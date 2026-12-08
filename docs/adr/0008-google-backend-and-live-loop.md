# 0008: The Google backend, its test double, and the live loop's operating rules

- Status: accepted
- Date: 2026-12-08

## Context
Phase 5 connects the real Google Calendar, lets the user pick the calendar, and adds the live
loop (`wbcal run`). The project is public, so setup has to work on other people's machines and
accounts with nothing shared. Several questions came up while building it.

1. The plan asked for vcrpy cassettes of the Google API. Recording needs a real account, which
   CI and cloud sessions don't have, and a cassette only replays the exact requests it saw.
2. How an update should treat fields the user changed in Google (colour, reminders, guests).
3. Spec O1's warning event is created by the app, so it would be an owned event on today's date,
   inside the sync window: the diff engine would delete it as "erased from the board".
4. `WBCAL_MIN_SECONDS_BETWEEN_CALLS` was checked before every Claude call. The alignment re-ask
   and the strong-tier re-read come seconds after the first call, so live escalation (M2) would
   always have been refused.
5. The S3 memory of what the app last wrote refers to event IDs on one calendar. After switching
   calendars, every board item would look "deleted by the user" and never be written.
6. With the default `calendar.app.created` scope, Google allows creating calendars but not
   listing the user's calendars (`calendarList.list` needs a calendar-list scope).

## Decision
- **Test double instead of cassettes.** `tests/google_fake.py` is an in-process fake of the
  Calendar API v3, plugged in as the `httplib2` transport of the real `googleapiclient` client,
  so request building and response parsing are the library's own. It models what matters:
  overlap filtering, paging, tombstones for deleted events (410 on a second delete), JSON
  merge-patch with `null`, scope limits, and injected 429/5xx. The backend contract suite runs on
  it in every CI run, and `tests/live/test_live_google.py` runs the same suite against the real
  API on a throwaway calendar (`--run-live`). `pytest-recording`/`vcrpy` are not added.
- **PATCH, not PUT.** Updates send only the fields the app owns (title, description, start,
  end, `wbcal*` properties), clearing the other start/end key with `null` when an event switches
  between all-day and timed. A board rewrite keeps the user's colour, reminders and guests.
  Before patching, the backend fetches the event: Google can patch a deleted event and quietly
  bring it back, which would undo a user's delete.
- **Retries** with `tenacity` (5 attempts, exponential backoff with jitter) on 429, 5xx,
  rate-limit 403s and network errors. Other errors become `CalendarError` with a hint (sign in
  again, enable the API, pick a calendar the app may write to).
- **The status event is tagged `wbcal = "status"`**, not `"1"`. It is invisible to the diff
  engine and the MCP tools; only `wbcal.live.health` creates, moves and deletes it.
- **Pacing is per reading.** The extractor checks only the budget before each call; the live
  loop checks the gap and the daily cap before starting a reading. A failed reading is tried at
  most 3 times; a held plan (S5) gets its confirming reading from a fresh frame after the gap.
- **One checkpoint thread per calendar** (`board:<calendar id>`), so switching calendars starts
  the S3 memory fresh and the new calendar receives the whole board.
- **Scope modes.** `app_created` (default) requests only `calendar.app.created`;
  `wbcal calendars create` makes the calendar and saves its ID. `owned` requests
  `calendar.events.owned` plus `calendar.calendarlist.readonly` so `wbcal calendars list/use`
  can find an existing calendar by name. Tokens are saved with owner-only permissions.
- **Dry run.** `wbcal run --dry-run` wraps the backend in `DryRunCalendar` (reads pass through,
  writes are recorded and printed) and works on a copy of the checkpoint file, so a dry run
  plans exactly like a real run and changes nothing.

## Consequences
- CI stays offline and free and still exercises the Google code path end to end. The fake can
  drift from Google; the live suite is the check, and should be run after Google API changes.
- `wbcal calendars list` shows only the configured calendar in the default scope mode; finding
  calendars by name needs the broader mode. The docs say so.
- A long camera or Google outage writes at most one warning event, moved day by day.
- Checkpoint pruning relies on the SQLite saver's table layout (`checkpoints`, `writes`); a
  LangGraph upgrade that changes it would surface in `test_live.py`.
