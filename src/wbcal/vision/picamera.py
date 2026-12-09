"""``PiCameraSource``: frames from a Raspberry Pi camera module through picamera2.

picamera2 is installed from apt (``python3-picamera2``), not PyPI, because it needs the
libcamera bindings built for the system Python; the app's venv is created with
``--system-site-packages`` so it can import it (``scripts/install-pi.sh``, ADR 0009). On any
other machine the import fails and the source raises :class:`FrameSourceError` with a hint.

Two choices keep the change detector calm:

- **Focus is set once.** On a Camera Module 3 the source runs one autofocus cycle when the
  camera opens and then holds the lens still (``autofocus="once"``). Continuous autofocus
  hunts when someone walks past, which looks like a change to the whole board.
  ``"continuous"`` and ``"off"`` (fixed-focus modules) are available too.
- **Frames are slow on purpose.** The board changes a few times a day; ``fps`` (2 by default)
  is enough to see someone writing and keeps the Pi's CPU mostly idle.

picamera2's ``RGB888`` format stores pixels in B, G, R order, which is what OpenCV expects, so
frames need no colour conversion.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from typing import Any, Literal, Protocol

import numpy as np

from wbcal.log import get_logger
from wbcal.vision.frames import Frame, FrameSourceError

log = get_logger(__name__)

Autofocus = Literal["once", "continuous", "off"]

# libcamera's AfMode values (controls::AfModeEnum): Manual, Auto, Continuous.
AF_MODE_MANUAL = 0
AF_MODE_AUTO = 1
AF_MODE_CONTINUOUS = 2

INSTALL_HINT = (
    "picamera2 is not available. On Raspberry Pi OS install it with "
    "`sudo apt install python3-picamera2` and create the venv with --system-site-packages "
    "(scripts/install-pi.sh does both). On other machines use WBCAL_FRAME_SOURCE=webcam."
)


class Camera(Protocol):
    """The part of ``picamera2.Picamera2`` this source uses (so tests can pass a fake)."""

    camera_controls: dict[str, Any]

    def create_still_configuration(self, main: dict[str, Any], **kwargs: Any) -> Any: ...
    def configure(self, config: Any) -> None: ...
    def start(self) -> None: ...
    def set_controls(self, controls: dict[str, Any]) -> None: ...
    def autofocus_cycle(self) -> bool: ...
    def capture_array(self, name: str = "main") -> Any: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...


CameraFactory = Callable[[int], Camera]


def _picamera2(index: int) -> Camera:  # pragma: no cover - needs a Raspberry Pi
    try:
        from picamera2 import Picamera2  # type: ignore[import-not-found,unused-ignore]
    except ImportError as exc:
        raise FrameSourceError(INSTALL_HINT) from exc
    camera: Camera = Picamera2(index)
    return camera


class PiCameraSource:
    """Frames from a Pi camera module, with wall-clock timestamps."""

    def __init__(
        self,
        index: int = 0,
        *,
        size: tuple[int, int] = (2304, 1296),
        fps: float = 2.0,
        autofocus: Autofocus = "once",
        camera_factory: CameraFactory = _picamera2,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if fps <= 0:
            msg = "fps must be positive"
            raise ValueError(msg)
        if size[0] <= 0 or size[1] <= 0:
            msg = "camera size must be positive"
            raise ValueError(msg)
        self.index = index
        self.size = size
        self.fps = fps
        self.autofocus = autofocus
        self.camera_factory = camera_factory
        self.sleep = sleep
        self.monotonic = monotonic

    def _open(self) -> Camera:
        try:
            camera = self.camera_factory(self.index)
        except FrameSourceError:
            raise
        except (RuntimeError, IndexError, OSError) as exc:
            # picamera2 raises IndexError when there is no camera and RuntimeError when it is
            # busy (another process holds it) or the cable is loose.
            msg = f"cannot open Pi camera {self.index}: {exc}"
            raise FrameSourceError(msg) from exc
        try:
            config = camera.create_still_configuration(
                main={"size": self.size, "format": "RGB888"}, buffer_count=2
            )
            camera.configure(config)
            camera.start()
            self._focus(camera)
        except (RuntimeError, OSError) as exc:
            camera.close()
            msg = f"cannot start Pi camera {self.index}: {exc}"
            raise FrameSourceError(msg) from exc
        return camera

    def _focus(self, camera: Camera) -> None:
        if "AfMode" not in camera.camera_controls:
            return  # fixed-focus module (v1, v2, HQ)
        if self.autofocus == "continuous":
            camera.set_controls({"AfMode": AF_MODE_CONTINUOUS})
        elif self.autofocus == "once":
            camera.set_controls({"AfMode": AF_MODE_AUTO})
            focused = camera.autofocus_cycle()
            log.info("camera_focused", ok=focused)
            camera.set_controls({"AfMode": AF_MODE_MANUAL})

    def frames(self) -> Iterator[Frame]:
        camera = self._open()
        log.info("camera_opened", index=self.index, size=self.size, fps=self.fps)
        try:
            start = self.monotonic()
            index = 0
            while True:
                try:
                    array = camera.capture_array("main")
                except (RuntimeError, OSError) as exc:
                    msg = f"Pi camera {self.index} stopped returning frames: {exc}"
                    raise FrameSourceError(msg) from exc
                image = np.ascontiguousarray(np.asarray(array, dtype=np.uint8)[:, :, :3])
                yield Frame(image=image, timestamp=self.monotonic() - start, index=index)
                index += 1
                self.sleep(1.0 / self.fps)
        finally:
            try:
                camera.stop()
            finally:
                camera.close()
