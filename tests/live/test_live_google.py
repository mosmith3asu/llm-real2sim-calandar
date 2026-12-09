"""The calendar backend contract against the real Google Calendar API (``pytest --run-live``).

Free, but it touches your Google account: it creates one throwaway calendar named
``wbcal-test-<random>``, runs the same contract the in-memory and fake-Google backends pass,
and deletes the calendar at the end. Your other calendars are never opened.

Needs ``wbcal auth google`` done with the default scope mode (``app_created``), which is the one
that lets the app create calendars. Run it from the repo root::

    uv run pytest tests/live/test_live_google.py --run-live -v
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.factories import all_day, timed
from tests.unit import test_calendar_backend as contract
from wbcal.calendar import OWNER_PROP, CalendarBackend, EventNotFoundError
from wbcal.calendar.google import (
    GoogleCalendarBackend,
    GoogleCalendars,
    build_service,
    close_service,
)
from wbcal.calendar.google_auth import GoogleAuthError, load_credentials
from wbcal.config import GoogleScopeMode, Settings

REPO = Path(__file__).resolve().parents[2]
NOV6 = dt.date(2026, 11, 6)
WIDE = (dt.date(2026, 10, 1), dt.date(2027, 1, 1))

pytestmark = pytest.mark.live_google


def _settings() -> Settings:
    s = Settings(_env_file=REPO / ".env")  # type: ignore[call-arg]
    paths = {
        "google_client_secrets": s.google_client_secrets,
        "google_token_file": s.google_token_file,
    }
    return s.model_copy(update={k: (v if v.is_absolute() else REPO / v) for k, v in paths.items()})


@pytest.fixture(scope="module")
def live() -> Iterator[tuple[Any, str, str]]:
    settings = _settings()
    if settings.google_scope_mode is not GoogleScopeMode.APP_CREATED:
        pytest.skip(
            "the live test creates a calendar, which needs WBCAL_GOOGLE_SCOPE_MODE=app_created"
        )
    try:
        service = build_service(load_credentials(settings))
    except GoogleAuthError as exc:
        pytest.skip(f"not signed in to Google: {exc}")
    # Closing the client at the end matters: httplib2 leaves its HTTPS connection open, and
    # pytest reports the unclosed ssl.SSLSocket as an error at teardown.
    try:
        calendars = GoogleCalendars(service)
        created = calendars.create(f"wbcal-test-{uuid.uuid4().hex[:8]}", settings.timezone)
        try:
            yield service, created.id, settings.timezone
        finally:
            calendars.delete(created.id)
    finally:
        close_service(service)


@pytest.fixture
def backend(live: tuple[Any, str, str]) -> CalendarBackend:
    service, calendar_id, tz = live
    google = GoogleCalendarBackend(service, calendar_id, tz)
    for event in google.list_events(*WIDE):
        google.delete_event(event.id)
    return google


@pytest.mark.parametrize(
    "check",
    [
        contract.test_implements_the_protocol,
        contract.test_create_list_update_delete,
        contract.test_missing_events_raise,
        contract.test_list_returns_overlapping_events_only,
        contract.test_private_properties_round_trip,
        contract.test_unowned_events_are_listed_but_not_owned,
    ],
    ids=lambda f: f.__name__.removeprefix("test_"),
)
def test_contract(backend: CalendarBackend, check: Any) -> None:
    check(backend)


def test_all_day_timed_switch_and_deleted_events(backend: CalendarBackend) -> None:
    owned = {OWNER_PROP: "1", "wbcal_key": "k", "wbcal_hash": "h"}
    event = backend.create_event(all_day("Trip", NOV6), owned)
    assert not backend.update_event(event.id, timed("Trip", NOV6, 9), owned).fields.all_day
    assert backend.update_event(event.id, all_day("Trip", NOV6), owned).fields.all_day
    backend.delete_event(event.id)
    with pytest.raises(EventNotFoundError):
        backend.update_event(event.id, all_day("Back?", NOV6), owned)
    with pytest.raises(EventNotFoundError):
        backend.delete_event(event.id)
    assert backend.list_events(*WIDE) == []
