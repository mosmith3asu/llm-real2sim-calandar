"""Open a frame source from a command-line ``--source`` value or from settings."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from wbcal.config import Autofocus, FrameSourceKind, Settings
from wbcal.synth.scene import Scenario, SyntheticSceneSource
from wbcal.vision.frames import (
    FrameSource,
    ImageSequenceSource,
    RotatedSource,
    VideoFileSource,
)
from wbcal.vision.picamera import PiCameraSource
from wbcal.vision.webcam import WebcamSource

PICAMERA_SIZE = (2304, 1296)
"""Camera Module 3's full-view binned mode."""
WEBCAM_SIZE = (1920, 1080)
"""1080p: what most USB webcams deliver at full rate with MJPG."""


@dataclass(frozen=True, slots=True)
class CameraOptions:
    """How live cameras are driven (``WBCAL_CAMERA_*``)."""

    fps: float = 2.0
    size: tuple[int, int] | None = None
    """``None``: each camera's default (``PICAMERA_SIZE`` or ``WEBCAM_SIZE``)."""
    autofocus: Autofocus = "once"
    fourcc: str | None = "MJPG"
    """Webcam pixel format; ``None`` keeps the camera's default."""
    rotate: int = 0
    """Degrees to turn each frame clockwise (``WBCAL_CAMERA_ROTATE``)."""

    @classmethod
    def from_settings(cls, settings: Settings) -> CameraOptions:
        return cls(
            fps=settings.camera_fps,
            size=settings.camera_size,
            autofocus=settings.camera_autofocus,
            fourcc=None if settings.camera_fourcc == "auto" else settings.camera_fourcc,
            rotate=settings.camera_rotate,
        )


def webcam_device(arg: str) -> int | str:
    """``"1"`` is camera number 1; anything else (``/dev/v4l/by-id/...``) is a device path."""
    text = arg.strip()
    if not text:
        return 0
    return int(text) if text.isdigit() else text


def _camera(kind: str, index: str, camera: CameraOptions) -> FrameSource:
    source: FrameSource
    if kind == "picamera":
        source = PiCameraSource(
            int(index or "0"),
            size=camera.size or PICAMERA_SIZE,
            fps=camera.fps,
            autofocus=camera.autofocus,
        )
    else:
        source = WebcamSource(
            webcam_device(index),
            fps=camera.fps,
            size=camera.size or WEBCAM_SIZE,
            fourcc=camera.fourcc,
            autofocus=camera.autofocus,
        )
    return RotatedSource(source, camera.rotate) if camera.rotate else source


def open_source(
    spec: str,
    *,
    interval: float = 1.0,
    every_nth: int = 1,
    camera: CameraOptions | None = None,
) -> FrameSource:
    """Turn ``spec`` into a source.

    - ``scene.yaml``: a synthetic scenario (see ``tests/data/scenarios``)
    - a folder: photos in name order, ``interval`` seconds apart
    - ``webcam``, ``webcam:N`` or ``webcam:/dev/...``: a USB or laptop webcam
    - ``picamera`` or ``picamera:N``: a Raspberry Pi camera module
    - anything else: a video file
    """
    for kind in ("webcam", "picamera"):
        if spec == kind or spec.startswith(f"{kind}:"):
            _, _, index = spec.partition(":")
            return _camera(kind, index, camera or CameraOptions())
    path = Path(spec)
    if path.suffix.lower() in {".yaml", ".yml"}:
        return SyntheticSceneSource(Scenario.load(path))
    if path.is_dir():
        return ImageSequenceSource(path, interval=interval)
    return VideoFileSource(path, every_nth=every_nth)


def source_from_settings(settings: Settings) -> FrameSource:
    """The source named by ``WBCAL_FRAME_SOURCE`` and ``WBCAL_FRAME_SOURCE_ARG``."""
    kind, arg = settings.frame_source, settings.frame_source_arg
    if kind in (FrameSourceKind.PICAMERA, FrameSourceKind.WEBCAM):
        return _camera(kind.value, arg, CameraOptions.from_settings(settings))
    if kind is FrameSourceKind.SYNTHETIC:
        return SyntheticSceneSource(Scenario.load(Path(arg)))
    if kind is FrameSourceKind.IMAGES:
        return ImageSequenceSource(Path(arg))
    return VideoFileSource(Path(arg))
