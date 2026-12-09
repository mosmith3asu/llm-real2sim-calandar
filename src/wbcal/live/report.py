"""``wbcal report``: per-day numbers from a running install (Phase 6 measurements).

Joins the loop's ``metrics.jsonl`` (hourly performance samples and one line per reading) with
the Claude cost ledger, so the README can quote real figures: frames per second, CPU, memory,
change detections, readings, Claude calls and dollars per day.

Phantom or missed edits can't be counted by the app itself (it doesn't know when someone wrote
on the board); ``--readings`` lists every reading and what it changed so a person can compare
it with the edits they made.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any
from zoneinfo import ZoneInfo

from wbcal.budget import LedgerEntry, Purpose


@dataclass
class DayStats:
    day: dt.date
    seconds: float = 0.0
    frames: int = 0
    detections: int = 0
    cpu_seconds: float = 0.0
    """CPU percent weighted by sample length, summed (divide by ``seconds``)."""
    cpu_known_seconds: float = 0.0
    peak_rss_mb: float | None = None
    triggers: Counter[str] = field(default_factory=Counter)
    outcomes: Counter[str] = field(default_factory=Counter)
    created: int = 0
    updated: int = 0
    deleted: int = 0
    calls: int = 0
    cost_usd: float = 0.0

    @property
    def readings(self) -> int:
        return sum(self.triggers.values())

    @property
    def fps(self) -> float | None:
        return self.frames / self.seconds if self.seconds else None

    @property
    def cpu_percent(self) -> float | None:
        return self.cpu_seconds / self.cpu_known_seconds if self.cpu_known_seconds else None


def _local_day(stamp: str, tz: ZoneInfo) -> dt.date | None:
    try:
        at = dt.datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=tz)
    return at.astimezone(tz).date()


def daily_stats(
    metrics: Iterable[Mapping[str, Any]],
    ledger: Iterable[LedgerEntry],
    tz: ZoneInfo,
    *,
    first: dt.date,
    last: dt.date,
) -> list[DayStats]:
    """One row per local day from ``first`` to ``last`` inclusive."""
    days = {first + dt.timedelta(days=i): None for i in range((last - first).days + 1)}
    rows = {day: DayStats(day) for day in days}
    for entry in metrics:
        day = _local_day(str(entry.get("at")), tz)
        row = rows.get(day) if day is not None else None
        if row is None:
            continue
        if entry.get("kind") == "sample":
            seconds = float(entry.get("seconds") or 0.0)
            row.seconds += seconds
            row.frames += int(entry.get("frames") or 0)
            row.detections += int(entry.get("detections") or 0)
            cpu = entry.get("cpu_percent")
            if cpu is not None:
                row.cpu_seconds += float(cpu) * seconds
                row.cpu_known_seconds += seconds
            rss = entry.get("rss_mb")
            if rss is not None:
                row.peak_rss_mb = max(row.peak_rss_mb or 0.0, float(rss))
        elif entry.get("kind") == "reading":
            row.triggers[str(entry.get("trigger"))] += 1
            row.outcomes[str(entry.get("outcome"))] += 1
            applied = entry.get("applied") or {}
            row.created += int(applied.get("created", 0))
            row.updated += int(applied.get("updated", 0))
            row.deleted += int(applied.get("deleted", 0))
    for item in ledger:
        if item.purpose is not Purpose.LIVE:
            continue
        row = rows.get(item.at.astimezone(tz).date())
        if row is not None:
            row.calls += 1
            row.cost_usd += item.cost_usd
    return [rows[day] for day in days]


def _num(value: float | None, fmt: str) -> str:
    return "-" if value is None else format(value, fmt)


def format_table(rows: list[DayStats]) -> str:
    """A Markdown table (it reads fine in a terminal too) with a total line."""
    header = (
        "| Day | Hours watched | FPS | CPU % | Peak MB | Detections | Readings "
        "| Changes (+/~/-) | Claude calls | Cost |\n"
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
    )
    lines = [header]
    for r in rows:
        lines.append(
            f"| {r.day:%a %Y-%m-%d} | {r.seconds / 3600:.1f} | {_num(r.fps, '.2f')} "
            f"| {_num(r.cpu_percent, '.1f')} | {_num(r.peak_rss_mb, '.0f')} | {r.detections} "
            f"| {r.readings} | +{r.created} ~{r.updated} -{r.deleted} | {r.calls} "
            f"| ${r.cost_usd:.3f} |"
        )
    total = DayStats(rows[0].day if rows else dt.date.today())
    for r in rows:
        total.seconds += r.seconds
        total.frames += r.frames
        total.detections += r.detections
        total.cpu_seconds += r.cpu_seconds
        total.cpu_known_seconds += r.cpu_known_seconds
        if r.peak_rss_mb is not None:
            total.peak_rss_mb = max(total.peak_rss_mb or 0.0, r.peak_rss_mb)
        total.triggers.update(r.triggers)
        total.created += r.created
        total.updated += r.updated
        total.deleted += r.deleted
        total.calls += r.calls
        total.cost_usd += r.cost_usd
    n = max(len(rows), 1)
    lines.append(
        f"| **Total ({len(rows)} days)** | {total.seconds / 3600:.1f} "
        f"| {_num(total.fps, '.2f')} | {_num(total.cpu_percent, '.1f')} "
        f"| {_num(total.peak_rss_mb, '.0f')} | {total.detections} | {total.readings} "
        f"| +{total.created} ~{total.updated} -{total.deleted} | {total.calls} "
        f"| ${total.cost_usd:.3f} (${total.cost_usd / n:.3f}/day) |"
    )
    triggers = ", ".join(f"{k} {v}" for k, v in sorted(total.triggers.items())) or "none"
    lines.append("")
    lines.append(f"Readings by trigger: {triggers}.")
    return "\n".join(lines)


def format_readings(metrics: Iterable[Mapping[str, Any]], tz: ZoneInfo, first: dt.date) -> str:
    """One line per reading since ``first``, to compare with the edits actually made."""
    out = []
    for entry in metrics:
        if entry.get("kind") != "reading":
            continue
        day = _local_day(str(entry.get("at")), tz)
        if day is None or day < first:
            continue
        at = dt.datetime.fromisoformat(str(entry["at"])).astimezone(tz)
        applied = entry.get("applied") or {}
        changes = (
            f"+{applied.get('created', 0)} ~{applied.get('updated', 0)} "
            f"-{applied.get('deleted', 0)}"
        )
        out.append(
            f"{at:%a %m-%d %H:%M}  {entry.get('trigger', '?'):<7} "
            f"{entry.get('outcome', '?'):<9} {changes:<11} ${float(entry.get('cost_usd') or 0):.4f}"
        )
    return "\n".join(out) if out else "No readings in this period."
