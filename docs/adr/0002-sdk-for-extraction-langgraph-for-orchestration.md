# 0002: Anthropic SDK for extraction, LangGraph for orchestration

- Status: accepted
- Date: 2026-12-07

## Context
The project should show both raw API skill and framework fluency, without adding a framework
where it brings nothing.

## Decision
- The extract node calls the Anthropic Python SDK directly (`messages.parse` with the Pydantic
  contract), which keeps full control of structured outputs, prompt caching, effort, refusal
  handling and usage logging.
- LangGraph runs the pipeline as a `StateGraph`: typed state, conditional edges (date-alignment
  retry, mass-delete guard) and a SQLite checkpointer for crash recovery on the Pi.
- Calendar operations are exposed by our MCP server and loaded into the graph via
  `langchain-mcp-adapters`.

## Consequences
- Two layers to learn, but each is used for what it is good at.
- Swapping the extractor (e.g. to `ChatAnthropic`) is a one-node change if ever needed.
