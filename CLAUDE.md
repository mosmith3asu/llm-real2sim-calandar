# Working rules for this repository

These rules apply to every contributor, human or AI (Claude Code reads this file automatically).
`CONTRIBUTING.md` has the human-oriented version of the same workflow.

## What this project is

A Raspberry Pi camera watches a hand-drawn whiteboard calendar. When OpenCV detects a stable
change, the cropped board image goes to the Claude API, which returns a `WhiteboardReading`
(the custom contract in `src/wbcal/contract.py`). A deterministic diff engine compares it to the
events this app owns in Google Calendar and applies the changes. The plan is in
`docs/implementation-plan.md`; the product rules are in `docs/spec.md`; the extraction process
is in `docs/extraction.md`; tool choices are in `docs/research/tooling.md`. When code and
`docs/spec.md` disagree, the spec wins until it is changed in a PR.

## Architecture rules

1. **The LLM reads; code decides.** Claude only turns an image into a `WhiteboardReading`. Which
   events to create, update or delete is decided by the diff engine, never by a model.
2. **The contract is the boundary.** Everything downstream of the extractor consumes
   `WhiteboardReading`, never raw model text. Changing the contract means bumping
   `schema_version`, updating fixtures, and a note in the PR.
3. **Every external dependency sits behind a protocol with a fake.** `FrameSource`, `Extractor`,
   `CalendarBackend`. New integrations ship with their fake in the same PR.
4. **Only touch owned events.** Calendar writes are limited to events tagged
   `extendedProperties.private.wbcal = "1"` on the configured calendar.
5. **Automated, but guarded.** Writes need no human approval. Titles are tagged by code, never
   by the model: `[!] Unreadable Event` for unreadable items and `[?] <title>` for uncertain
   ones. Mass deletes or an empty reading wait for a second agreeing reading.
6. **Any board format, no board modifications.** Never require markers, stickers or a fixed
   layout. Layout and date alignment are Claude's job; checking the alignment is ours.
7. **No secrets in code, logs, fixtures or cassettes.** Credentials come from `.env`, the
   `ant auth login` profile, or files ignored by git. Cassettes scrub `Authorization` headers
   and tokens.

## Code standards

- Python 3.12+, `src/` layout, managed with `uv`. Add deps with `uv add`, never hand-edit pins.
- `ruff check`, `ruff format`, and `mypy --strict src/` must pass. Pre-commit runs them.
- Type every public function. Prefer dataclasses or Pydantic models over dicts across modules.
- Config lives in `wbcal.config.Settings` (pydantic-settings). No `os.environ` reads elsewhere.
- Logging via `structlog` with a `run_id`; log token usage and cost for every Claude call.
- Prompts live in `src/wbcal/prompts/` as versioned files, not inline strings.

## Claude API rules

- Two model tiers (spec M1-M3): `claude-haiku-5-5` reads first, `claude-opus-5-5` re-reads on
  escalation. Change models or thresholds only with an eval report that supports the change.
- Use structured outputs with `WhiteboardReading`: the schema goes in `output_config.format` via
  the SDK helper `messages.parse` uses, and the text is parsed with the SDK's `parse_response`
  after the `stop_reason` check (ADR 0006). No prefill, no "reply in JSON" instructions, no regex
  parsing of model text.
- Set `output_config.effort` explicitly per tier. Don't send `temperature`, `top_p`, `top_k` or
  `budget_tokens` (rejected on current models).
- Check `stop_reason` for `refusal` and `max_tokens` before using `parsed_output`.
- Keep the system prompt and examples byte-stable so prompt caching works; put the date
  context and image after the cached prefix.
- Don't add a retry loop around the SDK; it retries already. Catch typed errors most-specific
  first.

## Testing rules

- Default `pytest` run is offline, free and under ~60 s. It must never call Claude or Google.
- Markers: `unit`, `integration`, `live_llm`, `live_google`. Live markers are skipped unless
  `--run-live` is passed and credentials exist.
- Every bug fix gets a test that fails without the fix.
- New CV behaviour needs a synthetic scenario; new extraction behaviour needs a recorded fixture
  and an eval-set entry.
- Re-record fixtures with `wbcal eval --record` and say so in the PR (it costs money).

## Git and PR workflow

- Branch from `main`: `feat/...`, `fix/...`, `docs/...`, `chore/...`.
- Conventional Commits (`feat(cv): add stability window`). Small PRs, one concern each.
- PR description: what changed, why, how it was tested, and for any prompt/model change the eval
  numbers before and after.
- Squash-merge after CI is green. Never push directly to `main`.
- Significant design choices get an ADR in `docs/adr/` (copy `0000-template.md`).

## Cost and safety

- PR CI never spends API money. The live eval runs only from the manual `eval-live` workflow.
- Change detection exists to save credits: one Claude call per real edit. Its sensitivity is
  tunable (`WBCAL_SENSITIVITY`); changes to detector defaults need a `wbcal tune` comparison.
- Live loop limits: max one Claude call per `MIN_SECONDS_BETWEEN_CALLS`, max
  `MAX_CALLS_PER_DAY`, and the monthly dollar budget `WBCAL_MONTHLY_BUDGET_USD` (spec C4).
