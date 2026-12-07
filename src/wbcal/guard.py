"""The mass-delete guard (spec S5).

A blurred photo, someone standing in front of the board or a bad read can make a reading look
empty. To stop that wiping the calendar, a plan that deletes more than
``WBCAL_CONFIRM_DELETES_ABOVE`` events, or an empty reading that would delete owned events, is
held. It is applied only when the next reading produces a plan that deletes exactly the same
events. Everything is automatic; nothing waits for a person.

The guard is a pure function over a small piece of state (``PendingConfirmation``) so the
orchestrator can checkpoint it.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum

from wbcal.diff import ChangePlan


class GuardAction(StrEnum):
    APPLY = "apply"
    HOLD = "hold"


@dataclass(frozen=True)
class PendingConfirmation:
    """A held plan waiting for a second agreeing reading."""

    fingerprint: str
    """Identifies the set of events the held plan would delete."""
    deletes: int


@dataclass(frozen=True)
class GuardDecision:
    action: GuardAction
    pending: PendingConfirmation | None
    """State to keep for the next reading (``None`` once nothing is waiting)."""
    reason: str


def is_suspicious(plan: ChangePlan, confirm_deletes_above: int) -> bool:
    """True if the plan needs a second agreeing reading before it is applied.

    Also used to decide escalation to the strong model (spec M2).
    """
    if len(plan.deletes) > confirm_deletes_above:
        return True
    return plan.empty_reading and bool(plan.deletes)


def _fingerprint(plan: ChangePlan) -> str:
    ids = sorted(d.event.id for d in plan.deletes)
    return hashlib.sha1("|".join(ids).encode(), usedforsecurity=False).hexdigest()


def evaluate_guard(
    plan: ChangePlan,
    pending: PendingConfirmation | None,
    *,
    confirm_deletes_above: int,
) -> GuardDecision:
    """Decide whether to apply ``plan`` now, given what is already waiting."""
    if not is_suspicious(plan, confirm_deletes_above):
        return GuardDecision(GuardAction.APPLY, None, "plan is within the normal limits")
    fingerprint = _fingerprint(plan)
    if pending is not None and pending.fingerprint == fingerprint:
        return GuardDecision(
            GuardAction.APPLY, None, "confirmed by a second reading with the same deletes"
        )
    what = "empty reading" if plan.empty_reading else f"{len(plan.deletes)} deletes"
    return GuardDecision(
        GuardAction.HOLD,
        PendingConfirmation(fingerprint=fingerprint, deletes=len(plan.deletes)),
        f"{what} held until the next reading agrees",
    )
