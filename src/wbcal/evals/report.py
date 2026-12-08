"""Markdown eval reports, written to ``docs/evals/<date>-<model>-<prompt>.md``."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from wbcal.evals.metrics import Totals, agreement
from wbcal.evals.runner import CaseResult, EvalRun
from wbcal.extract.base import TierMode
from wbcal.prompts import prompt_digest

MODE_LABEL = {
    TierMode.FAST_ONLY: "Fast only",
    TierMode.STRONG_ONLY: "Strong only",
    TierMode.TIERED: "Two-tier",
}


def report_path(run: EvalRun, folder: Path) -> Path:
    model = run.config.fast.model if TierMode.STRONG_ONLY not in run.modes else "tiers"
    if run.modes == (TierMode.STRONG_ONLY,):
        model = run.config.strong.model
    name = f"{run.started.date().isoformat()}-{model}-{run.config.prompt_version}.md"
    return folder / name


def totals(results: Sequence[CaseResult]) -> Totals:
    total = Totals()
    for result in results:
        if result.score is not None:
            total.add(result.score)
    return total


def _pct(value: float) -> str:
    return f"{value:.1%}"


def _row(mode: TierMode, results: Sequence[CaseResult]) -> str:
    t = totals(results)
    ok = [r for r in results if r.extraction is not None]
    boards = len(results)
    failed = boards - len(ok)
    cost = sum(r.list_cost_usd for r in ok) / len(ok) if ok else 0.0
    latency = sum(r.latency_s for r in ok) / len(ok) if ok else 0.0
    tag_p, tag_r = t.tag_calibration()
    escalated = sum(r.extraction.escalated for r in ok if r.extraction is not None)
    esc = _pct(escalated / len(ok)) if mode is TierMode.TIERED and ok else "-"
    return (
        f"| {MODE_LABEL[mode]} | {len(ok)}/{boards}{f' ({failed} failed)' if failed else ''} "
        f"| {t.f1:.3f} | {t.precision:.3f} | {t.recall:.3f} | {_pct(t.date_accuracy)} "
        f"| {t.dates_exact}/{t.cases} | {t.title_similarity:.1f} | {_pct(t.time_accuracy)} "
        f"| {tag_p:.2f} / {tag_r:.2f} | {esc} | ${cost:.4f} | {latency:.1f} s |"
    )


SUMMARY_HEADER = (
    "| Mode | Boards read | F1 | Precision | Recall | Date accuracy | All dates anchored "
    "| Title similarity | Time accuracy | Tag precision / recall | Escalated | Cost per board "
    "| Latency per board |\n"
    "|---|---|---|---|---|---|---|---|---|---|---|---|---|"
)


def render_report(run: EvalRun) -> str:
    cfg = run.config
    kinds: dict[str, int] = {}
    for case in run.cases:
        kinds[case.kind] = kinds.get(case.kind, 0) + 1
    dataset = ", ".join(f"{n} {kind}" for kind, n in sorted(kinds.items()))
    lines = [
        f"# Eval: {cfg.prompt_version} on {run.started.date().isoformat()}",
        "",
        f"- Prompt: `{cfg.prompt_version}` (digest `{prompt_digest(cfg.prompt_version)}`)",
        f"- Fast tier: `{cfg.fast.model}`, effort `{cfg.fast.effort}`",
        f"- Strong tier: `{cfg.strong.model}`, effort `{cfg.strong.effort}`",
        f"- Escalation threshold: more than {cfg.escalate_uncertain_ratio:.0%} of events tagged",
        f"- Boards: {dataset}; repeats: {run.repeat}",
        "- Responses: " + ("live calls, recorded" if run.live else "replayed from recordings"),
        f"- Paid in this run: ${run.paid_usd:.4f} (replayed calls are free)",
        "",
        "## Summary",
        "",
        "Events are compared after the item rules (what would land in the calendar). Cost per "
        "board is at standard prices from the recorded `usage`, so modes compare fairly even "
        "when calls were replayed or batched.",
        "",
        SUMMARY_HEADER,
    ]
    lines += [_row(mode, run.for_mode(mode)) for mode in run.modes]

    if run.repeat > 1:
        lines += ["", "## Read-to-read agreement", ""]
        lines += ["| Mode | Mean agreement (F1 between repeats) |", "|---|---|"]
        for mode in run.modes:
            first = {r.case.name: r for r in run.for_mode(mode, 0) if r.extraction}
            scores = [
                agreement(first[r.case.name].predicted, r.predicted)
                for sample in range(1, run.repeat)
                for r in run.for_mode(mode, sample)
                if r.extraction and r.case.name in first
            ]
            mean = sum(scores) / len(scores) if scores else 0.0
            lines.append(f"| {MODE_LABEL[mode]} | {mean:.3f} |")

    escalated = [
        (r.case.name, r.extraction.escalation_reasons)
        for r in run.for_mode(TierMode.TIERED)
        if r.extraction is not None and r.extraction.escalated
    ]
    if escalated:
        lines += ["", "## Escalations", ""]
        lines += [f"- `{name}`: {'; '.join(reasons)}" for name, reasons in escalated]

    lines += ["", "## Per board", ""]
    lines += [
        "| Board | Mode | Events (truth) | TP | FP | FN | Wrong date | All dates anchored "
        "| Tier used | Cost |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for mode in run.modes:
        for r in run.for_mode(mode):
            if r.score is None or r.extraction is None:
                lines.append(
                    f"| {r.case.name} | {MODE_LABEL[mode]} | {len(r.case.events)} "
                    f"| - | - | - | - | - | - | {r.error} |"
                )
                continue
            s = r.score
            lines.append(
                f"| {r.case.name} | {MODE_LABEL[mode]} | {len(r.case.events)} "
                f"| {s.true_positives} | {s.false_positives} | {s.false_negatives} "
                f"| {s.wrong_date} | {'yes' if s.dates_exact else 'no'} "
                f"| {r.extraction.tier.value} | ${r.list_cost_usd:.4f} |"
            )
    lines.append("")
    return "\n".join(lines)


def write_report(run: EvalRun, folder: Path) -> Path:
    path = report_path(run, folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_report(run), encoding="utf-8")
    return path
