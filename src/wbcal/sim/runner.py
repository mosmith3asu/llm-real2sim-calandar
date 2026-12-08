"""Run a :class:`~wbcal.sim.scenario.Simulation` through the real pipeline graph, offline.

What is real: the LangGraph pipeline, the two-tier ``ClaudeExtractor`` logic (stop reasons,
alignment check, escalation), the item rules, the diff engine, the guard, the calendar MCP
server and its LangChain tools, and (for scenes) the change detector. What is simulated: the
camera (synthetic frames or a placeholder photo per step), Claude's answers (scripted from the
board's truth and the step's misreads) and Google Calendar (the in-memory backend).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from anthropic.types import Message
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from wbcal.calendar.base import CalendarBackend, CalendarEvent, EventFields
from wbcal.calendar.mcp_client import mcp_calendar
from wbcal.calendar.memory import InMemoryCalendarBackend
from wbcal.contract import (
    BoardEvent,
    CellRef,
    DateAnchor,
    GridLayout,
    Legibility,
    Weekday,
    WhiteboardReading,
)
from wbcal.extract.claude import ClaudeExtractor, ExtractorConfig, TierSettings
from wbcal.extract.fakes import ScriptedTransport, fake_message
from wbcal.extract.image import BoardImage, prepare_image
from wbcal.extract.request import ClaudeRequest
from wbcal.pipeline.graph import Pipeline, PipelineConfig
from wbcal.pipeline.state import RunResult
from wbcal.rules import ReadContext, RenderedReading, RuleConfig, render_reading
from wbcal.sim.scenario import BoardItem, Expect, Grid, Misread, Simulation, Step, UserAction

FAST_MODEL = "claude-haiku-5-5"
STRONG_MODEL = "claude-opus-5-5"
SUNDAY_FIRST = [Weekday.SUNDAY, *list(Weekday)[:6]]


# ---------------------------------------------------------------------------- the board


def _cell(day: dt.date, grid: Grid) -> CellRef:
    index = (day - grid.first_sunday).days
    return CellRef(row=index // 7 + 1, column=index % 7 + 1)


def board_event(item: BoardItem, grid: Grid) -> BoardEvent:
    in_grid = grid.first_sunday <= item.date < grid.first_sunday + dt.timedelta(weeks=grid.rows)
    return BoardEvent(
        title=item.title,
        raw_text=item.title,
        start_date=item.date,
        end_date=item.end or item.date,
        start_time_text=item.time,
        end_time_text=item.end_time,
        am_pm_written=bool(item.time and "m" in item.time.lower()),
        legibility=item.legibility,
        confidence=item.confidence,
        crossed_out=item.crossed_out,
        color=item.color,
        medium=item.medium or f"{item.color} marker",
        location_on_board=f"cell for {item.date}",
        anchors=[_cell(item.date, grid)] if in_grid else [],
    )


def board_reading(grid: Grid, items: list[BoardItem]) -> WhiteboardReading:
    """What a perfect reader returns for the board."""
    anchors = [
        DateAnchor(row=i // 7 + 1, column=i % 7 + 1, day_number=day.day, date=day)
        for i, day in enumerate(grid.dates())
    ]
    return WhiteboardReading(
        layout=GridLayout(
            description=f"Sunday-first grid of {grid.rows} weeks from {grid.first_sunday}",
            columns=7,
            rows=grid.rows,
            column_weekdays=SUNDAY_FIRST,
        ),
        anchors=anchors,
        events=[board_event(item, grid) for item in items],
    )


def misread(truth: WhiteboardReading, how: Misread | None) -> WhiteboardReading | None:
    """``truth`` as a model tier misreads it; ``None`` means the call is refused."""
    if how is None:
        return truth
    if how.refuse:
        return None
    if how.blank:
        return truth.model_copy(update={"events": []})
    events: list[BoardEvent] = []
    for event in truth.events:
        if event.title in how.drop:
            continue
        if event.title in how.uncertain:
            read_as = how.uncertain[event.title] or event.title
            event = event.model_copy(
                update={"title": read_as, "legibility": Legibility.UNCERTAIN, "confidence": 0.5}
            )
        elif event.title in how.unreadable:
            event = event.model_copy(
                update={"title": "", "legibility": Legibility.UNREADABLE, "confidence": 0.2}
            )
        events.append(event)
    return truth.model_copy(update={"events": events})


@dataclass
class Board:
    """The board as it is now, edited step by step."""

    grid: Grid
    items: list[BoardItem]

    def apply(self, step: Step) -> None:
        if step.grid is not None:
            self.grid = step.grid
        missing = [t for t in [*step.erase, *(c.title for c in step.change)] if not self._has(t)]
        if missing:
            msg = f"not on the board: {', '.join(missing)}"
            raise ValueError(msg)
        self.items = [i for i in self.items if i.title not in step.erase]
        for change in step.change:
            self.items = [change if i.title == change.title else i for i in self.items]
        self.items.extend(step.add)

    def _has(self, title: str) -> bool:
        return any(i.title == title for i in self.items)

    def reading(self) -> WhiteboardReading:
        return board_reading(self.grid, self.items)


# ---------------------------------------------------------------------------- Claude


class ScriptedClaude:
    """Answers each tier with the reading set for the current photo."""

    def __init__(self) -> None:
        self.fast: WhiteboardReading | None = None
        self.strong: WhiteboardReading | None = None
        self.transport = ScriptedTransport(self._respond)

    def set(self, truth: WhiteboardReading, fast: Misread | None, strong: Misread | None) -> None:
        self.fast, self.strong = misread(truth, fast), misread(truth, strong)

    def _respond(self, request: ClaudeRequest) -> Message:
        strong = request.model == STRONG_MODEL
        reading = self.strong if strong else self.fast
        if reading is None:
            return fake_message("", model=request.model, stop_reason="refusal")
        return fake_message(reading, model=request.model)

    @property
    def calls(self) -> int:
        return len(self.transport.requests)


def scripted_extractor(rules: RuleConfig) -> tuple[ClaudeExtractor, ScriptedClaude]:
    claude = ScriptedClaude()
    config = ExtractorConfig(
        fast=TierSettings(FAST_MODEL, "medium"),
        strong=TierSettings(STRONG_MODEL, "high"),
        timezone=str(rules.tz),
    )
    return ClaudeExtractor(claude.transport, config, rules), claude


# ---------------------------------------------------------------------------- reports


@dataclass
class StepReport:
    index: int
    note: str
    result: RunResult | None
    failures: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures


@dataclass
class SimulationReport:
    name: str
    steps: list[StepReport]
    calendar: list[CalendarEvent]
    claude_calls: int

    @property
    def passed(self) -> bool:
        return all(s.passed for s in self.steps)

    @property
    def failures(self) -> list[str]:
        return [f"step {s.index} ({s.note or 'read'}): {f}" for s in self.steps for f in s.failures]


def _owned_titles(calendar: InMemoryCalendarBackend) -> list[str]:
    return sorted(e.fields.title for e in calendar.events if e.owned)


def _event_shape(fields: EventFields) -> tuple[str, str, str]:
    return fields.title, fields.start.isoformat(), fields.end.isoformat()


def _board_mismatches(calendar: InMemoryCalendarBackend, rendered: RenderedReading) -> list[str]:
    wanted = {_event_shape(d.fields) for d in rendered.events}
    have = {
        _event_shape(e.fields)
        for e in calendar.events
        if e.owned and e.fields.start_date in rendered.window
    }
    problems = [f"missing from the calendar: {w}" for w in sorted(wanted - have)]
    problems += [f"not on the board: {h}" for h in sorted(have - wanted)]
    return problems


def check(
    expect: Expect,
    result: RunResult | None,
    calendar: InMemoryCalendarBackend,
    rendered: RenderedReading | None,
) -> list[str]:
    """Every way the calendar or the run differs from ``expect``."""
    failures: list[str] = []
    titles = _owned_titles(calendar)
    if expect.titles is not None and titles != sorted(expect.titles):
        failures.append(f"titles {titles} != expected {sorted(expect.titles)}")
    failures += [f"{t!r} is not on the calendar" for t in expect.contains if t not in titles]
    failures += [f"{t!r} should not be on the calendar" for t in expect.absent if t in titles]
    if expect.matches_board and rendered is not None:
        failures += _board_mismatches(calendar, rendered)
    if result is not None:
        if expect.outcome is not None and result.outcome is not expect.outcome:
            failures.append(f"outcome {result.outcome.value} != expected {expect.outcome.value}")
        if expect.tier is not None and result.tier != expect.tier:
            failures.append(f"tier {result.tier} != expected {expect.tier}")
        if expect.escalated is not None and result.escalated != expect.escalated:
            failures.append(f"escalated {result.escalated} != expected {expect.escalated}")
    return failures


# ---------------------------------------------------------------------------- running


@contextmanager
def _calendar_view(
    calendar: InMemoryCalendarBackend, rules: RuleConfig, via_mcp: bool
) -> Iterator[CalendarBackend]:
    if via_mcp:
        with mcp_calendar(calendar, rules) as client:
            yield client
    else:
        yield calendar


def _user_edits(calendar: InMemoryCalendarBackend, action: UserAction) -> list[str]:
    """Edit the calendar as a person would in Google. Returns titles that were not found."""
    missing: list[str] = []
    by_title = {e.fields.title: e for e in calendar.events if e.owned}
    for old, new in action.rename.items():
        event = by_title.get(old)
        if event is None:
            missing.append(old)
            continue
        f = event.fields
        renamed = EventFields(new, f.start, f.end, f.all_day, f.description)
        calendar.update_event(event.id, renamed, event.private)
    for title in action.delete:
        event = by_title.get(title)
        if event is None:
            missing.append(title)
            continue
        calendar.delete_event(event.id)
    return missing


def _unowned(sim: Simulation, calendar: InMemoryCalendarBackend) -> list[CalendarEvent]:
    events = []
    for item in sim.unowned:
        last = item.end or item.date
        fields = EventFields(item.title, item.date, last + dt.timedelta(days=1), True)
        events.append(calendar.add_unowned(fields))
    return events


def run_simulation(
    sim: Simulation,
    *,
    rules: RuleConfig,
    via_mcp: bool = True,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> SimulationReport:
    """Run ``sim`` end to end and check every expectation."""
    calendar = InMemoryCalendarBackend()
    unowned = _unowned(sim, calendar)
    extractor, claude = scripted_extractor(rules)
    config = PipelineConfig(rules=rules, confirm_deletes_above=sim.confirm_deletes_above)
    with ExitStack() as stack:
        view = stack.enter_context(_calendar_view(calendar, rules, via_mcp))
        pipeline = Pipeline(extractor, view, config, checkpointer or InMemorySaver())
        if sim.scene is not None:
            steps = _run_scene(sim, sim.scene, pipeline, claude, calendar, rules)
        elif sim.grid is not None:
            steps = _run_steps(sim, sim.grid, pipeline, claude, calendar, rules)
        else:  # pragma: no cover - the model validator rules this out
            raise ValueError(sim.name)
    untouched = {e.id: e for e in calendar.events if not e.owned}
    for event in unowned:
        if untouched.get(event.id) != event:
            steps[-1].failures.append(f"the user's own event {event.fields.title!r} was changed")
    return SimulationReport(sim.name, steps, calendar.events, claude.calls)


def _run_steps(
    sim: Simulation,
    grid: Grid,
    pipeline: Pipeline,
    claude: ScriptedClaude,
    calendar: InMemoryCalendarBackend,
    rules: RuleConfig,
) -> list[StepReport]:
    board = Board(grid, list(sim.board))
    reports: list[StepReport] = []
    for index, step in enumerate(sim.steps, start=1):
        board.apply(step)
        report = StepReport(index, step.note, None)
        if step.user is not None:
            report.failures += [
                f"user edit: no event {t!r}" for t in _user_edits(calendar, step.user)
            ]
        truth = board.reading()
        claude.set(truth, step.fast, step.strong)
        photo = BoardImage(
            data=f"{sim.name}/step-{index}".encode(), width=1, height=1, cropped=False
        )
        report.result = pipeline.read(photo, sim.today)
        rendered = render_reading(truth, rules, ReadContext(model="truth", run_id=""))
        report.failures += check(step.expect, report.result, calendar, rendered)
        reports.append(report)
    return reports


def _run_scene(
    sim: Simulation,
    scene: Path,
    pipeline: Pipeline,
    claude: ScriptedClaude,
    calendar: InMemoryCalendarBackend,
    rules: RuleConfig,
) -> list[StepReport]:
    from wbcal.synth.scene import Scenario, SyntheticSceneSource
    from wbcal.vision.detector import ChangeDetector, params_for

    scenario = Scenario.load(scene).model_copy(update={"fps": 1.0})
    source = SyntheticSceneSource(scenario)
    detector = ChangeDetector(params_for(sim.sensitivity), source.region)
    reports: list[StepReport] = []
    truth: WhiteboardReading | None = None
    for frame in source.frames():
        decision = detector.update(frame)
        if not decision.fire:
            continue
        truth = source.reading_at(frame.timestamp)
        claude.set(truth, None, None)
        result = pipeline.read(prepare_image(frame.image, find_board=False), sim.today)
        note = f"t={frame.timestamp:.0f}s {decision.reason.value}"
        reports.append(StepReport(len(reports) + 1, note, result))
    final = StepReport(len(reports) + 1, "end of scene, calendar checked against the board", None)
    if truth is None:
        final.failures.append("the detector never read the board")
    else:
        rendered = render_reading(truth, rules, ReadContext(model="truth", run_id=""))
        final.failures += check(sim.expect, None, calendar, rendered)
    if sim.expect.reads is not None and len(reports) != sim.expect.reads:
        final.failures.append(f"{len(reports)} board reads != expected {sim.expect.reads}")
    reports.append(final)
    return reports
