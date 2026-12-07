"""Environment checks behind ``wbcal doctor``.

Each check returns a ``Check``. ``FAIL`` means the app cannot run as configured; ``WARN`` means
something is missing that a later step (a live run, Google sync) will need, with a hint on how
to fix it. Checks never call a network API and never print secret values.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pydantic import ValidationError

from wbcal.config import CalendarBackendKind, Settings, load_settings

MIN_PYTHON = (3, 12)


class Status(StrEnum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    status: Status
    detail: str
    hint: str | None = None


def check_python(version: Sequence[int] | None = None) -> Check:
    if version is None:
        version = tuple(sys.version_info[:3])
    found = ".".join(str(part) for part in version[:3])
    if tuple(version[:2]) >= MIN_PYTHON:
        return Check("python", Status.OK, f"Python {found}")
    need = ".".join(str(part) for part in MIN_PYTHON)
    return Check(
        "python",
        Status.FAIL,
        f"Python {found} is too old; {need}+ is required",
        hint="Run `uv sync`; uv downloads a suitable Python for you.",
    )


def check_env_file(env_file: Path | None) -> Check:
    if env_file is None:
        return Check("env file", Status.OK, "not used (settings from the environment only)")
    if env_file.is_file():
        return Check("env file", Status.OK, f"found {env_file}")
    return Check(
        "env file",
        Status.WARN,
        f"{env_file} not found; using defaults and environment variables",
        hint="Copy .env.example to .env and fill it in.",
    )


def check_anthropic(settings: Settings) -> Check:
    if settings.anthropic_api_key is not None:
        return Check("claude credentials", Status.OK, "ANTHROPIC_API_KEY is set")
    profile_dir = settings.anthropic_profile_dir
    if profile_dir.is_dir() and any(profile_dir.iterdir()):
        return Check("claude credentials", Status.OK, f"`ant auth login` profile in {profile_dir}")
    return Check(
        "claude credentials",
        Status.WARN,
        "no Claude credentials found (needed for live reads)",
        hint="Run `ant auth login`, or set ANTHROPIC_API_KEY. See docs/setup/anthropic.md.",
    )


def check_google(settings: Settings) -> list[Check]:
    if settings.calendar_backend is not CalendarBackendKind.GOOGLE:
        return [
            Check(
                "google calendar",
                Status.OK,
                f"skipped (WBCAL_CALENDAR_BACKEND={settings.calendar_backend.value})",
            )
        ]
    guide = "See docs/setup/google-calendar.md."
    checks: list[Check] = []
    if settings.google_client_secrets.is_file():
        checks.append(
            Check("google client secrets", Status.OK, f"found {settings.google_client_secrets}")
        )
    else:
        checks.append(
            Check(
                "google client secrets",
                Status.WARN,
                f"{settings.google_client_secrets} not found",
                hint=f"Download the OAuth client file (Desktop app) from Google Cloud. {guide}",
            )
        )
    if settings.google_token_file.is_file():
        checks.append(Check("google token", Status.OK, f"found {settings.google_token_file}"))
    else:
        checks.append(
            Check(
                "google token",
                Status.WARN,
                f"{settings.google_token_file} not found (not signed in yet)",
                hint=f"Sign in with `wbcal auth google` once it is available. {guide}",
            )
        )
    if settings.calendar_id:
        checks.append(Check("target calendar", Status.OK, "WBCAL_CALENDAR_ID is set"))
    else:
        checks.append(
            Check(
                "target calendar",
                Status.WARN,
                "WBCAL_CALENDAR_ID is not set",
                hint=f"Pick or create the calendar events are written to. {guide}",
            )
        )
    return checks


def _env_name(loc: tuple[int | str, ...]) -> str:
    """Map a validation error location to the environment variable the user sets."""
    if not loc:
        return "settings"
    field = Settings.model_fields.get(str(loc[0]))
    if field is not None and isinstance(field.validation_alias, str):
        return field.validation_alias
    prefix = Settings.model_config.get("env_prefix", "")
    return f"{prefix}{loc[0]}".upper()


def run_checks(env_file: Path | None = Path(".env")) -> list[Check]:
    """Run every check. Settings errors become one ``FAIL`` instead of an exception."""
    checks = [check_python(), check_env_file(env_file)]
    try:
        settings = load_settings(env_file)
    except ValidationError as exc:
        problems = "; ".join(f"{_env_name(err['loc'])}: {err['msg']}" for err in exc.errors())
        checks.append(
            Check(
                "settings",
                Status.FAIL,
                f"invalid configuration: {problems}",
                hint="Fix the values above in .env (see .env.example for the allowed values).",
            )
        )
        return checks
    checks.append(Check("settings", Status.OK, "configuration is valid"))
    checks.append(check_anthropic(settings))
    checks.extend(check_google(settings))
    return checks


def worst(checks: Sequence[Check]) -> Status:
    """The most severe status in ``checks``."""
    statuses = {c.status for c in checks}
    for status in (Status.FAIL, Status.WARN):
        if status in statuses:
            return status
    return Status.OK
