"""Debug views for ``wbcal detect``: the frame, the board crop, the change mask and the verdict."""

from __future__ import annotations

from pathlib import Path
from types import TracebackType

import cv2
import numpy as np

from wbcal.vision.board import BoardRegion, draw_region
from wbcal.vision.detector import Decision
from wbcal.vision.frames import ImageArray

PANEL_HEIGHT = 360
_COLOURS = {True: (40, 170, 40), False: (60, 60, 60)}


def _fit(image: ImageArray, height: int = PANEL_HEIGHT) -> ImageArray:
    if image.ndim == 2:
        image = np.asarray(cv2.cvtColor(image, cv2.COLOR_GRAY2BGR), dtype=np.uint8)
    h, w = image.shape[:2]
    return np.asarray(
        cv2.resize(image, (max(1, round(w * height / h)), height), interpolation=cv2.INTER_AREA),
        dtype=np.uint8,
    )


def mosaic(
    frame: ImageArray, region: BoardRegion, decision: Decision, height: int = PANEL_HEIGHT
) -> ImageArray:
    """Frame with the board outlined | board crop | change mask (red), with the verdict below.

    ``height`` is the height of each panel in pixels; the verdict text scales with it.
    """
    mask = np.zeros((*decision.change_mask.shape, 3), dtype=np.uint8)
    mask[decision.change_mask > 0] = (40, 40, 230)
    overlay = cv2.addWeighted(decision.board, 0.6, mask, 0.8, 0)
    panels = [
        _fit(draw_region(frame, region), height),
        _fit(decision.board, height),
        _fit(np.asarray(overlay, dtype=np.uint8), height),
    ]
    top = np.hstack(panels)
    scale = 0.6 * max(1.0, height / PANEL_HEIGHT)
    bar_h = round(40 * scale / 0.6)
    bar = np.full((bar_h, top.shape[1], 3), 255, dtype=np.uint8)
    text = ("READ BOARD  " if decision.fire else "") + decision.summary()
    cv2.putText(
        bar,
        text,
        (10, round(bar_h * 0.68)),
        cv2.FONT_HERSHEY_SIMPLEX,
        scale,
        _COLOURS[decision.fire],
        max(2, round(2 * scale / 0.6)),
        cv2.LINE_AA,
    )
    return np.vstack([top, bar])


class MosaicWriter:
    """Writes mosaics to a video file (``.mp4`` or ``.avi``)."""

    def __init__(self, path: Path, fps: float) -> None:
        self.path = path
        self.fps = fps
        self._writer: cv2.VideoWriter | None = None

    def write(self, image: ImageArray) -> None:
        if self._writer is None:
            fourcc = cv2.VideoWriter.fourcc(
                *("MJPG" if self.path.suffix.lower() == ".avi" else "mp4v")
            )
            h, w = image.shape[:2]
            self._writer = cv2.VideoWriter(str(self.path), fourcc, self.fps, (w, h))
        self._writer.write(image)

    def close(self) -> None:
        if self._writer is not None:
            self._writer.release()
            self._writer = None

    def __enter__(self) -> MosaicWriter:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
