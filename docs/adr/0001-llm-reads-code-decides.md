# 0001: The LLM reads the board; deterministic code decides calendar changes

- Status: accepted
- Date: 2026-12-07

## Context
We could give Claude calendar tools and let it decide which events to create, update and
delete. That is a flashy demo, but a misread board could delete real events, the behaviour is
hard to test, and every run would cost more tokens.

## Decision
Claude's only job is perception: image in, `WhiteboardReading` (structured output) out. A
deterministic diff engine compares that reading to the events this app owns and produces a
`ChangePlan` and applies it automatically. Code, not the model, tags uncertain items as
`[?] <title>` and unreadable ones as `[!] Unreadable Event`, so nothing is silently guessed or
dropped. Plans that would delete many events, or an empty reading over a non-empty calendar,
wait for a second agreeing reading before they are applied.

## Consequences
- The diff engine is fully unit- and property-testable without a model.
- Model quality is measured in one place (the extraction eval) instead of end to end.
- The calendar MCP server still exists, for the apply step and for ad-hoc use from MCP
  clients, but no model gets free rein over deletes.
