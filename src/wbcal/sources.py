"""Open a frame source from a command-line ``--source`` value or from settings."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from wbcal.config import Autofocus, FrameSourceKind, Settings
from wbcal.synth.scene import Scenario, SyntheticSceneSource
from wbcal.vision.frames import (
    FrameSource,
    ImageSequenceSource,
    VideoFileSource,
    WebcamSource,
)
from wbcal.vision.picamera import PiCameraSource


@dataclass(frozen=True, slots=True)
class CameraOptions:
    """How live cameras are driven (``WBCAL_CAMERA_*``)."""

    fps: float = 2.0
    size: tuple[int, int] = (2304, 1296)
    autofocus: Autofocus = "once"

    @classmethod
    def from_settings(cls, settings: Settings) -> CameraOptions:
        return cls(
            fps=settings.camera_fps,
            size=settings.camera_size,
            autofocus=settings.camera_autofocus,
        )


def _camera(kind: str, index: str, camera: CameraOptions) -> FrameSource:
    number = int(index or "0")
    if kind == "picamera":
        return PiCameraSource(number, size=camera.size, fps=camera.fps, autofocus=camera.autofocus)
    return WebcamSource(number, fps=camera.fps)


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
    - ``webcam`` or ``webcam:N``: a local camera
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
