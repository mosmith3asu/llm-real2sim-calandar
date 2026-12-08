"""An in-process fake of the Google Calendar API v3, served to ``googleapiclient`` as its HTTP.

It is a stand-in for ``httplib2.Http``: the real client library builds every request (URL,
query, JSON body) from the bundled discovery document and parses every response, so the tests
exercise :class:`wbcal.calendar.google.GoogleCalendarBackend` exactly as it talks to Google. The
fake keeps calendars and events in dicts and implements the parts of the API the app uses,
including the details that matter for correctness:

- ``events.list`` filters by ``timeMin``/``timeMax`` overlap, hides cancelled events, pages with
  ``maxResults``/``nextPageToken``;
- a deleted event stays fetchable with ``status: cancelled``; deleting it again gives 410;
- ``PATCH`` merges objects and ``null`` clears a key (so all-day <-> timed switches must clear
  the other key, as on the real API);
- ``calendarList.list`` and calendar access depend on the granted scope (``app_created`` can
  only see calendars it created, and can't list at all);
- ``faults`` queues error responses (429, 503, ...) to test retries.

The ``live_google`` tests run the same contract against the real API, so the fake can't drift
far without a test noticing.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo

import httplib2

PREFIX = "/calendar/v3/"


@dataclass
class FakeCalendar:
    id: str
    summary: str
    time_zone: str
    access_role: str = "owner"
    app_created: bool = True
    primary: bool = False
    events: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass
class Fault:
    status: int
    reason: str = "backendError"
    match: str = ""
    """Only fail requests whose ``METHOD path`` contains this text (empty: any request)."""


class FakeGoogleCalendarHttp:
    """``httplib2.Http`` stand-in. Pass to ``wbcal.calendar.google.build_service(http=...)``."""

    def __init__(self, *, scope_mode: str = "app_created", page_size: int | None = None) -> None:
        self.scope_mode = scope_mode
        self.page_size = page_size
        self.calendars: dict[str, FakeCalendar] = {}
        self.requests: list[str] = []
        self.faults: list[Fault] = []
        self.closes = 0
        """How many times the client closed its connections (``httplib2.Http.close``)."""
        self._ids = itertools.count(1)

    # ------------------------------------------------------------------ setup helpers

    def add_calendar(
        self,
        name: str,
        *,
        calendar_id: str | None = None,
        time_zone: str = "America/Phoenix",
        access_role: str = "owner",
        app_created: bool = True,
        primary: bool = False,
    ) -> FakeCalendar:
        cid = calendar_id or f"cal{next(self._ids)}@group.calendar.google.com"
        calendar = FakeCalendar(cid, name, time_zone, access_role, app_created, primary)
        self.calendars[cid] = calendar
        return calendar

    def fail_next(self, status: int, reason: str = "backendError", match: str = "") -> None:
        self.faults.append(Fault(status, reason, match))

    # ------------------------------------------------------------------ httplib2 interface

    def close(self) -> None:
        self.closes += 1

    def request(
        self,
        uri: str,
        method: str = "GET",
        body: str | bytes | None = None,
        headers: Mapping[str, str] | None = None,
        redirections: int = 5,
        connection_type: Any = None,
    ) -> tuple[httplib2.Response, bytes]:
        parsed = urlparse(uri)
        path = parsed.path
        query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
        self.requests.append(f"{method} {unquote(path)}")
        for fault in self.faults:
            if fault.match in f"{method} {unquote(path)}":
                self.faults.remove(fault)
                return self._error(fault.status, fault.reason)
        if isinstance(body, bytes):
            body = body.decode()
        payload = json.loads(body) if body else {}
        if not path.startswith(PREFIX):
            return self._error(404, "notFound")
        parts = [unquote(p) for p in path[len(PREFIX) :].split("/")]
        try:
            status, result = self._route(method, parts, query, payload)
        except _ApiError as exc:
            return self._error(exc.status, exc.reason)
        return self._json(status, result)

    # ------------------------------------------------------------------ routing

    def _route(
        self, method: str, parts: list[str], query: dict[str, str], payload: dict[str, Any]
    ) -> tuple[int, Any]:
        if parts == ["users", "me", "calendarList"] and method == "GET":
            return 200, self._calendar_list(query)
        if parts == ["calendars"] and method == "POST":
            return 200, self._create_calendar(payload)
        if len(parts) == 2 and parts[0] == "calendars":
            calendar = self._calendar(parts[1])
            if method == "GET":
                return 200, self._calendar_resource(calendar)
            if method == "DELETE":
                self._require_app_created(calendar)
                del self.calendars[calendar.id]
                return 204, None
        if len(parts) >= 3 and parts[0] == "calendars" and parts[2] == "events":
            calendar = self._calendar(parts[1])
            if len(parts) == 3:
                if method == "GET":
                    return 200, self._list_events(calendar, query)
                if method == "POST":
                    self._require_writable(calendar)
                    return 200, self._insert(calendar, payload)
            if len(parts) == 4:
                event = calendar.events.get(parts[3])
                if event is None:
                    raise _ApiError(404, "notFound")
                if method == "GET":
                    return 200, event
                self._require_writable(calendar)
                if method == "PATCH":
                    _merge(event, payload)
                    event["updated"] = _now()
                    return 200, event
                if method == "PUT":
                    payload.update(id=event["id"], status="confirmed")
                    calendar.events[event["id"]] = payload
                    return 200, payload
                if method == "DELETE":
                    if event.get("status") == "cancelled":
                        raise _ApiError(410, "deleted")
                    event["status"] = "cancelled"
                    return 204, None
        raise _ApiError(404, "notFound")

    # ------------------------------------------------------------------ calendars

    def _calendar(self, calendar_id: str) -> FakeCalendar:
        calendar = self.calendars.get(calendar_id)
        if calendar is None or (self.scope_mode == "app_created" and not calendar.app_created):
            raise _ApiError(404, "notFound")
        return calendar

    def _require_app_created(self, calendar: FakeCalendar) -> None:
        if not calendar.app_created:
            raise _ApiError(403, "insufficientPermissions")

    def _require_writable(self, calendar: FakeCalendar) -> None:
        if calendar.access_role != "owner":
            raise _ApiError(403, "insufficientPermissions")

    def _calendar_resource(self, calendar: FakeCalendar) -> dict[str, Any]:
        return {
            "kind": "calendar#calendar",
            "id": calendar.id,
            "summary": calendar.summary,
            "timeZone": calendar.time_zone,
        }

    def _calendar_list(self, query: dict[str, str]) -> dict[str, Any]:
        if self.scope_mode == "app_created":
            raise _ApiError(403, "insufficientPermissions")
        items = [
            {
                **self._calendar_resource(c),
                "accessRole": c.access_role,
                **({"primary": True} if c.primary else {}),
            }
            for c in self.calendars.values()
        ]
        return self._page(items, query)

    def _create_calendar(self, payload: dict[str, Any]) -> dict[str, Any]:
        calendar = self.add_calendar(
            payload["summary"], time_zone=payload.get("timeZone", "UTC"), app_created=True
        )
        return self._calendar_resource(calendar)

    # ------------------------------------------------------------------ events

    def _insert(self, calendar: FakeCalendar, payload: dict[str, Any]) -> dict[str, Any]:
        event = {k: v for k, v in payload.items() if v is not None}
        for key in ("start", "end"):
            event[key] = {k: v for k, v in event[key].items() if v is not None}
        props = event.get("extendedProperties", {}).get("private")
        if props is not None:
            event["extendedProperties"]["private"] = {
                k: v for k, v in props.items() if v is not None
            }
        event.update(id=f"evt{next(self._ids)}", status="confirmed", updated=_now())
        calendar.events[event["id"]] = event
        return event

    def _list_events(self, calendar: FakeCalendar, query: dict[str, str]) -> dict[str, Any]:
        tz = ZoneInfo(calendar.time_zone)
        lo = dt.datetime.fromisoformat(query["timeMin"]) if "timeMin" in query else None
        hi = dt.datetime.fromisoformat(query["timeMax"]) if "timeMax" in query else None
        show_deleted = query.get("showDeleted") == "true"
        items = []
        for event in calendar.events.values():
            if event.get("status") == "cancelled" and not show_deleted:
                continue
            start, end = _instant(event["start"], tz), _instant(event["end"], tz)
            if (hi is None or start < hi) and (lo is None or end > lo):
                items.append(event)
        return self._page(items, query)

    def _page(self, items: list[dict[str, Any]], query: dict[str, str]) -> dict[str, Any]:
        size = int(query.get("maxResults", 250))
        if self.page_size is not None:
            size = min(size, self.page_size)
        offset = int(query.get("pageToken", "0") or "0")
        page: dict[str, Any] = {"items": items[offset : offset + size]}
        if offset + size < len(items):
            page["nextPageToken"] = str(offset + size)
        return page

    # ------------------------------------------------------------------ responses

    @staticmethod
    def _json(status: int, result: Any) -> tuple[httplib2.Response, bytes]:
        content = b"" if result is None else json.dumps(result).encode()
        return httplib2.Response({"status": str(status), "content-type": "application/json"}), (
            content
        )

    @staticmethod
    def _error(status: int, reason: str) -> tuple[httplib2.Response, bytes]:
        body = {"error": {"code": status, "message": reason, "errors": [{"reason": reason}]}}
        return httplib2.Response({"status": str(status), "content-type": "application/json"}), (
            json.dumps(body).encode()
        )


class _ApiError(Exception):
    def __init__(self, status: int, reason: str) -> None:
        super().__init__(f"{status} {reason}")
        self.status = status
        self.reason = reason


def _merge(target: dict[str, Any], patch: Mapping[str, Any]) -> None:
    """JSON merge-patch: objects merge, ``null`` removes a key."""
    for key, value in patch.items():
        if value is None:
            target.pop(key, None)
        elif isinstance(value, dict) and isinstance(target.get(key), dict):
            _merge(target[key], value)
        else:
            target[key] = value.copy() if isinstance(value, dict) else value
            if isinstance(value, dict):
                target[key] = {k: v for k, v in value.items() if v is not None}
    if "start" in target and "date" in target["start"] and "dateTime" in target["start"]:
        raise _ApiError(400, "invalid: start has both date and dateTime")


def _instant(value: Mapping[str, str], tz: ZoneInfo) -> dt.datetime:
    if "dateTime" in value:
        return dt.datetime.fromisoformat(value["dateTime"])
    return dt.datetime.combine(dt.date.fromisoformat(value["date"]), dt.time(), tz)


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def fake_google_backend(
    *, page_size: int | None = 2, tz: str = "America/Phoenix"
) -> tuple[Any, FakeGoogleCalendarHttp, FakeCalendar]:
    """A ``GoogleCalendarBackend`` on a fresh fake API, with no waiting between retries."""
    from wbcal.calendar.google import GoogleCalendarBackend, RetryPolicy, build_service

    fake = FakeGoogleCalendarHttp(page_size=page_size)
    calendar = fake.add_calendar("Whiteboard", time_zone=tz)
    backend = GoogleCalendarBackend(
        build_service(http=fake), calendar.id, tz, retry=RetryPolicy(max_wait=0)
    )
    return backend, fake, calendar
