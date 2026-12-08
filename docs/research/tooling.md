# Tooling research: what this project should demonstrate

_Last verified: 2026-12-07. Versions are the latest on PyPI on that date; pin them in `uv.lock`, not in prose._

The goal of this repository is to show **professional competency integrating LLMs into a real
workflow**. Hiring managers and reviewers look for the same things in LLM projects: a typed
contract around the model, deterministic code wherever determinism is possible, tests that don't
need the network, measured quality (evals), cost awareness, and clean setup. Every tool below is
chosen because it demonstrates one of those, not because it is fashionable. Where a tool would be
decoration, this document says so.

## Summary table

| Area | Tool (version checked) | What it demonstrates | Status |
|---|---|---|---|
| LLM call | `anthropic` Python SDK 2.18 | Vision input, structured outputs, prompt caching, retries, refusal handling, usage/cost tracking | **Core** |
| Model | Two tiers: Claude Haiku 5.5 reads first, Claude Opus 5.5 on escalation | Cost-aware model routing, tuned with eval data | **Core** |
| Custom contract | `pydantic` 2.14 | One schema drives the API's `output_config.format`, runtime validation, the fake backends and the docs | **Core** |
| Orchestration | `langgraph` 1.2 (+ `langchain` 1.5, `langchain-anthropic` 1.9) | Explicit state machine, conditional retry and guard edges, checkpointing | **Core** |
| Tool protocol | `mcp` 1.30 (Python SDK, `FastMCP`; 2.x waits on the adapters, ADR 0007) + `langchain-mcp-adapters` 0.3 | A calendar MCP server usable by this pipeline *and* by Claude Desktop/Code | **Core** |
| Computer vision | `opencv-python-headless` 5.1 | Board-region detection, credit-saving change detection with tunable sensitivity | **Core** |
| Calendar | `google-api-python-client` 2.203, `google-auth-oauthlib` 1.5 | Least-privilege OAuth, idempotent sync via `extendedProperties` | **Core** |
| Config | `pydantic-settings` 2.16 | Typed config from `.env` + env vars, validated at startup | **Core** |
| CLI | `typer` 0.29 | `wbcal init / doctor / auth / simulate / eval / run` | **Core** |
| Packaging | `uv` 0.13 | Lockfile, reproducible installs on laptop, CI and Pi | **Core** |
| Lint/format | `ruff` 0.17 | One fast tool for lint + format | **Core** |
| Types | `mypy` 2.4 (strict on `src/`) | Typed boundaries between CV, LLM, sync and IO | **Core** |
| Tests | `pytest` 9.2, `hypothesis` 6.170, `freezegun` 1.5, `pytest-recording` 0.15 / `vcrpy` 9.4 | Offline tests, property tests for the diff engine, recorded HTTP for Google | **Core** |
| Fuzzy matching | `rapidfuzz` 3.14 | Matching "Dentist" to "Dentist appt" across reads | **Core** |
| Retries | `tenacity` 9.2 | Backoff around Google API calls (Anthropic SDK already retries) | Core |
| Logging | `structlog` 26.1 | JSON logs with run IDs, token usage and cost per call | Core |
| Hooks | `pre-commit` 4.7 | ruff, mypy, secret scanning, large-file guard before commit | Core |
| CI | GitHub Actions | Lint, types, offline tests on every PR; opt-in live eval workflow | Core |
| Container | Docker (multi-arch `linux/amd64` + `linux/arm64` via buildx) | Same image on laptop and Pi | Phase 6 |
| Tracing | `langsmith` 0.16 (optional) or OpenTelemetry | Trace each graph run; off by default, opt-in via env | Optional |
| Eval frameworks | `deepeval` 4.3 | **Skip.** A ~200-line custom harness with exact-match metrics is clearer for structured extraction and shows more skill | Not used |

## Why each piece, and how it is used

### Claude API (Anthropic SDK)

- **Vision + structured outputs.** One call per detected change: the cropped board image plus
  context (today's date, timezone) goes in. Claude works out the layout itself (any format; see
  `docs/extraction.md`); a `WhiteboardReading` comes back. Use
  `client.messages.parse(..., output_format=WhiteboardReading)` so the SDK sends the JSON Schema
  as `output_config.format` and returns a validated Pydantic object in `response.parsed_output`.
  Structured outputs constrain the response to the schema, so there is no "please reply in JSON"
  prompt hacking and no regex parsing.
- **Models.** Two tiers (see `docs/spec.md` M1-M3): `claude-haiku-5-5` reads first and
  `claude-opus-5-5` re-reads when the date check fails, too many items are uncertain, or the plan
  would delete a lot. Effort is set explicitly per tier (`output_config.effort`; both default to
  `medium`). The eval reports accuracy, cost and escalation rate for each tier and the combined
  setup, so the routing threshold is tuned with data. A $10/month budget cap is enforced from
  logged `usage`.
- **Things to handle explicitly** (each one is a talking point in an interview):
  - `stop_reason == "refusal"` and `"max_tokens"`: check before reading the parsed output.
  - Thinking can't be disabled on Opus 5.5; effort is the cost lever.
  - Prompt caching: the system prompt + few-shot examples are a stable prefix; mark it with
    `cache_control` and log `usage.cache_read_input_tokens` to prove it works.
  - Cost: log `usage` per call and convert to dollars from a pricing table in config.
  - Typed SDK errors (`RateLimitError`, `APIConnectionError`, ...) caught most-specific-first; the
    SDK already retries twice, so don't wrap it in a second retry loop.
- **Message Batches** (50% cost) for running the offline eval set; not for the live loop.
- **Credentials:** `ant auth login` (browser sign-in, no key to copy) or `ANTHROPIC_API_KEY`.
  The zero-arg `Anthropic()` client picks up either.

### The custom contract (Pydantic)

The contract is the single most important artifact in the repo. It lives in
`src/wbcal/contract.py`, is versioned (`schema_version`), and is used in four places: the API
response format, runtime validation, the synthetic data generator's ground truth, and the fake
extractor. A draft is in the implementation plan. Rules for it:

- Every field has a `description` (the model reads these).
- Dates are ISO dates resolved by the model using the date context we pass in; times are local
  wall-clock times; the timezone comes from config, never from the model.
- Each item carries `confidence` and a `source_cell` (where on the board it was read) for
  traceability and for the `[?]` / `[!]` title tagging done in code.
- Numeric bounds (e.g. confidence 0..1) are enforced by Pydantic on our side; don't rely on the
  API to enforce every JSON Schema keyword.

### LangGraph / LangChain: used where they add something

Be honest about this in the README: the extraction itself is one API call and doesn't need a
framework. LangGraph earns its place as the **orchestrator** of the pipeline:

```
capture -> detect_change -> preprocess -> extract -> validate/align -> diff -> guard -> apply -> record
```

- Each node is a pure-ish function over a typed state, unit-testable in isolation.
- **Conditional edges** re-ask Claude once when the date-alignment check fails, and hold a
  mass-delete plan until a second reading agrees. Writes are fully automated (no human
  approval), by design.
- A **checkpointer** (SQLite) makes a run resumable after a crash or power loss on the Pi.
- The `apply` node calls calendar operations through the MCP server using
  `langchain-mcp-adapters`, so the same tools are shared with any MCP client.
- `langchain-anthropic`'s `ChatAnthropic` is optional; the extract node calls the Anthropic SDK
  directly so the repo shows the raw API too. An ADR records this choice.

### MCP server for calendar operations

`wbcal-calendar-mcp` exposes a small, safe tool surface built with the official `mcp` SDK.
`langchain-mcp-adapters` 0.3 needs `mcp<2`, so this is `mcp` 1.x and its `FastMCP` class
(ADR 0007). The tools mirror the `CalendarBackend` protocol, so every decision stays in the diff
engine:

- `list_whiteboard_events(start, end)`, `get_whiteboard_event(event_id)`: only events this app
  owns. Unowned events do not exist as far as the tools are concerned.
- `create_whiteboard_event(event)`, `update_whiteboard_event(event_id, event)`,
  `delete_whiteboard_event(event_id)`: only on the configured calendar, only owned events;
  creates are always tagged.
- `preview_sync(reading)`: returns the diff without applying it.

It is backed by the same `CalendarBackend` interface as the pipeline (Google or in-memory), and
it is tested through a real MCP session over in-memory streams. Bonus demo: point Claude Desktop
or Claude Code at it ([setup](../setup/mcp.md)) and ask "what's on the whiteboard this week?"

### OpenCV

- **No board modifications.** The board region is found as the largest bright quadrilateral
  (with a one-time manual crop as fallback); no markers or stickers. Claude handles perspective
  and layout.
- **Change detection (the credit saver):** grayscale + blur, `absdiff` against the last frame
  sent to Claude, threshold, morphological open, changed-area fraction. A change must persist
  with low frame-to-frame motion before it counts (rejects a person walking past or standing in
  front). Sensitivity is one preset setting (`low` / `medium` / `high`) with per-value
  overrides, and `wbcal tune` replays a recording to show calls made vs. edits missed per
  preset. Optional SSIM via `scikit-image` for comparison.

### Google Calendar API

- **Scopes, least privilege first:** default to
  `https://www.googleapis.com/auth/calendar.app.created` ("Create secondary calendars, and see,
  change, and delete events on them"). `wbcal init` creates a dedicated "Whiteboard" calendar, and
  the app physically cannot touch the user's other calendars. Users who want to write to an
  existing calendar opt into `calendar.events.owned` (or `calendar.events`) and pass the calendar
  ID; document the trade-off.
- **Ownership tagging:** every event the app creates carries
  `extendedProperties.private = {"wbcal": "1", "wbcal_key": "<stable key>"}`. The diff engine only
  ever updates/deletes events with that tag, so a manual event the user adds in Google Calendar
  is never deleted because it isn't on the whiteboard.
- **OAuth on a headless Pi:** the loopback flow (`InstalledAppFlow.run_local_server`) needs a
  browser. Supported paths: authorize on a laptop and copy `token.json`, or SSH port-forward the
  loopback port. The old copy-paste out-of-band flow is gone.
- **Testing-mode caveat:** for an External app in "Testing" status, authorizations expire 7
  days after consent and there is a 100 test-user cap. Personal users should either use a
  Workspace "Internal" app, or move the app to "In production" and accept the unverified-app
  warning (100-user lifetime cap). `docs/setup/google-calendar.md` walks through this.

### Testing stack

- `pytest` with markers: `unit` (default), `integration` (in-memory backends, synthetic images),
  `live_llm` and `live_google` (opt-in, cost money or touch a real account, never run in PR CI).
- **Recorded LLM fixtures:** a `RecordedExtractor` that replays stored `WhiteboardReading` JSON
  keyed by image hash + prompt version. Re-record with `wbcal eval --record`.
- `pytest-recording` (vcrpy) cassettes for Google Calendar HTTP, with auth headers scrubbed.
  *Superseded in Phase 5 by an in-process fake of the Calendar API plus an opt-in live suite
  (ADR 0008): cassettes can't be recorded without a real account and only replay fixed requests.*
- `hypothesis` property tests for the diff engine: applying `diff(A, B)` to A always yields B;
  diff is idempotent; non-owned events are never touched.
- `freezegun` for "today" so date resolution tests are deterministic.

### Deliberately not used

- **A vector DB / RAG:** nothing to retrieve.
- **Agentic free-form tool calling for the sync:** the diff is deterministic code; an LLM
  deciding which events to delete is a liability, not a feature. The ADR says so; this is itself
  a mark of judgment worth showing.
- **deepeval / ragas:** generic LLM-judge metrics are the wrong fit for exact structured
  extraction.

## Sources

- Anthropic SDK / structured outputs / models: Claude API docs via the `claude-api` reference, PyPI `anthropic`
- [MCP Python SDK on PyPI](https://pypi.org/project/mcp/2.0.0/)
- [Google Calendar Python quickstart](https://developers.google.com/workspace/calendar/quickstart/python)
- [Google Calendar API scopes](https://developers.google.com/calendar/api/auth)
- [Google OAuth app audience / testing limits](https://support.google.com/cloud/answer/15549945?hl=en)
- [LangChain / LangGraph release notes](https://docs.langchain.com/oss/python/releases)
- PyPI JSON API for every version number in the table
