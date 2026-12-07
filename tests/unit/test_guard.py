"""The mass-delete guard (spec S5)."""

from __future__ import annotations

import datetime as dt

from tests.factories import all_day
from wbcal.calendar import OWNER_PROP, CalendarEvent
from wbcal.diff import ChangePlan, Delete
from wbcal.guard import GuardAction, PendingConfirmation, evaluate_guard, is_suspicious

NOV7 = dt.date(2026, 11, 7)


def _plan(deletes: int, *, empty: bool = False, offset: int = 0) -> ChangePlan:
    events = [
        CalendarEvent(f"e{i + offset}", all_day(f"t{i}", NOV7), {OWNER_PROP: "1"})
        for i in range(deletes)
    ]
    return ChangePlan(
        window=frozenset({NOV7}),
        deletes=tuple(Delete(e) for e in events),
        empty_reading=empty,
    )


def test_normal_plans_apply() -> None:
    decision = evaluate_guard(_plan(5), None, confirm_deletes_above=5)
    assert decision.action is GuardAction.APPLY
    assert decision.pending is None


def test_normal_plan_clears_a_pending_hold() -> None:
    held = evaluate_guard(_plan(6), None, confirm_deletes_above=5)
    decision = evaluate_guard(_plan(1), held.pending, confirm_deletes_above=5)
    assert decision.action is GuardAction.APPLY
    assert decision.pending is None


def test_many_deletes_wait_for_a_second_agreeing_reading() -> None:
    first = evaluate_guard(_plan(6), None, confirm_deletes_above=5)
    assert first.action is GuardAction.HOLD
    assert first.pending == PendingConfirmation(fingerprint=first.pending.fingerprint, deletes=6)  # type: ignore[union-attr]
    assert "6 deletes" in first.reason

    second = evaluate_guard(_plan(6), first.pending, confirm_deletes_above=5)
    assert second.action is GuardAction.APPLY
    assert second.pending is None
    assert "confirmed" in second.reason


def test_a_different_second_reading_does_not_confirm() -> None:
    first = evaluate_guard(_plan(6), None, confirm_deletes_above=5)
    second = evaluate_guard(_plan(6, offset=1), first.pending, confirm_deletes_above=5)
    assert second.action is GuardAction.HOLD
    assert second.pending != first.pending
    third = evaluate_guard(_plan(6, offset=1), second.pending, confirm_deletes_above=5)
    assert third.action is GuardAction.APPLY


def test_empty_reading_over_owned_events_waits() -> None:
    plan = _plan(1, empty=True)
    assert is_suspicious(plan, 5)
    first = evaluate_guard(plan, None, confirm_deletes_above=5)
    assert first.action is GuardAction.HOLD
    assert "empty reading" in first.reason
    assert evaluate_guard(plan, first.pending, confirm_deletes_above=5).action is GuardAction.APPLY


def test_empty_reading_over_an_empty_window_is_fine() -> None:
    assert not is_suspicious(_plan(0, empty=True), 5)
