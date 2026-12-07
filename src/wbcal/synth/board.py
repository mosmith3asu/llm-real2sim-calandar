"""Synthetic whiteboard calendars with exact ground truth (docs/implementation-plan.md, section 4).

A board is built in two steps so that scenes can add and erase single items:

1. :func:`design_board` picks everything from a seed: the format (monthly, rolling multi-month,
   one or two weeks), Sunday- or Monday-first, headers, handwriting font, grid colour, and a
   list of :class:`Item` objects with their exact positions.
2. :func:`render_board` draws any subset of those items onto the board surface, and
   :func:`render_photo` puts the surface into a camera photo (frame, wall, perspective, glare,
   blur, noise).

:func:`truth_reading` turns the same design into the :class:`WhiteboardReading` a perfect
reader would return, so every board doubles as an eval case. Everything is deterministic in
the seed for a given version of this module, OpenCV and Pillow.
"""

from __future__ import annotations

import calendar
import datetime as dt
import random
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cache
from importlib import resources

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from wbcal.contract import (
    BoardEvent,
    CellRef,
    DateAnchor,
    GridLayout,
    Legibility,
    Weekday,
    WhiteboardReading,
)
from wbcal.vision.frames import ImageArray

GENERATOR_VERSION = 1
"""Bump when a change alters the pixels or truth produced for an existing seed."""

RGB = tuple[int, int, int]
Box = tuple[int, int, int, int]
"""``(x0, y0, x1, y1)`` on the board surface."""

FONT_FILES = {
    "caveat": "Caveat.ttf",
    "indie-flower": "IndieFlower-Regular.ttf",
    "patrick-hand": "PatrickHand-Regular.ttf",
}

MARKERS: dict[str, RGB] = {
    "black": (35, 35, 40),
    "blue": (35, 70, 180),
    "navy": (25, 35, 110),
    "red": (200, 40, 45),
    "green": (35, 140, 70),
    "purple": (115, 55, 160),
    "orange": (225, 115, 35),
    "pink": (215, 70, 140),
    "brown": (120, 85, 55),
}
NOTES: dict[str, RGB] = {
    "yellow": (250, 235, 120),
    "orange": (252, 178, 92),
    "pink": (250, 160, 200),
    "green": (175, 230, 150),
    "blue": (160, 205, 245),
}
HOLIDAYS: dict[tuple[int, int], str] = {
    (1, 1): "New Year's Day",
    (2, 14): "Valentine's Day",
    (7, 4): "Independence Day",
    (10, 31): "Halloween",
    (11, 11): "Veterans Day",
    (12, 24): "Christmas Eve",
    (12, 25): "Christmas Day",
    (12, 31): "New Year's Eve",
}
TITLES = (
    "Dentist",
    "Soccer practice",
    "Book club",
    "Mom's bday",
    "Dinner w/ Sam",
    "Oil change",
    "Vet appt",
    "Yoga",
    "Piano lesson",
    "Team lunch",
    "Haircut",
    "Pay rent",
    "Game night",
    "Concert",
    "Parent teacher conf",
    "Pick up meds",
    "Date night",
    "Garage sale",
    "Movie night",
    "Grandma visit",
    "Swim class",
    "Recycling",
    "Plumber",
    "Bake sale",
    "Field trip",
    "Doctor",
    "Trash day",
    "Car inspection",
    "Family photos",
    "Brunch w/ Jo",
    "Volunteer",
    "Payday",
    "Gym",
    "Library books due",
    "Eye exam",
    "Team offsite",
    "Choir",
    "Karate",
    "Taxes due",
    "Water plants",
    "Call Grandpa",
    "Farmers market",
    "Run club",
    "Paint night",
)
TRIP_TITLES = (
    "Camping trip",
    "Ski weekend",
    "Beach trip",
    "Conference",
    "Visit Aunt Liz",
    "Road trip",
    "Lake house",
    "Work travel",
    "Hiking trip",
    "Spring break",
)
DOODLES = ("star", "heart", "smiley", "flower")


class BoardFormat(StrEnum):
    MONTHLY = "monthly"
    ROLLING = "rolling"
    WEEKLY = "weekly"
    TWO_WEEK = "two_week"


class ItemKind(StrEnum):
    TEXT = "text"
    STICKY = "sticky"
    BAR = "bar"
    HOLIDAY = "holiday"
    SCRIBBLE = "scribble"
    DOODLE = "doodle"
    GHOST = "ghost"
    MARK = "mark"

    @property
    def is_event(self) -> bool:
        return self in {
            ItemKind.TEXT,
            ItemKind.STICKY,
            ItemKind.BAR,
            ItemKind.HOLIDAY,
            ItemKind.SCRIBBLE,
        }


@dataclass(frozen=True)
class Item:
    """One thing drawn on the board, with its exact place and what a perfect reader sees."""

    kind: ItemKind
    row: int
    """0-based grid row."""
    col: int
    """0-based grid column of the first cell."""
    end_col: int
    """0-based grid column of the last cell (bars span several)."""
    lines: tuple[str, ...]
    origin: tuple[int, int]
    """Top-left of the text block on the board surface."""
    font_size: int
    color: str
    rgb: RGB
    title: str = ""
    start_time_text: str | None = None
    end_time_text: str | None = None
    am_pm_written: bool = False
    boxed: bool = False
    crossed_out: bool = False
    note_color: str | None = None
    extent: Box = (0, 0, 0, 0)
    """Area the item occupies, for bars the whole line."""
    description: str = ""

    @property
    def raw_text(self) -> str:
        return " ".join(self.lines)


@dataclass(frozen=True)
class BoardDesign:
    """Everything needed to draw one board and its truth."""

    seed: int
    format: BoardFormat
    week_start: Weekday
    size: tuple[int, int]
    grid: Box
    rows: int
    cell_dates: tuple[tuple[dt.date | None, ...], ...]
    """Date of each cell, row by row; ``None`` for a blank cell."""
    font: str
    grid_rgb: RGB
    number_rgb: RGB
    number_size: int
    number_right: bool
    title: str | None
    weekday_style: str
    month_labels: tuple[tuple[str, Box, bool], ...]
    """``(text, box, vertical)`` for each month label drawn in a margin or title."""
    month_label_notes: tuple[str, ...]
    first_of_month_prefix: bool
    items: tuple[Item, ...] = field(default=())

    @property
    def columns(self) -> int:
        return 7

    @property
    def column_weekdays(self) -> list[Weekday]:
        order = list(Weekday)
        start = self.week_start.iso_index
        return [order[(start + i) % 7] for i in range(7)]

    def cell_box(self, row: int, col: int) -> Box:
        x0, y0, x1, y1 = self.grid
        cw = (x1 - x0) / 7
        ch = (y1 - y0) / self.rows
        return (
            round(x0 + col * cw),
            round(y0 + row * ch),
            round(x0 + (col + 1) * cw),
            round(y0 + (row + 1) * ch),
        )

    def date_at(self, row: int, col: int) -> dt.date | None:
        return self.cell_dates[row][col]


@cache
def load_font(name: str, size: int) -> ImageFont.FreeTypeFont:
    """A bundled OFL handwriting font (see ``fonts/OFL-*.txt``)."""
    ref = resources.files("wbcal.synth").joinpath("fonts", FONT_FILES[name])
    with resources.as_file(ref) as path:
        return ImageFont.truetype(str(path), size)


@cache
def _printed_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size)


def _text_size(font: ImageFont.FreeTypeFont | ImageFont.ImageFont, text: str) -> tuple[int, int]:
    left, top, right, bottom = font.getbbox(text)
    return int(right - left), int(bottom - top)


def _line_height(size: int) -> int:
    return round(size * 1.15)


# ---------------------------------------------------------------- design


def _cell_dates(
    fmt: BoardFormat, week_start: Weekday, rng: random.Random
) -> tuple[list[list[dt.date | None]], str | None, int]:
    """Cell dates, the month name for a monthly title, and the row count."""
    anchor = dt.date(2026, 1, 1) + dt.timedelta(days=rng.randrange(0, 3 * 365))
    offset = (anchor.weekday() - week_start.iso_index) % 7
    if fmt is BoardFormat.MONTHLY:
        first = anchor.replace(day=1)
        lead = (first.weekday() - week_start.iso_index) % 7
        days = calendar.monthrange(first.year, first.month)[1]
        rows = -(-(lead + days) // 7)
        cells: list[list[dt.date | None]] = []
        for r in range(rows):
            row: list[dt.date | None] = []
            for c in range(7):
                n = r * 7 + c - lead
                row.append(first + dt.timedelta(days=n) if 0 <= n < days else None)
            cells.append(row)
        return cells, first.strftime("%B"), rows
    rows = {BoardFormat.WEEKLY: 1, BoardFormat.TWO_WEEK: 2}.get(fmt) or rng.randint(6, 9)
    start = anchor - dt.timedelta(days=offset)
    cells = [[start + dt.timedelta(days=r * 7 + c) for c in range(7)] for r in range(rows)]
    return cells, None, rows


def _time_text(rng: random.Random) -> tuple[str, str | None, str | None, bool]:
    """``(written, start, end, am_pm_written)``."""
    hour = rng.randint(1, 12)
    minute = rng.choice(["", "", ":30", ":15", ":45"])
    style = rng.randrange(4)
    if style == 0:
        suffix = rng.choice(["pm", "am", "PM"])
        text = f"{hour}{minute}{suffix}"
        return text, text, None, True
    if style == 1:
        text = f"{hour}{minute or ':00'}"
        return text, text, None, False
    end = hour % 12 + 1
    if style == 2:
        suffix = rng.choice(["pm", "am"])
        return f"{hour}-{end}{suffix}", str(hour), f"{end}{suffix}", True
    return f"{hour}{minute}-{end}", f"{hour}{minute}", str(end), False


class _Layout:
    """Tracks the free vertical space in each cell while items are placed."""

    def __init__(self, design: BoardDesign) -> None:
        self.design = design
        self.cursor: dict[tuple[int, int], int] = {}
        self.bottom: dict[tuple[int, int], int] = {}
        for r in range(design.rows):
            for c in range(7):
                _, y0, _, y1 = design.cell_box(r, c)
                self.cursor[(r, c)] = y0 + round(design.number_size * 1.35)
                self.bottom[(r, c)] = y1 - 6
        for item in design.items:
            if item.kind is ItemKind.HOLIDAY:
                self.bottom[(item.row, item.col)] = item.extent[1] - 6
            elif item.kind.is_event or item.kind is ItemKind.MARK:
                self.take(item.row, item.col, item.end_col, item.extent[3])

    def room(self, row: int, col: int, end_col: int, height: int) -> int | None:
        top = max(self.cursor[(row, c)] for c in range(col, end_col + 1))
        bottom = min(self.bottom[(row, c)] for c in range(col, end_col + 1))
        return top if top + height <= bottom else None

    def take(self, row: int, col: int, end_col: int, bottom: int) -> None:
        for c in range(col, end_col + 1):
            self.cursor[(row, c)] = bottom + 6


def _wrap(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str] | None:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if _text_size(font, trial)[0] <= width:
            current = trial
            continue
        if not current:
            return None
        lines.append(current)
        current = word
        if _text_size(font, current)[0] > width:
            return None
    if current:
        lines.append(current)
    return lines


def _fit_text(
    text: str, font_name: str, base: int, width: int, max_lines: int = 2
) -> tuple[list[str], int] | None:
    for size in range(base, max(13, base // 2) - 1, -2):
        lines = _wrap(text, load_font(font_name, size), width)
        if lines and len(lines) <= max_lines:
            return lines, size
    return None


def _event_cells(design: BoardDesign) -> list[tuple[int, int]]:
    return [
        (r, c) for r in range(design.rows) for c in range(7) if design.date_at(r, c) is not None
    ]


def _place_items(design: BoardDesign, rng: random.Random, count: int) -> list[Item]:
    layout = _Layout(design)
    items: list[Item] = []
    cells = _event_cells(design)
    base = max(16, min(40, round((design.cell_box(0, 0)[3] - design.cell_box(0, 0)[1]) * 0.2)))
    used_titles: set[str] = set()

    def place_text(
        kind: ItemKind, row: int, col: int, end_col: int, text: str, title: str, **extra: object
    ) -> Item | None:
        x0, _, x1, _ = design.cell_box(row, col)
        pad = 8
        width = x1 - x0 - 2 * pad - (12 if kind is ItemKind.STICKY else 0)
        fitted = _fit_text(text, design.font, base, width)
        if fitted is None:
            return None
        lines, size = fitted
        height = _line_height(size) * len(lines) + (
            14 if kind in {ItemKind.STICKY, ItemKind.BAR} else 4
        )
        top = layout.room(row, col, end_col, height)
        if top is None:
            return None
        layout.take(row, col, end_col, top + height)
        ex1 = design.cell_box(row, end_col)[2] - pad if kind is ItemKind.BAR else x1 - pad
        item = Item(
            kind=kind,
            row=row,
            col=col,
            end_col=end_col,
            lines=tuple(lines),
            origin=(
                x0 + pad + (6 if kind is ItemKind.STICKY else 0),
                top + (6 if kind is ItemKind.STICKY else 0),
            ),
            font_size=size,
            title=title,
            extent=(x0 + pad, top, ex1, top + height),
            **extra,  # type: ignore[arg-type]
        )
        return item

    attempts = 0
    while len(items) < count and attempts < count * 20:
        attempts += 1
        row, col = rng.choice(cells)
        roll = rng.random()
        marker = rng.choice(list(MARKERS))
        if roll < 0.12:
            note = rng.choice(list(NOTES))
            title = rng.choice([t for t in TITLES if t not in used_titles] or TITLES)
            item = place_text(
                ItemKind.STICKY,
                row,
                col,
                col,
                title,
                title,
                color=note,
                rgb=MARKERS["black"],
                note_color=note,
            )
        elif roll < 0.22:
            span = rng.randint(1, 3)
            end_col = min(6, col + span)
            if end_col == col or any(
                design.date_at(row, c) is None for c in range(col, end_col + 1)
            ):
                continue
            title = rng.choice(TRIP_TITLES)
            item = place_text(
                ItemKind.BAR, row, col, end_col, title, title, color=marker, rgb=MARKERS[marker]
            )
        elif roll < 0.27:
            item = place_text(
                ItemKind.SCRIBBLE, row, col, col, "xxxx xx", "", color=marker, rgb=MARKERS[marker]
            )
        else:
            title = rng.choice([t for t in TITLES if t not in used_titles] or TITLES)
            timed = rng.random() < 0.35
            time_written, start, end, ampm = _time_text(rng) if timed else ("", None, None, False)
            text = f"{time_written} {title}".strip() if timed else title
            item = place_text(
                ItemKind.TEXT,
                row,
                col,
                col,
                text,
                title,
                color=marker,
                rgb=MARKERS[marker],
                start_time_text=start,
                end_time_text=end,
                am_pm_written=ampm,
                boxed=rng.random() < 0.08,
                crossed_out=rng.random() < 0.05,
            )
        if item is not None:
            used_titles.add(item.title)
            items.append(item)
    return items


def _holiday_items(design: BoardDesign) -> list[Item]:
    items: list[Item] = []
    size = max(12, round(design.number_size * 0.6))
    for r in range(design.rows):
        for c in range(7):
            day = design.date_at(r, c)
            name = HOLIDAYS.get((day.month, day.day)) if day else None
            if not name:
                continue
            x0, _, x1, y1 = design.cell_box(r, c)
            tw, th = _text_size(_printed_font(size), name)
            if tw > x1 - x0 - 8:
                continue
            origin = (x0 + 6, y1 - th - 10)
            items.append(
                Item(
                    kind=ItemKind.HOLIDAY,
                    row=r,
                    col=c,
                    end_col=c,
                    lines=(name,),
                    origin=origin,
                    font_size=size,
                    color="grey",
                    rgb=(90, 95, 110),
                    title=name,
                    extent=(origin[0], origin[1], origin[0] + tw, origin[1] + th),
                )
            )
    return items


def _decor_items(design: BoardDesign, rng: random.Random) -> list[Item]:
    """Doodles and faint erased writing: marks that are not events, placed in free space."""
    items: list[Item] = []
    layout = _Layout(design)
    cells = [(r, c) for r in range(design.rows) for c in range(7)]
    for _ in range(rng.randint(0, 2)):
        r, c = rng.choice(cells)
        x0, y0, x1, y1 = design.cell_box(r, c)
        size = max(12, min(x1 - x0, y1 - y0) // 6)
        top = layout.room(r, c, c, 2 * size + 8)
        if top is None:
            continue
        cx, cy = x1 - size - 12, layout.bottom[(r, c)] - size - 4
        layout.take(r, c, c, cy + size)
        kind = rng.choice(DOODLES)
        marker = rng.choice(list(MARKERS))
        items.append(
            Item(
                kind=ItemKind.DOODLE,
                row=r,
                col=c,
                end_col=c,
                lines=(kind,),
                origin=(cx, cy),
                font_size=size,
                color=marker,
                rgb=MARKERS[marker],
                description=f"{marker} {kind} doodle in row {r + 1}, column {c + 1}",
                extent=(cx - size, cy - size, cx + size, cy + size),
            )
        )
    if rng.random() < 0.5:
        r, c = rng.choice(cells)
        x0, y0, x1, y1 = design.cell_box(r, c)
        size = max(14, (y1 - y0) // 6)
        top = layout.room(r, c, c, size + 8)
        if top is not None:
            word = rng.choice(TITLES)
            items.append(
                Item(
                    kind=ItemKind.GHOST,
                    row=r,
                    col=c,
                    end_col=c,
                    lines=(word,),
                    origin=(x0 + 10, top),
                    font_size=size,
                    color="grey",
                    rgb=(212, 212, 212),
                    description=f"faint erased writing in row {r + 1}, column {c + 1}",
                    extent=(x0 + 10, top, x1 - 10, top + size + 8),
                )
            )
    return items


def design_board(seed: int) -> BoardDesign:
    """Choose a whole board from ``seed``."""
    rng = random.Random(seed)
    fmt = rng.choices(list(BoardFormat), weights=[4, 3, 2, 1])[0]
    week_start = Weekday.SUNDAY if rng.random() < 0.65 else Weekday.MONDAY
    width, height = 1500, rng.choice([1000, 1050, 1125])
    cells, month_name, rows = _cell_dates(fmt, week_start, rng)
    font = rng.choice(list(FONT_FILES))
    grid_rgb = rng.choice([MARKERS["black"], MARKERS["black"], MARKERS["blue"], (90, 90, 95)])
    number_rgb = rng.choice([MARKERS["black"], MARKERS["blue"], MARKERS["navy"], MARKERS["red"]])
    weekday_style = rng.choice(["full", "short", "letter", "none"])
    if (
        fmt in {BoardFormat.ROLLING, BoardFormat.WEEKLY, BoardFormat.TWO_WEEK}
        and weekday_style == "none"
    ):
        weekday_style = "short"
    has_title = fmt is BoardFormat.MONTHLY or (
        fmt is not BoardFormat.ROLLING and rng.random() < 0.6
    )
    top = 40 + (110 if has_title else 0) + (0 if weekday_style == "none" else 50)
    margin_left = 150 if fmt is BoardFormat.ROLLING else 40
    grid = (margin_left, top, width - 40, height - 40)

    all_dates = [d for row in cells for d in row if d is not None]
    title: str | None = None
    labels: list[tuple[str, Box, bool]] = []
    label_notes: list[str] = []
    first_prefix = False
    if fmt is BoardFormat.MONTHLY:
        title = rng.choice(
            [month_name or "", f"{month_name} {all_dates[0].year}", (month_name or "").upper()]
        )
        label_notes.append(f"{title} (title)")
    elif fmt is BoardFormat.ROLLING:
        first_prefix = rng.random() < 0.35
        if not first_prefix:
            rows_of: dict[tuple[int, int], list[int]] = {}
            for r, row in enumerate(cells):
                for d in row:
                    if d is not None:
                        rows_of.setdefault((d.year, d.month), []).append(r)
            for (year, month), rs in sorted(rows_of.items()):
                r0, r1 = min(rs), max(rs)
                name = dt.date(year, month, 1).strftime("%B").upper()
                labels.append((name, (12, 0, margin_left - 12, 0), True))
                label_notes.append(f"{name} rows {r0 + 1}-{r1 + 1}")
                labels[-1] = (name, (12, r0, margin_left - 12, r1), True)
    else:
        if has_title:
            start = all_dates[0]
            title = (
                f"Week of {start.strftime('%b')} {start.day}"
                if fmt is BoardFormat.WEEKLY
                else f"{start.strftime('%B')}"
            )
            label_notes.append(f"{title} (title)")

    design = BoardDesign(
        seed=seed,
        format=fmt,
        week_start=week_start,
        size=(width, height),
        grid=grid,
        rows=rows,
        cell_dates=tuple(tuple(r) for r in cells),
        font=font,
        grid_rgb=grid_rgb,
        number_rgb=number_rgb,
        number_size=0,
        number_right=rng.random() < 0.3,
        title=title,
        weekday_style=weekday_style,
        month_labels=tuple(labels),
        month_label_notes=tuple(label_notes),
        first_of_month_prefix=first_prefix,
    )
    cell_h = design.cell_box(0, 0)[3] - design.cell_box(0, 0)[1]
    design = _replace(design, number_size=max(16, min(34, round(cell_h * 0.2))))
    max_items = {
        BoardFormat.MONTHLY: 12,
        BoardFormat.ROLLING: 16,
        BoardFormat.WEEKLY: 10,
        BoardFormat.TWO_WEEK: 12,
    }[fmt]
    count = rng.randint(3, max_items)
    holidays = _holiday_items(design) if rng.random() < 0.6 else []
    design = _replace(design, items=tuple(holidays))
    items = _place_items(design, rng, count) + holidays
    design = _replace(design, items=tuple(items))
    return _replace(design, items=tuple(items + _decor_items(design, rng)))


def _replace(design: BoardDesign, **changes: object) -> BoardDesign:
    from dataclasses import replace

    return replace(design, **changes)  # type: ignore[arg-type]


def extra_item(
    design: BoardDesign, seed: int, kind: ItemKind = ItemKind.TEXT, text: str | None = None
) -> Item:
    """A new item that fits in free space on ``design``, for scene edits (add an event)."""
    rng = random.Random(seed)
    layout = _Layout(design)
    cells = _event_cells(design)
    rng.shuffle(cells)
    base = max(16, min(40, round((design.cell_box(0, 0)[3] - design.cell_box(0, 0)[1]) * 0.2)))
    for row, col in cells:
        x0, _, x1, _ = design.cell_box(row, col)
        if kind is ItemKind.MARK:
            label = text or str(rng.randint(2, 9))
            size = base
            w, h = _text_size(load_font(design.font, size), label)
            top = layout.room(row, col, col, h + 8)
            if top is None:
                continue
            origin = (x0 + 12, top)
            return Item(
                kind=kind,
                row=row,
                col=col,
                end_col=col,
                lines=(label,),
                origin=origin,
                font_size=size,
                color="black",
                rgb=MARKERS["black"],
                description=f"single character '{label}' in row {row + 1}, column {col + 1}",
                extent=(origin[0], top, origin[0] + w, top + h + 8),
            )
        title = text or rng.choice(TITLES)
        sticky = kind is ItemKind.STICKY
        width = x1 - x0 - 16 - (12 if sticky else 0)
        fitted = _fit_text(title, design.font, base, width)
        if fitted is None:
            continue
        lines, size = fitted
        height = _line_height(size) * len(lines) + (14 if sticky else 4)
        top = layout.room(row, col, col, height)
        if top is None:
            continue
        note = rng.choice(list(NOTES)) if sticky else None
        marker = "black" if sticky else rng.choice(list(MARKERS))
        return Item(
            kind=kind,
            row=row,
            col=col,
            end_col=col,
            lines=tuple(lines),
            origin=(x0 + 8 + (6 if sticky else 0), top + (6 if sticky else 0)),
            font_size=size,
            color=note or marker,
            rgb=MARKERS[marker],
            title=title,
            note_color=note,
            extent=(x0 + 8, top, x1 - 8, top + height),
        )
    msg = f"no free space for a new {kind} item on board seed {design.seed}"
    raise ValueError(msg)


# ---------------------------------------------------------------- rendering


def _jitter_line(
    draw: ImageDraw.ImageDraw,
    p0: tuple[float, float],
    p1: tuple[float, float],
    rgb: RGB,
    width: int,
    rng: random.Random,
    wobble: float = 1.5,
) -> None:
    steps = 6
    pts = []
    for i in range(steps + 1):
        t = i / steps
        x = p0[0] + (p1[0] - p0[0]) * t
        y = p0[1] + (p1[1] - p0[1]) * t
        if 0 < i < steps:
            x += rng.gauss(0, wobble)
            y += rng.gauss(0, wobble)
        pts.append((x, y))
    draw.line(pts, fill=rgb, width=width, joint="curve")


def _weekday_label(day: Weekday, style: str) -> str:
    name = day.value.capitalize()
    return {"full": name.upper(), "short": name[:3], "letter": name[0]}.get(style, "")


def _draw_vertical_text(
    img: Image.Image, text: str, box: Box, font: ImageFont.FreeTypeFont, rgb: RGB
) -> None:
    w, h = _text_size(font, text)
    layer = Image.new("RGBA", (w + 10, h + 20), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((5, 5 - font.getbbox(text)[1]), text, font=font, fill=(*rgb, 255))
    layer = layer.rotate(90, expand=True)
    x0, y0, x1, y1 = box
    if layer.height > y1 - y0:
        layer = layer.resize((max(1, round(layer.width * (y1 - y0) / layer.height)), y1 - y0))
    img.paste(layer, (x0 + (x1 - x0 - layer.width) // 2, y0 + (y1 - y0 - layer.height) // 2), layer)


def _draw_item(
    img: Image.Image, draw: ImageDraw.ImageDraw, design: BoardDesign, item: Item, rng: random.Random
) -> None:
    font = load_font(design.font, item.font_size)
    x, y = item.origin
    lh = _line_height(item.font_size)
    if item.kind is ItemKind.HOLIDAY:
        draw.text((x, y), item.lines[0], font=_printed_font(item.font_size), fill=item.rgb)
        return
    if item.kind is ItemKind.DOODLE:
        cx, cy, s = x, y, item.font_size
        if item.lines[0] == "star":
            pts = []
            for i in range(10):
                ang = np.pi / 2 + i * np.pi / 5
                rad = s if i % 2 == 0 else s * 0.45
                pts.append((cx + rad * np.cos(ang), cy - rad * np.sin(ang)))
            draw.line([*pts, pts[0]], fill=item.rgb, width=3)
        elif item.lines[0] == "heart":
            pts = [
                (
                    cx + s * 0.9 * (16 * np.sin(t) ** 3) / 16,
                    cy
                    - s
                    * 0.9
                    * (13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t))
                    / 16,
                )
                for t in np.linspace(0, 2 * np.pi, 40)
            ]
            draw.line(pts, fill=item.rgb, width=3)
        elif item.lines[0] == "smiley":
            draw.ellipse((cx - s, cy - s, cx + s, cy + s), outline=item.rgb, width=3)
            draw.arc(
                (cx - s * 0.6, cy - s * 0.5, cx + s * 0.6, cy + s * 0.6),
                20,
                160,
                fill=item.rgb,
                width=3,
            )
            draw.ellipse((cx - s * 0.4, cy - s * 0.4, cx - s * 0.2, cy - s * 0.2), fill=item.rgb)
            draw.ellipse((cx + s * 0.2, cy - s * 0.4, cx + s * 0.4, cy - s * 0.2), fill=item.rgb)
        else:
            for i in range(5):
                ang = i * 2 * np.pi / 5
                px, py = cx + s * 0.55 * np.cos(ang), cy + s * 0.55 * np.sin(ang)
                draw.ellipse(
                    (px - s * 0.35, py - s * 0.35, px + s * 0.35, py + s * 0.35),
                    outline=item.rgb,
                    width=2,
                )
        return
    if item.kind is ItemKind.SCRIBBLE:
        x0, y0, x1, y1 = item.extent
        pts = [(x0 + (x1 - x0) * i / 24, y0 + 6 + rng.random() * (y1 - y0 - 12)) for i in range(25)]
        draw.line(pts, fill=item.rgb, width=3, joint="curve")
        return
    if item.kind is ItemKind.STICKY and item.note_color:
        x0, y0, _, _ = item.extent
        w = max(_text_size(font, line)[0] for line in item.lines) + 12
        h = lh * len(item.lines) + 14
        angle = rng.uniform(-0.05, 0.05)
        corners = np.array([(0, 0), (w, 0), (w, h), (0, h)], dtype=np.float64)
        rot = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
        pts_arr = corners @ rot.T + np.array([x0, y0])
        draw.polygon([(float(px), float(py)) for px, py in pts_arr], fill=NOTES[item.note_color])
    for i, line in enumerate(item.lines):
        top = font.getbbox(line)[1]
        draw.text((x, y + i * lh - top), line, font=font, fill=item.rgb)
    text_w = max(_text_size(font, line)[0] for line in item.lines)
    text_h = lh * len(item.lines)
    if item.boxed:
        draw.rectangle((x - 5, y - 4, x + text_w + 5, y + text_h + 2), outline=item.rgb, width=3)
    if item.crossed_out:
        _jitter_line(
            draw, (x - 4, y + text_h * 0.55), (x + text_w + 4, y + text_h * 0.45), item.rgb, 3, rng
        )
    if item.kind is ItemKind.BAR:
        x0, _, x1, y1 = item.extent
        by = y1 - 6
        _jitter_line(draw, (x0, by), (x1, by), item.rgb, 5, rng, wobble=1.0)
        draw.line([(x1 - 14, by - 9), (x1, by), (x1 - 14, by + 9)], fill=item.rgb, width=4)


def render_board(design: BoardDesign, visible: Iterable[int] | None = None) -> Image.Image:
    """Draw the board surface with the items whose indices are in ``visible`` (all if ``None``)."""
    rng = random.Random(design.seed * 7919 + 1)
    width, height = design.size
    tint = 246 + rng.randint(-3, 5)
    img = Image.new("RGB", (width, height), (tint, tint, min(255, tint + 2)))
    draw = ImageDraw.Draw(img)
    x0, y0, x1, y1 = design.grid
    lw = rng.choice([3, 4, 5])
    for r in range(design.rows + 1):
        y = design.cell_box(min(r, design.rows - 1), 0)[1 if r < design.rows else 3]
        _jitter_line(draw, (x0, y), (x1, y), design.grid_rgb, lw, rng)
    for c in range(8):
        x = design.cell_box(0, min(c, 6))[0 if c < 7 else 2]
        _jitter_line(draw, (x, y0), (x, y1), design.grid_rgb, lw, rng)
    hand = load_font(design.font, 34)
    if design.weekday_style != "none":
        for c, weekday in enumerate(design.column_weekdays):
            cx0, _, cx1, _ = design.cell_box(0, c)
            label = _weekday_label(weekday, design.weekday_style)
            w, _ = _text_size(hand, label)
            draw.text(
                ((cx0 + cx1 - w) / 2, y0 - 44 - hand.getbbox(label)[1]),
                label,
                font=hand,
                fill=design.number_rgb,
            )
    if design.title:
        big = load_font(design.font, 72)
        w, _ = _text_size(big, design.title)
        draw.text(
            ((width - w) / 2, 30 - big.getbbox(design.title)[1]),
            design.title,
            font=big,
            fill=design.grid_rgb,
        )
    label_font = load_font(design.font, 44)
    for text, (lx0, r0, lx1, r1), _vertical in design.month_labels:
        top = design.cell_box(r0, 0)[1] + 6
        bottom = design.cell_box(r1, 0)[3] - 6
        _draw_vertical_text(img, text, (lx0, top, lx1, bottom), label_font, design.number_rgb)
    num_font = load_font(design.font, design.number_size)
    for r in range(design.rows):
        for c in range(7):
            day = design.date_at(r, c)
            if day is None:
                continue
            label = str(day.day)
            if design.first_of_month_prefix and day.day == 1:
                label = f"{day.strftime('%b')} 1"
            cx0, cy0, cx1, _ = design.cell_box(r, c)
            w, _ = _text_size(num_font, label)
            nx = cx1 - w - 10 if design.number_right else cx0 + 10
            draw.text(
                (nx, cy0 + 6 - num_font.getbbox(label)[1]),
                label,
                font=num_font,
                fill=design.number_rgb,
            )
    shown = set(range(len(design.items))) if visible is None else set(visible)
    for i, item in enumerate(design.items):
        if i in shown:
            _draw_item(img, draw, design, item, random.Random(design.seed * 104729 + i))
    return img


@dataclass(frozen=True)
class PhotoStyle:
    """How the board surface becomes a camera photo."""

    size: tuple[int, int]
    corners: tuple[tuple[float, float], ...]
    """Writing-surface corners in the photo: TL, TR, BR, BL."""
    frame_px: int
    frame_rgb: RGB
    wall_rgb: RGB
    glare: tuple[float, float, float, float] | None
    """``(x, y, radius, strength)`` in photo pixels."""
    gradient: tuple[float, float]
    """Brightness at the left and right edges (1.0 = no change)."""
    blur_sigma: float
    noise_sigma: float


def photo_style(
    seed: int,
    size: tuple[int, int] = (1280, 960),
    *,
    board_size: tuple[int, int] = (1500, 1050),
    clean: bool = False,
) -> PhotoStyle:
    """Pick a camera placement and photo defects from ``seed``. ``clean`` turns defects off."""
    rng = random.Random(seed * 31 + 7)
    pw, ph = size
    bw, bh = board_size
    scale = rng.uniform(0.62, 0.84) * min(pw / bw, ph / bh)
    w, h = bw * scale, bh * scale
    cx = pw / 2 + rng.uniform(-0.06, 0.06) * pw
    cy = ph / 2 + rng.uniform(-0.05, 0.05) * ph
    j = 0.035
    corners = (
        (cx - w / 2 + rng.uniform(-j, j) * pw, cy - h / 2 + rng.uniform(-j, j) * ph),
        (cx + w / 2 + rng.uniform(-j, j) * pw, cy - h / 2 + rng.uniform(-j, j) * ph),
        (cx + w / 2 + rng.uniform(-j, j) * pw, cy + h / 2 + rng.uniform(-j, j) * ph),
        (cx - w / 2 + rng.uniform(-j, j) * pw, cy + h / 2 + rng.uniform(-j, j) * ph),
    )
    wall_tone = rng.randint(70, 165)
    wall = (
        min(255, wall_tone + rng.randint(-15, 25)),
        wall_tone,
        max(0, wall_tone - rng.randint(-10, 25)),
    )
    glare = (
        None
        if clean or rng.random() < 0.5
        else (
            rng.uniform(0.25, 0.75) * pw,
            rng.uniform(0.25, 0.75) * ph,
            rng.uniform(0.08, 0.2) * pw,
            rng.uniform(0.08, 0.2),
        )
    )
    frame_tone = rng.randint(150, 200)
    gradient = (1.0, 1.0) if clean else (rng.uniform(0.85, 1.0), rng.uniform(0.85, 1.0))
    return PhotoStyle(
        size=size,
        corners=corners,
        frame_px=0 if rng.random() < 0.2 else rng.randint(10, 22),
        frame_rgb=(frame_tone, frame_tone, frame_tone),
        wall_rgb=wall,
        glare=glare,
        gradient=gradient,
        blur_sigma=0.0 if clean else rng.uniform(0.0, 1.0),
        noise_sigma=0.0 if clean else rng.uniform(1.0, 3.5),
    )


def render_photo(
    board: Image.Image, style: PhotoStyle, *, noise_seed: int | None = None
) -> ImageArray:
    """Put a rendered board surface into a camera photo (BGR)."""
    pw, ph = style.size
    surface = cv2.cvtColor(np.asarray(board, dtype=np.uint8), cv2.COLOR_RGB2BGR)
    # Downscale with area averaging before the warp so thin strokes don't alias.
    tl, tr, br, bl = (np.array(p) for p in style.corners)
    target_w = max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))
    factor = min(1.0, target_w / surface.shape[1] * 1.25)
    if factor < 1.0:
        surface = cv2.resize(surface, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    sh, sw = surface.shape[:2]
    src = np.array([(0, 0), (sw, 0), (sw, sh), (0, sh)], dtype=np.float32)
    dst = np.array(style.corners, dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(src, dst)

    ys, xs = np.mgrid[0:ph, 0:pw].astype(np.float32)
    wall = np.empty((ph, pw, 3), dtype=np.float32)
    wall[:] = style.wall_rgb[::-1]
    wall *= (0.9 + 0.1 * ys / ph)[..., None]
    photo = wall
    if style.frame_px:
        frame = np.full(
            (sh + 2 * style.frame_px, sw + 2 * style.frame_px, 3),
            style.frame_rgb[0],
            dtype=np.uint8,
        )
        fsrc = np.array(
            [
                (-style.frame_px, -style.frame_px),
                (sw + style.frame_px, -style.frame_px),
                (sw + style.frame_px, sh + style.frame_px),
                (-style.frame_px, sh + style.frame_px),
            ],
            dtype=np.float32,
        )
        fdst = cv2.perspectiveTransform(fsrc[None], matrix)[0]
        fmatrix = cv2.getPerspectiveTransform(
            np.array(
                [
                    (0, 0),
                    (frame.shape[1], 0),
                    (frame.shape[1], frame.shape[0]),
                    (0, frame.shape[0]),
                ],
                dtype=np.float32,
            ),
            fdst.astype(np.float32),
        )
        warped_frame = cv2.warpPerspective(frame, fmatrix, (pw, ph), flags=cv2.INTER_LINEAR)
        mask = cv2.warpPerspective(np.full(frame.shape[:2], 255, np.uint8), fmatrix, (pw, ph))
        photo = np.where(mask[..., None] > 127, warped_frame.astype(np.float32), photo)
    warped = cv2.warpPerspective(surface, matrix, (pw, ph), flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(
        np.full((sh, sw), 255, np.uint8), matrix, (pw, ph), flags=cv2.INTER_LINEAR
    )
    alpha = (mask.astype(np.float32) / 255.0)[..., None]
    photo = photo * (1 - alpha) + warped.astype(np.float32) * alpha

    left, right = style.gradient
    photo *= (left + (right - left) * xs / pw)[..., None]
    if style.glare:
        gx, gy, radius, strength = style.glare
        glow = np.exp(-((xs - gx) ** 2 + (ys - gy) ** 2) / (2 * radius**2)) * strength * 255
        photo += glow[..., None]
    if style.blur_sigma > 0.05:
        photo = np.asarray(cv2.GaussianBlur(photo, (0, 0), style.blur_sigma), dtype=np.float32)
    if style.noise_sigma > 0:
        nrng = np.random.default_rng(noise_seed if noise_seed is not None else 0)
        photo += nrng.normal(0, style.noise_sigma, photo.shape).astype(np.float32)
    return np.clip(photo, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- truth


def _cell_note(design: BoardDesign, item: Item) -> str:
    day = design.column_weekdays[item.col].value.capitalize()
    note = f"row {item.row + 1}, {day} cell"
    if item.kind is ItemKind.BAR:
        end = design.column_weekdays[item.end_col].value.capitalize()
        note = f"row {item.row + 1}, bar from {day} to {end}"
    if item.boxed:
        note += f", boxed in {item.color}"
    return note


def _medium(item: Item) -> str:
    if item.kind is ItemKind.STICKY:
        return f"{item.note_color} sticky note"
    if item.kind is ItemKind.HOLIDAY:
        return "printed label"
    return f"{item.color} marker"


def item_event(design: BoardDesign, item: Item) -> BoardEvent:
    """What a perfect reader reports for one event item."""
    start = design.date_at(item.row, item.col)
    end = design.date_at(item.row, item.end_col)
    if start is None or end is None:  # pragma: no cover - items are only placed on dated cells
        msg = "item placed on a blank cell"
        raise ValueError(msg)
    unreadable = item.kind is ItemKind.SCRIBBLE
    return BoardEvent(
        title="" if unreadable else item.title,
        raw_text="" if unreadable else item.raw_text,
        start_date=start,
        end_date=end,
        start_time_text=item.start_time_text,
        end_time_text=item.end_time_text,
        am_pm_written=item.am_pm_written,
        legibility=Legibility.UNREADABLE if unreadable else Legibility.CLEAR,
        confidence=0.0 if unreadable else 1.0,
        crossed_out=item.crossed_out,
        is_holiday_label=item.kind is ItemKind.HOLIDAY,
        color=item.color,
        medium=_medium(item),
        location_on_board=_cell_note(design, item),
        anchors=[
            CellRef(row=item.row + 1, column=c + 1) for c in range(item.col, item.end_col + 1)
        ],
    )


def layout_description(design: BoardDesign) -> str:
    first = "Sunday-first" if design.week_start is Weekday.SUNDAY else "Monday-first"
    dates = [d for row in design.cell_dates for d in row if d is not None]
    span = f"{dates[0].isoformat()} to {dates[-1].isoformat()}"
    kind = {
        BoardFormat.MONTHLY: "monthly grid",
        BoardFormat.ROLLING: f"rolling {design.rows}-week grid",
        BoardFormat.WEEKLY: "one-week grid",
        BoardFormat.TWO_WEEK: "two-week grid",
    }[design.format]
    return f"{first} {kind}, {span}"


def truth_reading(design: BoardDesign, visible: Iterable[int] | None = None) -> WhiteboardReading:
    """The reading a perfect reader returns for ``design`` with the ``visible`` items."""
    shown = set(range(len(design.items))) if visible is None else set(visible)
    items = [it for i, it in enumerate(design.items) if i in shown]
    anchors = [
        DateAnchor(row=r + 1, column=c + 1, day_number=day.day, date=day)
        for r in range(design.rows)
        for c in range(7)
        if (day := design.date_at(r, c)) is not None
    ]
    return WhiteboardReading(
        layout=GridLayout(
            description=layout_description(design),
            columns=7,
            rows=design.rows,
            column_weekdays=design.column_weekdays,
            month_labels=list(design.month_label_notes),
        ),
        anchors=anchors,
        events=[item_event(design, it) for it in items if it.kind.is_event],
        non_event_marks=[it.description for it in items if not it.kind.is_event],
    )


def surface_corners(style: PhotoStyle) -> list[tuple[float, float]]:
    return [(float(x), float(y)) for x, y in style.corners]


def visible_except(design: BoardDesign, hidden: Sequence[int]) -> list[int]:
    return [i for i in range(len(design.items)) if i not in set(hidden)]
