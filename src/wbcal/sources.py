"""Open a frame source from a command-line ``--source`` value."""

from __future__ import annotations

from pathlib import Path

from wbcal.synth.scene import Scenario, SyntheticSceneSource
from wbcal.vision.frames import FrameSource, ImageSequenceSource, VideoFileSource, WebcamSource


def open_source(spec: str, *, interval: float = 1.0, every_nth: int = 1) -> FrameSource:
    """Turn ``spec`` into a source.

    - ``scene.yaml``: a synthetic scenario (see ``tests/data/scenarios``)
    - a folder: photos in name order, ``interval`` seconds apart
    - ``webcam`` or ``webcam:N``: a local camera
    - anything else: a video file
    """
    if spec == "webcam" or spec.startswith("webcam:"):
        _, _, index = spec.partition(":")
        return WebcamSource(int(index or "0"))
    path = Path(spec)
    if path.suffix.lower() in {".yaml", ".yml"}:
        return SyntheticSceneSource(Scenario.load(path))
    if path.is_dir():
        return ImageSequenceSource(path, interval=interval)
    return VideoFileSource(path, every_nth=every_nth)
