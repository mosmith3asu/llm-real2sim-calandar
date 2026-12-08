"""The calendar boundary: event values and the ``CalendarBackend`` protocol.

Every backend (Google, in-memory, later others) is bound to one calendar, the one the user
configured, and speaks in :class:`EventFields` plus a small map of private properties. The
private properties carry the ownership tag (spec S4): the app only ever updates or deletes
events whose ``wbcal`` property is ``"1"``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, runtime_checkable

OWNER_PROP = "wbcal"
"""Private extended property that marks an event as created by this app."""
OWNER_VALUE = "1"
KEY_PROP = "wbcal_key"
"""Stable identity of the board item the event came from (see ``wbcal.rules.event_key``)."""
HASH_PROP = "wbcal_hash"
"""Fingerprint of the board item when the app last wrote the event (spec S3)."""
STATUS_VALUE = "status"
"""``wbcal`` value of the app's own status event (``[!] Whiteboard sync is down``, spec O1).

It is not ``"1"``, so the diff engine and the MCP tools never see the warning as a board item:
only :mod:`wbcal.live.health` creates and deletes it."""

_ONE_DAY = dt.timedelta(days=1)


class EventNotFoundError(LookupError):
    """The event does not exist (any more) on the backend's calendar."""


class CalendarError(RuntimeError):
    """The calendar could not be reached or refused a request (after any retries).

    The message says what to do about it where that is known (sign in again, pick a calendar
    the app may write to). The live loop reports it through the failure warning (spec O1).
    """


@dataclass(frozen=True)
class EventFields:
    """The user-visible fields of a calendar event.

    All-day events use plain dates with an exclusive ``end`` (the Google convention: a one-day
    event on 6 Nov has ``start=6 Nov, end=7 Nov``). Timed events use timezone-aware datetimes.
    """

    title: str
    start: dt.date | dt.datetime
    end: dt.date | dt.datetime
    all_day: bool
    description: str = ""

    def __post_init__(self) -> None:
        if self.all_day:
            if isinstance(self.start, dt.datetime) or isinstance(self.end, dt.datetime):
                msg = "all-day events take dates, not datetimes"
                raise ValueError(msg)
        elif not (isinstance(self.start, dt.datetime) and isinstance(self.end, dt.datetime)):
            msg = "timed events take datetimes"
            raise ValueError(msg)
        elif self.start.tzinfo is None or self.end.tzinfo is None:
            msg = "timed events need timezone-aware datetimes"
            raise ValueError(msg)
        if self.end <= self.start:
            msg = f"event ends ({self.end}) before it starts ({self.start})"
            raise ValueError(msg)

    @property
    def start_date(self) -> dt.date:
        """The local date the event starts on."""
        if isinstance(self.start, dt.datetime):
            return self.start.date()
        return self.start

    @property
    def last_date(self) -> dt.date:
        """The last local date the event covers (inclusive)."""
        if isinstance(self.end, dt.datetime):
            return max(self.start_date, (self.end - dt.timedelta(microseconds=1)).date())
        return self.end - _ONE_DAY

    def overlaps(self, start: dt.date, end: dt.date) -> bool:
        """True if the event covers any date in ``[start, end)``."""
        return self.start_date < end and self.last_date >= start


@dataclass(frozen=True)
class CalendarEvent:
    """An event as stored on a calendar, with its backend ID and private properties."""

    id: str
    fields: EventFields
    private: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "private", MappingProxyType(dict(self.private)))

    @property
    def owned(self) -> bool:
        """True if this app created the event (spec S4)."""
        return self.private.get(OWNER_PROP) == OWNER_VALUE

    @property
    def is_status(self) -> bool:
        """True for the app's own status event (spec O1), which is never a board item."""
        return self.private.get(OWNER_PROP) == STATUS_VALUE

    @property
    def key(self) -> str | None:
        return self.private.get(KEY_PROP)

    @property
    def item_hash(self) -> str | None:
        return self.private.get(HASH_PROP)


@runtime_checkable
class CalendarBackend(Protocol):
    """One calendar the app reads and writes. Implementations must not filter by ownership:
    the diff engine does that, and the contract tests check it never writes unowned events."""

    def list_events(self, start: dt.date, end: dt.date) -> list[CalendarEvent]:
        """All events (owned or not) that cover any date in ``[start, end)``."""
        ...

    def get_event(self, event_id: str) -> CalendarEvent:
        """One event by ID. Raises :class:`EventNotFoundError` if it does not exist."""
        ...

    def create_event(self, fields: EventFields, private: Mapping[str, str]) -> CalendarEvent:
        """Create an event and return it with its new ID."""
        ...

    def update_event(
        self, event_id: str, fields: EventFields, private: Mapping[str, str]
    ) -> CalendarEvent:
        """Replace an event's fields and private properties.

        Raises :class:`EventNotFoundError` if it no longer exists.
        """
        ...

    def delete_event(self, event_id: str) -> None:
        """Delete an event. Raises :class:`EventNotFoundError` if it no longer exists."""
        ...
