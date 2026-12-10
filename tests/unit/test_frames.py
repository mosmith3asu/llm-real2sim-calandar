from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from wbcal.sources import open_source
from wbcal.synth.scene import SyntheticSceneSource
from wbcal.vision.frames import (
    FrameSource,
    FrameSourceError,
    ImageSequenceSource,
    VideoFileSource,
    read_image,
)
from wbcal.vision.webcam import WebcamSource

REPO = Path(__file__).resolve().parents[2]


def _write_video(path: Path, count: int, fps: float = 4.0) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), fps, (64, 48))
    for i in range(count):
        writer.write(np.full((48, 64, 3), i * 20, dtype=np.uint8))
    writer.release()


def test_video_file_source(tmp_path: Path) -> None:
    path = tmp_path / "clip.avi"
    _write_video(path, 6)
    frames = list(VideoFileSource(path).frames())
    assert [f.index for f in frames] == list(range(6))
    assert frames[2].timestamp == pytest.approx(0.5)
    assert frames[0].image.shape == (48, 64, 3)
    assert isinstance(VideoFileSource(path), FrameSource)


def test_video_every_nth(tmp_path: Path) -> None:
    path = tmp_path / "clip.avi"
    _write_video(path, 6)
    assert [f.index for f in VideoFileSource(path, every_nth=2).frames()] == [0, 2, 4]


def test_missing_video(tmp_path: Path) -> None:
    with pytest.raises(FrameSourceError, match="not found"):
        list(VideoFileSource(tmp_path / "nope.mp4").frames())


def test_unreadable_video(tmp_path: Path) -> None:
    path = tmp_path / "bad.mp4"
    path.write_bytes(b"not a video")
    with pytest.raises(FrameSourceError, match="cannot open"):
        list(VideoFileSource(path).frames())


def test_image_sequence(tmp_path: Path) -> None:
    for name in ("b.png", "a.jpg", "notes.txt"):
        if name.endswith(".txt"):
            (tmp_path / name).write_text("x")
        else:
            cv2.imwrite(str(tmp_path / name), np.zeros((10, 12, 3), dtype=np.uint8))
    frames = list(ImageSequenceSource(tmp_path, interval=5).frames())
    assert [f.timestamp for f in frames] == [0, 5]
    assert ImageSequenceSource(tmp_path).paths()[0].name == "a.jpg"


def test_image_sequence_errors(tmp_path: Path) -> None:
    with pytest.raises(FrameSourceError, match="not found"):
        list(ImageSequenceSource(tmp_path / "missing").frames())
    (tmp_path / "broken.jpg").write_bytes(b"nope")
    with pytest.raises(FrameSourceError, match="cannot read"):
        list(ImageSequenceSource(tmp_path).frames())
    with pytest.raises(FrameSourceError, match="cannot read"):
        read_image(tmp_path / "broken.jpg")


@pytest.mark.parametrize(
    "make",
    [
        lambda p: VideoFileSource(p, every_nth=0),
        lambda p: ImageSequenceSource(p, interval=0),
        lambda p: WebcamSource(0, fps=0),
    ],
)
def test_bad_arguments(make: object, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        make(tmp_path)  # type: ignore[operator]


def test_open_source_dispatch(tmp_path: Path) -> None:
    scenario = REPO / "tests" / "data" / "scenarios" / "erase_event.yaml"
    assert isinstance(open_source(str(scenario)), SyntheticSceneSource)
    assert isinstance(open_source(str(tmp_path)), ImageSequenceSource)
    assert isinstance(open_source(str(tmp_path / "x.mp4")), VideoFileSource)
    cam = open_source("webcam:2")
    assert isinstance(cam, WebcamSource)
    assert cam.device == 2
    assert isinstance(open_source("webcam"), WebcamSource)
