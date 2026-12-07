"""The sample board end to end through rules, diff, guard and the in-memory calendar."""

from __future__ import annotations

import pytest

from tests.factories import render, sample_board_reading
from wbcal.calendar import InMemoryCalendarBackend
from wbcal.diff import apply_plan, plan_changes
from wbcal.guard import GuardAction, evaluate_guard

pytestmark = pytest.mark.integration


def test_sample_board_syncs_and_survives_a_blank_photo() -> None:
    calendar = InMemoryCalendarBackend()
    rendered = render(sample_board_reading())
    start, end = rendered.list_range()  # type: ignore[misc]

    plan = plan_changes(rendered, calendar.list_events(start, end))
    decision = evaluate_guard(plan, None, confirm_deletes_above=5)
    assert decision.action is GuardAction.APPLY
    state = apply_plan(plan, calendar).state
    assert len(calendar.events) == 25
    titles = {e.fields.title for e in calendar.events}
    assert {"[?] Backpacking", "[?] Josh Wedding & Rehearsal", "[!] Unreadable Event"} <= titles

    # Someone stands in front of the board: the reading has the dates but no events.
    blank = render(sample_board_reading().model_copy(update={"events": []}))
    blank_plan = plan_changes(blank, calendar.list_events(start, end), state)
    assert len(blank_plan.deletes) == 25
    held = evaluate_guard(blank_plan, None, confirm_deletes_above=5)
    assert held.action is GuardAction.HOLD

    # They step away and the next reading is the full board again: nothing is lost.
    again = plan_changes(rendered, calendar.list_events(start, end), state)
    assert again.is_noop
    assert evaluate_guard(again, held.pending, confirm_deletes_above=5).pending is None
    assert len(calendar.events) == 25
