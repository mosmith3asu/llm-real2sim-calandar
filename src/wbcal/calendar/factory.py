"""Open the configured calendar backend (``WBCAL_CALENDAR_BACKEND``)."""

from __future__ import annotations

from wbcal.calendar.base import CalendarBackend
from wbcal.calendar.memory import InMemoryCalendarBackend
from wbcal.config import CalendarBackendKind, Settings


class BackendUnavailableError(RuntimeError):
    """The configured backend cannot be used (yet)."""


def open_backend(settings: Settings) -> CalendarBackend:
    if settings.calendar_backend is CalendarBackendKind.MEMORY:
        return InMemoryCalendarBackend()
    msg = (
        "the Google Calendar backend arrives in Phase 5 of the plan; "
        "set WBCAL_CALENDAR_BACKEND=memory to try the in-memory calendar"
    )
    raise BackendUnavailableError(msg)
