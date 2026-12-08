"""Contract tests every ``CalendarBackend`` must pass.

They run on the in-memory backend and on the Google backend talking to a fake Calendar API
(``tests/google_fake.py``). ``tests/live/test_live_google.py`` runs them against the real API
(opt-in, ``live_google``), so neither fake can drift from the real thing.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

import pytest

from tests.factories import TZ, all_day, timed
from tests.google_fake import fake_google_backend
from wbcal.calendar import (
    OWNER_PROP,
    CalendarBackend,
    CalendarEvent,
    EventFields,
    EventNotFoundError,
    InMemoryCalendarBackend,
)

BACKENDS: dict[str, Callable[[], CalendarBackend]] = {
    "memory": InMemoryCalendarBackend,
    "google-fake": lambda: fake_google_backend()[0],
}
NOV6 = dt.date(2026, 11, 6)


@pytest.fixture(params=sorted(BACKENDS))
def backend(request: pytest.FixtureRequest) -> CalendarBackend:
    return BACKENDS[request.param]()


def test_implements_the_protocol(backend: CalendarBackend) -> None:
    assert isinstance(backend, CalendarBackend)


def test_create_list_update_delete(backend: CalendarBackend) -> None:
    created = backend.create_event(all_day("Mud run", NOV6), {OWNER_PROP: "1"})
    assert created.owned
    assert backend.list_events(NOV6, NOV6 + dt.timedelta(days=1)) == [created]

    assert backend.get_event(created.id) == created
    updated = backend.update_event(created.id, timed("Mud run", NOV6, 9), {OWNER_PROP: "1"})
    assert updated.id == created.id
    assert backend.get_event(created.id) == updated
    assert backend.list_events(NOV6, NOV6 + dt.timedelta(days=1)) == [updated]

    backend.delete_event(created.id)
    assert backend.list_events(NOV6, NOV6 + dt.timedelta(days=1)) == []


def test_missing_events_raise(backend: CalendarBackend) -> None:
    with pytest.raises(EventNotFoundError):
        backend.get_event("nope")
    with pytest.raises(EventNotFoundError):
        backend.update_event("nope", all_day("x", NOV6), {})
    with pytest.raises(EventNotFoundError):
        backend.delete_event("nope")


def test_list_returns_overlapping_events_only(backend: CalendarBackend) -> None:
    span = backend.create_event(all_day("Trip", dt.date(2026, 11, 3), days=3), {})  # 3-5 Nov
    late = backend.create_event(timed("Late", dt.date(2026, 11, 7), 23, minutes=120), {})
    assert backend.list_events(dt.date(2026, 11, 5), dt.date(2026, 11, 6)) == [span]
    assert backend.list_events(dt.date(2026, 11, 6), dt.date(2026, 11, 7)) == []
    assert backend.list_events(dt.date(2026, 11, 8), dt.date(2026, 11, 9)) == [late]
    assert backend.list_events(dt.date(2026, 11, 1), dt.date(2026, 11, 3)) == []


def test_private_properties_round_trip(backend: CalendarBackend) -> None:
    props = {OWNER_PROP: "1", "wbcal_key": "abc", "wbcal_hash": "def"}
    created = backend.create_event(all_day("x", NOV6), props)
    (listed,) = backend.list_events(NOV6, NOV6 + dt.timedelta(days=1))
    assert dict(listed.private) == props
    assert (listed.key, listed.item_hash) == ("abc", "def")
    assert created.private == listed.private


def test_unowned_events_are_listed_but_not_owned(backend: CalendarBackend) -> None:
    backend.create_event(all_day("Dentist", NOV6), {})
    (listed,) = backend.list_events(NOV6, NOV6 + dt.timedelta(days=1))
    assert not listed.owned
    assert listed.key is None


# ----------------------------------------------------------------------------- value types


def test_event_fields_validation() -> None:
    start = dt.datetime(2026, 11, 6, 9, tzinfo=TZ)
    with pytest.raises(ValueError, match="all-day events take dates"):
        EventFields("x", start, start + dt.timedelta(hours=1), all_day=True)
    with pytest.raises(ValueError, match="timed events take datetimes"):
        EventFields("x", NOV6, NOV6 + dt.timedelta(days=1), all_day=False)
    with pytest.raises(ValueError, match="timezone-aware"):
        EventFields("x", start.replace(tzinfo=None), start + dt.timedelta(hours=1), all_day=False)
    with pytest.raises(ValueError, match="ends"):
        EventFields("x", NOV6, NOV6, all_day=True)


def test_event_dates() -> None:
    assert all_day("x", NOV6, days=3).last_date == dt.date(2026, 11, 8)
    midnight_end = timed("x", NOV6, 23, minutes=60)
    assert (midnight_end.start_date, midnight_end.last_date) == (NOV6, NOV6)


def test_calendar_event_private_is_read_only() -> None:
    props = {OWNER_PROP: "1"}
    event = CalendarEvent(id="1", fields=all_day("x", NOV6), private=props)
    props[OWNER_PROP] = "0"
    assert event.owned
    with pytest.raises(TypeError):
        event.private[OWNER_PROP] = "0"  # type: ignore[index]


def test_memory_backend_helpers() -> None:
    seeded = CalendarEvent(id="mem-1", fields=all_day("seed", NOV6))
    backend = InMemoryCalendarBackend([seeded])
    other = backend.add_unowned(all_day("Dentist", NOV6))
    assert other.id == "mem-2"  # skips the seeded ID
    assert backend.events == [seeded, other]
    assert backend.get_event("mem-2") == other
