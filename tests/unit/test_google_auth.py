"""Google sign-in: client file checks, saved tokens, scopes and the loopback flow (faked)."""

from __future__ import annotations

import datetime as dt
import json
import stat
import sys
from pathlib import Path
from typing import Any

import pytest
import requests
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials

from wbcal.calendar.google_auth import (
    SCOPES,
    GoogleAuthError,
    authorize,
    check_client_secrets,
    load_credentials,
    missing_scopes,
    save_token,
)
from wbcal.config import GoogleScopeMode, load_settings

APP = list(SCOPES[GoogleScopeMode.APP_CREATED])


def write_token(path: Path, scopes: list[str], *, expired: bool = False) -> None:
    expiry = dt.datetime.now(dt.UTC) + dt.timedelta(hours=-1 if expired else 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "token": "access",
                "refresh_token": "refresh",
                "client_id": "id.apps.googleusercontent.com",
                "client_secret": "not-a-real-secret",  # pragma: allowlist secret
                "token_uri": "https://oauth2.googleapis.com/token",
                "scopes": scopes,
                "expiry": expiry.replace(tzinfo=None).isoformat() + "Z",
            }
        )
    )


def test_client_secrets_must_be_a_desktop_client(tmp_path: Path) -> None:
    path = tmp_path / "credentials.json"
    with pytest.raises(GoogleAuthError, match="not found"):
        check_client_secrets(path)
    path.write_text('{"web": {}}')
    with pytest.raises(GoogleAuthError, match="Desktop app"):
        check_client_secrets(path)
    path.write_text("not json")
    with pytest.raises(GoogleAuthError, match="not an OAuth client file"):
        check_client_secrets(path)
    path.write_text('{"installed": {"client_id": "x"}}')
    check_client_secrets(path)


def test_not_signed_in_says_how() -> None:
    with pytest.raises(GoogleAuthError, match="wbcal auth google"):
        load_credentials(load_settings(env_file=None))


def test_a_token_for_the_wrong_scope_mode_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load_settings(env_file=None)
    write_token(settings.google_token_file, APP)
    monkeypatch.setenv("WBCAL_GOOGLE_SCOPE_MODE", "owned")
    owned = load_settings(env_file=None)
    assert missing_scopes(owned.google_token_file, owned.google_scope_mode)
    with pytest.raises(GoogleAuthError, match="--force"):
        load_credentials(owned)


def test_a_valid_token_loads_without_network() -> None:
    settings = load_settings(env_file=None)
    write_token(settings.google_token_file, APP)
    creds = load_credentials(settings)
    assert creds.valid
    assert creds.refresh_token == "refresh"


def test_an_expired_token_is_refreshed_and_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load_settings(env_file=None)
    write_token(settings.google_token_file, APP, expired=True)

    def refresh(self: Credentials, request: Any) -> None:
        self.token = "fresh"
        self.expiry = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)).replace(tzinfo=None)

    monkeypatch.setattr(Credentials, "refresh", refresh)
    creds = load_credentials(settings)
    assert creds.token == "fresh"
    assert json.loads(settings.google_token_file.read_text())["token"] == "fresh"


def test_a_refresh_closes_its_http_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: the refresh's requests.Session was left open (unclosed SSLSocket warning)."""
    settings = load_settings(env_file=None)
    write_token(settings.google_token_file, APP, expired=True)
    used: list[Any] = []

    def refresh(self: Credentials, request: Any) -> None:
        used.append(request)
        self.token = "fresh"
        self.expiry = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)).replace(tzinfo=None)

    monkeypatch.setattr(Credentials, "refresh", refresh)
    closed: list[bool] = []
    monkeypatch.setattr(requests.Session, "close", lambda self: closed.append(True))
    load_credentials(settings)
    assert len(used) == 1
    assert closed == [True]


def test_a_revoked_token_explains_the_testing_mode_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load_settings(env_file=None)
    write_token(settings.google_token_file, APP, expired=True)

    def refresh(self: Credentials, request: Any) -> None:
        raise RefreshError("invalid_grant: Token has been expired or revoked.")

    monkeypatch.setattr(Credentials, "refresh", refresh)
    with pytest.raises(GoogleAuthError, match="7 days"):
        load_credentials(settings)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_tokens_are_private_to_the_owner(tmp_path: Path) -> None:
    path = tmp_path / "secrets" / "token.json"
    path.parent.mkdir()
    path.write_text("{}")
    path.chmod(0o644)
    creds = Credentials(token="t", refresh_token="r", client_id="c", client_secret="s")
    save_token(creds, path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text())["refresh_token"] == "r"


class FakeFlow:
    def __init__(self, scopes: tuple[str, ...]) -> None:
        self.scopes = scopes
        self.kwargs: dict[str, Any] = {}

    def run_local_server(self, **kwargs: Any) -> Credentials:
        self.kwargs = kwargs
        return Credentials(
            token="t", refresh_token="r", client_id="c", client_secret="s", scopes=list(self.scopes)
        )


def test_authorize_runs_the_loopback_flow_and_saves_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WBCAL_GOOGLE_SCOPE_MODE", "owned")
    settings = load_settings(env_file=None)
    settings.google_client_secrets.parent.mkdir(parents=True)
    settings.google_client_secrets.write_text('{"installed": {"client_id": "x"}}')
    flows: list[FakeFlow] = []

    def factory(path: Path, scopes: tuple[str, ...]) -> FakeFlow:
        flows.append(FakeFlow(scopes))
        return flows[-1]

    authorize(settings, open_browser=False, port=8765, flow_factory=factory)
    (flow,) = flows
    assert flow.scopes == SCOPES[GoogleScopeMode.OWNED]
    assert flow.kwargs["port"] == 8765
    assert flow.kwargs["open_browser"] is False
    assert flow.kwargs["access_type"] == "offline"
    assert not missing_scopes(settings.google_token_file, GoogleScopeMode.OWNED)


def test_authorize_needs_the_client_file() -> None:
    with pytest.raises(GoogleAuthError, match="Desktop app"):
        authorize(load_settings(env_file=None), flow_factory=lambda p, s: None)
