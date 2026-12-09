"""The Google Calendar backend (Calendar API v3) and calendar administration.

:class:`GoogleCalendarBackend` implements :class:`~wbcal.calendar.base.CalendarBackend` for one
calendar, the one in ``WBCAL_CALENDAR_ID``. It never filters by ownership (the diff engine and
the MCP server do that) and never touches another calendar.

How events map to the API:

- All-day events use ``{"date": ...}`` with an exclusive end, exactly like :class:`EventFields`.
  Timed events use ``{"dateTime": ..., "timeZone": WBCAL_TIMEZONE}``.
- Private properties go in ``extendedProperties.private`` (spec S4, ADR 0004).
- Updates are a ``PATCH`` of the fields the app owns (title, description, start, end and the
  ``wbcal*`` properties). Anything else the user set in Google (colour, reminders, guests,
  location) is kept when the board rewrites the event.

Requests that fail with 429, a 5xx, a rate-limit 403 or a network error are retried with
exponential backoff (``tenacity``); other failures become :class:`CalendarError` with a hint.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from types import TracebackType
from typing import TYPE_CHECKING, Any, Protocol, Self

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from wbcal.calendar.base import (
    HASH_PROP,
    KEY_PROP,
    OWNER_PROP,
    CalendarError,
    CalendarEvent,
    EventFields,
    EventNotFoundError,
)
from wbcal.log import get_logger

if TYPE_CHECKING:
    from google.auth.credentials import Credentials

log = get_logger(__name__)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
RATE_LIMIT_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})
PAGE_SIZE = 250
OUR_PROPS = (OWNER_PROP, KEY_PROP, HASH_PROP)
"""Private properties the app writes; an update clears any of them it does not set."""


class Request(Protocol):
    """A ``googleapiclient`` request object (``HttpRequest``)."""

    def execute(self) -> Any: ...


def build_service(credentials: Credentials | None = None, http: Any = None) -> Any:
    """A Calendar API v3 client from the discovery document bundled with the library.

    Pass ``credentials`` for real use, or ``http`` (an ``httplib2.Http``-like object) for tests.
    Building it makes no network call. httplib2 keeps its HTTPS connections open until told
    otherwise, so close the client with :func:`close_service` (or close the backend that owns it)
    when done; otherwise Python warns about an unclosed ``ssl.SSLSocket`` when it exits.
    """
    return build(
        "calendar",
        "v3",
        credentials=credentials,
        http=http,
        cache_discovery=False,
        static_discovery=True,
    )


def close_service(service: Any) -> None:
    """Close the HTTP connections of a client from :func:`build_service`. Safe to call twice."""
    close = getattr(service, "close", None)
    if callable(close):
        close()


class _Closing:
    """Context-manager support for objects that hold a Calendar API client."""

    _service: Any

    def close(self) -> None:
        """Close the client's HTTP connections. The object can't make API calls afterwards."""
        close_service(self._service)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


# ---------------------------------------------------------------------------- errors and retry


def _reason(exc: HttpError) -> str:
    try:
        details = json.loads(exc.content.decode("utf-8", "replace"))
        errors = details.get("error", {}).get("errors", [])
        if errors:
            return str(errors[0].get("reason", ""))
        return str(details.get("error", {}).get("status", ""))
    except (ValueError, AttributeError):
        return ""


def _status(exc: HttpError) -> int:
    return int(exc.resp.status)


def is_retryable(exc: BaseException) -> bool:
    """True for errors worth retrying: rate limits, server errors and network trouble."""
    if isinstance(exc, HttpError):
        status = _status(exc)
        return status in RETRY_STATUSES or (status == 403 and _reason(exc) in RATE_LIMIT_REASONS)
    return isinstance(exc, (TransportError, httplib2.HttpLib2Error, OSError))


def _log_retry(state: RetryCallState) -> None:
    outcome = state.outcome
    error = outcome.exception() if outcome is not None else None
    log.warning("google_retry", attempt=state.attempt_number, error=str(error)[:200])


@dataclass(frozen=True)
class RetryPolicy:
    """Backoff for Google API calls. Tests use ``RetryPolicy(max_wait=0)``."""

    attempts: int = 5
    initial_wait: float = 1.0
    max_wait: float = 30.0

    def retrying(self) -> Retrying:
        return Retrying(
            retry=retry_if_exception(is_retryable),
            stop=stop_after_attempt(self.attempts),
            wait=wait_exponential_jitter(
                multiplier=self.initial_wait if self.max_wait else 0,
                max=self.max_wait,
                jitter=1.0 if self.max_wait else 0,
            ),
            before_sleep=_log_retry,
            reraise=True,
        )


def describe_http_error(exc: HttpError, calendar_id: str | None = None) -> str:
    """A one-line explanation of a Google API error, with what to do about it."""
    status, reason = _status(exc), _reason(exc)
    where = f" calendar {calendar_id!r}" if calendar_id else ""
    if status == 401:
        return "Google rejected the sign-in (401). Run `wbcal auth google` again."
    if status == 403 and reason in {"insufficientPermissions", "forbidden", "accessNotConfigured"}:
        if reason == "accessNotConfigured":
            return (
                "the Google Calendar API is not enabled in your Cloud project. Enable it "
                "(docs/setup/google-calendar.md, step 1)."
            )
        return (
            f"no permission to write to{where} (403 {reason}). With the default scope the app "
            "can only use calendars it created: run `wbcal calendars create`, or set "
            "WBCAL_GOOGLE_SCOPE_MODE=owned and run `wbcal auth google --force`."
        )
    if status == 404:
        return (
            f"Google Calendar can't find{where} (404). Check WBCAL_CALENDAR_ID, or run "
            "`wbcal calendars create` / `wbcal calendars use`."
        )
    return f"Google Calendar API error {status} {reason}".rstrip() + f": {_message(exc)}"


def _message(exc: HttpError) -> str:
    try:
        return str(exc.error_details or exc.reason)[:200]
    except AttributeError:  # pragma: no cover - older client versions
        return str(exc)[:200]


class _Caller:
    """Runs requests with retries and turns failures into the app's error types."""

    def __init__(self, retry: RetryPolicy, calendar_id: str | None = None) -> None:
        self.retry = retry
        self.calendar_id = calendar_id

    def __call__(self, make: Callable[[], Request], *, event_id: str | None = None) -> Any:
        try:
            for attempt in self.retry.retrying():
                with attempt:
                    return make().execute()
        except HttpError as exc:
            if event_id is not None and _status(exc) in {404, 410}:
                raise EventNotFoundError(event_id) from exc
            raise CalendarError(describe_http_error(exc, self.calendar_id)) from exc
        except RefreshError as exc:
            msg = (
                "the Google sign-in has expired or was revoked "
                f"({exc.args[0] if exc.args else exc}). Run `wbcal auth google` again. "
                "If this happens every 7 days, publish the OAuth app "
                "(docs/setup/google-calendar.md, step 2)."
            )
            raise CalendarError(msg) from exc
        except (TransportError, httplib2.HttpLib2Error, OSError) as exc:
            msg = f"can't reach Google Calendar: {exc}"
            raise CalendarError(msg) from exc
        raise AssertionError("unreachable")  # pragma: no cover


# ---------------------------------------------------------------------------- event mapping


def _when(value: dt.date | dt.datetime, all_day: bool, tz_name: str) -> dict[str, str | None]:
    # Both keys are always sent: PATCH merges objects, so switching an event between all-day and
    # timed must clear the other key explicitly (JSON null).
    if all_day:
        return {"date": value.isoformat(), "dateTime": None, "timeZone": None}
    return {"date": None, "dateTime": value.isoformat(), "timeZone": tz_name}


def to_body(
    fields: EventFields, private: Mapping[str, str], tz_name: str, *, clear_missing: bool = False
) -> dict[str, Any]:
    """The API request body for an event. ``clear_missing`` nulls our unset private keys."""
    props: dict[str, str | None] = dict(private)
    if clear_missing:
        for key in OUR_PROPS:
            props.setdefault(key, None)
    return {
        "summary": fields.title,
        "description": fields.description,
        "start": _when(fields.start, fields.all_day, tz_name),
        "end": _when(fields.end, fields.all_day, tz_name),
        "extendedProperties": {"private": props},
    }


def _parse_when(value: Mapping[str, Any], tz: dt.tzinfo) -> dt.date | dt.datetime:
    if value.get("dateTime"):
        moment = dt.datetime.fromisoformat(str(value["dateTime"]))
        if moment.tzinfo is None:  # pragma: no cover - the API always sends an offset
            moment = moment.replace(tzinfo=tz)
        return moment.astimezone(tz)
    return dt.date.fromisoformat(str(value["date"]))


def from_item(item: Mapping[str, Any], tz: dt.tzinfo) -> CalendarEvent | None:
    """An API event resource as a :class:`CalendarEvent` (``None`` for a cancelled event)."""
    if item.get("status") == "cancelled":
        return None
    start = _parse_when(item.get("start", {}), tz)
    end = _parse_when(item.get("end", {}), tz)
    all_day = not isinstance(start, dt.datetime)
    if all_day and isinstance(end, dt.datetime):  # pragma: no cover - not produced by the API
        end = end.date()
    if end <= start:
        # Google allows zero-length events; EventFields does not. Treat them as one minute
        # (timed) or one day (all-day) long. Only matters for events the user made by hand.
        end = start + (dt.timedelta(minutes=1) if not all_day else dt.timedelta(days=1))
    private = item.get("extendedProperties", {}).get("private", {}) or {}
    fields = EventFields(
        title=str(item.get("summary", "")),
        start=start,
        end=end,
        all_day=all_day,
        description=str(item.get("description", "") or ""),
    )
    return CalendarEvent(
        id=str(item["id"]),
        fields=fields,
        private={str(k): str(v) for k, v in private.items() if v is not None},
    )


# ---------------------------------------------------------------------------- the backend


class GoogleCalendarBackend(_Closing):
    """``CalendarBackend`` for one Google calendar.

    It closes the API client it was given on :meth:`close` (or at the end of a ``with`` block).
    """

    def __init__(
        self,
        service: Any,
        calendar_id: str,
        tz_name: str,
        *,
        retry: RetryPolicy | None = None,
    ) -> None:
        from zoneinfo import ZoneInfo

        if not calendar_id:
            msg = "no calendar ID: set WBCAL_CALENDAR_ID (see `wbcal calendars --help`)"
            raise CalendarError(msg)
        self._service = service
        self._events = service.events()
        self.calendar_id = calendar_id
        self.tz_name = tz_name
        self.tz = ZoneInfo(tz_name)
        self._call = _Caller(retry or RetryPolicy(), calendar_id)

    def _midnight(self, day: dt.date) -> str:
        return dt.datetime.combine(day, dt.time(), self.tz).isoformat()

    def _list_request(
        self, start: dt.date, end: dt.date, token: str | None
    ) -> Callable[[], Request]:
        def make() -> Request:
            request: Request = self._events.list(
                calendarId=self.calendar_id,
                timeMin=self._midnight(start),
                timeMax=self._midnight(end),
                singleEvents=True,
                showDeleted=False,
                maxResults=PAGE_SIZE,
                pageToken=token,
            )
            return request

        return make

    def _pages(self, start: dt.date, end: dt.date) -> Iterator[Mapping[str, Any]]:
        token: str | None = None
        while True:
            page = self._call(self._list_request(start, end, token))
            yield from page.get("items", [])
            token = page.get("nextPageToken")
            if not token:
                return

    def list_events(self, start: dt.date, end: dt.date) -> list[CalendarEvent]:
        events = []
        for item in self._pages(start, end):
            event = from_item(item, self.tz)
            # timeMin/timeMax are instants; all-day events are placed in the calendar's own
            # timezone, so check the overlap again in ours.
            if event is not None and event.fields.overlaps(start, end):
                events.append(event)
        return events

    def get_event(self, event_id: str) -> CalendarEvent:
        item = self._call(
            lambda: self._events.get(calendarId=self.calendar_id, eventId=event_id),
            event_id=event_id,
        )
        event = from_item(item, self.tz)
        if event is None:
            raise EventNotFoundError(event_id)
        return event

    def create_event(self, fields: EventFields, private: Mapping[str, str]) -> CalendarEvent:
        body = to_body(fields, private, self.tz_name)
        item = self._call(lambda: self._events.insert(calendarId=self.calendar_id, body=body))
        created = from_item(item, self.tz)
        if created is None:  # pragma: no cover - a new event is never cancelled
            raise CalendarError("Google returned a cancelled event for a create")
        log.debug("google_create", event_id=created.id)
        return created

    def update_event(
        self, event_id: str, fields: EventFields, private: Mapping[str, str]
    ) -> CalendarEvent:
        # A deleted event can still be fetched (status "cancelled") and even patched, which
        # would quietly bring it back. Check first, so a user's delete stays a delete.
        self.get_event(event_id)
        body = to_body(fields, private, self.tz_name, clear_missing=True)
        item = self._call(
            lambda: self._events.patch(calendarId=self.calendar_id, eventId=event_id, body=body),
            event_id=event_id,
        )
        updated = from_item(item, self.tz)
        if updated is None:  # pragma: no cover - checked above
            raise EventNotFoundError(event_id)
        return updated

    def delete_event(self, event_id: str) -> None:
        self._call(
            lambda: self._events.delete(calendarId=self.calendar_id, eventId=event_id),
            event_id=event_id,
        )


# ---------------------------------------------------------------------------- calendars


@dataclass(frozen=True)
class CalendarInfo:
    """One calendar, as ``wbcal calendars`` shows it."""

    id: str
    name: str
    time_zone: str | None = None
    access_role: str | None = None
    """``owner``, ``writer``, ``reader`` or ``freeBusyReader`` (``None`` when unknown)."""
    primary: bool = False

    @property
    def writable(self) -> bool | None:
        """Whether the app could write events here (``None`` when the role is unknown)."""
        if self.access_role is None:
            return None
        return self.access_role == "owner"


class GoogleCalendars(_Closing):
    """Find, create and check calendars (``wbcal calendars``).

    With the default ``calendar.app.created`` scope Google lets the app create calendars and
    read the ones it created, but not list the user's other calendars; :meth:`list_all` needs the
    ``owned`` scope mode.
    """

    def __init__(self, service: Any, *, retry: RetryPolicy | None = None) -> None:
        self._service = service
        self._call = _Caller(retry or RetryPolicy())

    def get(self, calendar_id: str) -> CalendarInfo:
        try:
            item = self._call(
                lambda: self._service.calendars().get(calendarId=calendar_id),
                event_id=calendar_id,
            )
        except EventNotFoundError:
            msg = (
                f"calendar {calendar_id!r} was not found, or the app may not open it. With the "
                "default scope the app can only open calendars it created."
            )
            raise CalendarError(msg) from None
        return CalendarInfo(
            id=str(item["id"]), name=str(item.get("summary", "")), time_zone=item.get("timeZone")
        )

    def _calendar_list_request(self, token: str | None) -> Callable[[], Request]:
        def make() -> Request:
            request: Request = self._service.calendarList().list(
                pageToken=token, maxResults=PAGE_SIZE
            )
            return request

        return make

    def list_all(self) -> list[CalendarInfo]:
        calendars: list[CalendarInfo] = []
        token: str | None = None
        while True:
            page = self._call(self._calendar_list_request(token))
            for item in page.get("items", []):
                calendars.append(
                    CalendarInfo(
                        id=str(item["id"]),
                        name=str(item.get("summaryOverride") or item.get("summary", "")),
                        time_zone=item.get("timeZone"),
                        access_role=item.get("accessRole"),
                        primary=bool(item.get("primary", False)),
                    )
                )
            token = page.get("nextPageToken")
            if not token:
                return calendars

    def find(self, name: str) -> list[CalendarInfo]:
        """Calendars whose name matches ``name`` (case-insensitive)."""
        wanted = name.strip().casefold()
        return [c for c in self.list_all() if c.name.strip().casefold() == wanted]

    def create(self, name: str, tz_name: str, description: str = "") -> CalendarInfo:
        body = {"summary": name, "timeZone": tz_name, "description": description}
        item = self._call(lambda: self._service.calendars().insert(body=body))
        log.info("google_calendar_created", calendar_id=item["id"])
        return CalendarInfo(
            id=str(item["id"]),
            name=str(item.get("summary", name)),
            time_zone=item.get("timeZone"),
            access_role="owner",
        )

    def delete(self, calendar_id: str) -> None:
        """Delete a calendar the app created (used by the ``live_google`` tests)."""
        self._call(lambda: self._service.calendars().delete(calendarId=calendar_id))
