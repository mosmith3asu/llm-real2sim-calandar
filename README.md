# llm-real2sim-calandar

**Keep Google Calendar in sync with a hand-drawn whiteboard calendar.** A Raspberry Pi camera
watches the board; when OpenCV sees a real change, Claude reads the board into a typed contract,
and a deterministic diff engine updates Google Calendar.

> **Status:** planning. See the [implementation plan](docs/implementation-plan.md). Commands
> below describe the target interface and are built phase by phase.

```mermaid
flowchart LR
    A[Camera] -->|stable change| B[OpenCV<br/>rectify + detect]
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
- **Agent tooling:** a LangGraph pipeline with checkpointing and human-in-the-loop approval, and
  an MCP server for calendar operations that also works from Claude Desktop or Claude Code.
- **Computer vision:** ArUco rectification and change detection that ignores passers-by.
- **Simulation-first engineering:** every external dependency (camera, model, calendar) has a
  fake, so the whole pipeline runs and is tested on a laptop with no hardware or network.
- **Production hygiene:** uv, ruff, mypy, pytest + hypothesis, pre-commit, GitHub Actions,
  Docker, least-privilege OAuth, dry-run by default.

## Quick start (target)

```bash
git clone https://github.com/mosmith3asu/llm-real2sim-calandar && cd llm-real2sim-calandar
uv sync
uv run pytest                     # offline, no credentials needed
uv run wbcal simulate scenarios/week_edits.yaml   # full pipeline, all virtual
uv run wbcal init                 # guided setup: Claude credentials, Google OAuth, calendar
uv run wbcal run --source webcam  # dry run against your real calendar
uv run wbcal run --source webcam --apply
```

Setup guides:
[Claude API](docs/setup/anthropic.md) ·
[Google Calendar](docs/setup/google-calendar.md) ·
[Raspberry Pi](docs/setup/raspberry-pi.md)

## Docs

- [Implementation plan](docs/implementation-plan.md)
- [Tooling research](docs/research/tooling.md)
- [Architecture decisions](docs/adr/)
- [Working rules](CLAUDE.md) and [contributing](CONTRIBUTING.md)

## License

MIT. See [LICENSE](LICENSE).
