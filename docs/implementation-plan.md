# Implementation plan

This is the plan for building the whiteboard-to-Google-Calendar pipeline. The guiding rule:
**everything except the physical camera is built and tested on a laptop first.** The Raspberry
Pi only shows up in Phase 6, and by then it should be a deployment target, not a debugging
environment.

## 1. The pipeline

```mermaid
flowchart LR
    CAM[FrameSource<br/>PiCamera / webcam / video / synthetic] --> DET[Change detector<br/>OpenCV]
    DET -- stable change --> RECT[Rectify board<br/>ArUco warp]
    RECT --> EXT[Extractor<br/>Claude vision + structured output]
    EXT --> VAL[Validate contract<br/>Pydantic + business rules]
    VAL --> DIFF[Diff engine<br/>deterministic]
    DIFF -- low confidence or destructive --> HITL{Human approval}
    DIFF -- safe --> APPLY
    HITL -- approved --> APPLY[Apply via Calendar MCP server]
    APPLY --> CAL[(CalendarBackend<br/>Google / in-memory)]
    APPLY --> STATE[(Local state<br/>SQLite checkpoint + history)]
```

Each box is an interface with at least two implementations: a real one and a virtual one.

| Interface | Real | Virtual (for tests and simulation) |
|---|---|---|
| `FrameSource` | `PiCameraSource` (picamera2), `WebcamSource` (OpenCV) | `VideoFileSource`, `ImageSequenceSource`, `SyntheticSceneSource` |
| `ChangeDetector` | `DiffChangeDetector` | same code, fed virtual frames |
| `Extractor` | `ClaudeExtractor` | `RecordedExtractor` (replays fixtures), `GroundTruthExtractor` (returns the synthetic board's truth) |
| `CalendarBackend` | `GoogleCalendarBackend` | `InMemoryCalendarBackend`, `IcsFileBackend` (writes a `.ics` you can open) |
| `Notifier` (approvals) | CLI prompt, optional ntfy/Pushover | `AutoApprove`, `AutoReject` |

## 2. The custom contract (draft)

`src/wbcal/contract.py`, version `1.0`. This is what Claude must return.

```python
class CalendarItem(BaseModel):
    title: str = Field(description="Event text as written, cleaned of obvious typos")
    date: dt.date = Field(description="Resolved ISO date of the event")
    start_time: dt.time | None = Field(None, description="Local start time if written")
    end_time: dt.time | None = Field(None, description="Local end time if written")
    all_day: bool = Field(description="True when no time is written")
    location: str | None = None
    notes: str | None = None
    raw_text: str = Field(description="Exact characters as read from the board")
    source_cell: str = Field(description="Where it was read, e.g. 'Tue 9 Dec, line 2'")
    confidence: float = Field(description="0-1, how sure the reading is")

class WhiteboardReading(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    board_range_start: dt.date   # first date visible on the board
    board_range_end: dt.date     # last date visible on the board
    items: list[CalendarItem]
    unreadable: list[str] = Field(description="Cells or marks that could not be read")
```

Our side adds validation the model can't be trusted with: `end_time > start_time`, dates inside
the board range, confidence in [0, 1], no duplicate items. Validation failures are logged and the
item is dropped or sent to approval; they never crash the loop.

**Identity.** An item's stable key is `sha1(normalize(title) | date)`. A changed time on the same
date and title is an *update*; a fuzzy title match (`rapidfuzz` ratio above a threshold) on the
same date is also an update. Anything else is delete + create.

**Ownership.** Events the app creates carry `extendedProperties.private.wbcal = "1"` and
`wbcal_key`. The diff only ever touches tagged events.

## 3. Virtual testing strategy

The whole loop can run with zero hardware and zero network:

1. **Synthetic whiteboards.** `wbcal synth` renders a weekly or monthly grid with handwriting
   fonts (OFL fonts such as Caveat, Indie Flower, Patrick Hand), random marker colours, smudges,
   glare, blur, a perspective warp and ArUco corners, and writes `board.png` + `truth.json`
   (a `WhiteboardReading`). Deterministic from a seed.
2. **Synthetic scenes.** A scenario YAML is a timeline: _t=0 board A; t=10s a person
   (a dark blob) walks in front; t=20s board B (one event added); t=40s lighting change_.
   `SyntheticSceneSource` turns it into frames. This tests the change detector without a camera.
3. **Recorded and fake LLM.** `GroundTruthExtractor` returns the truth file, so pipeline tests
   don't depend on model accuracy. `RecordedExtractor` replays real Claude responses captured
   once, so prompt and parsing code are tested against real model output for free.
4. **Fake calendar.** `InMemoryCalendarBackend` implements the same interface, including
   `extendedProperties` and the "not owned" case. A contract-test suite runs against every
   backend, so the fake can't drift from Google (Google runs it opt-in against a throwaway
   calendar).
5. **End-to-end simulation.** `wbcal simulate scenarios/week_edits.yaml` runs the full graph:
   synthetic scene, then detector, extractor (fake, recorded or live), diff, in-memory calendar,
   then asserts the final calendar equals the expected one. These run in CI.
6. **Real photos.** As soon as there is a physical board, phone photos (and a short phone video)
   go into `tests/data/real/` with hand-labelled truth. They feed the eval set and the
   `VideoFileSource` tests, still on the laptop.
7. **Laptop webcam.** `WebcamSource` runs the live loop pointed at the real board before the Pi
   exists. That covers everything except picamera2 and the Pi's CPU.

## 4. Phases

Each phase ends in a PR with green CI and a short demo note in the PR description.

### Phase 0: Repository foundations
- `pyproject.toml` with `uv`, `src/wbcal/` layout, Python 3.12+ (3.13 is what current
  Raspberry Pi OS ships).
- ruff, mypy (strict on `src/`), pytest, pre-commit (ruff, mypy, `detect-secrets`, large files).
- GitHub Actions: lint, typecheck, unit tests on 3.12 and 3.13.
- `Settings` class (pydantic-settings) and `.env.example`.
- Typer CLI skeleton with `wbcal --version` and `wbcal doctor` (checks Python, config, creds).
- **Done when:** `uv sync && uv run pytest` passes on a fresh clone; CI is green.

### Phase 1: Contract and diff engine (no network, no images)
- `contract.py`, validation rules, stable keys.
- `CalendarBackend` protocol and `InMemoryCalendarBackend`.
- Diff engine: `plan_changes(reading, existing_events) -> ChangePlan` (creates, updates, deletes,
  skipped-low-confidence) and `apply(plan, backend)`.
- Property tests (hypothesis): apply(diff(A,B)) on A gives B; re-applying is a no-op; untagged
  events are never touched; a reading with zero items over a non-empty calendar is flagged as
  suspicious, never auto-applied (a blank photo must not wipe the calendar).
- **Done when:** diff engine has ~100% branch coverage and the property tests pass.

### Phase 2: Synthetic data and computer vision
- `wbcal synth` generator plus 50 seeded boards checked in (small PNGs) with truth.
- ArUco rectification; occlusion check.
- `ChangeDetector` with a stability window and tunable thresholds in config.
- `SyntheticSceneSource`, `VideoFileSource`, `ImageSequenceSource`.
- Tests: detector fires exactly once per real edit in each scenario, never for a passer-by or
  lighting drift; rectification error below N px on synthetic boards with known corners.
- **Done when:** detector scenarios pass and a `wbcal detect --source video.mp4` debug view
  shows the warped board and change mask.

### Phase 3: Claude extraction and evals
- `ClaudeExtractor`: `messages.parse` with `WhiteboardReading`, system prompt with board-layout
  rules and today's date, prompt caching on the stable prefix, explicit effort, refusal and
  `max_tokens` handling, usage and cost logging.
- Prompt lives in `src/wbcal/prompts/extract_v1.md` with a version string that goes into logs and
  fixture keys.
- `RecordedExtractor` and fixture recording.
- **Eval harness** (`wbcal eval`): runs an extractor over a dataset (synthetic + real) and reports
  item precision, recall and F1 (matched by key), field accuracy (date, time, title similarity),
  calibration (is confidence meaningful?), latency, and cost per board. Results go to
  `docs/evals/<date>-<model>-<prompt>.md`. Supports Message Batches for cheap full runs.
- Compare Opus 5.5 / Sonnet 5.5 / Haiku 5.5 and effort levels; pick the default with data.
- **Done when:** a committed eval report justifies the default model and prompt, and CI tests
  run against recorded fixtures only.

### Phase 4: Orchestration (LangGraph) and the MCP server
- LangGraph `StateGraph` with the nodes from section 1, SQLite checkpointer, and an `interrupt`
  for approval when the plan has deletes above a threshold or items below the confidence bar.
- `wbcal-calendar-mcp` server (official `mcp` SDK) over `CalendarBackend`, tested with the
  in-memory `Client`. The graph's apply node uses it through `langchain-mcp-adapters`.
- Optional LangSmith or OpenTelemetry tracing behind an env flag.
- `wbcal simulate` end-to-end scenarios in CI (synthetic scene, recorded extractor, in-memory
  calendar).
- **Done when:** three scenarios (add, edit, erase) pass end to end, plus one approval scenario.

### Phase 5: Google Calendar for real
- `GoogleCalendarBackend` with least-privilege scope (`calendar.app.created` by default),
  `extendedProperties` tagging, timezone from config, `tenacity` backoff on 429 and 5xx.
- `wbcal auth google` (loopback OAuth, with the headless instructions) and
  `wbcal calendars create/list`.
- Backend contract tests recorded with vcrpy (scrubbed), plus an opt-in `live_google` run against
  a throwaway calendar.
- **Dry-run is the default.** `wbcal run --apply` is required to write; dry-run prints the plan.
- **Done when:** the laptop with `WebcamSource` (or `VideoFileSource`) and a live extractor keeps
  a real test calendar in sync across a scripted set of board edits.

### Phase 6: Raspberry Pi deployment
- `PiCameraSource` (picamera2 from apt; venv created with `--system-site-packages`).
- Install script `scripts/install-pi.sh`: apt deps, `uv sync`, systemd unit with restart,
  journald logging, and a health endpoint or heartbeat file.
- Multi-arch Docker image (amd64 + arm64) as an alternative to the systemd install.
- Hardware rollout in three steps: Pi + in-memory calendar (1 day soak), then Pi + Google
  dry-run (1 day), then Pi + `--apply`.
- Measure on the Pi: detector FPS and CPU, memory, API calls per day, cost per day.
- **Done when:** a week of unattended running with no missed or phantom edits, with the numbers
  in the README.

### Phase 7: Polish for the portfolio
- README with a GIF of the board changing and the calendar updating, architecture diagram,
  eval table, cost per day, and "design decisions" linking the ADRs.
- `docs/` site (MkDocs Material) optional.
- Tag `v1.0.0`, GitHub release, changelog.

## 5. Safety rails (apply in every phase)

- Never delete more than `MAX_DELETES_PER_RUN` (default 3) without approval.
- Never act on a reading taken while the board was occluded or markers were missing.
- Never touch events without the `wbcal` tag.
- Always keep a local history of readings and applied plans so any change can be reverted
  (`wbcal history`, `wbcal revert <run-id>`).
- Rate-limit Claude calls (e.g. at most one per 2 minutes, at most N per day) so a flickering
  light can't run up a bill.

## 6. Open questions for Mason

1. Weekly or monthly board layout (or both)? This drives the synthetic generator and the prompt.
2. Is a dedicated "Whiteboard" calendar fine as the default, or should it write into your main
   calendar?
3. How should approvals reach you on the Pi: CLI only, or a phone push (ntfy is free and simple)?
4. OK with ArUco markers taped to the board corners? It's the biggest reliability win for CV.
