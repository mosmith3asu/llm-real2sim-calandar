"""Detector decisions over time: a CSV writer and a plain line chart (``wbcal detect``).

The chart is drawn with OpenCV so no plotting library is needed on the Pi. It shows the share of
the board that changed against the read threshold, motion and occlusion, and a marker at every
frame where the detector decided to read the board.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import TextIO

import cv2
import numpy as np

from wbcal.config import Sensitivity
from wbcal.vision.detector import PRESETS, Decision
from wbcal.vision.frames import ImageArray

CSV_COLUMNS = (
    "t_s",
    "reason",
    "fire",
    "changed_pct",
    "motion_pct",
    "occluded_pct",
    "still_s",
)

_QUIET = PRESETS[Sensitivity.MEDIUM]
"""Motion and occlusion limits (the same in every preset) that mark a frame as still."""

# BGR
_CHANGED = (200, 90, 30)
_MOTION = (30, 140, 230)
_OCCLUDED = (150, 60, 160)
_THRESHOLD = (40, 40, 220)
_FIRE = (40, 160, 40)
_INK = (40, 40, 40)
_FONT = cv2.FONT_HERSHEY_SIMPLEX


@dataclass(frozen=True, slots=True)
class Sample:
    """The numbers of one decision, without its images (a long recording stays small)."""

    timestamp: float
    changed_area: float
    motion_area: float
    occluded_area: float
    fire: bool

    @classmethod
    def of(cls, decision: Decision) -> Sample:
        return cls(
            decision.timestamp,
            decision.changed_area,
            decision.motion_area,
            decision.occluded_area,
            decision.fire,
        )


def decision_row(decision: Decision) -> dict[str, str]:
    return {
        "t_s": f"{decision.timestamp:.2f}",
        "reason": decision.reason.value,
        "fire": "1" if decision.fire else "0",
        "changed_pct": f"{decision.changed_area * 100:.4f}",
        "motion_pct": f"{decision.motion_area * 100:.4f}",
        "occluded_pct": f"{decision.occluded_area * 100:.4f}",
        "still_s": f"{decision.still_for:.2f}",
    }


class DecisionCsv:
    """Writes one row per frame."""

    def __init__(self, path: Path) -> None:
        self._fh: TextIO = path.open("w", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._fh, fieldnames=CSV_COLUMNS)
        self._writer.writeheader()

    def write(self, decision: Decision) -> None:
        self._writer.writerow(decision_row(decision))

    def close(self) -> None:
        self._fh.close()

    def __enter__(self) -> DecisionCsv:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


def plot_decisions(
    decisions: Sequence[Sample],
    threshold: float,
    *,
    size: tuple[int, int] = (1600, 600),
) -> ImageArray:
    """A line chart of changed, motion and occluded area (percent of board) over time.

    ``threshold`` is the detector's ``min_changed_area`` (a share, 0-1). Reads are marked with
    green vertical lines.
    """
    width, height = size
    img = np.full((height, width, 3), 255, dtype=np.uint8)
    left, right, top, bottom = 80, 30, 50, 60
    pw, ph = width - left - right, height - top - bottom
    if not decisions:
        cv2.putText(img, "no frames", (left, top + 40), _FONT, 0.8, _INK, 2)
        return img
    t0, t1 = decisions[0].timestamp, decisions[-1].timestamp
    span = max(t1 - t0, 1e-6)
    # The scale is set by the still frames after the first read, so a small real edit is visible
    # next to the threshold. Frames before the first read (no reference yet: everything counts as
    # changed) and frames with someone moving in front of the board are drawn clipped at the top.
    first_fire = next((i for i, d in enumerate(decisions) if d.fire), 0)
    still = [
        d.changed_area
        for d in decisions[first_fire + 1 :]
        if d.motion_area < _QUIET.motion_area and d.occluded_area < _QUIET.occlusion_area
    ]
    peak = max(threshold * 3, *still) if still else threshold * 3
    ymax = peak * 1.1 * 100

    def xy(t: float, share: float) -> tuple[int, int]:
        x = left + (t - t0) / span * pw
        y = top + ph - min(share * 100 / ymax, 1.0) * ph
        return round(x), round(y)

    # Axes and grid
    cv2.rectangle(img, (left, top), (left + pw, top + ph), (210, 210, 210), 1)
    for i in range(5):
        value = ymax * i / 4
        y = round(top + ph - ph * i / 4)
        cv2.line(img, (left, y), (left + pw, y), (235, 235, 235), 1)
        cv2.putText(img, f"{value:.2f}%", (8, y + 5), _FONT, 0.45, _INK, 1, cv2.LINE_AA)
    for i in range(6):
        t = t0 + span * i / 5
        x = round(left + pw * i / 5)
        cv2.putText(img, f"{t:.0f}s", (x - 15, top + ph + 22), _FONT, 0.45, _INK, 1, cv2.LINE_AA)

    for d in decisions:
        if d.fire:
            x, _ = xy(d.timestamp, 0)
            cv2.line(img, (x, top), (x, top + ph), _FIRE, 2)
            cv2.putText(img, "READ", (x + 4, top + 16), _FONT, 0.5, _FIRE, 1, cv2.LINE_AA)

    ty = xy(t0, threshold)[1]
    for x in range(left, left + pw, 16):
        cv2.line(img, (x, ty), (min(x + 8, left + pw), ty), _THRESHOLD, 1)

    for colour, values in (
        (_OCCLUDED, [d.occluded_area for d in decisions]),
        (_MOTION, [d.motion_area for d in decisions]),
        (_CHANGED, [d.changed_area for d in decisions]),
    ):
        pts = np.array(
            [xy(d.timestamp, v) for d, v in zip(decisions, values, strict=True)], dtype=np.int32
        )
        cv2.polylines(img, [pts], False, colour, 2, cv2.LINE_AA)

    x = left
    for name, colour in (
        ("changed area", _CHANGED),
        ("motion", _MOTION),
        ("occluded", _OCCLUDED),
        (f"read threshold {threshold * 100:.2f}%", _THRESHOLD),
        ("read fired", _FIRE),
    ):
        cv2.rectangle(img, (x, 18), (x + 16, 32), colour, -1)
        cv2.putText(img, name, (x + 22, 30), _FONT, 0.5, _INK, 1, cv2.LINE_AA)
        x += 40 + cv2.getTextSize(name, _FONT, 0.5, 1)[0][0]
    cv2.putText(
        img, "share of board (%) vs time", (left, height - 12), _FONT, 0.5, _INK, 1, cv2.LINE_AA
    )
    return img
