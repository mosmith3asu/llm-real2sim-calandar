"""Write a set of seeded synthetic boards with their truth (``wbcal synth``).

Each board gets its own folder::

    board_007/
        board.jpg    # the camera photo
        truth.json   # SyntheticTruth: generator version, seed, board corners, WhiteboardReading

Photos are JPEG rather than PNG to keep the checked-in set small; real camera frames are JPEG
too, so the extractor sees the same kind of artefacts.
"""

from __future__ import annotations

from pathlib import Path

import cv2
from pydantic import BaseModel, ConfigDict

from wbcal.contract import WhiteboardReading
from wbcal.synth.board import (
    GENERATOR_VERSION,
    design_board,
    photo_style,
    render_board,
    render_photo,
    truth_reading,
)

PHOTO_NAME = "board.jpg"
TRUTH_NAME = "truth.json"
JPEG_QUALITY = 85


class SyntheticTruth(BaseModel):
    """Ground truth for one synthetic board photo."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    generator_version: int
    seed: int
    format: str
    image: str
    image_size: tuple[int, int]
    board_corners: list[tuple[float, float]]
    """Writing-surface corners in the photo: top-left, top-right, bottom-right, bottom-left."""
    reading: WhiteboardReading
    """What a perfect reader returns for this photo."""

    @classmethod
    def load(cls, path: Path) -> SyntheticTruth:
        return cls.model_validate_json(path.read_text(encoding="utf-8"))


def write_board(out_dir: Path, seed: int, size: tuple[int, int] = (1280, 960)) -> SyntheticTruth:
    """Render board ``seed`` into ``out_dir`` and return its truth."""
    design = design_board(seed)
    style = photo_style(seed, size, board_size=design.size)
    photo = render_photo(render_board(design), style, noise_seed=seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_dir / PHOTO_NAME), photo, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    truth = SyntheticTruth(
        generator_version=GENERATOR_VERSION,
        seed=seed,
        format=design.format.value,
        image=PHOTO_NAME,
        image_size=size,
        board_corners=[(round(x, 2), round(y, 2)) for x, y in style.corners],
        reading=truth_reading(design),
    )
    (out_dir / TRUTH_NAME).write_text(truth.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return truth


def write_dataset(
    root: Path, count: int, first_seed: int = 0, size: tuple[int, int] = (1280, 960)
) -> list[SyntheticTruth]:
    """Write ``count`` boards with seeds ``first_seed`` .. ``first_seed + count - 1``."""
    return [
        write_board(root / f"board_{seed:03d}", seed, size)
        for seed in range(first_seed, first_seed + count)
    ]


def load_dataset(root: Path) -> list[tuple[Path, SyntheticTruth]]:
    """Every ``(photo path, truth)`` pair under ``root``, in folder order."""
    pairs = []
    for folder in sorted(p for p in root.iterdir() if (p / TRUTH_NAME).is_file()):
        truth = SyntheticTruth.load(folder / TRUTH_NAME)
        pairs.append((folder / truth.image, truth))
    return pairs
