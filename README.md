# llm-real2sim-calendar

**Keep Google Calendar in sync with a hand-drawn whiteboard calendar.** A Raspberry Pi camera
watches the board; when OpenCV sees a real change, Claude reads the board into a typed contract,
and a deterministic diff engine updates Google Calendar.

[![CI](https://github.com/mosmith3asu/llm-real2sim-calendar/actions/workflows/ci.yml/badge.svg)](https://github.com/mosmith3asu/llm-real2sim-calendar/actions/workflows/ci.yml)

> **Status:** Phases 0-4 are in place: foundations, the contract and diff engine, synthetic
> boards and change detection, the two-tier Claude extractor with its eval harness, and the
> LangGraph pipeline with the calendar MCP server and end-to-end simulations. See the
> [implementation plan](docs/implementation-plan.md). The other commands below describe the
> target interface and are built phase by phase.

```mermaid
flowchart LR
    A[Camera] -->|stable change| B[OpenCV<br/>change detection]
    B --> C[Claude API<br/>vision + structured output]
    C -->|WhiteboardReading| D[Diff engine]
    D -->|ChangePlan| E[Calendar MCP server]
    E --> F[(Google Calendar)]
```

## What this project demonstrates

- **LLM integration done carefully:** Claude vision with structured outputs into a versioned
  Pydantic contract, explicit effort and refusal handling, prompt caching, cost logging.
- **Measured quality:** an eval harness over synthetic and real boards, comparing models and
  prompts on precision, recall, field accuracy, latency and cost.
- **Works with any hand-drawn layout:** Claude reads the grid, aligns it to real dates, and
  code double-checks the alignment. Unclear items are created as `[?] title` or
  `[!] Unreadable Event` instead of being guessed or dropped.
- **Agent tooling:** a LangGraph pipeline with checkpointing and crash recovery, and
  an MCP server for calendar operations that also works from Claude Desktop or Claude Code.
- **Computer vision that saves money:** change detection with tunable sensitivity, so Claude is
  called once per real edit and never for someone walking past. No markers on the board.
- **Simulation-first engineering:** every external dependency (camera, model, calendar) has a
  fake, so the whole pipeline runs and is tested on a laptop with no hardware or network.
- **Production hygiene:** uv, ruff, mypy, pytest + hypothesis, pre-commit, GitHub Actions,
  Docker, least-privilege OAuth, dry-run by default.

## Quick start (target)

```bash
git clone https://github.com/mosmith3asu/llm-real2sim-calendar && cd llm-real2sim-calendar
uv sync
uv run pytest                     # offline, no credentials needed
uv run wbcal doctor               # checks Python, config and credentials (no network calls)
uv run wbcal tune --source tests/data/scenarios/two_edits.yaml   # pick a sensitivity, offline
uv run wbcal extract tests/data/real/sample_board_2026-11.jpg   # one live Claude read
uv run wbcal eval                 # score the extractor from recorded responses (free)
uv run wbcal simulate             # full pipeline on scripted scenarios, offline and free
uv run wbcal init                 # guided setup: Claude credentials, Google OAuth, calendar
uv run wbcal run --source webcam --dry-run   # show what would change
uv run wbcal run --source webcam             # keep your calendar in sync
```

Setup guides:
[Claude API](docs/setup/anthropic.md) ·
[Google Calendar](docs/setup/google-calendar.md) ·
[Calendar MCP server](docs/setup/mcp.md) ·
[Raspberry Pi](docs/setup/raspberry-pi.md)

## Docs

- [Behaviour spec](docs/spec.md)
- [Implementation plan](docs/implementation-plan.md)
- [How the board is read (flowchart)](docs/extraction.md)
- [Computer vision and synthetic boards](docs/vision.md)
- [Tooling research](docs/research/tooling.md)
- [Architecture decisions](docs/adr/)
- [Working rules](CLAUDE.md) and [contributing](CONTRIBUTING.md)

## License

MIT. See [LICENSE](LICENSE).
