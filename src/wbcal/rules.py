"""Item rules and title rendering: from a ``WhiteboardReading`` to the events we want.

This is code, not the model (CLAUDE.md, architecture rule 5). It applies spec R1-R11:

- R1/R2: titles are rendered here as ``[!] Unreadable Event``, ``[?] <title>`` or ``<title>``.
  Any tag the model put in a title is stripped first, so only code decides the tag.
- R4: times without AM/PM use a fixed rule (1:00-6:59 PM, 7:00-11:59 AM, 12:xx noon).
- R5/R6/R7: start time only lasts the default duration; no time is all-day; a multi-day bar is
  one all-day event with its times in the description.
- R8/R10: holiday labels (unless enabled) and crossed-out items are dropped.
- R11: the description records raw text, medium, confidence, model and run ID.
- S1: only items whose start date is anchored in this reading are kept (the sync window).

Each kept item becomes a :class:`DesiredEvent` with a stable ``key`` (identity) and an
``item_hash`` (what the board says about it). The diff engine compares those to the calendar.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from wbcal.alignment import AlignmentReport, check_alignment
from wbcal.calendar.base import HASH_PROP, KEY_PROP, OWNER_PROP, OWNER_VALUE, EventFields
from wbcal.contract import BoardEvent, Legibility, WhiteboardReading

if TYPE_CHECKING:
    from wbcal.config import Settings

UNREADABLE_TITLE = "[!] Unreadable Event"
UNCERTAIN_PREFIX = "[?] "
_ONE_DAY = dt.timedelta(days=1)
_TAG_PREFIX = re.compile(r"^\s*\[[!?]\]\s*")
_TIME = re.compile(
    r"^(?P<hour>\d{1,2})(?:[:.]?(?P<minute>\d{2}))?\s*(?:(?P<ampm>[ap])\.?\s*m?\.?)?$",
    re.IGNORECASE,
)
_LETTER_ZERO = re.compile(r"(?<=[\d:.])o|o(?=[\d:.])")
_RANGE_SPLIT = re.compile(r"\s*(?:-|–|—|\bto\b)\s*", re.IGNORECASE)  # noqa: RUF001


class Tag(StrEnum):
    """How an event's title is tagged."""

    CLEAR = "clear"
    UNCERTAIN = "uncertain"
    UNREADABLE = "unreadable"


class SkipReason(StrEnum):
    CROSSED_OUT = "crossed out (R10)"
    HOLIDAY_LABEL = "printed holiday label (R8)"
    OUTSIDE_WINDOW = "start date is not anchored on the board (S1)"


@dataclass(frozen=True)
class RuleConfig:
    """The settings the item rules depend on."""

    tz: ZoneInfo
    uncertain_below: float = 0.7
    default_duration_minutes: int = 60
    include_holiday_labels: bool = False

    @classmethod
    def from_settings(cls, settings: Settings) -> RuleConfig:
        return cls(
            tz=settings.tz,
            uncertain_below=settings.uncertain_below,
            default_duration_minutes=settings.default_duration_minutes,
            include_holiday_labels=settings.include_holiday_labels,
        )

    @property
    def default_duration(self) -> dt.timedelta:
        return dt.timedelta(minutes=self.default_duration_minutes)


@dataclass(frozen=True)
class ReadContext:
    """Who produced the reading; recorded in each event description (R11)."""

    model: str
    run_id: str


@dataclass(frozen=True)
class DesiredEvent:
    """An event the board says should exist."""

    key: str
    item_hash: str
    fields: EventFields
    tag: Tag
    source_index: int
    """Index of the item in ``reading.events``."""
    reasons: tuple[str, ...] = ()
    """Why the item was tagged ``[?]`` beyond the model's own legibility, if anything."""

    @property
    def start_date(self) -> dt.date:
        return self.fields.start_date

    @property
    def private(self) -> dict[str, str]:
        """Private extended properties to write with the event."""
        return {OWNER_PROP: OWNER_VALUE, KEY_PROP: self.key, HASH_PROP: self.item_hash}


@dataclass(frozen=True)
class SkippedItem:
    source_index: int
    title: str
    reason: SkipReason


@dataclass(frozen=True)
class RenderedReading:
    """A reading after the item rules: the sync window and the events wanted in it."""

    window: frozenset[dt.date]
    """Dates anchored on the board (spec S1). Only these dates are synced."""
    events: tuple[DesiredEvent, ...]
    skipped: tuple[SkippedItem, ...] = ()
    alignment: AlignmentReport = field(default_factory=AlignmentReport)

    def list_range(self) -> tuple[dt.date, dt.date] | None:
        """The ``[start, end)`` date range to list existing events for, or ``None``."""
        if not self.window:
            return None
        return min(self.window), max(self.window) + _ONE_DAY

    @property
    def tagged_ratio(self) -> float:
        """Share of events tagged ``[?]`` or ``[!]`` (input to escalation, spec M2)."""
        if not self.events:
            return 0.0
        return sum(e.tag is not Tag.CLEAR for e in self.events) / len(self.events)


# ---------------------------------------------------------------------------- titles and keys


def clean_title(title: str) -> str:
    """Strip any ``[?]``/``[!]`` tags the model added and collapse whitespace."""
    text = " ".join(title.split())
    while True:
        stripped = _TAG_PREFIX.sub("", text, count=1)
        if stripped == text:
            return text
        text = stripped


def render_title(title: str, tag: Tag) -> str:
    """The calendar title for a cleaned board title and its tag (spec R1, R2)."""
    if tag is Tag.UNREADABLE:
        return UNREADABLE_TITLE
    if tag is Tag.UNCERTAIN:
        return f"{UNCERTAIN_PREFIX}{title}"
    return title


def normalize_title(title: str) -> str:
    """Case-, accent- and punctuation-insensitive form of a title, for matching."""
    text = unicodedata.normalize("NFKD", clean_title(title)).casefold()
    text = "".join(ch for ch in text if not unicodedata.combining(ch) and ch not in "'\u2019")
    text = "".join(ch if ch.isalnum() else " " for ch in text)
    return " ".join(text.split())


def _digest(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode(), usedforsecurity=False).hexdigest()[:20]


def event_key(item: BoardEvent) -> str:
    """Stable identity of a board item: ``sha1(normalize(title) | start_date)``.

    Unreadable items have no title, so they are keyed by date, marker colour and written time.
    """
    if _is_unreadable(item):
        time_text = (item.start_time_text or "").replace(" ", "").casefold()
        return _digest(
            "unreadable", item.start_date.isoformat(), normalize_title(item.color), time_text
        )
    return _digest(normalize_title(item.title), item.start_date.isoformat())


def item_hash(title: str, tag: Tag, fields: EventFields) -> str:
    """Fingerprint of what the board says about an item (title, tag and timing).

    The description is left out on purpose: it records the model, run ID and confidence, which
    change on every read without the board changing.
    """
    return _digest(
        tag.value,
        normalize_title(title),
        str(fields.all_day),
        fields.start.isoformat(),
        fields.end.isoformat(),
    )


def _is_unreadable(item: BoardEvent) -> bool:
    return item.legibility is Legibility.UNREADABLE or not clean_title(item.title)


# ---------------------------------------------------------------------------- times (R4-R7)


@dataclass(frozen=True)
class ParsedTime:
    value: dt.time
    am_pm_written: bool


def parse_time(text: str) -> ParsedTime | None:
    """Parse a time as written on the board; ``None`` if it can't be read.

    Accepts ``7``, ``7pm``, ``7:00 PM``, ``1:30``, ``7.30``, ``19:00``, ``noon`` and
    ``midnight``, and times written without a colon (``530``, ``1045``, ``230pm``). A round
    letter ``o`` next to a digit is read as a zero (``6oo``).

    Without AM/PM the fixed rule R4 applies: 1:00-6:59 is PM, 7:00-11:59 is AM,
    12:xx is noon or afternoon. Hours 13-23 and 0 are read as a 24-hour clock.
    """
    cleaned = text.strip().casefold()
    if cleaned == "noon":
        return ParsedTime(dt.time(12, 0), am_pm_written=True)
    if cleaned == "midnight":
        return ParsedTime(dt.time(0, 0), am_pm_written=True)
    while (zeroed := _LETTER_ZERO.sub("0", cleaned)) != cleaned:
        cleaned = zeroed
    match = _TIME.match(cleaned)
    if match is None:
        return None
    hour = int(match["hour"])
    minute = int(match["minute"] or 0)
    if minute > 59:
        return None
    ampm = match["ampm"]
    if ampm is not None:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if ampm == "p" else 0)
        return ParsedTime(dt.time(hour, minute), am_pm_written=True)
    if hour > 23:
        return None
    if 1 <= hour <= 6:
        hour += 12
    return ParsedTime(dt.time(hour, minute), am_pm_written=False)


def _split_range(start_text: str | None, end_text: str | None) -> tuple[str | None, str | None]:
    """``"5:25AM-8:45AM"`` in the start field becomes a start and an end."""
    if start_text is None or end_text is not None:
        return start_text, end_text
    parts = _RANGE_SPLIT.split(start_text.strip(), maxsplit=1)
    if len(parts) == 2 and all(parts) and parse_time(parts[0]) is not None:
        return parts[0], parts[1]
    return start_text, None


def _end_after(start: dt.datetime, end_text: str) -> dt.datetime | None:
    """Resolve an end time to the first matching clock time after ``start``.

    A written AM/PM is taken as is. Without one, R4 is tried first, then the same clock time
    12 hours later (so "6-8" is 6 PM to 8 PM, not 8 AM).
    """
    parsed = parse_time(end_text)
    if parsed is None:
        return None
    end = dt.datetime.combine(start.date(), parsed.value, tzinfo=start.tzinfo)
    if end <= start and not parsed.am_pm_written and parsed.value.hour < 12:
        end += dt.timedelta(hours=12)
    if end <= start:
        return None
    return end


# ---------------------------------------------------------------------------- rendering


def _timing(
    item: BoardEvent, config: RuleConfig, reasons: list[str], notes: list[str]
) -> EventFields:
    """Work out the event's timing; appends to ``reasons`` when something had to be guessed."""
    start_date, end_date = item.start_date, item.end_date
    if end_date < start_date:
        reasons.append(f"end date {end_date} is before start date {start_date}")
        end_date = start_date
    start_text, end_text = _split_range(item.start_time_text, item.end_time_text)

    if end_date > start_date:  # R7: multi-day bar, all-day, times go in the description
        if start_text or end_text:
            written = " - ".join(t for t in (start_text, end_text) if t)
            notes.append(f"Times on board: {written}")
        return EventFields("", start_date, end_date + _ONE_DAY, all_day=True)

    all_day = EventFields("", start_date, start_date + _ONE_DAY, all_day=True)
    if not start_text:
        return all_day  # R6
    parsed = parse_time(start_text)
    if parsed is None:
        reasons.append(f"could not read the time {start_text!r}")
        return all_day
    start = dt.datetime.combine(start_date, parsed.value, tzinfo=config.tz)
    end = start + config.default_duration  # R5
    if end_text:
        resolved = _end_after(start, end_text)
        if resolved is None:
            reasons.append(f"could not read the end time {end_text!r}")
        else:
            end = resolved
    return EventFields("", start, end, all_day=False)


def _describe(
    item: BoardEvent, tag: Tag, reasons: list[str], notes: list[str], context: ReadContext
) -> str:
    read_as = tag.value
    if reasons:
        read_as += f" ({'; '.join(reasons)})"
    lines = [
        f"Board text: {item.raw_text or '(none)'}",
        f"Medium: {item.medium}",
        f"Location: {item.location_on_board}",
        *notes,
        f"Read as: {read_as}, confidence {item.confidence:.2f}",
        f"Model: {context.model}, run {context.run_id}",
        "",
        "Created from the whiteboard by wbcal. Edits you make here are kept until this item "
        "changes on the board.",
    ]
    return "\n".join(lines)


def render_event(
    item: BoardEvent,
    index: int,
    config: RuleConfig,
    context: ReadContext,
    *,
    misaligned: bool = False,
) -> DesiredEvent:
    """Turn one board item into the event it should become (no skip rules applied)."""
    reasons: list[str] = []
    notes: list[str] = []
    if misaligned:
        reasons.append("its date failed the alignment check")
    timing = _timing(item, config, reasons, notes)
    title = clean_title(item.title)
    if _is_unreadable(item):
        tag = Tag.UNREADABLE
    elif (
        item.legibility is Legibility.UNCERTAIN
        or item.confidence < config.uncertain_below
        or reasons
    ):
        tag = Tag.UNCERTAIN
    else:
        tag = Tag.CLEAR
    fields = EventFields(
        title=render_title(title, tag),
        start=timing.start,
        end=timing.end,
        all_day=timing.all_day,
        description=_describe(item, tag, reasons, notes, context),
    )
    return DesiredEvent(
        key=event_key(item),
        item_hash=item_hash(title, tag, fields),
        fields=fields,
        tag=tag,
        source_index=index,
        reasons=tuple(reasons),
    )


def render_reading(
    reading: WhiteboardReading,
    config: RuleConfig,
    context: ReadContext,
    alignment: AlignmentReport | None = None,
) -> RenderedReading:
    """Apply every item rule to a reading. ``alignment`` defaults to a fresh check."""
    report = alignment if alignment is not None else check_alignment(reading)
    window = frozenset(a.date for a in reading.anchors)
    events: list[DesiredEvent] = []
    skipped: list[SkippedItem] = []
    for index, item in enumerate(reading.events):
        reason: SkipReason | None = None
        if item.crossed_out:
            reason = SkipReason.CROSSED_OUT
        elif item.is_holiday_label and not config.include_holiday_labels:
            reason = SkipReason.HOLIDAY_LABEL
        elif item.start_date not in window:
            reason = SkipReason.OUTSIDE_WINDOW
        if reason is not None:
            skipped.append(SkippedItem(index, item.title, reason))
            continue
        events.append(
            render_event(item, index, config, context, misaligned=index in report.bad_events)
        )
    return RenderedReading(
        window=window,
        events=tuple(_dedupe_keys(events)),
        skipped=tuple(skipped),
        alignment=report,
    )


def _dedupe_keys(events: list[DesiredEvent]) -> list[DesiredEvent]:
    """Give items that share a key (same title and date, different colours, R3) distinct keys.

    The first keeps the plain key; later ones get ``#2``, ``#3``, ... in board order.
    """
    seen: Counter[str] = Counter()
    result: list[DesiredEvent] = []
    for event in events:
        seen[event.key] += 1
        if seen[event.key] == 1:
            result.append(event)
        else:
            result.append(replace(event, key=f"{event.key}#{seen[event.key]}"))
    return result
