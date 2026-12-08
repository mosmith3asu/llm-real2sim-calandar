# Using the calendar MCP server from Claude Desktop or Claude Code

`wbcal-calendar-mcp` serves the whiteboard calendar as MCP tools. The sync pipeline uses the
same server internally; you can also connect any MCP client to it and ask questions such as
"what's on the whiteboard this week?" or "what would this reading change?".

The server only ever sees events wbcal created on the configured calendar. Your other events
are invisible to it and cannot be changed through it.

| Tool | What it does |
|---|---|
| `list_whiteboard_events(start, end)` | Whiteboard events covering `[start, end)` (dates as `YYYY-MM-DD`) |
| `get_whiteboard_event(event_id)` | One whiteboard event |
| `create_whiteboard_event(event)` | Create an event, always tagged as wbcal's |
| `update_whiteboard_event(event_id, event)` | Replace a whiteboard event's fields |
| `delete_whiteboard_event(event_id)` | Delete a whiteboard event |
| `preview_sync(reading)` | The changes a `WhiteboardReading` would make, without writing |

> Until Phase 5 adds Google Calendar, the server runs on the in-memory calendar
> (`WBCAL_CALENDAR_BACKEND=memory`), which starts empty each time. It is useful for trying the
> tools; it becomes your real whiteboard calendar once Google is configured.

## Claude Code

From the repository folder:

```bash
claude mcp add wbcal-calendar -- uv --directory "$PWD" run wbcal-calendar-mcp
```

## Claude Desktop

Add this to `claude_desktop_config.json` (Settings, Developer, Edit Config), with the absolute
path to your clone:

```json
{
  "mcpServers": {
    "wbcal-calendar": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/llm-real2sim-calendar", "run", "wbcal-calendar-mcp"]
    }
  }
}
```

The server reads the same `.env` as the rest of the app (calendar backend, calendar ID,
timezone), from the folder given to `--directory`.
