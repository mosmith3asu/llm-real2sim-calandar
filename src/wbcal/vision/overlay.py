"""Draw a reading on top of the board photo it came from (``wbcal overlay``).

The contract places dates and events by grid cell (row, column), not by pixel, so the grid is
drawn as equal cells over the board, or over ``grid_box`` when the grid does not fill the photo
(a title band, a margin). It is an illustration of what Claude read, not a measurement.

Colours follow the tags the rules give each item: green for clear, amber for ``[?]``, red for
``[!]`` and grey for items that are not synced (holiday labels, crossed out, outside the window).
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from wbcal.contract import CellRef, WhiteboardReading
from wbcal.rules import RenderedReading, Tag
from wbcal.vision.frames import ImageArray

# BGR
Colour = tuple[int, int, int]
CLEAR = (60, 170, 60)
UNCERTAIN = (0, 165, 245)
UNREADABLE = (40, 40, 220)
SKIPPED = (150, 150, 150)
GRID = (200, 120, 40)
_TAG_COLOURS: dict[Tag, Colour] = {
    Tag.CLEAR: CLEAR,
    Tag.UNCERTAIN: UNCERTAIN,
    Tag.UNREADABLE: UNREADABLE,
}
_FONT = cv2.FONT_HERSHEY_SIMPLEX


@dataclass(frozen=True)
class GridBox:
    """Where the grid sits in the photo, in pixels."""

    x: int
    y: int
    w: int
    h: int


def _cell_rect(box: GridBox, rows: int, cols: int, cell: CellRef) -> tuple[int, int, int, int]:
    cw, ch = box.w / cols, box.h / rows
    x0 = round(box.x + (cell.column - 1) * cw)
    y0 = round(box.y + (cell.row - 1) * ch)
    return x0, y0, round(x0 + cw), round(y0 + ch)


def _put(img: ImageArray, text: str, org: tuple[int, int], scale: float, colour: Colour) -> None:
    thickness = max(1, round(scale * 2))
    cv2.putText(img, text, org, _FONT, scale, (255, 255, 255), thickness + 2, cv2.LINE_AA)
    cv2.putText(img, text, org, _FONT, scale, colour, thickness, cv2.LINE_AA)


def _fit_text(text: str, width: int, scale: float) -> str:
    while text and cv2.getTextSize(text, _FONT, scale, 1)[0][0] > width:
        text = text[:-2] + "~" if len(text) > 2 else ""
    return text


def draw_reading(
    image: ImageArray,
    reading: WhiteboardReading,
    rendered: RenderedReading,
    *,
    grid_box: GridBox | None = None,
    caption: str = "",
) -> ImageArray:
    """``image`` with the grid, the resolved dates and each event drawn on it, plus a legend."""
    h, w = image.shape[:2]
    box = grid_box or GridBox(0, 0, w, h)
    rows, cols = reading.layout.rows, reading.layout.columns
    canvas = image.copy()
    fill = image.copy()
    cell_h = box.h / rows
    scale = max(0.35, min(1.2, cell_h / 120))
    line = int(28 * scale) + 4

    tags: dict[int, Colour] = {e.source_index: _TAG_COLOURS[e.tag] for e in rendered.events}
    titles: dict[int, str] = {e.source_index: e.fields.title for e in rendered.events}
    for s in rendered.skipped:
        tags.setdefault(s.source_index, SKIPPED)
        titles.setdefault(s.source_index, f"{s.title} ({s.reason.value})")
    anchor_cells = {a.date: CellRef(row=a.row, column=a.column) for a in reading.anchors}

    def cells_of(index: int) -> list[CellRef]:
        event = reading.events[index]
        if event.anchors:
            return [c for c in event.anchors if c.row <= rows and c.column <= cols]
        cell = anchor_cells.get(event.start_date)
        return [cell] if cell is not None else []

    for index in range(len(reading.events)):
        for cell in cells_of(index):
            x0, y0, x1, y1 = _cell_rect(box, rows, cols, cell)
            cv2.rectangle(fill, (x0, y0), (x1, y1), tags.get(index, SKIPPED), -1)
    canvas = np.asarray(cv2.addWeighted(fill, 0.25, canvas, 0.75, 0), dtype=np.uint8)
    # Labels go on top of the tint so they stay sharp; several items in a cell stack down.
    stacked: dict[tuple[int, int], int] = {}
    for index, event in enumerate(reading.events):
        cells = cells_of(index)
        if not cells:
            continue
        x0, y0, x1, _ = _cell_rect(box, rows, cols, cells[0])
        slot = stacked.get((cells[0].row, cells[0].column), 0)
        stacked[(cells[0].row, cells[0].column)] = slot + 1
        label = _fit_text(titles.get(index, event.title), x1 - x0 - 8, scale)
        _put(canvas, label, (x0 + 4, y0 + line * (slot + 2)), scale, tags.get(index, SKIPPED))

    for r in range(rows + 1):
        y = round(box.y + r * box.h / rows)
        cv2.line(canvas, (box.x, y), (box.x + box.w, y), GRID, 1, cv2.LINE_AA)
    for c in range(cols + 1):
        x = round(box.x + c * box.w / cols)
        cv2.line(canvas, (x, box.y), (x, box.y + box.h), GRID, 1, cv2.LINE_AA)
    for anchor in reading.anchors:
        if anchor.row > rows or anchor.column > cols:
            continue
        x0, y0, _, _ = _cell_rect(box, rows, cols, CellRef(row=anchor.row, column=anchor.column))
        _put(canvas, anchor.date.strftime("%m-%d"), (x0 + 4, y0 + line), scale, GRID)

    return _with_legend(canvas, reading, rendered, caption)


def _with_legend(
    canvas: ImageArray, reading: WhiteboardReading, rendered: RenderedReading, caption: str
) -> ImageArray:
    w = canvas.shape[1]
    bar = np.full((70, w, 3), 255, dtype=np.uint8)
    x = 10
    for name, colour in (
        ("clear", CLEAR),
        ("[?] uncertain", UNCERTAIN),
        ("[!] unreadable", UNREADABLE),
        ("not synced", SKIPPED),
        ("grid + resolved date", GRID),
    ):
        cv2.rectangle(bar, (x, 10), (x + 18, 28), colour, -1)
        cv2.putText(bar, name, (x + 24, 25), _FONT, 0.5, (30, 30, 30), 1, cv2.LINE_AA)
        x += 34 + cv2.getTextSize(name, _FONT, 0.5, 1)[0][0]
    info = (
        f"{reading.layout.description} | {len(reading.anchors)} dates, "
        f"{len(rendered.events)} events, {rendered.tagged_ratio:.0%} tagged, "
        f"alignment {'ok' if rendered.alignment.ok else 'FAILED'}"
    )
    if caption:
        info = f"{caption} | {info}"
    cv2.putText(bar, _fit_text(info, w - 20, 0.5), (10, 55), _FONT, 0.5, (30, 30, 30), 1)
    return np.vstack([canvas, bar])
