"""Calendar backends: the ``CalendarBackend`` protocol and its implementations."""

from wbcal.calendar.base import (
    HASH_PROP,
    KEY_PROP,
    OWNER_PROP,
    OWNER_VALUE,
    STATUS_VALUE,
    CalendarBackend,
    CalendarError,
    CalendarEvent,
    EventFields,
    EventNotFoundError,
)
from wbcal.calendar.memory import InMemoryCalendarBackend

__all__ = [
    "HASH_PROP",
    "KEY_PROP",
    "OWNER_PROP",
    "OWNER_VALUE",
    "STATUS_VALUE",
    "CalendarBackend",
    "CalendarError",
    "CalendarEvent",
    "EventFields",
    "EventNotFoundError",
    "InMemoryCalendarBackend",
]
