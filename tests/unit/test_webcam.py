"""``WebcamSource`` with a fake ``cv2.VideoCapture``, and the webcam doctor check."""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import structlog

from wbcal.config import FrameSourceKind, Settings
from wbcal.doctor import Status, check_camera
from wbcal.sources import CameraOptions, open_source, source_from_settings, webcam_device
from wbcal.vision.frames import FrameSourceError
from wbcal.vision.picamera import PiCameraSource
from wbcal.vision.webcam import WebcamSource, fourcc_code, fourcc_text

pytestmark = pytest.mark.unit


@pytest.fixture
def logs() -> Iterator[list[dict[str, Any]]]:
    """Every log event, whatever level an earlier test configured."""
    saved = structlog.get_config()
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.DEBUG))
    try:
        with structlog.testing.capture_logs() as captured:
            yield captured
    finally:
        structlog.configure(**saved)


class FakeCapture:
    """Behaves like a UVC webcam behind OpenCV's V4L2 backend.

    Opens at 640x480 YUYV, like most USB webcams, and snaps a requested size to the nearest
    one in ``modes``; ``read`` returns frames of the current size.
    """

    def __init__(
        self,
        *,
        opened: bool = True,
        modes: tuple[tuple[int, int], ...] = ((640, 480), (1280, 720), (1920, 1080)),
        autofocus: bool = True,
        fourcc_ok: bool = True,
        failed_reads: int = 0,
        die_after: int | None = None,
    ) -> None:
        self.opened = opened
        self.modes = modes
        self.autofocus = autofocus
        self.fourcc_ok = fourcc_ok
        self.failed_reads = failed_reads
        self.die_after = die_after
        self.props: dict[int, float] = {
            cv2.CAP_PROP_FRAME_WIDTH: 640,
            cv2.CAP_PROP_FRAME_HEIGHT: 480,
            cv2.CAP_PROP_FOURCC: fourcc_code("YUYV"),
        }
        self.sets: list[tuple[int, float]] = []
        self.reads = 0
        self.released = False

    def isOpened(self) -> bool:
        return self.opened

    def set(self, prop: int, value: float) -> bool:
        self.sets.append((prop, value))
        if prop == cv2.CAP_PROP_AUTOFOCUS and not self.autofocus:
            return False
        if prop == cv2.CAP_PROP_FOURCC and not self.fourcc_ok:
            return False
        self.props[prop] = value
        if prop in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT):
            want = (
                int(self.props[cv2.CAP_PROP_FRAME_WIDTH]),
                int(self.props[cv2.CAP_PROP_FRAME_HEIGHT]),
            )
            near = min(self.modes, key=lambda m: abs(m[0] - want[0]) + abs(m[1] - want[1]))
            self.props[cv2.CAP_PROP_FRAME_WIDTH], self.props[cv2.CAP_PROP_FRAME_HEIGHT] = near
        return True

    def get(self, prop: int) -> float:
        return self.props.get(prop, -1.0)

    def read(self) -> tuple[bool, Any]:
        if self.die_after is not None and self.reads >= self.die_after:
            return False, None
        if self.failed_reads > 0:
            self.failed_reads -= 1
            return False, None
        self.reads += 1
        width = int(self.props[cv2.CAP_PROP_FRAME_WIDTH])
        height = int(self.props[cv2.CAP_PROP_FRAME_HEIGHT])
        return True, np.full((height, width, 3), 128, dtype=np.uint8)

    def release(self) -> None:
        self.released = True

    def autofocus_values(self) -> list[float]:
        return [v for p, v in self.sets if p == cv2.CAP_PROP_AUTOFOCUS]


def source(capture: FakeCapture, **kwargs: Any) -> tuple[WebcamSource, list[float]]:
    sleeps: list[float] = []
    clock = iter(float(i) * 0.5 for i in range(10_000))  # each tick: half a second
    opened: list[int | str] = []

    def factory(device: int | str) -> FakeCapture:
        opened.append(device)
        return capture

    src = WebcamSource(
        kwargs.pop("device", 0),
        capture_factory=factory,
        sleep=sleeps.append,
        monotonic=lambda: next(clock),
        **kwargs,
    )
    return src, sleeps


def take(src: WebcamSource, n: int) -> list[Any]:
    frames = src.frames()
    out = [next(frames) for _ in range(n)]
    frames.close()
    return out


def test_asks_for_1080p_mjpg_before_reading() -> None:
    capture = FakeCapture()
    src, sleeps = source(capture, fps=2.0)
    frames = take(src, 3)
    assert frames[0].image.shape == (1080, 1920, 3)
    props = [p for p, _ in capture.sets]
    # MJPG first (V4L2 needs the format before the size), then the size, then a short buffer.
    assert props[:4] == [
        cv2.CAP_PROP_FOURCC,
        cv2.CAP_PROP_FRAME_WIDTH,
        cv2.CAP_PROP_FRAME_HEIGHT,
        cv2.CAP_PROP_BUFFERSIZE,
    ]
    assert fourcc_text(capture.get(cv2.CAP_PROP_FOURCC)) == "MJPG"
    assert capture.get(cv2.CAP_PROP_BUFFERSIZE) == 1
    assert [f.index for f in frames] == [0, 1, 2]
    assert sleeps.count(0.5) >= 2
    assert capture.released


def test_without_settings_a_webcam_is_not_left_at_640x480() -> None:
    src = source_from_settings(Settings(frame_source=FrameSourceKind.WEBCAM))
    assert isinstance(src, WebcamSource)
    assert src.size == (1920, 1080)
    assert src.fourcc == "MJPG"


def test_logs_the_size_the_camera_really_gives(logs: list[dict[str, Any]]) -> None:
    capture = FakeCapture(modes=((640, 480), (1280, 720)))
    src, _ = source(capture, size=(1920, 1080))
    frames = take(src, 1)
    assert frames[0].image.shape == (720, 1280, 3)
    opened = next(e for e in logs if e["event"] == "camera_opened")
    assert opened["size"] == "1280x720"
    assert opened["requested_size"] == "1920x1080"
    adjusted = next(e for e in logs if e["event"] == "camera_size_adjusted")
    assert adjusted["actual"] == "1280x720"


def test_exact_size_logs_no_adjustment(logs: list[dict[str, Any]]) -> None:
    src, _ = source(FakeCapture(), size=(1280, 720))
    take(src, 1)
    assert not [e for e in logs if e["event"] == "camera_size_adjusted"]


def test_fourcc_none_leaves_the_camera_format() -> None:
    capture = FakeCapture()
    src, _ = source(capture, fourcc=None)
    take(src, 1)
    assert cv2.CAP_PROP_FOURCC not in [p for p, _ in capture.sets]


def test_unsupported_fourcc_is_logged_not_fatal(logs: list[dict[str, Any]]) -> None:
    src, _ = source(FakeCapture(fourcc_ok=False))
    take(src, 1)
    assert any(e["event"] == "camera_fourcc_unsupported" for e in logs)


def test_autofocus_once_focuses_then_locks() -> None:
    capture = FakeCapture()
    src, _ = source(capture, autofocus="once", focus_seconds=2.0, warmup_frames=1)
    take(src, 1)
    assert capture.autofocus_values() == [1, 0]
    # Frames read while focusing (2 s at the fake clock's half-second ticks) are skipped.
    assert capture.reads > 2


@pytest.mark.parametrize(("mode", "expected"), [("continuous", [1]), ("off", [0])])
def test_autofocus_continuous_and_off(mode: str, expected: list[int]) -> None:
    capture = FakeCapture()
    src, _ = source(capture, autofocus=mode)
    take(src, 1)
    assert capture.autofocus_values() == expected


def test_camera_without_autofocus_still_works(logs: list[dict[str, Any]]) -> None:
    src, _ = source(FakeCapture(autofocus=False), autofocus="once")
    frames = take(src, 2)
    assert len(frames) == 2
    assert any(e["event"] == "camera_autofocus_unsupported" for e in logs)


def test_warmup_frames_are_skipped() -> None:
    capture = FakeCapture()
    src, _ = source(capture, autofocus="off", warmup_frames=5)
    frames = take(src, 1)
    assert frames[0].index == 0
    assert capture.reads == 6


def test_a_few_failed_reads_are_tolerated() -> None:
    src, _ = source(FakeCapture(failed_reads=3), autofocus="off", warmup_frames=0)
    assert len(take(src, 2)) == 2


def test_camera_that_stops_raises_and_releases() -> None:
    capture = FakeCapture(die_after=3)
    src, _ = source(capture, autofocus="off", warmup_frames=0)
    frames = src.frames()
    next(frames)
    next(frames)
    next(frames)
    with pytest.raises(FrameSourceError, match="stopped returning frames"):
        next(frames)
    assert capture.released


def test_camera_that_does_not_open() -> None:
    capture = FakeCapture(opened=False)
    src, _ = source(capture, device=3)
    with pytest.raises(FrameSourceError, match="cannot open webcam 3"):
        next(src.frames())
    assert capture.released


@pytest.mark.parametrize(
    "kwargs",
    [{"fps": 0}, {"size": (0, 1080)}, {"fourcc": "MJPEG"}, {"autofocus": "sometimes"}],
)
def test_bad_arguments(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        WebcamSource(0, **kwargs)


# ----------------------------------------------------------------------------- wiring


def test_device_is_a_number_or_a_path() -> None:
    assert webcam_device("") == 0
    assert webcam_device("2") == 2
    path = "/dev/v4l/by-id/usb-Logi_C920-video-index0"
    assert webcam_device(path) == path
    src = open_source(f"webcam:{path}")
    assert isinstance(src, WebcamSource)
    assert src.device == path


def test_settings_reach_the_webcam() -> None:
    settings = Settings(
        frame_source=FrameSourceKind.WEBCAM,
        frame_source_arg="1",
        camera_fps=1.0,
        camera_size="1280x720",  # type: ignore[arg-type]
        camera_autofocus="off",
        camera_fourcc="YUYV",
    )
    src = source_from_settings(settings)
    assert isinstance(src, WebcamSource)
    assert (src.device, src.fps, src.size, src.autofocus, src.fourcc) == (
        1,
        1.0,
        (1280, 720),
        "off",
        "YUYV",
    )
    auto = CameraOptions.from_settings(settings.model_copy(update={"camera_fourcc": "auto"}))
    assert auto.fourcc is None


def test_blank_size_means_each_cameras_default() -> None:
    settings = Settings(frame_source=FrameSourceKind.PICAMERA)
    assert settings.camera_size is None
    pi = source_from_settings(settings)
    assert isinstance(pi, PiCameraSource)
    assert pi.size == (2304, 1296)


@pytest.mark.parametrize("bad", ["MJPEG", "mj", "M-PG"])
def test_camera_fourcc_is_validated(bad: str) -> None:
    with pytest.raises(ValueError, match="camera_fourcc"):
        Settings(camera_fourcc=bad)


# ----------------------------------------------------------------------------- doctor


def fake_dev(tmp_path: Path, *names: str) -> Path:
    dev = tmp_path / "dev"
    (dev / "v4l" / "by-id").mkdir(parents=True)
    for name in names:
        (dev / name).touch()
    return dev


def test_doctor_finds_the_webcam(tmp_path: Path) -> None:
    dev = fake_dev(tmp_path, "video0", "video1")
    check = check_camera(Settings(), platform="linux", dev=dev)
    assert check is not None and check.status is Status.OK
    assert "video0" in check.detail
    assert "1920x1080 MJPG" in check.detail


def test_doctor_warns_when_the_webcam_is_missing(tmp_path: Path) -> None:
    dev = fake_dev(tmp_path, "video2", "video3")
    (dev / "v4l" / "by-id" / "usb-Cam-video-index0").touch()
    check = check_camera(Settings(frame_source_arg="0"), platform="linux", dev=dev)
    assert check is not None and check.status is Status.WARN
    assert "video2" in check.detail
    assert "usb-Cam-video-index0" in (check.hint or "")


def test_doctor_checks_a_webcam_path(tmp_path: Path) -> None:
    dev = fake_dev(tmp_path)
    path = dev / "v4l" / "by-id" / "usb-Cam-video-index0"
    path.touch()
    check = check_camera(Settings(frame_source_arg=str(path)), platform="linux", dev=dev)
    assert check is not None and check.status is Status.OK


def test_doctor_skips_webcams_off_linux() -> None:
    assert check_camera(Settings(), platform="win32") is None


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need extra rights on Windows")
def test_a_device_path_is_opened_by_its_camera_number(tmp_path: Path) -> None:
    """opencv-python's V4L2 backend can't open by name, so by-id paths must become numbers."""
    from wbcal.vision.webcam import device_index

    node = tmp_path / "video2"
    node.touch()
    link = tmp_path / "usb-Sonix_USB_Live_camera-video-index0"
    link.symlink_to(node)
    assert device_index(str(link)) == 2
    assert device_index(str(node)) == 2
    assert device_index(3) == 3
    missing = str(tmp_path / "gone-video-index0")
    assert device_index(missing) == missing
    other = tmp_path / "not-a-camera"
    other.touch()
    assert device_index(str(other)) == str(other)


def test_rotation_turns_camera_frames_clockwise() -> None:
    from wbcal.vision.frames import Frame, RotatedSource

    class Tall:
        def frames(self) -> Any:
            image = np.zeros((2, 3, 3), dtype=np.uint8)
            image[0, 0] = 255  # top-left corner marked
            yield Frame(image=image, timestamp=1.5, index=7)

    (frame,) = RotatedSource(Tall(), 90).frames()
    assert frame.image.shape == (3, 2, 3)
    assert frame.image[0, 1].tolist() == [255, 255, 255]  # top-left went to top-right
    assert (frame.timestamp, frame.index) == (1.5, 7)
    (upside_down,) = RotatedSource(Tall(), 180).frames()
    assert upside_down.image[1, 2].tolist() == [255, 255, 255]
    (left,) = RotatedSource(Tall(), 270).frames()
    assert left.image[2, 0].tolist() == [255, 255, 255]
    with pytest.raises(ValueError, match="90, 180 or 270"):
        RotatedSource(Tall(), 45)


def test_camera_rotate_setting_wraps_live_cameras_only() -> None:
    from wbcal.vision.frames import RotatedSource

    settings = Settings(frame_source=FrameSourceKind.WEBCAM, camera_rotate=90)
    src = source_from_settings(settings)
    assert isinstance(src, RotatedSource) and src.degrees == 90
    assert isinstance(src.source, WebcamSource)
    assert isinstance(source_from_settings(settings.model_copy(update={"camera_rotate": 0})),
                      WebcamSource)  # fmt: skip
    with pytest.raises(ValueError):
        Settings(camera_rotate=45)
