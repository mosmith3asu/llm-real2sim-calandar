"""Property tests for the diff engine (docs/implementation-plan.md, Phase 1)."""

from __future__ import annotations

import datetime as dt

from hypothesis import given, settings
from hypothesis import strategies as st

from tests.factories import all_day, board_event, reading, render
from wbcal.calendar import InMemoryCalendarBackend
from wbcal.contract import BoardEvent, Legibility
from wbcal.diff import WrittenRecord, apply_plan, plan_changes
from wbcal.rules import RenderedReading

FIRST = dt.date(2026, 11, 1)
DAYS = 14  # reading() default: two Sunday-first rows

titles = st.sampled_from(["Mud run", "Indy Vet", "Dinner", "Baby Shower", "Zoolights", "Gym"])
items = st.builds(
    board_event,
    title=titles,
    start=st.integers(0, DAYS - 1).map(lambda d: FIRST + dt.timedelta(days=d)),
    time=st.sampled_from([None, "9", "1:30", "7:00PM"]),
    legibility=st.sampled_from([Legibility.CLEAR, Legibility.UNCERTAIN]),
    color=st.sampled_from(["blue", "red"]),
)
boards = st.lists(items, max_size=8)


def _snapshot(rendered: RenderedReading) -> list[tuple[str, str, str]]:
    return sorted(
        (e.fields.title, e.fields.start.isoformat(), e.fields.end.isoformat())
        for e in rendered.events
    )


def _owned(calendar: InMemoryCalendarBackend) -> list[tuple[str, str, str]]:
    return sorted(
        (e.fields.title, e.fields.start.isoformat(), e.fields.end.isoformat())
        for e in calendar.events
        if e.owned
    )


def _sync(
    events: list[BoardEvent],
    calendar: InMemoryCalendarBackend,
    state: dict[str, WrittenRecord],
) -> dict[str, WrittenRecord]:
    rendered = render(reading(events))
    start, end = rendered.list_range()  # type: ignore[misc]
    plan = plan_changes(rendered, calendar.list_events(start, end), state)
    return apply_plan(plan, calendar, state).state


@settings(max_examples=150, deadline=None)
@given(a=boards, b=boards)
def test_applying_the_diff_from_a_to_b_gives_b(a: list[BoardEvent], b: list[BoardEvent]) -> None:
    calendar = InMemoryCalendarBackend()
    dentist = calendar.add_unowned(all_day("Dentist", FIRST + dt.timedelta(days=3)))
    state = _sync(a, calendar, {})
    assert _owned(calendar) == _snapshot(render(reading(a)))

    state = _sync(b, calendar, state)
    assert _owned(calendar) == _snapshot(render(reading(b)))
    # untagged events are never touched
    assert calendar.get_event(dentist.id) == dentist

    # re-applying is a no-op
    rendered = render(reading(b))
    start, end = rendered.list_range()  # type: ignore[misc]
    assert plan_changes(rendered, calendar.list_events(start, end), state).is_noop


@settings(max_examples=100, deadline=None)
@given(board=boards.filter(bool))
def test_uncertain_reads_that_become_clear_are_updated_not_duplicated(
    board: list[BoardEvent],
) -> None:
    uncertain = [e.model_copy(update={"legibility": Legibility.UNCERTAIN}) for e in board]
    clear = [e.model_copy(update={"legibility": Legibility.CLEAR}) for e in board]
    calendar = InMemoryCalendarBackend()
    state = _sync(uncertain, calendar, {})
    count = len(calendar.events)
    rendered = render(reading(clear))
    start, end = rendered.list_range()  # type: ignore[misc]
    plan = plan_changes(rendered, calendar.list_events(start, end), state)
    assert not plan.creates and not plan.deletes
    apply_plan(plan, calendar, state)
    assert len(calendar.events) == count
    assert not any(e.fields.title.startswith("[?]") for e in calendar.events)
