"""``WebcamSource``: frames from a USB or built-in webcam through OpenCV.

This is the camera for a Raspberry Pi with a USB webcam as well as for a laptop. Left alone,
OpenCV opens most USB webcams at 640x480, which is too small to read handwriting across a
whole board, so the source asks for more when it opens the camera:

- **Size.** ``size`` (``WBCAL_CAMERA_SIZE``, default 1920x1080). The driver picks the nearest
  size the camera supports; the size it actually delivers is logged as ``camera_opened`` and a
  difference is logged as ``camera_size_adjusted``.
- **MJPG.** Over USB 2, uncompressed YUYV at 1080p runs at about 5 fps or not at all; MJPG
  gives the camera's full rate (``WBCAL_CAMERA_FOURCC``, blank keeps the camera's default).
  It is requested before the size, which is the order Linux's V4L2 driver needs.
- **One-frame buffer.** Frames are taken slowly (``fps``, 2 by default), so a deep driver
  buffer would hand back frames from seconds ago.
- **Focus, like the Pi camera.** ``autofocus="once"`` lets the camera focus for
  ``focus_seconds`` and then turns autofocus off, so the lens doesn't hunt when someone walks
  past. ``"continuous"`` leaves it on; ``"off"`` turns it off. Cameras without autofocus
  ignore it (logged, not an error).
- **Exposure settles first.** The first frames, while auto-exposure adjusts, are skipped.

``device`` is a number (``/dev/video0`` is 0) or, on Linux, a device path. A stable path such as
``/dev/v4l/by-id/usb-...-video-index0`` keeps working when the numbers change after a reboot.
"""

from __future__ import annotations

import re
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Literal, Protocol

import cv2
import numpy as np

from wbcal.log import get_logger
from wbcal.vision.frames import Frame, FrameSourceError

log = get_logger(__name__)

Autofocus = Literal["once", "continuous", "off"]

DEFAULT_SIZE = (1920, 1080)
DEFAULT_FOURCC = "MJPG"
FOCUS_SECONDS = 2.0
WARMUP_FRAMES = 5
MAX_FAILED_READS = 5
"""Consecutive failed reads (a USB hiccup) before the camera counts as gone."""


class Capture(Protocol):
    """The part of ``cv2.VideoCapture`` this source uses (so tests can pass a fake)."""

    def isOpened(self) -> bool: ...
    def set(self, prop: int, value: float) -> bool: ...
    def get(self, prop: int) -> float: ...
    def read(self) -> tuple[bool, Any]: ...
    def release(self) -> None: ...


CaptureFactory = Callable[[int | str], Capture]


_VIDEO_NODE = re.compile(r"video(\d+)")


def device_index(device: int | str) -> int | str:
    """The camera number behind a device path such as ``/dev/v4l/by-id/...-video-index0``.

    The opencv-python wheels' V4L2 backend can only open cameras by number ("backend is
    generally available but can't be used to capture by name"), so a path is followed to the
    ``/dev/videoN`` it points at, each time the camera is opened (the number can change after a
    replug). A path that doesn't lead to a ``videoN`` node is returned unchanged.
    """
    if isinstance(device, int):
        return device
    try:
        target = Path(device).resolve(strict=True)
    except OSError:
        return device
    match = _VIDEO_NODE.fullmatch(target.name)
    return int(match.group(1)) if match else device


def _video_capture(device: int | str) -> Capture:  # pragma: no cover - needs a camera
    # V4L2 directly on Linux: it honours the properties set below.
    backend = cv2.CAP_V4L2 if sys.platform.startswith("linux") else cv2.CAP_ANY
    capture: Capture = cv2.VideoCapture(device_index(device), backend)
    return capture


def fourcc_code(text: str) -> int:
    """``"MJPG"`` as OpenCV's FOURCC number."""
    if len(text) != 4:
        msg = f"a FOURCC code has four characters, got {text!r}"
        raise ValueError(msg)
    return int(cv2.VideoWriter.fourcc(*text))


def fourcc_text(code: float) -> str:
    """OpenCV's FOURCC number as text (``""`` if the backend doesn't report it)."""
    number = int(code)
    if number <= 0:
        return ""
    return "".join(chr((number >> (8 * i)) & 0xFF) for i in range(4)).strip("\x00 ")


class WebcamSource:
    """Frames from a webcam, with wall-clock timestamps."""

    def __init__(
        self,
        device: int | str = 0,
        *,
        fps: float = 2.0,
        size: tuple[int, int] = DEFAULT_SIZE,
        fourcc: str | None = DEFAULT_FOURCC,
        autofocus: Autofocus = "once",
        focus_seconds: float = FOCUS_SECONDS,
        warmup_frames: int = WARMUP_FRAMES,
        capture_factory: CaptureFactory = _video_capture,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if fps <= 0:
            msg = "fps must be positive"
            raise ValueError(msg)
        if size[0] <= 0 or size[1] <= 0:
            msg = "camera size must be positive"
            raise ValueError(msg)
        if fourcc:
            fourcc_code(fourcc)  # validate early
        if autofocus not in ("once", "continuous", "off"):
            msg = f"autofocus must be once, continuous or off, got {autofocus!r}"
            raise ValueError(msg)
        self.device = device
        self.fps = fps
        self.size = size
        self.fourcc = fourcc or None
        self.autofocus = autofocus
        self.focus_seconds = focus_seconds
        self.warmup_frames = warmup_frames
        self.capture_factory = capture_factory
        self.sleep = sleep
        self.monotonic = monotonic

    # ------------------------------------------------------------------ opening

    def _open(self) -> Capture:
        capture = self.capture_factory(self.device)
        if not capture.isOpened():
            capture.release()
            msg = f"cannot open webcam {self.device}"
            if sys.platform.startswith("linux"):
                msg += " (is it plugged in? `v4l2-ctl --list-devices` lists cameras)"
            raise FrameSourceError(msg)
        if self.fourcc and not capture.set(cv2.CAP_PROP_FOURCC, fourcc_code(self.fourcc)):
            log.warning("camera_fourcc_unsupported", device=self.device, fourcc=self.fourcc)
        width, height = self.size
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return capture

    def _read(self, capture: Capture) -> np.ndarray[Any, np.dtype[np.uint8]]:
        for _ in range(MAX_FAILED_READS):
            ok, image = capture.read()
            if ok and image is not None:
                return np.asarray(image, dtype=np.uint8)
            self.sleep(0.1)
        msg = f"webcam {self.device} stopped returning frames"
        raise FrameSourceError(msg)

    def _focus_and_settle(self, capture: Capture) -> None:
        """Let auto-exposure (and, for ``once``, autofocus) settle, then lock focus."""
        if self.autofocus in ("once", "continuous"):
            if not capture.set(cv2.CAP_PROP_AUTOFOCUS, 1):
                log.info("camera_autofocus_unsupported", device=self.device)
        elif not capture.set(cv2.CAP_PROP_AUTOFOCUS, 0):
            log.info("camera_autofocus_unsupported", device=self.device)
        deadline = self.monotonic() + (self.focus_seconds if self.autofocus == "once" else 0.0)
        skipped = 0
        while skipped < self.warmup_frames or self.monotonic() < deadline:
            self._read(capture)
            skipped += 1
        if self.autofocus == "once":
            locked = capture.set(cv2.CAP_PROP_AUTOFOCUS, 0)
            log.info("camera_focused", device=self.device, locked=locked)

    def _report(self, capture: Capture) -> None:
        actual = (
            int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
            int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        )
        fourcc = fourcc_text(capture.get(cv2.CAP_PROP_FOURCC))
        log.info(
            "camera_opened",
            device=self.device,
            requested_size=f"{self.size[0]}x{self.size[1]}",
            size=f"{actual[0]}x{actual[1]}",
            fourcc=fourcc or None,
            fps=self.fps,
        )
        if actual != self.size:
            log.warning(
                "camera_size_adjusted",
                device=self.device,
                requested=f"{self.size[0]}x{self.size[1]}",
                actual=f"{actual[0]}x{actual[1]}",
                hint="The camera doesn't support the requested WBCAL_CAMERA_SIZE; "
                "`v4l2-ctl --list-formats-ext` lists the sizes it does.",
            )

    # ------------------------------------------------------------------ frames

    def frames(self) -> Iterator[Frame]:
        capture = self._open()
        try:
            self._focus_and_settle(capture)
            self._report(capture)
            start = self.monotonic()
            index = 0
            while True:
                image = self._read(capture)
                yield Frame(image=image, timestamp=self.monotonic() - start, index=index)
                index += 1
                self.sleep(1.0 / self.fps)
        finally:
            capture.release()
