"""The deterministic diff engine (ADR 0001): rendered reading + calendar -> ``ChangePlan``.

``plan_changes`` decides which events to create, update or delete. ``apply_plan`` carries a plan
out on a ``CalendarBackend``. Neither involves a model. The rules come from docs/spec.md:

- **S1 sync window.** Only owned events that start on a date anchored in the reading can be
  deleted. Events on dates no longer on the board are frozen.
- **S2 deletes.** An owned event in the window that no board item matches is deleted.
- **S3 your edits win until the board changes.** Each owned event carries the ``item_hash`` of
  the board item when it was last written. While the board item is unchanged the event is left
  alone, whatever the user did to it in Google, including deleting it (remembered through
  ``last_written``). Once the item changes on the board, the board wins again.
- **S4 owned events only.** Events without the ``wbcal`` tag are never matched, updated or
  deleted; ``apply_plan`` refuses them as a second line of defence.

Matching a board item to an event, in order: the same stable key; then, on the same start
date, the most similar title above ``fuzzy_threshold`` (so ``[?] Bren Party`` that later reads
as ``Bren's Party`` is updated, not duplicated). Anything else is a delete plus a create.

The mass-delete guard (S5) is in :mod:`wbcal.guard`; it decides whether a plan is applied.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from rapidfuzz import fuzz

from wbcal.calendar.base import CalendarBackend, CalendarEvent, EventFields, EventNotFoundError
from wbcal.log import get_logger
from wbcal.rules import DesiredEvent, RenderedReading, Tag, normalize_title

log = get_logger(__name__)

DEFAULT_FUZZY_THRESHOLD = 85.0
"""Minimum ``rapidfuzz`` ratio (0-100) for two titles on the same date to be the same item."""


@dataclass(frozen=True)
class WrittenRecord:
    """What the app last wrote for one board item (local state, spec S3)."""

    key: str
    event_id: str
    item_hash: str
    start_date: dt.date


class UpdateReason(StrEnum):
    BOARD_CHANGED = "the item changed on the board"
    REKEY = "same item, new identity key"


class SkipKind(StrEnum):
    USER_DELETED = "removed in the calendar by the user; the board item is unchanged (S3)"


@dataclass(frozen=True)
class Create:
    desired: DesiredEvent


@dataclass(frozen=True)
class Update:
    event: CalendarEvent
    """The event as it is now."""
    desired: DesiredEvent
    fields: EventFields
    """What to write. The board's fields, or the current ones for a key-only change."""
    reason: UpdateReason


@dataclass(frozen=True)
class Delete:
    event: CalendarEvent


@dataclass(frozen=True)
class Skip:
    desired: DesiredEvent
    kind: SkipKind


@dataclass(frozen=True)
class ChangePlan:
    """Everything one reading wants changed on the calendar."""

    window: frozenset[dt.date]
    creates: tuple[Create, ...] = ()
    updates: tuple[Update, ...] = ()
    deletes: tuple[Delete, ...] = ()
    skips: tuple[Skip, ...] = ()
    unchanged: tuple[str, ...] = ()
    """Keys of board items whose event is already up to date."""
    desired_keys: frozenset[str] = field(default_factory=frozenset)
    empty_reading: bool = False
    """True when the reading has no events at all inside its window."""

    @property
    def is_noop(self) -> bool:
        return not (self.creates or self.updates or self.deletes)

    def summary(self) -> str:
        return (
            f"{len(self.creates)} to create, {len(self.updates)} to update, "
            f"{len(self.deletes)} to delete, {len(self.unchanged)} unchanged, "
            f"{len(self.skips)} skipped"
        )


def plan_changes(
    rendered: RenderedReading,
    existing: Sequence[CalendarEvent],
    last_written: Mapping[str, WrittenRecord] | None = None,
    *,
    fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
) -> ChangePlan:
    """Compare what the board wants with the calendar and return the changes to make.

    ``existing`` should be every event listed for ``rendered.list_range()``; unowned events in
    it are ignored. ``last_written`` is the state returned by the previous ``apply_plan``.
    """
    state = last_written or {}
    owned = [e for e in existing if e.owned]
    by_key: dict[str, list[CalendarEvent]] = defaultdict(list)
    for event in owned:
        if event.key is not None:
            by_key[event.key].append(event)

    matched: dict[str, CalendarEvent] = {}  # desired key -> event
    used: set[str] = set()  # event IDs already matched
    for desired in rendered.events:
        candidates = by_key.get(desired.key, [])
        if candidates:
            event = candidates.pop(0)
            matched[desired.key] = event
            used.add(event.id)

    skips: list[Skip] = []
    unmatched: list[DesiredEvent] = []
    for desired in rendered.events:
        if desired.key in matched:
            continue
        record = state.get(desired.key)
        if record is not None and record.item_hash == desired.item_hash:
            skips.append(Skip(desired, SkipKind.USER_DELETED))
        else:
            unmatched.append(desired)

    skipped_keys = {s.desired.key for s in skips}
    for desired, fuzzy_event in _fuzzy_pairs(unmatched, owned, used, fuzzy_threshold):
        matched[desired.key] = fuzzy_event
        used.add(fuzzy_event.id)

    creates: list[Create] = []
    updates: list[Update] = []
    unchanged: list[str] = []
    for desired in rendered.events:
        current = matched.get(desired.key)
        if current is None:
            if desired.key not in skipped_keys:
                creates.append(Create(desired))
        elif current.item_hash != desired.item_hash:
            updates.append(Update(current, desired, desired.fields, UpdateReason.BOARD_CHANGED))
        elif current.key != desired.key:
            updates.append(Update(current, desired, current.fields, UpdateReason.REKEY))
        else:
            unchanged.append(desired.key)

    deletes = [
        Delete(e) for e in owned if e.id not in used and e.fields.start_date in rendered.window
    ]

    plan = ChangePlan(
        window=rendered.window,
        creates=tuple(creates),
        updates=tuple(updates),
        deletes=tuple(deletes),
        skips=tuple(skips),
        unchanged=tuple(unchanged),
        desired_keys=frozenset(d.key for d in rendered.events),
        empty_reading=not rendered.events,
    )
    log.info("planned changes", summary=plan.summary())
    return plan


def _fuzzy_pairs(
    unmatched: Sequence[DesiredEvent],
    owned: Sequence[CalendarEvent],
    used: set[str],
    threshold: float,
) -> list[tuple[DesiredEvent, CalendarEvent]]:
    """Best one-to-one title matches on the same start date, highest score first."""
    scored: list[tuple[float, int, int]] = []
    for d_index, desired in enumerate(unmatched):
        if desired.tag is Tag.UNREADABLE:
            continue
        wanted = normalize_title(desired.fields.title)
        for e_index, event in enumerate(owned):
            if event.id in used or event.fields.start_date != desired.start_date:
                continue
            score = fuzz.ratio(wanted, normalize_title(event.fields.title))
            if score >= threshold:
                scored.append((score, d_index, e_index))
    pairs: list[tuple[DesiredEvent, CalendarEvent]] = []
    taken_d: set[int] = set()
    taken_e: set[int] = set()
    for _, d_index, e_index in sorted(scored, key=lambda s: (-s[0], s[1], s[2])):
        if d_index in taken_d or e_index in taken_e:
            continue
        taken_d.add(d_index)
        taken_e.add(e_index)
        pairs.append((unmatched[d_index], owned[e_index]))
    return pairs


# ---------------------------------------------------------------------------- applying


class NotOwnedError(PermissionError):
    """A plan tried to change an event this app did not create (spec S4)."""


@dataclass(frozen=True)
class ApplyResult:
    created: tuple[CalendarEvent, ...]
    updated: tuple[CalendarEvent, ...]
    deleted: tuple[str, ...]
    """IDs of deleted events."""
    missing: tuple[str, ...]
    """IDs that vanished between listing and writing (deleted by the user meanwhile)."""
    state: dict[str, WrittenRecord]
    """The new ``last_written`` state to pass to the next ``plan_changes``."""


def apply_plan(
    plan: ChangePlan,
    backend: CalendarBackend,
    last_written: Mapping[str, WrittenRecord] | None = None,
) -> ApplyResult:
    """Carry out ``plan`` on ``backend`` and return the new ``last_written`` state.

    Order is update, create, then delete, so an interrupted run can leave a duplicate but never
    lose an event. Mass deletes must already have passed :func:`wbcal.guard.evaluate_guard`.
    """
    for event in [u.event for u in plan.updates] + [d.event for d in plan.deletes]:
        if not event.owned:
            msg = f"refusing to change event {event.id!r}: it is not owned by wbcal"
            raise NotOwnedError(msg)

    state = dict(last_written or {})
    created: list[CalendarEvent] = []
    updated: list[CalendarEvent] = []
    deleted: list[str] = []
    missing: list[str] = []

    def remember(desired: DesiredEvent, event: CalendarEvent) -> None:
        state[desired.key] = WrittenRecord(
            key=desired.key,
            event_id=event.id,
            item_hash=desired.item_hash,
            start_date=desired.start_date,
        )

    for update in plan.updates:
        try:
            event = backend.update_event(update.event.id, update.fields, update.desired.private)
        except EventNotFoundError:
            log.warning("event vanished before update", event_id=update.event.id)
            missing.append(update.event.id)
            continue
        updated.append(event)
        if update.event.key is not None and update.event.key != update.desired.key:
            state.pop(update.event.key, None)
        remember(update.desired, event)
        log.info(
            "updated event", event_id=event.id, title=event.fields.title, reason=update.reason.value
        )

    for create in plan.creates:
        event = backend.create_event(create.desired.fields, create.desired.private)
        created.append(event)
        remember(create.desired, event)
        log.info("created event", event_id=event.id, title=event.fields.title)

    for delete in plan.deletes:
        try:
            backend.delete_event(delete.event.id)
        except EventNotFoundError:
            missing.append(delete.event.id)
        else:
            deleted.append(delete.event.id)
            log.info("deleted event", event_id=delete.event.id, title=delete.event.fields.title)
        if delete.event.key is not None:
            state.pop(delete.event.key, None)

    # Forget items erased from dates still on the board, so they come back if redrawn.
    for key, record in list(state.items()):
        if record.start_date in plan.window and key not in plan.desired_keys:
            del state[key]

    return ApplyResult(
        created=tuple(created),
        updated=tuple(updated),
        deleted=tuple(deleted),
        missing=tuple(missing),
        state=state,
    )
