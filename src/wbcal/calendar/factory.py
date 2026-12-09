"""Open the configured calendar backend (``WBCAL_CALENDAR_BACKEND``)."""

from __future__ import annotations

from typing import Any

from wbcal.calendar.base import CalendarBackend, CalendarError
from wbcal.calendar.memory import InMemoryCalendarBackend
from wbcal.config import CalendarBackendKind, Settings


class BackendUnavailableError(CalendarError):
    """The configured backend cannot be used (yet); the message says why and what to do."""


def google_service(settings: Settings) -> Any:
    """A signed-in Calendar API client. Tests replace this function with a fake service."""
    from wbcal.calendar.google import build_service
    from wbcal.calendar.google_auth import GoogleAuthError, load_credentials

    try:
        credentials = load_credentials(settings)
    except GoogleAuthError as exc:
        raise BackendUnavailableError(str(exc)) from exc
    return build_service(credentials)


def close_backend(backend: object) -> None:
    """Release a backend's network connections, if it holds any. Safe to call twice.

    :class:`CalendarBackend` has no ``close`` (the in-memory backend and test fakes hold
    nothing), so this calls one only where a backend has it.
    """
    close = getattr(backend, "close", None)
    if callable(close):
        close()


def open_backend(settings: Settings) -> CalendarBackend:
    """The backend for the configured calendar. Makes no API call until it is used.

    Pass it to :func:`close_backend` when done, so the Google client's connections are closed.
    """
    if settings.calendar_backend is CalendarBackendKind.MEMORY:
        return InMemoryCalendarBackend()
    from wbcal.calendar.google import GoogleCalendarBackend

    if not settings.calendar_id:
        msg = (
            "WBCAL_CALENDAR_ID is not set. Create a calendar with `wbcal calendars create "
            '"Whiteboard"` or pick one with `wbcal calendars use "<name>"` '
            "(docs/setup/google-calendar.md, step 5)."
        )
        raise BackendUnavailableError(msg)
    return GoogleCalendarBackend(google_service(settings), settings.calendar_id, settings.timezone)
