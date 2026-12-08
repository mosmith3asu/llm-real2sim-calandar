"""The Google Calendar backend against the fake Calendar API (``tests/google_fake.py``).

The generic backend contract runs in ``test_calendar_backend.py``; these tests cover what is
specific to Google: request shapes, patch semantics, deleted events, paging and retries.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.factories import TZ, all_day, timed
from tests.google_fake import FakeGoogleCalendarHttp, fake_google_backend
from wbcal.calendar import OWNER_PROP, CalendarBackend, CalendarError, EventNotFoundError
from wbcal.calendar.factory import close_backend
from wbcal.calendar.google import (
    CalendarInfo,
    GoogleCalendarBackend,
    GoogleCalendars,
    RetryPolicy,
    build_service,
    close_service,
    from_item,
)
from wbcal.calendar.memory import InMemoryCalendarBackend

NOV6 = dt.date(2026, 11, 6)
OWNED = {OWNER_PROP: "1", "wbcal_key": "k1", "wbcal_hash": "h1"}


def test_is_a_calendar_backend() -> None:
    backend, _, _ = fake_google_backend()
    assert isinstance(backend, CalendarBackend)


def test_timed_events_carry_the_configured_timezone() -> None:
    backend, _, calendar = fake_google_backend()
    created = backend.create_event(timed("Dentist", NOV6, 15), OWNED)
    stored = calendar.events[created.id]
    assert stored["start"] == {
        "dateTime": "2026-11-06T15:00:00-07:00",
        "timeZone": "America/Phoenix",
    }
    assert stored["extendedProperties"]["private"] == OWNED
    assert created.fields.start == dt.datetime(2026, 11, 6, 15, tzinfo=TZ)


def test_all_day_and_timed_switch_both_ways() -> None:
    backend, _, calendar = fake_google_backend()
    event = backend.create_event(all_day("Trip", NOV6), OWNED)
    as_timed = backend.update_event(event.id, timed("Trip", NOV6, 9), OWNED)
    assert not as_timed.fields.all_day
    assert "date" not in calendar.events[event.id]["start"]
    back = backend.update_event(event.id, all_day("Trip", NOV6, days=2), OWNED)
    assert back.fields.all_day and back.fields.last_date == NOV6 + dt.timedelta(days=1)
    assert "dateTime" not in calendar.events[event.id]["start"]


def test_update_keeps_what_the_user_set_in_google() -> None:
    backend, _, calendar = fake_google_backend()
    event = backend.create_event(all_day("Soccer", NOV6), OWNED)
    calendar.events[event.id].update(colorId="5", location="Field 3")
    backend.update_event(event.id, all_day("Soccer game", NOV6), {**OWNED, "wbcal_hash": "h2"})
    stored = calendar.events[event.id]
    assert (stored["summary"], stored["colorId"], stored["location"]) == (
        "Soccer game",
        "5",
        "Field 3",
    )
    assert stored["extendedProperties"]["private"]["wbcal_hash"] == "h2"


def test_update_clears_wbcal_properties_it_does_not_set() -> None:
    backend, _, _ = fake_google_backend()
    event = backend.create_event(all_day("x", NOV6), OWNED)
    updated = backend.update_event(event.id, all_day("x", NOV6), {OWNER_PROP: "1"})
    assert dict(updated.private) == {OWNER_PROP: "1"}


def test_a_deleted_event_is_not_brought_back_by_an_update() -> None:
    backend, fake, calendar = fake_google_backend()
    event = backend.create_event(all_day("x", NOV6), OWNED)
    backend.delete_event(event.id)
    assert calendar.events[event.id]["status"] == "cancelled"  # Google keeps a tombstone
    with pytest.raises(EventNotFoundError):
        backend.get_event(event.id)
    with pytest.raises(EventNotFoundError):
        backend.update_event(event.id, all_day("y", NOV6), OWNED)
    with pytest.raises(EventNotFoundError):
        backend.delete_event(event.id)  # 410 Gone
    assert calendar.events[event.id]["status"] == "cancelled"
    assert backend.list_events(NOV6, NOV6 + dt.timedelta(days=1)) == []
    assert not any(r.startswith("PATCH") for r in fake.requests)


def test_list_follows_every_page() -> None:
    backend, fake, _ = fake_google_backend(page_size=2)
    for i in range(5):
        backend.create_event(all_day(f"e{i}", NOV6), {})
    titles = sorted(e.fields.title for e in backend.list_events(NOV6, NOV6 + dt.timedelta(1)))
    assert titles == [f"e{i}" for i in range(5)]
    assert sum(r.endswith("/events") and r.startswith("GET") for r in fake.requests) == 3


def test_only_the_configured_calendar_is_used() -> None:
    backend, fake, calendar = fake_google_backend()
    other = fake.add_calendar("Family")
    event = backend.create_event(all_day("x", NOV6), OWNED)
    backend.update_event(event.id, all_day("y", NOV6), OWNED)
    backend.list_events(NOV6, NOV6 + dt.timedelta(1))
    backend.delete_event(event.id)
    assert all(f"/calendars/{calendar.id}/" in r for r in fake.requests)
    assert other.events == {}


def test_zero_length_events_made_by_hand_are_listed() -> None:
    backend, _, calendar = fake_google_backend()
    calendar.events["z"] = {
        "id": "z",
        "status": "confirmed",
        "summary": "Reminder",
        "start": {"dateTime": "2026-11-06T09:00:00-07:00"},
        "end": {"dateTime": "2026-11-06T09:00:00-07:00"},
    }
    (event,) = backend.list_events(NOV6, NOV6 + dt.timedelta(1))
    assert event.fields.end - event.fields.start == dt.timedelta(minutes=1)
    assert not event.owned


def test_cancelled_items_map_to_nothing() -> None:
    assert from_item({"id": "x", "status": "cancelled"}, TZ) is None


# ----------------------------------------------------------------------------- errors, retries


@pytest.mark.parametrize(("status", "reason"), [(429, "rateLimitExceeded"), (503, "backendError"),
                                                (403, "userRateLimitExceeded")])  # fmt: skip
def test_transient_errors_are_retried(status: int, reason: str) -> None:
    backend, fake, _ = fake_google_backend()
    fake.fail_next(status, reason)
    fake.fail_next(status, reason)
    created = backend.create_event(all_day("x", NOV6), OWNED)
    assert backend.get_event(created.id) == created
    assert sum(r.startswith("POST") for r in fake.requests) == 3


def test_persistent_server_errors_become_a_calendar_error() -> None:
    backend, fake, _ = fake_google_backend()
    for _ in range(5):
        fake.fail_next(503)
    with pytest.raises(CalendarError, match="503"):
        backend.list_events(NOV6, NOV6 + dt.timedelta(1))
    assert len(fake.requests) == 5


def test_permission_errors_are_not_retried_and_say_what_to_do() -> None:
    fake = FakeGoogleCalendarHttp()
    shared = fake.add_calendar("Shared with me", access_role="reader")
    backend = GoogleCalendarBackend(
        build_service(http=fake), shared.id, "America/Phoenix", retry=RetryPolicy(max_wait=0)
    )
    with pytest.raises(CalendarError, match="calendars create"):
        backend.create_event(all_day("x", NOV6), OWNED)
    assert len(fake.requests) == 1


def test_an_unknown_calendar_says_how_to_pick_one() -> None:
    fake = FakeGoogleCalendarHttp()
    backend = GoogleCalendarBackend(
        build_service(http=fake), "nope@group.calendar.google.com", "America/Phoenix"
    )
    with pytest.raises(CalendarError, match="WBCAL_CALENDAR_ID"):
        backend.list_events(NOV6, NOV6 + dt.timedelta(1))


def test_a_calendar_id_is_required() -> None:
    with pytest.raises(CalendarError, match="WBCAL_CALENDAR_ID"):
        GoogleCalendarBackend(build_service(http=FakeGoogleCalendarHttp()), "", "UTC")


# ----------------------------------------------------------------------------- closing

# Regression: the API client's HTTPS connections were never closed, so Python warned about an
# unclosed ssl.SSLSocket at exit (seen at the end of the live Google tests on Windows).


def test_closing_the_backend_closes_its_connections() -> None:
    backend, fake, _ = fake_google_backend()
    backend.list_events(NOV6, NOV6 + dt.timedelta(1))
    assert fake.closes == 0
    backend.close()
    assert fake.closes == 1
    close_backend(backend)  # closing twice is harmless
    assert fake.closes == 2


def test_the_backend_and_calendars_close_at_the_end_of_a_with_block() -> None:
    fake = FakeGoogleCalendarHttp()
    made = fake.add_calendar("Whiteboard")
    with GoogleCalendarBackend(build_service(http=fake), made.id, "UTC") as backend:
        backend.list_events(NOV6, NOV6 + dt.timedelta(1))
    with calendars(fake) as cals:
        cals.get(made.id)
    assert fake.closes == 2


def test_close_backend_ignores_backends_without_connections() -> None:
    close_backend(InMemoryCalendarBackend())
    close_service(object())


# ----------------------------------------------------------------------------- calendars


def calendars(fake: FakeGoogleCalendarHttp) -> GoogleCalendars:
    return GoogleCalendars(build_service(http=fake), retry=RetryPolicy(max_wait=0))


def test_create_and_get_a_calendar() -> None:
    fake = FakeGoogleCalendarHttp()
    created = calendars(fake).create("Whiteboard", "America/Phoenix", "from the board")
    assert created == CalendarInfo(created.id, "Whiteboard", "America/Phoenix", "owner")
    assert calendars(fake).get(created.id).name == "Whiteboard"
    assert fake.calendars[created.id].time_zone == "America/Phoenix"


def test_default_scope_cannot_list_or_open_other_calendars() -> None:
    fake = FakeGoogleCalendarHttp(scope_mode="app_created")
    mine = fake.add_calendar("Family", app_created=False)
    with pytest.raises(CalendarError):
        calendars(fake).list_all()
    with pytest.raises(CalendarError, match="only open calendars it created"):
        calendars(fake).get(mine.id)


def test_owned_scope_lists_and_finds_by_name() -> None:
    fake = FakeGoogleCalendarHttp(scope_mode="owned", page_size=1)
    fake.add_calendar("me@example.com", app_created=False, primary=True)
    family = fake.add_calendar("Family", app_created=False)
    fake.add_calendar("Holidays", app_created=False, access_role="reader")
    listed = calendars(fake).list_all()
    assert [c.name for c in listed] == ["me@example.com", "Family", "Holidays"]
    assert [c.writable for c in listed] == [True, True, False]
    assert listed[0].primary
    assert calendars(fake).find(" family ") == [listed[1]]
    assert listed[1].id == family.id
