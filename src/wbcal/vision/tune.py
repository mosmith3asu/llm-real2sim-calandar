"""Replay a recording at every sensitivity preset (``wbcal tune``).

Shows how many Claude calls each preset would have made and which edits it would have missed,
so the sensitivity can be picked from data before any money is spent. All presets run in one
pass over the frames.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

from wbcal.config import Sensitivity
from wbcal.vision.board import BoardRegion
from wbcal.vision.detector import PRESETS, ChangeDetector, DetectorParams, Reason
from wbcal.vision.frames import Frame, ImageArray


@dataclass(frozen=True, slots=True)
class Fire:
    timestamp: float
    reason: Reason
    changed_area: float


@dataclass
class PresetResult:
    """What one preset would have done over the whole recording."""

    name: str
    params: DetectorParams
    fires: list[Fire] = field(default_factory=list)
    caught: list[int] = field(default_factory=list)
    """Indices of the edits that were followed by exactly one read."""
    missed: list[int] = field(default_factory=list)
    extra: list[Fire] = field(default_factory=list)
    """Reads not explained by an edit (false alarms or a second read for one edit)."""

    @property
    def calls(self) -> int:
        return len(self.fires)

    @property
    def change_calls(self) -> int:
        return sum(1 for f in self.fires if f.reason is Reason.CHANGE)


def match_edits(
    fires: Sequence[Fire], edit_times: Sequence[float]
) -> tuple[list[int], list[int], list[Fire]]:
    """Match change reads to edits. Edit ``i`` owns the reads after it and before edit ``i+1``."""
    changes = [f for f in fires if f.reason is Reason.CHANGE]
    bounds = [*edit_times, float("inf")]
    caught: list[int] = []
    missed: list[int] = []
    extra: list[Fire] = [f for f in changes if not edit_times or f.timestamp <= edit_times[0]]
    for i, start in enumerate(edit_times):
        inside = [f for f in changes if start < f.timestamp <= bounds[i + 1]]
        if inside:
            caught.append(i)
            extra.extend(inside[1:])
        else:
            missed.append(i)
    return caught, missed, extra


def replay(
    frames: Iterable[Frame],
    presets: dict[str, DetectorParams],
    region_for: Callable[[ImageArray], BoardRegion],
    edit_times: Sequence[float] = (),
) -> list[PresetResult]:
    """Run every preset over ``frames``; the region is resolved from the first frame."""
    results = {name: PresetResult(name=name, params=params) for name, params in presets.items()}
    detectors: dict[str, ChangeDetector] = {}
    for frame in frames:
        if not detectors:
            region = region_for(frame.image)
            detectors = {name: ChangeDetector(params, region) for name, params in presets.items()}
        for name, detector in detectors.items():
            decision = detector.update(frame)
            if decision.fire:
                results[name].fires.append(
                    Fire(decision.timestamp, decision.reason, decision.changed_area)
                )
    for result in results.values():
        result.caught, result.missed, result.extra = match_edits(result.fires, edit_times)
    return list(results.values())


def preset_table(overrides: dict[str, DetectorParams] | None = None) -> dict[str, DetectorParams]:
    table = {s.value: PRESETS[s] for s in Sensitivity}
    table.update(overrides or {})
    return table


def format_report(results: Sequence[PresetResult], edit_times: Sequence[float]) -> str:
    lines = [
        f"{'preset':<10} {'calls':>5} {'edits caught':>13} {'missed':>7} {'extra':>6}"
        "  read times (s)"
    ]
    for r in results:
        caught = f"{len(r.caught)}/{len(edit_times)}" if edit_times else "-"
        missed = ",".join(str(i + 1) for i in r.missed) or "-"
        times = " ".join(
            f"{f.timestamp:.0f}{'*' if f.reason is Reason.INITIAL else ''}" for f in r.fires
        )
        lines.append(
            f"{r.name:<10} {r.calls:>5} {caught:>13} {missed:>7} {len(r.extra):>6}  {times}"
        )
    lines.append("* = start-up read. 'missed' lists edit numbers in time order.")
    return "\n".join(lines)
