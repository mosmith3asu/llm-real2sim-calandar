"""``wbcal run --dry-run``: a calendar that reads the real one and only pretends to write.

Writes are recorded (and shown to the user) instead of being sent. Within one process the
pretend writes are visible to later reads, so a second reading plans against what the first one
would have written, like a real run.
"""

from __future__ import annotations

import datetime as dt
import itertools
from collections.abc import Mapping
from dataclasses import dataclass

from wbcal.calendar.base import CalendarBackend, CalendarEvent, EventFields, EventNotFoundError


@dataclass(frozen=True)
class PlannedWrite:
    action: str
    """``create``, ``update`` or ``delete``."""
    fields: EventFields

    def describe(self) -> str:
        f = self.fields
        when = f.start.strftime("%Y-%m-%d %H:%M") if not f.all_day else f"{f.start} (all day)"
        return f"{self.action:<6}  {when}  {f.title}"


class DryRunCalendar:
    """Wraps a backend: reads go through, writes are recorded in :attr:`writes`."""

    def __init__(self, backend: CalendarBackend) -> None:
        self.backend = backend
        self.writes: list[PlannedWrite] = []
        self._ids = itertools.count(1)
        self._created: dict[str, CalendarEvent] = {}
        self._changed: dict[str, CalendarEvent] = {}
        self._deleted: set[str] = set()

    def take_writes(self) -> list[PlannedWrite]:
        """The writes recorded since the last call."""
        writes, self.writes = self.writes, []
        return writes

    def list_events(self, start: dt.date, end: dt.date) -> list[CalendarEvent]:
        events = [
            self._changed.get(e.id, e)
            for e in self.backend.list_events(start, end)
            if e.id not in self._deleted
        ]
        events = [e for e in events if e.fields.overlaps(start, end)]
        return events + [e for e in self._created.values() if e.fields.overlaps(start, end)]

    def get_event(self, event_id: str) -> CalendarEvent:
        if event_id in self._deleted:
            raise EventNotFoundError(event_id)
        if event_id in self._created:
            return self._created[event_id]
        if event_id in self._changed:
            return self._changed[event_id]
        return self.backend.get_event(event_id)

    def create_event(self, fields: EventFields, private: Mapping[str, str]) -> CalendarEvent:
        event = CalendarEvent(id=f"dry-run-{next(self._ids)}", fields=fields, private=private)
        self._created[event.id] = event
        self.writes.append(PlannedWrite("create", fields))
        return event

    def update_event(
        self, event_id: str, fields: EventFields, private: Mapping[str, str]
    ) -> CalendarEvent:
        self.get_event(event_id)
        event = CalendarEvent(id=event_id, fields=fields, private=private)
        if event_id in self._created:
            self._created[event_id] = event
        else:
            self._changed[event_id] = event
        self.writes.append(PlannedWrite("update", fields))
        return event

    def delete_event(self, event_id: str) -> None:
        event = self.get_event(event_id)
        if self._created.pop(event_id, None) is None:
            self._deleted.add(event_id)
        self.writes.append(PlannedWrite("delete", event.fields))
