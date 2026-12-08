"""The pipeline's checkpointed state, and conversions to and from it.

Everything in :class:`PipelineState` is plain JSON-like data (strings, numbers, lists, dicts),
so the SQLite checkpointer stores it without pickling and a checkpoint stays readable across
versions of this app. Rich objects (the reading, the plan) are rebuilt from it by the nodes.

Two keys outlive a single reading and carry over from one run to the next on the same thread:
``pending`` (a plan held by the mass-delete guard, spec S5) and ``last_written`` (what the app
last wrote for each board item, spec S3 and ADR 0004).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, TypedDict

from wbcal.diff import ChangePlan, WrittenRecord
from wbcal.extract.image import BoardImage
from wbcal.guard import PendingConfirmation


class Outcome(StrEnum):
    """How one reading ended."""

    APPLIED = "applied"
    """Changes were written to the calendar."""
    NO_CHANGE = "no_change"
    """The calendar already matched the board."""
    HELD = "held"
    """The mass-delete guard is waiting for a second agreeing reading (S5)."""
    FAILED = "failed"
    """No usable reading (Claude error, budget, call limits). The calendar was not touched."""


class ImageRef(TypedDict):
    """Where the board photo for a run is stored (kept out of the checkpoint itself)."""

    path: str
    sha256: str
    width: int
    height: int
    cropped: bool


class PlanSummary(TypedDict):
    creates: int
    updates: int
    deletes: int
    unchanged: int
    skips: int
    empty_reading: bool
    suspicious: bool
    """True if the plan needs a second agreeing reading before it is applied (S5)."""


class PipelineState(TypedDict, total=False):
    # ---- one reading ----
    run_id: str
    today: str
    image: ImageRef
    reading: str | None
    """The ``WhiteboardReading`` in use, as JSON."""
    model: str | None
    tier: str | None
    escalation_reasons: list[str]
    guard_escalated: bool
    """True once the strong tier was asked because the plan tripped the guard (M2)."""
    calls: int
    cost_usd: float
    plan: PlanSummary | None
    applied: dict[str, int] | None
    outcome: str | None
    reason: str | None
    error: str | None
    # ---- carried over between readings ----
    pending: dict[str, Any] | None
    last_written: dict[str, dict[str, str]]


def run_input(run_id: str, today: dt.date, image: ImageRef) -> PipelineState:
    """The input for one reading: sets every per-reading key, leaves the carried-over ones."""
    return PipelineState(
        run_id=run_id,
        today=today.isoformat(),
        image=image,
        reading=None,
        model=None,
        tier=None,
        escalation_reasons=[],
        guard_escalated=False,
        calls=0,
        cost_usd=0.0,
        plan=None,
        applied=None,
        outcome=None,
        reason=None,
        error=None,
    )


def image_ref(image: BoardImage, path: str) -> ImageRef:
    return ImageRef(
        path=path,
        sha256=image.sha256,
        width=image.width,
        height=image.height,
        cropped=image.cropped,
    )


def summarize(plan: ChangePlan, suspicious: bool) -> PlanSummary:
    return PlanSummary(
        creates=len(plan.creates),
        updates=len(plan.updates),
        deletes=len(plan.deletes),
        unchanged=len(plan.unchanged),
        skips=len(plan.skips),
        empty_reading=plan.empty_reading,
        suspicious=suspicious,
    )


def dump_written(state: Mapping[str, WrittenRecord]) -> dict[str, dict[str, str]]:
    return {
        key: {
            "event_id": r.event_id,
            "item_hash": r.item_hash,
            "start_date": r.start_date.isoformat(),
        }
        for key, r in state.items()
    }


def load_written(data: Mapping[str, Mapping[str, str]] | None) -> dict[str, WrittenRecord]:
    return {
        key: WrittenRecord(
            key=key,
            event_id=r["event_id"],
            item_hash=r["item_hash"],
            start_date=dt.date.fromisoformat(r["start_date"]),
        )
        for key, r in (data or {}).items()
    }


def dump_pending(pending: PendingConfirmation | None) -> dict[str, Any] | None:
    if pending is None:
        return None
    return {"fingerprint": pending.fingerprint, "deletes": pending.deletes}


def load_pending(data: Mapping[str, Any] | None) -> PendingConfirmation | None:
    if not data:
        return None
    return PendingConfirmation(fingerprint=str(data["fingerprint"]), deletes=int(data["deletes"]))


@dataclass(frozen=True)
class RunResult:
    """What happened to one reading."""

    run_id: str
    outcome: Outcome
    reason: str | None
    error: str | None
    plan: PlanSummary | None
    applied: Mapping[str, int] | None
    model: str | None
    tier: str | None
    escalation_reasons: tuple[str, ...]
    calls: int
    cost_usd: float
    resumed: bool = False
    """True if this run was an interrupted one, finished on start-up."""

    @property
    def escalated(self) -> bool:
        return bool(self.escalation_reasons)

    @classmethod
    def of(cls, state: Mapping[str, Any], *, resumed: bool = False) -> RunResult:
        return cls(
            run_id=str(state.get("run_id", "")),
            outcome=Outcome(state.get("outcome") or Outcome.FAILED),
            reason=state.get("reason"),
            error=state.get("error"),
            plan=state.get("plan"),
            applied=state.get("applied"),
            model=state.get("model"),
            tier=state.get("tier"),
            escalation_reasons=tuple(state.get("escalation_reasons") or ()),
            calls=int(state.get("calls") or 0),
            cost_usd=float(state.get("cost_usd") or 0.0),
            resumed=resumed,
        )

    def summary(self, *, dry_run: bool = False) -> str:
        """One line for the console. In a dry run nothing was written, so a plan that would have
        been applied reads ``dry run (not applied)`` instead of ``applied``."""
        outcome = self.outcome.value
        if dry_run and self.outcome is Outcome.APPLIED:
            outcome = "dry run (not applied)"
        parts = [outcome]
        if self.plan is not None:
            p = self.plan
            parts.append(
                f"{p['creates']} create, {p['updates']} update, {p['deletes']} delete, "
                f"{p['unchanged']} unchanged"
            )
        if self.escalated:
            parts.append(f"escalated ({'; '.join(self.escalation_reasons)})")
        if self.reason:
            parts.append(self.reason)
        if self.error:
            parts.append(f"error: {self.error}")
        return " | ".join(parts)
