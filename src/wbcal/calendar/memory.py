"""An in-memory ``CalendarBackend`` for tests, simulations and ``WBCAL_CALENDAR_BACKEND=memory``."""

from __future__ import annotations

import datetime as dt
import itertools
from collections.abc import Iterable, Mapping

from wbcal.calendar.base import CalendarEvent, EventFields, EventNotFoundError


class InMemoryCalendarBackend:
    """Keeps events in a dict. Behaves like the Google backend for everything the app uses."""

    def __init__(self, events: Iterable[CalendarEvent] = ()) -> None:
        self._events: dict[str, CalendarEvent] = {}
        self._ids = itertools.count(1)
        for event in events:
            self._events[event.id] = event

    def _new_id(self) -> str:
        while True:
            candidate = f"mem-{next(self._ids)}"
            if candidate not in self._events:
                return candidate

    def add_unowned(self, fields: EventFields) -> CalendarEvent:
        """Add an event the app did not create, as a user would (test helper)."""
        return self.create_event(fields, {})

    @property
    def events(self) -> list[CalendarEvent]:
        """Every event on the calendar, in creation order."""
        return list(self._events.values())

    def get_event(self, event_id: str) -> CalendarEvent:
        try:
            return self._events[event_id]
        except KeyError:
            raise EventNotFoundError(event_id) from None

    def list_events(self, start: dt.date, end: dt.date) -> list[CalendarEvent]:
        return [e for e in self._events.values() if e.fields.overlaps(start, end)]

    def create_event(self, fields: EventFields, private: Mapping[str, str]) -> CalendarEvent:
        event = CalendarEvent(id=self._new_id(), fields=fields, private=private)
        self._events[event.id] = event
        return event

    def update_event(
        self, event_id: str, fields: EventFields, private: Mapping[str, str]
    ) -> CalendarEvent:
        self.get_event(event_id)
        event = CalendarEvent(id=event_id, fields=fields, private=private)
        self._events[event_id] = event
        return event

    def delete_event(self, event_id: str) -> None:
        self.get_event(event_id)
        del self._events[event_id]
