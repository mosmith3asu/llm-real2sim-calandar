"""Frame sources: where camera frames come from (docs/implementation-plan.md, section 1).

Every source yields :class:`Frame` objects with a timestamp in seconds, so the change detector
works the same on a live camera, a recorded video, a folder of photos or a synthetic scene.
``WebcamSource`` works on a laptop; the Raspberry Pi camera is
:class:`wbcal.vision.picamera.PiCameraSource`.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

import cv2
import numpy as np
import numpy.typing as npt

ImageArray = npt.NDArray[np.uint8]
"""An 8-bit image, ``H x W x 3`` (BGR, OpenCV's order) or ``H x W`` (grayscale)."""

IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"})


@dataclass(frozen=True, slots=True)
class Frame:
    """One camera frame."""

    image: ImageArray
    """BGR image."""
    timestamp: float
    """Seconds since the source started."""
    index: int
    """Frame number, from 0."""


@runtime_checkable
class FrameSource(Protocol):
    """Anything that yields frames in time order."""

    def frames(self) -> Iterator[Frame]:
        """Yield frames until the source is exhausted (or forever, for a live camera)."""
        ...


class FrameSourceError(RuntimeError):
    """A source could not be opened or read."""


class VideoFileSource:
    """Frames from a video file; timestamps come from the file's frame rate."""

    def __init__(self, path: Path, *, every_nth: int = 1) -> None:
        if every_nth < 1:
            msg = "every_nth must be at least 1"
            raise ValueError(msg)
        self.path = path
        self.every_nth = every_nth

    def frames(self) -> Iterator[Frame]:
        if not self.path.is_file():
            msg = f"video file not found: {self.path}"
            raise FrameSourceError(msg)
        cap = cv2.VideoCapture(str(self.path))
        try:
            if not cap.isOpened():
                msg = f"cannot open video: {self.path}"
                raise FrameSourceError(msg)
            fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
            if fps <= 0:
                fps = 30.0
            index = 0
            while True:
                ok, image = cap.read()
                if not ok:
                    break
                if index % self.every_nth == 0:
                    yield Frame(
                        image=np.asarray(image, dtype=np.uint8), timestamp=index / fps, index=index
                    )
                index += 1
        finally:
            cap.release()


class ImageSequenceSource:
    """Frames from a folder of photos, sorted by name, ``interval`` seconds apart."""

    def __init__(self, folder: Path, *, interval: float = 1.0) -> None:
        if interval <= 0:
            msg = "interval must be positive"
            raise ValueError(msg)
        self.folder = folder
        self.interval = interval

    def paths(self) -> list[Path]:
        if not self.folder.is_dir():
            msg = f"image folder not found: {self.folder}"
            raise FrameSourceError(msg)
        return sorted(p for p in self.folder.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)

    def frames(self) -> Iterator[Frame]:
        for index, path in enumerate(self.paths()):
            image = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if image is None:
                msg = f"cannot read image: {path}"
                raise FrameSourceError(msg)
            yield Frame(
                image=np.asarray(image, dtype=np.uint8),
                timestamp=index * self.interval,
                index=index,
            )


class WebcamSource:
    """Frames from a local webcam (OpenCV device index), with wall-clock timestamps."""

    def __init__(self, device: int = 0, *, fps: float = 2.0) -> None:  # fps: WBCAL_CAMERA_FPS
        if fps <= 0:
            msg = "fps must be positive"
            raise ValueError(msg)
        self.device = device
        self.fps = fps

    def frames(self) -> Iterator[Frame]:  # pragma: no cover - needs a camera
        cap = cv2.VideoCapture(self.device)
        try:
            if not cap.isOpened():
                msg = f"cannot open webcam {self.device}"
                raise FrameSourceError(msg)
            start = time.monotonic()
            index = 0
            while True:
                ok, image = cap.read()
                if not ok:
                    msg = f"webcam {self.device} stopped returning frames"
                    raise FrameSourceError(msg)
                yield Frame(
                    image=np.asarray(image, dtype=np.uint8),
                    timestamp=time.monotonic() - start,
                    index=index,
                )
                index += 1
                time.sleep(1.0 / self.fps)
        finally:
            cap.release()


def read_image(path: Path) -> ImageArray:
    """Read a BGR image or raise :class:`FrameSourceError`."""
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        msg = f"cannot read image: {path}"
        raise FrameSourceError(msg)
    return np.asarray(image, dtype=np.uint8)
