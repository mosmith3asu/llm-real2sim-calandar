"""The calendar MCP server, through a real MCP session and the LangChain tools the graph uses."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterator

import anyio
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from tests.factories import CONFIG, TZ, all_day, board_event, reading, timed
from wbcal.calendar import (
    HASH_PROP,
    KEY_PROP,
    OWNER_PROP,
    CalendarBackend,
    EventNotFoundError,
    InMemoryCalendarBackend,
)
from wbcal.calendar.mcp_client import McpCalendarBackend, McpCalendarError, mcp_calendar
from wbcal.calendar.mcp_server import EventList, build_server

NOV6 = dt.date(2026, 11, 6)
NOV = (dt.date(2026, 11, 1), dt.date(2026, 12, 1))
TAGS = {OWNER_PROP: "1", KEY_PROP: "k1", HASH_PROP: "h1"}


@pytest.fixture
def memory() -> InMemoryCalendarBackend:
    return InMemoryCalendarBackend()


@pytest.fixture
def client(memory: InMemoryCalendarBackend) -> Iterator[McpCalendarBackend]:
    with mcp_calendar(memory, CONFIG) as backend:
        yield backend


def test_backend_implements_the_protocol(client: McpCalendarBackend) -> None:
    assert isinstance(client, CalendarBackend)


def test_tools_are_listed_with_descriptions(memory: InMemoryCalendarBackend) -> None:
    async def tools() -> dict[str, str]:
        async with create_connected_server_and_client_session(build_server(memory, CONFIG)) as s:
            listed = await s.list_tools()
            return {t.name: t.description or "" for t in listed.tools}

    names = anyio.run(tools)
    assert set(names) == {
        "list_whiteboard_events",
        "get_whiteboard_event",
        "create_whiteboard_event",
        "update_whiteboard_event",
        "delete_whiteboard_event",
        "preview_sync",
    }
    assert all(names.values())


def test_round_trip_all_day_and_timed(
    client: McpCalendarBackend, memory: InMemoryCalendarBackend
) -> None:
    trip = client.create_event(all_day("Camping", NOV6, days=3), TAGS)
    party = client.create_event(timed("Party", NOV6, 19), {**TAGS, KEY_PROP: "k2"})
    assert client.list_events(*NOV) == [trip, party]
    assert memory.events == [trip, party]
    assert party.fields.start == dt.datetime(2026, 11, 6, 19, tzinfo=TZ)
    assert client.get_event(trip.id) == trip

    moved = client.update_event(party.id, timed("Party", NOV6, 20), {**TAGS, KEY_PROP: "k2"})
    assert memory.get_event(party.id) == moved
    client.delete_event(trip.id)
    assert memory.events == [moved]


def test_created_events_are_always_tagged_as_owned(
    client: McpCalendarBackend, memory: InMemoryCalendarBackend
) -> None:
    created = client.create_event(
        all_day("x", NOV6), {OWNER_PROP: "0", KEY_PROP: "k", HASH_PROP: "h"}
    )
    assert created.owned
    assert memory.get_event(created.id).owned


def test_unowned_events_are_invisible_and_untouchable(
    client: McpCalendarBackend, memory: InMemoryCalendarBackend
) -> None:
    mine = memory.add_unowned(all_day("Dentist", NOV6))
    assert client.list_events(*NOV) == []
    with pytest.raises(EventNotFoundError):
        client.get_event(mine.id)
    with pytest.raises(EventNotFoundError):
        client.update_event(mine.id, all_day("Hacked", NOV6), TAGS)
    with pytest.raises(EventNotFoundError):
        client.delete_event(mine.id)
    assert memory.events == [mine]


def test_missing_events_raise(client: McpCalendarBackend) -> None:
    with pytest.raises(EventNotFoundError):
        client.delete_event("nope")
    with pytest.raises(EventNotFoundError):
        client.update_event("nope", all_day("x", NOV6), TAGS)


def test_writes_need_identity_tags(client: McpCalendarBackend) -> None:
    with pytest.raises(McpCalendarError, match="wbcal_key"):
        client.create_event(all_day("x", NOV6), {OWNER_PROP: "1"})


def test_invalid_input_is_reported(client: McpCalendarBackend) -> None:
    with pytest.raises(McpCalendarError, match="invalid"):
        client._call("list_whiteboard_events", {"start": "soon", "end": "x"}, EventList)


def test_preview_sync_writes_nothing(memory: InMemoryCalendarBackend) -> None:
    board = reading(
        [board_event("Mud run", dt.date(2026, 11, 7)), board_event("Vet", NOV6, time="1:30")]
    )
    stale = memory.create_event(all_day("Old", dt.date(2026, 11, 3)), TAGS)

    async def preview() -> dict[str, object]:
        async with create_connected_server_and_client_session(build_server(memory, CONFIG)) as s:
            result = await s.call_tool("preview_sync", {"reading": board.model_dump(mode="json")})
            assert not result.isError, result.content
            text = result.content[0].text  # type: ignore[union-attr]
            return json.loads(text)  # type: ignore[no-any-return]

    out = anyio.run(preview)
    assert out["summary"] == "2 to create, 0 to update, 1 to delete, 0 unchanged, 0 skipped"
    actions = sorted((c["action"], c["title"]) for c in out["changes"])  # type: ignore[attr-defined]
    assert actions == [("create", "Mud run"), ("create", "Vet"), ("delete", "Old")]
    assert memory.events == [stale]
