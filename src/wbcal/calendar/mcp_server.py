"""``wbcal-calendar-mcp``: the calendar as a small, safe set of MCP tools.

The server wraps one :class:`~wbcal.calendar.base.CalendarBackend` (the configured calendar) and
exposes only what the pipeline needs, so the same tools serve the LangGraph pipeline (through
``langchain-mcp-adapters``, see :mod:`wbcal.calendar.mcp_client`) and any MCP client such as
Claude Desktop or Claude Code ("what's on the whiteboard this week?").

Safety is enforced here as well as in the diff engine (spec S4):

- Every tool sees **owned events only**. Events without ``wbcal = "1"`` are never listed,
  returned, changed or deleted; to the tools they do not exist.
- ``create_whiteboard_event`` always writes the ownership tag, so nothing the server creates is
  untagged.
- ``preview_sync`` returns the diff for a reading without writing anything.

Times travel as ISO 8601 strings. All-day events use dates with an exclusive end (the Google
convention); timed events use datetimes with a UTC offset and are stored in the configured
timezone.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import BaseModel, ConfigDict, Field

from wbcal.calendar.base import (
    HASH_PROP,
    KEY_PROP,
    OWNER_PROP,
    OWNER_VALUE,
    CalendarBackend,
    CalendarEvent,
    EventFields,
    EventNotFoundError,
)
from wbcal.contract import WhiteboardReading
from wbcal.diff import plan_changes
from wbcal.log import get_logger
from wbcal.rules import ReadContext, RuleConfig, render_reading

log = get_logger(__name__)

SERVER_NAME = "wbcal-calendar"
NOT_FOUND = "not_found"
"""Prefix of the error text when an event does not exist or is not owned by wbcal."""
INVALID = "invalid"
"""Prefix of the error text when the event fields are not valid."""

INSTRUCTIONS = (
    "Events on the user's whiteboard calendar, synced from a hand-drawn whiteboard. Only events "
    "this app created are visible here; the user's other events are never shown or changed. "
    "Titles starting with '[?]' were read with low confidence; '[!] Unreadable Event' marks an "
    "item that could not be read. Use preview_sync to see what a board reading would change."
)


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class EventInput(_Model):
    """An event to write."""

    title: str = Field(min_length=1)
    start: str = Field(description="YYYY-MM-DD for all-day events, else an ISO datetime.")
    end: str = Field(description="Exclusive end: the day after the last day, or an ISO datetime.")
    all_day: bool
    description: str = ""
    key: str = Field(min_length=1, description="Stable identity of the board item (wbcal_key).")
    item_hash: str = Field(
        min_length=1, description="Fingerprint of the board item when written (wbcal_hash)."
    )

    @classmethod
    def of(cls, fields: EventFields, key: str, item_hash: str) -> EventInput:
        return cls(
            title=fields.title,
            start=fields.start.isoformat(),
            end=fields.end.isoformat(),
            all_day=fields.all_day,
            description=fields.description,
            key=key,
            item_hash=item_hash,
        )

    def fields(self, tz: dt.tzinfo) -> EventFields:
        return fields_from_iso(self.title, self.start, self.end, self.all_day, self.description, tz)


class EventRecord(_Model):
    """An event on the whiteboard calendar."""

    id: str
    title: str
    start: str
    end: str
    all_day: bool
    description: str
    key: str | None
    item_hash: str | None

    @classmethod
    def of(cls, event: CalendarEvent) -> EventRecord:
        f = event.fields
        return cls(
            id=event.id,
            title=f.title,
            start=f.start.isoformat(),
            end=f.end.isoformat(),
            all_day=f.all_day,
            description=f.description,
            key=event.key,
            item_hash=event.item_hash,
        )

    def to_event(self, tz: dt.tzinfo) -> CalendarEvent:
        private = {OWNER_PROP: OWNER_VALUE}
        if self.key is not None:
            private[KEY_PROP] = self.key
        if self.item_hash is not None:
            private[HASH_PROP] = self.item_hash
        fields = fields_from_iso(
            self.title, self.start, self.end, self.all_day, self.description, tz
        )
        return CalendarEvent(id=self.id, fields=fields, private=private)


class EventList(_Model):
    events: list[EventRecord]


class Deleted(_Model):
    id: str
    deleted: bool = True


class PlannedChange(_Model):
    action: str
    title: str
    start: str
    reason: str = ""


class SyncPreview(_Model):
    """What applying a reading would change. Nothing is written."""

    summary: str
    window_start: str | None
    window_end: str | None
    changes: list[PlannedChange]


def fields_from_iso(
    title: str, start: str, end: str, all_day: bool, description: str, tz: dt.tzinfo
) -> EventFields:
    """Build :class:`EventFields` from ISO strings (timed values are moved into ``tz``)."""
    if all_day:
        return EventFields(
            title, dt.date.fromisoformat(start), dt.date.fromisoformat(end), True, description
        )
    s, e = dt.datetime.fromisoformat(start), dt.datetime.fromisoformat(end)
    if s.tzinfo is None or e.tzinfo is None:
        msg = "timed events need a UTC offset, e.g. 2026-11-06T19:00:00-07:00"
        raise ValueError(msg)
    return EventFields(title, s.astimezone(tz), e.astimezone(tz), False, description)


def build_server(backend: CalendarBackend, rules: RuleConfig) -> FastMCP:
    """An MCP server over ``backend``. Owned events only (spec S4)."""
    server = FastMCP(SERVER_NAME, instructions=INSTRUCTIONS, log_level="WARNING")
    tz = rules.tz

    def owned(event_id: str) -> CalendarEvent:
        try:
            event = backend.get_event(event_id)
        except EventNotFoundError:
            event = None
        if event is None or not event.owned:
            # Unowned events are reported exactly like missing ones: they do not exist here.
            raise ToolError(f"{NOT_FOUND}: no whiteboard event with id {event_id!r}")
        return event

    def checked_fields(event: EventInput) -> EventFields:
        try:
            return event.fields(tz)
        except ValueError as exc:
            raise ToolError(f"{INVALID}: {exc}") from exc

    def private(event: EventInput) -> dict[str, str]:
        return {OWNER_PROP: OWNER_VALUE, KEY_PROP: event.key, HASH_PROP: event.item_hash}

    @server.tool()
    def list_whiteboard_events(
        start: Annotated[str, Field(description="First date, YYYY-MM-DD.")],
        end: Annotated[str, Field(description="Exclusive end date, YYYY-MM-DD.")],
    ) -> EventList:
        """List the whiteboard events that cover any date in [start, end)."""
        try:
            first, after = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
        except ValueError as exc:
            raise ToolError(f"{INVALID}: {exc}") from exc
        events = [e for e in backend.list_events(first, after) if e.owned]
        return EventList(events=[EventRecord.of(e) for e in events])

    @server.tool()
    def get_whiteboard_event(event_id: str) -> EventRecord:
        """Get one whiteboard event by its ID."""
        return EventRecord.of(owned(event_id))

    @server.tool()
    def create_whiteboard_event(event: EventInput) -> EventRecord:
        """Create an event on the whiteboard calendar. It is always tagged as owned by wbcal."""
        created = backend.create_event(checked_fields(event), private(event))
        log.debug("mcp_create", event_id=created.id, title=created.fields.title)
        return EventRecord.of(created)

    @server.tool()
    def update_whiteboard_event(event_id: str, event: EventInput) -> EventRecord:
        """Replace a whiteboard event's fields. Only events wbcal created can be changed."""
        owned(event_id)
        fields = checked_fields(event)
        try:
            updated = backend.update_event(event_id, fields, private(event))
        except EventNotFoundError as exc:
            raise ToolError(f"{NOT_FOUND}: {exc}") from exc
        log.debug("mcp_update", event_id=event_id, title=fields.title)
        return EventRecord.of(updated)

    @server.tool()
    def delete_whiteboard_event(event_id: str) -> Deleted:
        """Delete a whiteboard event. Only events wbcal created can be deleted."""
        owned(event_id)
        try:
            backend.delete_event(event_id)
        except EventNotFoundError as exc:
            raise ToolError(f"{NOT_FOUND}: {exc}") from exc
        log.debug("mcp_delete", event_id=event_id)
        return Deleted(id=event_id)

    @server.tool()
    def preview_sync(reading: WhiteboardReading) -> SyncPreview:
        """Show what a whiteboard reading would change on the calendar, without writing."""
        rendered = render_reading(reading, rules, ReadContext(model="preview", run_id=""))
        bounds = rendered.list_range()
        existing = [e for e in backend.list_events(*bounds) if e.owned] if bounds else []
        plan = plan_changes(rendered, existing)
        changes = [
            PlannedChange(
                action="create",
                title=c.desired.fields.title,
                start=c.desired.fields.start.isoformat(),
            )
            for c in plan.creates
        ]
        changes += [
            PlannedChange(
                action="update",
                title=u.fields.title,
                start=u.fields.start.isoformat(),
                reason=u.reason.value,
            )
            for u in plan.updates
        ]
        changes += [
            PlannedChange(
                action="delete", title=d.event.fields.title, start=d.event.fields.start.isoformat()
            )
            for d in plan.deletes
        ]
        return SyncPreview(
            summary=plan.summary(),
            window_start=bounds[0].isoformat() if bounds else None,
            window_end=bounds[1].isoformat() if bounds else None,
            changes=changes,
        )

    return server


def main() -> None:  # pragma: no cover - runs a stdio server until the client disconnects
    """``wbcal-calendar-mcp``: serve the configured calendar over stdio for MCP clients."""
    import sys

    from wbcal.calendar.factory import BackendUnavailableError, close_backend, open_backend
    from wbcal.config import load_settings

    settings = load_settings()
    try:
        backend = open_backend(settings)
    except BackendUnavailableError as exc:
        sys.stderr.write(f"wbcal-calendar-mcp: {exc}\n")
        raise SystemExit(2) from exc
    try:
        build_server(backend, RuleConfig.from_settings(settings)).run("stdio")
    finally:
        close_backend(backend)
