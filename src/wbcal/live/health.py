"""The failure warning in the calendar (spec O1).

After a persistent failure (``failures_before_warning`` failed readings in a row, a camera that
can't be opened, Google write errors, or straight away when the monthly budget is reached) the
app puts an all-day ``[!] Whiteboard sync is down`` event on today's date in the target calendar,
with the reason in its description, and deletes it once a reading succeeds again.

The event is tagged ``wbcal = "status"`` rather than ``"1"``, so the diff engine never mistakes
it for a board item (and never deletes it), and the MCP tools don't show it. If Google itself is
unreachable the warning can't be written; the reason then goes to the logs and ``wbcal status``.
"""

from __future__ import annotations

import contextlib
import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field

from wbcal.calendar.base import (
    OWNER_PROP,
    STATUS_VALUE,
    CalendarBackend,
    CalendarError,
    CalendarEvent,
    EventFields,
    EventNotFoundError,
)
from wbcal.log import get_logger

log = get_logger(__name__)

WARNING_TITLE = "[!] Whiteboard sync is down"
SEARCH_BACK_DAYS = 31
"""How far back to look for an old warning to clear (an outage longer than this is unlikely)."""
_ONE_DAY = dt.timedelta(days=1)


def _description(reason: str, since: dt.datetime) -> str:
    return (
        f"The whiteboard calendar sync has stopped working since {since:%Y-%m-%d %H:%M}.\n\n"
        f"Reason: {reason}\n\n"
        "Run `wbcal status` on the device for details. This event disappears by itself once "
        "the sync works again."
    )


@dataclass
class HealthMonitor:
    """Counts failures and shows or clears the warning event."""

    calendar: CalendarBackend
    clock: Callable[[], dt.datetime]
    failures_before_warning: int = 3
    consecutive_failures: int = 0
    reason: str | None = None
    down_since: dt.datetime | None = None
    warning_shown: bool | None = None
    """``None`` until known: a warning may be left over from before a restart."""
    last_error: str | None = field(default=None)
    """Why the warning could not be written or cleared, if it couldn't."""

    @property
    def down(self) -> bool:
        return self.consecutive_failures >= self.failures_before_warning

    def failure(self, reason: str, *, persistent: bool = False) -> None:
        """Count a failure. ``persistent`` failures (budget reached) warn straight away."""
        now = self.clock()
        self.consecutive_failures = max(
            self.consecutive_failures + 1, self.failures_before_warning if persistent else 0
        )
        if self.down_since is None:
            self.down_since = now
        self.reason = reason
        log.warning("sync_failure", reason=reason, consecutive=self.consecutive_failures)
        if self.down:
            self._show(reason, now)

    def success(self) -> None:
        """A reading worked: reset the count and clear any warning."""
        was_down = self.consecutive_failures > 0
        self.consecutive_failures = 0
        self.reason = None
        self.down_since = None
        if self.warning_shown is not False:
            self._clear()
        elif was_down:
            log.info("sync_recovered")

    # ------------------------------------------------------------------ calendar

    def _status_events(self, start: dt.date, end: dt.date) -> list[CalendarEvent]:
        return [
            e
            for e in self.calendar.list_events(start, end)
            if e.private.get(OWNER_PROP) == STATUS_VALUE
        ]

    def _show(self, reason: str, now: dt.datetime) -> None:
        today = now.date()
        description = _description(reason, self.down_since or now)
        fields = EventFields(WARNING_TITLE, today, today + _ONE_DAY, True, description)
        try:
            existing = self._status_events(
                today - dt.timedelta(days=SEARCH_BACK_DAYS), today + _ONE_DAY
            )
            current = [e for e in existing if e.fields.start_date == today]
            for old in existing:
                if old not in current[:1]:
                    self._delete(old)
            if not current:
                self.calendar.create_event(fields, {OWNER_PROP: STATUS_VALUE})
                log.warning("sync_down_warning_shown", reason=reason)
            elif current[0].fields != fields:
                self.calendar.update_event(current[0].id, fields, {OWNER_PROP: STATUS_VALUE})
            self.warning_shown = True
            self.last_error = None
        except CalendarError as exc:
            self.last_error = str(exc)
            log.error("sync_down_warning_not_written", reason=reason, error=str(exc))

    def _clear(self) -> None:
        today = self.clock().date()
        try:
            for event in self._status_events(
                today - dt.timedelta(days=SEARCH_BACK_DAYS), today + 2 * _ONE_DAY
            ):
                self._delete(event)
                log.info("sync_down_warning_cleared")
            self.warning_shown = False
            self.last_error = None
        except CalendarError as exc:
            self.last_error = str(exc)
            log.error("sync_down_warning_not_cleared", error=str(exc))

    def _delete(self, event: CalendarEvent) -> None:
        with contextlib.suppress(EventNotFoundError):
            self.calendar.delete_event(event.id)
