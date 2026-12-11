"""``PiCameraSource`` with a fake picamera2 (the real one only exists on a Raspberry Pi)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from wbcal.config import FrameSourceKind, Settings
from wbcal.sources import CameraOptions, open_source, source_from_settings
from wbcal.vision.frames import FrameSource, FrameSourceError
from wbcal.vision.picamera import (
    AF_MODE_AUTO,
    AF_MODE_CONTINUOUS,
    AF_MODE_MANUAL,
    PiCameraSource,
)
from wbcal.vision.webcam import WebcamSource


class FakeCamera:
    def __init__(self, *, autofocus: bool = True, fail_capture_after: int | None = None) -> None:
        self.camera_controls: dict[str, Any] = {"AfMode": (0, 2, 0)} if autofocus else {}
        self.calls: list[tuple[str, Any]] = []
        self.captured = 0
        self.fail_capture_after = fail_capture_after
        self.size = (0, 0)

    def create_still_configuration(self, main: dict[str, Any], **kwargs: Any) -> Any:
        self.size = main["size"]
        self.calls.append(("config", (main, kwargs)))
        return {"main": main}

    def configure(self, config: Any) -> None:
        self.calls.append(("configure", config))

    def start(self) -> None:
        self.calls.append(("start", None))

    def set_controls(self, controls: dict[str, Any]) -> None:
        self.calls.append(("controls", controls))

    def autofocus_cycle(self) -> bool:
        self.calls.append(("autofocus_cycle", None))
        return True

    def capture_array(self, name: str = "main") -> Any:
        if self.fail_capture_after is not None and self.captured >= self.fail_capture_after:
            raise RuntimeError("Camera frontend has timed out!")
        self.captured += 1
        width, height = self.size
        image = np.zeros((height, width, 3), dtype=np.uint8)
        image[..., 0] = 10  # blue first: picamera2's RGB888 is B, G, R in memory
        image[..., 2] = 200
        return image

    def stop(self) -> None:
        self.calls.append(("stop", None))

    def close(self) -> None:
        self.calls.append(("close", None))


def source(camera: FakeCamera, **kwargs: Any) -> tuple[PiCameraSource, list[float]]:
    sleeps: list[float] = []
    ticks = iter(float(i) for i in range(1000))
    src = PiCameraSource(
        size=(64, 48),
        camera_factory=lambda index: camera,
        sleep=sleeps.append,
        monotonic=lambda: next(ticks),
        **kwargs,
    )
    return src, sleeps


def take(src: PiCameraSource, n: int) -> list[Any]:
    out = []
    frames = src.frames()
    for frame in frames:
        out.append(frame)
        if len(out) == n:
            break
    frames.close()  # runs the generator's clean-up, as a for loop that breaks would
    return out


def test_frames_are_bgr_with_timestamps_and_the_camera_is_released() -> None:
    camera = FakeCamera()
    src, sleeps = source(camera, fps=4)
    frames = take(src, 3)
    assert isinstance(src, FrameSource)
    assert [f.index for f in frames] == [0, 1, 2]
    assert frames[0].image.shape == (48, 64, 3)
    assert frames[0].image[0, 0].tolist() == [10, 0, 200]  # no colour conversion
    assert frames[1].timestamp > frames[0].timestamp
    assert sleeps[:2] == [0.25, 0.25]
    main, _ = camera.calls[0][1]
    assert main == {"size": (64, 48), "format": "RGB888"}
    assert [c for c, _ in camera.calls[-2:]] == ["stop", "close"]


def test_autofocus_once_focuses_then_holds_the_lens() -> None:
    camera = FakeCamera()
    take(source(camera)[0], 1)
    focus = [c for c in camera.calls if c[0] in ("controls", "autofocus_cycle")]
    assert focus == [
        ("controls", {"AfMode": AF_MODE_AUTO}),
        ("autofocus_cycle", None),
        ("controls", {"AfMode": AF_MODE_MANUAL}),
    ]


def test_continuous_autofocus() -> None:
    camera = FakeCamera()
    take(source(camera, autofocus="continuous")[0], 1)
    assert ("controls", {"AfMode": AF_MODE_CONTINUOUS}) in camera.calls
    assert ("autofocus_cycle", None) not in camera.calls


@pytest.mark.parametrize("autofocus", ["once", "continuous", "off"])
def test_fixed_focus_modules_get_no_focus_controls(autofocus: Any) -> None:
    camera = FakeCamera(autofocus=False)
    take(source(camera, autofocus=autofocus)[0], 1)
    assert not [c for c in camera.calls if c[0] in ("controls", "autofocus_cycle")]


def test_no_camera_is_a_frame_source_error() -> None:
    def missing(index: int) -> FakeCamera:
        raise IndexError("list index out of range")

    src = PiCameraSource(camera_factory=missing)
    with pytest.raises(FrameSourceError, match="cannot open Pi camera 0"):
        next(src.frames())


def test_a_camera_that_fails_to_start_is_closed() -> None:
    camera = FakeCamera()

    def broken_start() -> None:
        raise RuntimeError("Failed to start camera: Device or resource busy")

    camera.start = broken_start  # type: ignore[method-assign]
    src, _ = source(camera)
    with pytest.raises(FrameSourceError, match="cannot start"):
        next(src.frames())
    assert camera.calls[-1] == ("close", None)


def test_a_capture_timeout_ends_the_source_and_releases_the_camera() -> None:
    camera = FakeCamera(fail_capture_after=2)
    src, _ = source(camera)
    frames = src.frames()
    assert [next(frames).index, next(frames).index] == [0, 1]
    with pytest.raises(FrameSourceError, match="stopped returning frames"):
        next(frames)
    assert [c for c, _ in camera.calls[-2:]] == ["stop", "close"]


def test_missing_picamera2_explains_how_to_install_it() -> None:
    try:
        import picamera2  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        pass
    else:  # pragma: no cover - only on a Pi
        pytest.skip("picamera2 is installed here")
    with pytest.raises(FrameSourceError, match="apt install python3-picamera2"):
        next(PiCameraSource().frames())


@pytest.mark.parametrize("bad", [{"fps": 0}, {"size": (0, 10)}])
def test_invalid_options(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        PiCameraSource(**bad)


def test_open_source_understands_picamera() -> None:
    options = CameraOptions(fps=1.5, size=(1280, 720), autofocus="off")
    src = open_source("picamera:1", camera=options)
    assert isinstance(src, PiCameraSource)
    assert (src.index, src.fps, src.size, src.autofocus) == (1, 1.5, (1280, 720), "off")
    assert isinstance(open_source("picamera"), PiCameraSource)


def test_settings_choose_the_pi_camera_and_its_options() -> None:
    settings = Settings(
        frame_source=FrameSourceKind.PICAMERA,
        frame_source_arg="0",
        camera_fps=1.0,
        camera_size="1920x1080",  # type: ignore[arg-type]
        camera_autofocus="continuous",
    )
    src = source_from_settings(settings)
    assert isinstance(src, PiCameraSource)
    assert (src.fps, src.size, src.autofocus) == (1.0, (1920, 1080), "continuous")
    webcam = source_from_settings(
        settings.model_copy(update={"frame_source": FrameSourceKind.WEBCAM})
    )
    assert isinstance(webcam, WebcamSource)
    assert webcam.fps == 1.0


@pytest.mark.parametrize("bad", ["1920", "1920x", "0x1080", "wide x tall"])
def test_camera_size_must_be_width_x_height(bad: str) -> None:
    with pytest.raises(ValueError, match=r"WIDTHxHEIGHT|positive"):
        Settings(camera_size=bad)  # type: ignore[arg-type]
