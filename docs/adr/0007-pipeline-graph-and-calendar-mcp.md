# 0007: The pipeline graph, its checkpoint and the calendar MCP server

- Status: accepted
- Date: 2026-12-08

## Context
Phase 4 wires the pieces from Phases 1-3 into one LangGraph `StateGraph` with a SQLite
checkpointer, and puts the calendar behind an MCP server that the graph uses through
`langchain-mcp-adapters` (ADR 0002). Four questions came up while building it.

1. The plan asks for a conditional edge for the date-alignment retry, but the two-tier
   `ClaudeExtractor` (Phase 3) already does the retry and the uncertain-ratio escalation, and the
   evals measure exactly that code.
2. Spec M2 also escalates when "the resulting plan trips the mass-delete guard". Only the
   calendar can tell, so the extractor cannot decide that alone.
3. What goes in the checkpoint, so a power cut resumes cleanly and the file stays readable.
4. The tooling research assumed `mcp` 2.x (`MCPServer`). `langchain-mcp-adapters` 0.3 requires
   `mcp>=1.24,<2`, so the resolver installs `mcp` 1.30, whose server class is `FastMCP`.

## Decision
- **Graph:** `extract -> plan -> guard -> apply -> record`, with three conditional edges:
  extraction failed (go to `record`, calendar untouched); the fast tier's plan trips the guard
  (go to `escalate`, which re-reads with the strong tier, then back to `plan`, at most once);
  the guard holds the plan (go to `record`). The alignment retry and the uncertain-ratio
  escalation stay inside `ClaudeExtractor`, so the live loop and the evals share one code path.
  `ClaudeExtractor.escalate()` is the new entry point for the guard-triggered re-read.
- **Checkpoint:** the state is plain JSON-like data: the reading as JSON, a plan summary, the
  photo's path and hash (not its bytes), plus two keys carried from run to run on the same
  thread: `pending` (a held plan, S5) and `last_written` (S3). Nothing is pickled. The `guard`
  and `apply` nodes reuse the plan made by `plan`; after a restart they plan again from the
  checkpointed reading. That is safe because the diff engine matches by key: whatever the
  interrupted run already wrote is "unchanged", so nothing is written twice and no new Claude
  call is made.
- **MCP tools mirror `CalendarBackend`:** `list_whiteboard_events`, `get_whiteboard_event`,
  `create_whiteboard_event`, `update_whiteboard_event`, `delete_whiteboard_event` (by event ID),
  plus `preview_sync(reading)`, which writes nothing. The research draft's `upsert_event(item)` /
  `delete_event(event_key)` would have moved matching logic into the server; keeping the tools
  ID-based leaves every decision in the diff engine (ADR 0001) and lets the unchanged
  `apply_plan` run over MCP. The server shows **owned events only**: unowned events are reported
  as "not found" by every tool, and every create is tagged `wbcal = "1"`.
- **Sync graph, async MCP:** the graph runs synchronously (simple on the Pi, `SqliteSaver`).
  `McpCalendarBackend` keeps the MCP client session on an `anyio` blocking portal and calls the
  LangChain tools through it.
- **Use `mcp` 1.x (`FastMCP`)** until `langchain-mcp-adapters` supports 2.x.

## Consequences
- Simulations exercise the real graph, extractor logic, diff, guard and MCP server, so the
  Phase 4 scenarios catch regressions anywhere in the chain for free.
- A held mass delete costs two strong-tier reads when the fast tier sees the same deletes twice
  (M2 escalates each time the plan trips the guard). Watch this in Phase 6 call counts.
- The MCP backend is an owned-only view, so it is not in the generic backend contract suite
  (which checks that unowned events are listed); it has its own tests.
- Moving to `mcp` 2.x later is a change to two modules (`mcp_server`, `mcp_client`).
