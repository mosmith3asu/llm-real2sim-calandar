"""Image filters applied to the board photo before Claude reads it (docs/image-filters.md).

Each filter is off by default, so an untuned install sends exactly the image it always has
(same bytes, same hash, so recorded fixtures keep replaying). ``wbcal filters tune`` picks
settings that cut the fast tier's ``[?]``/``[!]`` tags on photos from this camera and saves them
to ``WBCAL_IMAGE_FILTERS_FILE``; :func:`wbcal.extract.image.prepare_image` applies them to every
image sent to Claude after that.

The filters run on the working-size image (after the crop and the resize), in a fixed order:

1. ``denoise``: edge-preserving bilateral smoothing of sensor noise.
2. ``flatten_background``: divide out the board's own brightness (glare, shadows, a lighting
   gradient), so the board turns an even white and only the writing is left.
3. ``white_balance``: make the board's brightest area neutral grey (removes a colour cast,
   which also helps tell marker colours apart, R3).
4. ``clahe``: local contrast (CLAHE on the lightness channel only, colours unchanged).
5. ``gamma``: values above 1 darken mid-tones, so faint strokes get heavier.
6. ``saturation``: values above 1 make marker colours stronger.
7. ``sharpen``: unsharp mask for soft focus.

Colour is never dropped: a different marker colour is a separate event (spec R3).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wbcal.vision.frames import ImageArray

FILE_VERSION = 1


class FilterFileError(ValueError):
    """The filter settings file exists but cannot be used."""


class ImageFilters(BaseModel):
    """Filter settings. The defaults leave the image untouched."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    denoise: int = Field(
        default=0, ge=0, le=100, description="Bilateral filter strength (sigma); 0 is off."
    )
    flatten_background: float = Field(
        default=0.0,
        ge=0.0,
        le=20.0,
        description="Background size as a percentage of the long edge; 0 is off.",
    )
    white_balance: bool = Field(default=False, description="Neutralise the board's colour cast.")
    clahe: float = Field(default=0.0, ge=0.0, le=10.0, description="CLAHE clip limit; 0 is off.")
    gamma: float = Field(
        default=1.0, ge=0.3, le=3.0, description="Above 1 darkens mid-tones; 1 is off."
    )
    saturation: float = Field(
        default=1.0, ge=0.0, le=3.0, description="Colour saturation multiplier; 1 is off."
    )
    sharpen: float = Field(
        default=0.0, ge=0.0, le=3.0, description="Unsharp-mask amount; 0 is off."
    )

    @property
    def is_identity(self) -> bool:
        """True when no filter is on (the image is sent as is)."""
        return self == ImageFilters()

    def active(self) -> dict[str, Any]:
        """The filters that are on, with their values."""
        off = ImageFilters()
        return {
            name: value for name, value in self.model_dump().items() if value != getattr(off, name)
        }

    def describe(self) -> str:
        active = self.active()
        if not active:
            return "none (image sent as captured)"
        return ", ".join(f"{name}={_fmt(value)}" for name, value in active.items())


def _fmt(value: object) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


# ---------------------------------------------------------------- the filters


def _denoise(image: ImageArray, strength: int) -> ImageArray:
    return np.asarray(cv2.bilateralFilter(image, 7, float(strength), float(strength)), np.uint8)


def _flatten_background(image: ImageArray, percent: float) -> ImageArray:
    """Divide each channel by an estimate of the bare board behind the writing.

    The estimate is a grey-level closing (which removes strokes thinner than the kernel)
    followed by a blur; dividing by it evens out glare and shadows and leaves ink dark.
    """
    long_edge = max(image.shape[:2])
    size = max(3, round(long_edge * percent / 100) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    background = cv2.morphologyEx(image, cv2.MORPH_CLOSE, kernel)
    background = cv2.GaussianBlur(background, (0, 0), size / 2)
    flat = image.astype(np.float32) / np.maximum(background.astype(np.float32), 1.0) * 255.0
    return np.asarray(np.clip(flat, 0, 255), dtype=np.uint8)


def _white_balance(image: ImageArray) -> ImageArray:
    """White-patch balance on the brightest fifth of the image (the bare board)."""
    lightness = image.astype(np.float32).mean(axis=2)
    bright = lightness >= np.percentile(lightness, 80)
    if not bright.any():
        return image
    means = image[bright].astype(np.float32).mean(axis=0)
    gains = means.mean() / np.maximum(means, 1.0)
    balanced = image.astype(np.float32) * gains[np.newaxis, np.newaxis, :]
    return np.asarray(np.clip(balanced, 0, 255), dtype=np.uint8)


def _clahe(image: ImageArray, clip: float) -> ImageArray:
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    lightness, a, b = cv2.split(lab)
    lightness = cv2.createCLAHE(clipLimit=clip, tileGridSize=(8, 8)).apply(lightness)
    return np.asarray(cv2.cvtColor(cv2.merge((lightness, a, b)), cv2.COLOR_LAB2BGR), np.uint8)


def _gamma(image: ImageArray, gamma: float) -> ImageArray:
    table = np.clip(((np.arange(256) / 255.0) ** gamma) * 255.0, 0, 255).astype(np.uint8)
    return np.asarray(cv2.LUT(image, table), dtype=np.uint8)


def _saturation(image: ImageArray, factor: float) -> ImageArray:
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV).astype(np.float32)
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * factor, 0, 255)
    return np.asarray(cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR), dtype=np.uint8)


def _sharpen(image: ImageArray, amount: float) -> ImageArray:
    blurred = cv2.GaussianBlur(image, (0, 0), 1.5)
    return np.asarray(cv2.addWeighted(image, 1.0 + amount, blurred, -amount, 0), dtype=np.uint8)


def apply_filters(image: ImageArray, filters: ImageFilters) -> ImageArray:
    """Apply ``filters`` to a BGR image. Returns ``image`` itself when every filter is off."""
    if filters.is_identity:
        return image
    out = np.ascontiguousarray(image)
    if filters.denoise:
        out = _denoise(out, filters.denoise)
    if filters.flatten_background:
        out = _flatten_background(out, filters.flatten_background)
    if filters.white_balance:
        out = _white_balance(out)
    if filters.clahe:
        out = _clahe(out, filters.clahe)
    if filters.gamma != 1.0:
        out = _gamma(out, filters.gamma)
    if filters.saturation != 1.0:
        out = _saturation(out, filters.saturation)
    if filters.sharpen:
        out = _sharpen(out, filters.sharpen)
    return out


# ---------------------------------------------------------------- the settings file


def load_filters(path: Path) -> ImageFilters:
    """Read the tuned filters. A missing file means every filter is off."""
    if not path.is_file():
        return ImageFilters()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return ImageFilters.model_validate(data["filters"])
    except (OSError, ValueError, KeyError, TypeError, ValidationError) as exc:
        msg = f"{path} is not a usable image filter file: {exc}"
        raise FilterFileError(msg) from exc


def read_filter_file(path: Path) -> dict[str, Any]:
    """The whole file, tuning notes included (``wbcal filters show``)."""
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def save_filters(
    path: Path,
    filters: ImageFilters,
    tuning: dict[str, Any] | None = None,
    *,
    now: dt.datetime | None = None,
) -> Path:
    """Write ``filters`` (and how they were chosen) to ``path`` as JSON."""
    record: dict[str, Any] = {
        "version": FILE_VERSION,
        "saved_at": (now or dt.datetime.now(dt.UTC)).isoformat(timespec="seconds"),
        "filters": filters.model_dump(),
        "active": filters.describe(),
    }
    if tuning is not None:
        record["tuning"] = tuning
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return path
