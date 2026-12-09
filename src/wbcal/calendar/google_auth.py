"""Google sign-in for ``wbcal auth google`` (ADR 0003).

Each user creates their own OAuth client ("Desktop app") in Google Cloud and downloads it to
``WBCAL_GOOGLE_CLIENT_SECRETS``. ``wbcal auth google`` runs the loopback flow (a browser on this
machine, or one on a laptop through an SSH port forward) and stores the refresh token in
``WBCAL_GOOGLE_TOKEN_FILE``, readable by the owner only.

Scopes by ``WBCAL_GOOGLE_SCOPE_MODE``:

- ``app_created`` (default): ``calendar.app.created`` only. The app can create calendars and
  manage events on them, and nothing else. It can't even list your other calendars.
- ``owned``: ``calendar.events.owned`` (events on calendars you own) plus
  ``calendar.calendarlist.readonly`` (so ``wbcal calendars list`` / ``use "<name>"`` can find a
  calendar by name).
"""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from wbcal.config import GoogleScopeMode, Settings
from wbcal.log import get_logger

log = get_logger(__name__)

_BASE = "https://www.googleapis.com/auth/"
SCOPES: dict[GoogleScopeMode, tuple[str, ...]] = {
    GoogleScopeMode.APP_CREATED: (_BASE + "calendar.app.created",),
    GoogleScopeMode.OWNED: (
        _BASE + "calendar.events.owned",
        _BASE + "calendar.calendarlist.readonly",
    ),
}
GUIDE = "docs/setup/google-calendar.md"


class GoogleAuthError(RuntimeError):
    """Google sign-in is missing or unusable; the message says how to fix it."""


def scopes_for(mode: GoogleScopeMode) -> tuple[str, ...]:
    return SCOPES[mode]


def client_type(path: Path) -> str | None:
    """``installed`` for a Desktop app client, ``web`` for a web one, ``None`` if unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    for kind in ("installed", "web"):
        if kind in data:
            return kind
    return None


def check_client_secrets(path: Path) -> None:
    """Raise :class:`GoogleAuthError` unless ``path`` is a Desktop app OAuth client file."""
    if not path.is_file():
        msg = (
            f"{path} not found. Create a Desktop app OAuth client in Google Cloud and save its "
            f"JSON there ({GUIDE}, steps 1-3)."
        )
        raise GoogleAuthError(msg)
    kind = client_type(path)
    if kind == "web":
        msg = (
            f"{path} is a 'Web application' client. Create a 'Desktop app' client instead "
            f"({GUIDE}, step 3)."
        )
        raise GoogleAuthError(msg)
    if kind is None:
        msg = f"{path} is not an OAuth client file downloaded from Google Cloud ({GUIDE}, step 3)."
        raise GoogleAuthError(msg)


def token_scopes(path: Path) -> set[str] | None:
    """The scopes a saved token was granted (``None`` if the file is missing or unreadable)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    scopes = data.get("scopes") if isinstance(data, dict) else None
    if isinstance(scopes, str):
        return set(scopes.split())
    if isinstance(scopes, list):
        return {str(s) for s in scopes}
    return None


def missing_scopes(path: Path, mode: GoogleScopeMode) -> set[str]:
    """Scopes ``mode`` needs that the saved token lacks (all of them if there is no token)."""
    granted = token_scopes(path) or set()
    return set(scopes_for(mode)) - granted


def save_token(credentials: Credentials, path: Path) -> None:
    """Write the token readable by the owner only (it grants access to the calendar)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text: str = credentials.to_json()  # type: ignore[no-untyped-call]
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)  # also tightens a file that already existed


def load_credentials(settings: Settings, *, refresh: bool = True) -> Credentials:
    """The saved credentials, refreshed if needed. Raises :class:`GoogleAuthError` with a hint."""
    path = settings.google_token_file
    if not path.is_file():
        msg = f"not signed in to Google yet ({path} not found). Run `wbcal auth google`."
        raise GoogleAuthError(msg)
    missing = missing_scopes(path, settings.google_scope_mode)
    if missing:
        names = ", ".join(sorted(s.removeprefix(_BASE) for s in missing))
        msg = (
            f"the saved Google sign-in lacks {names}, which "
            f"WBCAL_GOOGLE_SCOPE_MODE={settings.google_scope_mode.value} needs. "
            "Run `wbcal auth google --force`."
        )
        raise GoogleAuthError(msg)
    try:
        creds: Credentials = Credentials.from_authorized_user_file(  # type: ignore[no-untyped-call]
            str(path)
        )
    except (ValueError, KeyError) as exc:
        msg = f"{path} is not a valid Google token ({exc}). Run `wbcal auth google --force`."
        raise GoogleAuthError(msg) from exc
    if refresh and not creds.valid:
        if not creds.refresh_token:
            msg = "the saved Google sign-in can't be renewed. Run `wbcal auth google --force`."
            raise GoogleAuthError(msg)
        try:
            request = Request()
            try:
                creds.refresh(request)  # type: ignore[no-untyped-call]
            finally:
                # The request owns a requests.Session that is otherwise left open, and Python
                # warns about its socket at exit.
                request.session.close()
        except RefreshError as exc:
            msg = (
                f"Google refused to renew the sign-in ({exc.args[0] if exc.args else exc}). "
                "Run `wbcal auth google --force`. If it expires every 7 days, your OAuth app is "
                f"in Testing: publish it ({GUIDE}, step 2)."
            )
            raise GoogleAuthError(msg) from exc
        except TransportError as exc:
            msg = f"can't reach Google to renew the sign-in: {exc}"
            raise GoogleAuthError(msg) from exc
        save_token(creds, path)
    return creds


FlowFactory = Callable[[Path, tuple[str, ...]], Any]


def _default_flow(client_secrets: Path, scopes: tuple[str, ...]) -> Any:
    from google_auth_oauthlib.flow import InstalledAppFlow

    return InstalledAppFlow.from_client_secrets_file(str(client_secrets), scopes=list(scopes))


def authorize(
    settings: Settings,
    *,
    open_browser: bool = True,
    port: int = 0,
    flow_factory: FlowFactory = _default_flow,
) -> Credentials:
    """Run the loopback OAuth flow and save the token. Blocks until the browser step is done.

    ``port=0`` picks a free port. Use a fixed port with an SSH forward on a headless machine.
    """
    check_client_secrets(settings.google_client_secrets)
    flow = flow_factory(settings.google_client_secrets, scopes_for(settings.google_scope_mode))
    creds = flow.run_local_server(
        host="localhost",
        port=port,
        open_browser=open_browser,
        authorization_prompt_message=(
            "Open this link in a browser to let wbcal use your calendar:\n{url}\n"
        ),
        success_message="wbcal is signed in. You can close this tab.",
        access_type="offline",
        prompt="consent",
    )
    if not isinstance(creds, Credentials):  # pragma: no cover - the flow returns user credentials
        msg = "Google sign-in did not return user credentials"
        raise GoogleAuthError(msg)
    save_token(creds, settings.google_token_file)
    log.info("google_signed_in", scope_mode=settings.google_scope_mode.value)
    return creds
