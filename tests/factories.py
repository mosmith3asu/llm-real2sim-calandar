"""Builders for readings and events used across tests."""

from __future__ import annotations

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

from wbcal.calendar import EventFields
from wbcal.contract import (
    BoardEvent,
    CellRef,
    DateAnchor,
    GridLayout,
    Legibility,
    Weekday,
    WhiteboardReading,
)
from wbcal.rules import ReadContext, RenderedReading, RuleConfig, render_reading

TZ = ZoneInfo("America/Phoenix")
CONFIG = RuleConfig(tz=TZ)
CONTEXT = ReadContext(model="test-model", run_id="run-test")
SUNDAY_FIRST = [
    Weekday.SUNDAY,
    Weekday.MONDAY,
    Weekday.TUESDAY,
    Weekday.WEDNESDAY,
    Weekday.THURSDAY,
    Weekday.FRIDAY,
    Weekday.SATURDAY,
]


def grid_anchors(first_sunday: dt.date, rows: int) -> list[DateAnchor]:
    """Anchors for a Sunday-first grid starting at ``first_sunday``, every cell numbered."""
    assert first_sunday.weekday() == 6, "grid must start on a Sunday"
    anchors = []
    for index in range(rows * 7):
        day = first_sunday + dt.timedelta(days=index)
        anchors.append(
            DateAnchor(row=index // 7 + 1, column=index % 7 + 1, day_number=day.day, date=day)
        )
    return anchors


def cell_of(day: dt.date, first_sunday: dt.date) -> CellRef:
    index = (day - first_sunday).days
    return CellRef(row=index // 7 + 1, column=index % 7 + 1)


def board_event(
    title: str,
    start: dt.date,
    end: dt.date | None = None,
    *,
    time: str | None = None,
    end_time: str | None = None,
    legibility: Legibility = Legibility.CLEAR,
    confidence: float = 0.95,
    color: str = "blue",
    medium: str | None = None,
    first_sunday: dt.date | None = None,
    **extra: Any,
) -> BoardEvent:
    anchors = [cell_of(start, first_sunday)] if first_sunday else []
    return BoardEvent(
        title=title,
        raw_text=title,
        start_date=start,
        end_date=end or start,
        start_time_text=time,
        end_time_text=end_time,
        am_pm_written=bool(time and ("m" in time.lower())),
        legibility=legibility,
        confidence=confidence,
        color=color,
        medium=medium or f"{color} marker",
        location_on_board=f"cell for {start}",
        anchors=anchors,
        **extra,
    )


def reading(
    events: list[BoardEvent],
    *,
    first_sunday: dt.date = dt.date(2026, 11, 1),
    rows: int = 2,
    anchors: list[DateAnchor] | None = None,
) -> WhiteboardReading:
    return WhiteboardReading(
        layout=GridLayout(
            description="Sunday-first grid",
            columns=7,
            rows=rows,
            column_weekdays=SUNDAY_FIRST,
        ),
        anchors=anchors if anchors is not None else grid_anchors(first_sunday, rows),
        events=events,
    )


def render(r: WhiteboardReading, config: RuleConfig = CONFIG) -> RenderedReading:
    return render_reading(r, config, CONTEXT)


def all_day(title: str, day: dt.date, days: int = 1) -> EventFields:
    return EventFields(title, day, day + dt.timedelta(days=days), all_day=True)


def timed(title: str, day: dt.date, hour: int, minute: int = 0, minutes: int = 60) -> EventFields:
    start = dt.datetime.combine(day, dt.time(hour, minute), tzinfo=TZ)
    return EventFields(title, start, start + dt.timedelta(minutes=minutes), all_day=False)


# ----------------------------------------------------------------------------- sample board

SAMPLE_FIRST_SUNDAY = dt.date(2026, 11, 1)


def sample_board_reading() -> WhiteboardReading:
    """A correct reading of tests/data/real/sample_board_2026-11.jpg, from its draft truth.

    Rolling Sunday-first grid of 10 rows, 1 Nov 2026 to 9 Jan 2027.
    """
    d = dt.date
    fs = SAMPLE_FIRST_SUNDAY

    def ev(title: str, day: dt.date, **kw: Any) -> BoardEvent:
        return board_event(title, day, first_sunday=fs, **kw)

    events = [
        ev("Backpacking", d(2026, 11, 1), color="green", confidence=0.6),
        ev("Get swaggy costumes for BDAY", d(2026, 11, 2), color="orange",
           medium="orange sticky note"),
        ev("Zoolights Preview", d(2026, 11, 4)),
        ev("Scott BDAY", d(2026, 11, 6), time="7:00PM"),
        ev("Mud run", d(2026, 11, 7)),
        ev("Baby Shower Planning", d(2026, 11, 11)),
        ev("Veteran's Day", d(2026, 11, 11), color="black", medium="printed label",
           is_holiday_label=True),
        ev("Josh Wedding & Rehearsal", d(2026, 11, 14), legibility=Legibility.UNCERTAIN),
        ev("Actual Wedding", d(2026, 11, 15)),
        ev("Dissertation due", d(2026, 11, 18), color="navy"),
        ev("Indy Vet", d(2026, 11, 20), time="1:30"),
        ev("Order Brennan Present", d(2026, 11, 20), color="pink"),
        ev("Bedroom slat panels", d(2026, 11, 21), color="orange", medium="orange sticky note"),
        ev("Thanksgiving", d(2026, 11, 26)),
        ev("Baby Shower", d(2026, 11, 29)),
        ev("Prescott Tree Lighting", d(2026, 12, 5)),
        ev("Botanical garden Lights", d(2026, 12, 11)),
        ev("Bren's Party", d(2026, 12, 12), legibility=Legibility.UNCERTAIN, confidence=0.5),
        ev("Host the gals", d(2026, 12, 13)),
        ev("Brennan Bday", d(2026, 12, 20)),
        ev("Oliver BDAY", d(2026, 12, 23)),
        ev("Natasha Family? christmas", d(2026, 12, 24), color="pink", medium="pink sticky note"),
        ev("Christmas Eve", d(2026, 12, 24), color="black", medium="printed label",
           is_holiday_label=True),
        ev("Christmas Day", d(2026, 12, 25), color="black", medium="printed label",
           is_holiday_label=True),
        board_event("In San Diego", d(2026, 12, 25), d(2026, 12, 27), color="pink",
                    first_sunday=fs),
        ev("", d(2026, 12, 25), time="5:25AM", end_time="8:45AM", color="light green",
           legibility=Legibility.UNREADABLE, confidence=0.3),
        ev("Travis BDAY", d(2027, 1, 1)),
        ev("Bedroom Headboard + tables", d(2027, 1, 9), color="orange",
           medium="orange sticky note"),
    ]  # fmt: skip
    return WhiteboardReading(
        layout=GridLayout(
            description="Rolling Sunday-first grid, 1 Nov 2026 to 9 Jan 2027",
            columns=7,
            rows=10,
            column_weekdays=SUNDAY_FIRST,
            month_labels=["NOVEMBER rows 1-5", "DECEMBER rows 5-10"],
        ),
        anchors=grid_anchors(fs, 10),
        events=events,
        non_event_marks=["turkey doodle", "empty grey line in 6 Dec cell", "tree doodle"],
    )
