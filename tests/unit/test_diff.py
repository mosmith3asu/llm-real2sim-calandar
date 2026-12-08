"""The diff engine (spec S1-S4) on the in-memory calendar."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace

import pytest

from tests.factories import all_day, board_event, reading, render, timed
from wbcal.calendar import OWNER_PROP, CalendarEvent, EventFields, InMemoryCalendarBackend
from wbcal.contract import BoardEvent, Legibility
from wbcal.diff import (
    ApplyResult,
    ChangePlan,
    Delete,
    NotOwnedError,
    SkipKind,
    Update,
    UpdateReason,
    WrittenRecord,
    apply_plan,
    plan_changes,
)

NOV6 = dt.date(2026, 11, 6)
NOV7 = dt.date(2026, 11, 7)
NOV12 = dt.date(2026, 11, 12)


class Board:
    """A calendar plus the app's local state, synced one reading at a time."""

    def __init__(self) -> None:
        self.calendar = InMemoryCalendarBackend()
        self.state: dict[str, WrittenRecord] = {}

    def plan(self, events: list[BoardEvent], **kw: object) -> ChangePlan:
        rendered = render(reading(events, **kw))  # type: ignore[arg-type]
        start, end = rendered.list_range() or (NOV6, NOV6)
        return plan_changes(rendered, self.calendar.list_events(start, end), self.state)

    def sync(self, events: list[BoardEvent], **kw: object) -> tuple[ChangePlan, ApplyResult]:
        plan = self.plan(events, **kw)
        result = apply_plan(plan, self.calendar, self.state)
        self.state = result.state
        return plan, result

    def titles(self) -> list[str]:
        return sorted(e.fields.title for e in self.calendar.events)

    def owned(self, title: str) -> CalendarEvent:
        return next(e for e in self.calendar.events if e.fields.title == title and e.owned)

    def user_edits(self, name: str, **changes: object) -> None:
        event = self.owned(name)
        self.calendar.update_event(event.id, replace(event.fields, **changes), event.private)  # type: ignore[arg-type]


@pytest.fixture
def board() -> Board:
    return Board()


def test_first_sync_creates_everything_then_is_a_noop(board: Board) -> None:
    events = [board_event("Mud run", NOV7), board_event("Indy Vet", NOV12, time="1:30")]
    plan, result = board.sync(events)
    assert len(plan.creates) == 2
    assert len(result.created) == 2
    assert board.titles() == ["Indy Vet", "Mud run"]
    assert all(e.owned for e in board.calendar.events)
    assert set(result.state) == {c.desired.key for c in plan.creates}

    again = board.plan(events)
    assert again.is_noop
    assert len(again.unchanged) == 2
    assert again.summary() == "0 to create, 0 to update, 0 to delete, 2 unchanged, 0 skipped"


def test_unowned_events_are_never_touched(board: Board) -> None:  # S4
    dentist = board.calendar.add_unowned(all_day("Mud run", NOV7))
    plan, _ = board.sync([board_event("Mud run", NOV7)])
    assert len(plan.creates) == 1
    assert not plan.deletes
    board.sync([])
    assert board.calendar.get_event(dentist.id) == dentist


def test_erased_item_on_a_visible_date_is_deleted(board: Board) -> None:  # S2
    board.sync([board_event("Mud run", NOV7), board_event("Indy Vet", NOV12)])
    plan, result = board.sync([board_event("Indy Vet", NOV12)])
    assert [d.event.fields.title for d in plan.deletes] == ["Mud run"]
    assert len(result.deleted) == 1
    assert board.titles() == ["Indy Vet"]
    assert len(result.state) == 1


def test_dates_erased_from_the_board_are_frozen(board: Board) -> None:  # S1
    board.sync([board_event("Mud run", NOV7), board_event("Indy Vet", NOV12)])
    # The first week was erased to make room: the board now starts on 8 Nov.
    plan, _ = board.sync([board_event("Indy Vet", NOV12)], first_sunday=dt.date(2026, 11, 8))
    assert plan.is_noop
    assert board.titles() == ["Indy Vet", "Mud run"]


def test_user_edits_win_until_the_board_changes(board: Board) -> None:  # S3
    board.sync([board_event("Mud run", NOV7)])
    board.user_edits("Mud run", title="Mud run 5k", description="bring shoes")
    assert board.plan([board_event("Mud run", NOV7)]).is_noop

    # The item changes on the board: the board wins again.
    plan, _ = board.sync([board_event("Mud run", NOV7, time="8")])
    (update,) = plan.updates
    assert update.reason is UpdateReason.BOARD_CHANGED
    assert board.titles() == ["Mud run"]
    assert board.owned("Mud run").fields.start == timed("x", NOV7, 8).start


def test_user_moving_an_event_is_kept(board: Board) -> None:  # S3
    board.sync([board_event("Mud run", NOV7)])
    board.user_edits("Mud run", start=NOV6, end=NOV7)
    plan = board.plan([board_event("Mud run", NOV7)])
    assert plan.is_noop


def test_user_deleting_an_event_is_kept_until_the_board_changes(board: Board) -> None:  # S3
    board.sync([board_event("Mud run", NOV7)])
    board.calendar.delete_event(board.owned("Mud run").id)

    plan, _ = board.sync([board_event("Mud run", NOV7)])
    assert plan.is_noop
    assert [s.kind for s in plan.skips] == [SkipKind.USER_DELETED]
    assert board.titles() == []

    plan, _ = board.sync([board_event("Mud run", NOV7, time="9")])
    assert len(plan.creates) == 1
    assert board.titles() == ["Mud run"]


def test_redrawn_item_comes_back_after_being_erased(board: Board) -> None:
    board.sync([board_event("Mud run", NOV7)])
    board.calendar.delete_event(board.owned("Mud run").id)
    board.sync([])  # erased from the board: the state forgets it
    assert board.state == {}
    plan, _ = board.sync([board_event("Mud run", NOV7)])
    assert len(plan.creates) == 1


def test_uncertain_then_clear_is_an_update_not_a_duplicate(board: Board) -> None:
    board.sync([board_event("Bren's Party", NOV7, legibility=Legibility.UNCERTAIN)])
    assert board.titles() == ["[?] Bren's Party"]
    plan, _ = board.sync([board_event("Bren's Party", NOV7)])
    assert len(plan.updates) == 1
    assert not plan.creates and not plan.deletes
    assert board.titles() == ["Bren's Party"]


def test_fuzzy_title_match_on_the_same_date_is_an_update(board: Board) -> None:
    board.sync([board_event("Botanical garden Light", NOV7, legibility=Legibility.UNCERTAIN)])
    old_key = next(iter(board.state))
    plan, result = board.sync([board_event("Botanical garden Lights", NOV7)])
    assert len(plan.updates) == 1
    assert not plan.creates and not plan.deletes
    assert board.titles() == ["Botanical garden Lights"]
    assert old_key not in result.state
    assert board.plan([board_event("Botanical garden Lights", NOV7)]).is_noop


def test_different_title_is_delete_plus_create(board: Board) -> None:
    board.sync([board_event("Mud run", NOV7)])
    plan, _ = board.sync([board_event("Zoolights Preview", NOV7)])
    assert (len(plan.creates), len(plan.updates), len(plan.deletes)) == (1, 0, 1)


def test_fuzzy_match_needs_the_same_date(board: Board) -> None:
    board.sync([board_event("Botanical garden Light", NOV7)])
    plan = board.plan([board_event("Botanical garden Lights", NOV6)])
    assert (len(plan.creates), len(plan.deletes)) == (1, 1)


def test_unreadable_items_are_not_fuzzy_matched(board: Board) -> None:
    board.sync([board_event("Unreadable Event", NOV7)])
    plan = board.plan([board_event("", NOV7, legibility=Legibility.UNREADABLE)])
    assert (len(plan.creates), len(plan.deletes)) == (1, 1)


def test_same_item_with_a_new_key_is_rekeyed_without_overwriting(board: Board) -> None:
    board.sync([board_event("Mud run", NOV7)])
    event = board.owned("Mud run")
    board.calendar.update_event(event.id, event.fields, {**event.private, "wbcal_key": "legacy"})
    board.state = {}
    plan, result = board.sync([board_event("Mud run", NOV7)])
    (update,) = plan.updates
    assert update.reason is UpdateReason.REKEY
    assert update.fields == event.fields
    assert board.owned("Mud run").key == next(iter(result.state))
    assert "legacy" not in result.state


def test_two_colours_same_title_are_two_events(board: Board) -> None:  # R3
    board.sync([board_event("Dinner", NOV7, color="red"), board_event("Dinner", NOV7)])
    assert board.titles() == ["Dinner", "Dinner"]
    plan, _ = board.sync([board_event("Dinner", NOV7)])
    assert len(plan.deletes) == 1
    assert board.titles() == ["Dinner"]


def test_duplicate_and_keyless_owned_events_in_the_window_are_cleaned_up(board: Board) -> None:
    board.sync([board_event("Mud run", NOV7)])
    event = board.owned("Mud run")
    board.calendar.create_event(event.fields, event.private)  # duplicate from a crashed run
    board.calendar.create_event(all_day("odd", NOV7), {OWNER_PROP: "1"})  # owned, no key
    plan, _ = board.sync([board_event("Mud run", NOV7)])
    assert len(plan.deletes) == 2
    assert board.titles() == ["Mud run"]


def test_empty_reading_flag() -> None:
    plan = plan_changes(render(reading([])), [])
    assert plan.empty_reading
    assert plan.is_noop


# ----------------------------------------------------------------------------- apply_plan


def _owned_event(event_id: str = "x") -> CalendarEvent:
    return CalendarEvent(event_id, all_day("Mud run", NOV7), {OWNER_PROP: "1", "wbcal_key": "k"})


def test_apply_refuses_unowned_events() -> None:  # S4, second line of defence
    calendar = InMemoryCalendarBackend()
    victim = calendar.add_unowned(all_day("Dentist", NOV7))
    plan = ChangePlan(window=frozenset({NOV7}), deletes=(Delete(victim),))
    with pytest.raises(NotOwnedError):
        apply_plan(plan, calendar)
    assert calendar.events == [victim]


def test_events_that_vanish_before_writing_are_reported() -> None:
    desired = render(reading([board_event("Mud run", NOV7)])).events[0]
    gone = _owned_event()
    plan = ChangePlan(
        window=frozenset({NOV7}),
        updates=(Update(gone, desired, desired.fields, UpdateReason.BOARD_CHANGED),),
        deletes=(Delete(_owned_event("y")),),
        desired_keys=frozenset({desired.key}),
    )
    result = apply_plan(plan, InMemoryCalendarBackend())
    assert result.missing == ("x", "y")
    assert result.updated == () and result.deleted == ()
    assert result.state == {}


def test_state_outside_the_window_is_kept() -> None:
    record = WrittenRecord("k", "e1", "h", dt.date(2026, 1, 1))
    result = apply_plan(
        ChangePlan(window=frozenset({NOV7})), InMemoryCalendarBackend(), {"k": record}
    )
    assert result.state == {"k": record}


def test_event_fields_replace_helper_keeps_validation() -> None:
    fields = all_day("x", NOV7)
    with pytest.raises(ValueError, match="ends"):
        replace(fields, end=NOV6)
    assert isinstance(replace(fields, title="y"), EventFields)


def test_fuzzy_matching_is_one_to_one_best_first(board: Board) -> None:
    board.sync([board_event("Botanical garden Light", NOV7)])
    plan = board.plan(
        [board_event("Botanical gardn Lites", NOV7), board_event("Botanical garden Lights", NOV7)]
    )
    assert [u.desired.fields.title for u in plan.updates] == ["Botanical garden Lights"]
    assert [c.desired.fields.title for c in plan.creates] == ["Botanical gardn Lites"]
    assert not plan.deletes
