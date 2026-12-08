"""A ``CalendarBackend`` that talks to ``wbcal-calendar-mcp`` through LangChain MCP tools.

The pipeline's apply step reaches the calendar through the MCP server (ADR 0002), using the
tools that ``langchain-mcp-adapters`` loads from an MCP session. The pipeline itself is
synchronous, so the async MCP session runs on its own event loop in a background thread (an
``anyio`` blocking portal) and each backend method waits for its tool call.

Unlike other backends, this one only ever sees **owned** events: the server hides the rest
(spec S4). That is all the diff engine needs, since it ignores unowned events anyway.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any, TypeVar

from anyio.from_thread import BlockingPortal, start_blocking_portal
from langchain_core.tools import BaseTool, ToolException
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import BaseModel

from wbcal.calendar.base import (
    HASH_PROP,
    KEY_PROP,
    CalendarBackend,
    CalendarError,
    CalendarEvent,
    EventFields,
    EventNotFoundError,
)
from wbcal.calendar.mcp_server import (
    NOT_FOUND,
    Deleted,
    EventInput,
    EventList,
    EventRecord,
    build_server,
)
from wbcal.rules import RuleConfig

M = TypeVar("M", bound=BaseModel)

TOOL_NAMES = (
    "list_whiteboard_events",
    "get_whiteboard_event",
    "create_whiteboard_event",
    "update_whiteboard_event",
    "delete_whiteboard_event",
)


class McpCalendarError(CalendarError):
    """The MCP server refused a call for a reason other than a missing event."""


class McpCalendarBackend:
    """``CalendarBackend`` over the calendar MCP tools (owned events only)."""

    def __init__(self, portal: BlockingPortal, tools: Mapping[str, BaseTool], tz: dt.tzinfo):
        missing = [name for name in TOOL_NAMES if name not in tools]
        if missing:
            msg = f"the calendar MCP server lacks tools: {', '.join(missing)}"
            raise McpCalendarError(msg)
        self._portal = portal
        self._tools = dict(tools)
        self._tz = tz
        self.calls: list[str] = []
        """Names of the tools called, in order (for tests and tracing)."""

    def _call(self, name: str, args: dict[str, Any], model: type[M]) -> M:
        self.calls.append(name)
        tool = self._tools[name]
        try:
            content = self._portal.call(tool.ainvoke, args)
        except ToolException as exc:
            text = str(exc)
            if text.startswith(NOT_FOUND) or f"{NOT_FOUND}:" in text:
                raise EventNotFoundError(text) from exc
            raise McpCalendarError(f"{name}: {text}") from exc
        return model.model_validate(json.loads(_text_of(content)))

    def list_events(self, start: dt.date, end: dt.date) -> list[CalendarEvent]:
        args = {"start": start.isoformat(), "end": end.isoformat()}
        listed = self._call("list_whiteboard_events", args, EventList)
        return [record.to_event(self._tz) for record in listed.events]

    def get_event(self, event_id: str) -> CalendarEvent:
        record = self._call("get_whiteboard_event", {"event_id": event_id}, EventRecord)
        return record.to_event(self._tz)

    def create_event(self, fields: EventFields, private: Mapping[str, str]) -> CalendarEvent:
        args = {"event": _input(fields, private).model_dump()}
        return self._call("create_whiteboard_event", args, EventRecord).to_event(self._tz)

    def update_event(
        self, event_id: str, fields: EventFields, private: Mapping[str, str]
    ) -> CalendarEvent:
        args = {"event_id": event_id, "event": _input(fields, private).model_dump()}
        return self._call("update_whiteboard_event", args, EventRecord).to_event(self._tz)

    def delete_event(self, event_id: str) -> None:
        self._call("delete_whiteboard_event", {"event_id": event_id}, Deleted)


def _input(fields: EventFields, private: Mapping[str, str]) -> EventInput:
    key, item_hash = private.get(KEY_PROP), private.get(HASH_PROP)
    if not key or not item_hash:
        msg = "events written through the MCP server need a wbcal_key and wbcal_hash"
        raise McpCalendarError(msg)
    return EventInput.of(fields, key, item_hash)


def _text_of(content: object) -> str:
    """The text of a LangChain tool result: a string or a list of content blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = [b["text"] for b in content if isinstance(b, dict) and b.get("type") == "text"]
        texts += [b for b in content if isinstance(b, str)]
        if texts:
            return "".join(texts)
    msg = f"unexpected MCP tool result: {content!r}"
    raise McpCalendarError(msg)


@contextmanager
def connect_in_process(server: FastMCP, tz: dt.tzinfo) -> Iterator[McpCalendarBackend]:
    """Connect to ``server`` over in-memory streams and yield a backend using its tools."""
    with (
        start_blocking_portal() as portal,
        portal.wrap_async_context_manager(
            create_connected_server_and_client_session(server)
        ) as session,
    ):
        tools = portal.call(lambda: load_mcp_tools(session, handle_tool_errors=False))
        yield McpCalendarBackend(portal, {t.name: t for t in tools}, tz)


@contextmanager
def mcp_calendar(backend: CalendarBackend, rules: RuleConfig) -> Iterator[McpCalendarBackend]:
    """Serve ``backend`` with ``wbcal-calendar-mcp`` in-process and yield an MCP-backed view."""
    with connect_in_process(build_server(backend, rules), rules.tz) as client:
        yield client


def _assert_protocol(backend: McpCalendarBackend) -> CalendarBackend:  # pragma: no cover
    return backend
