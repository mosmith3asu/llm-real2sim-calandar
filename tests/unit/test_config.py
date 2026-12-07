from __future__ import annotations

import re
import shutil
from datetime import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from tests.conftest import REPO_ROOT
from wbcal.config import (
    CalendarBackendKind,
    FrameSourceKind,
    GoogleScopeMode,
    Sensitivity,
    Settings,
    load_settings,
)


def test_defaults_match_spec() -> None:
    s = load_settings(env_file=None)
    assert s.model_fast == "claude-haiku-5-5"
    assert s.model_strong == "claude-opus-5-5"
    assert s.effort_fast == "medium"
    assert s.effort_strong == "high"
    assert s.monthly_budget_usd == 10
    assert s.escalate_uncertain_ratio == 0.2
    assert s.uncertain_below == 0.7
    assert s.default_duration_minutes == 60
    assert s.include_holiday_labels is False
    assert s.daily_read_time == time(12, 0)
    assert s.sensitivity is Sensitivity.MEDIUM
    assert s.calendar_backend is CalendarBackendKind.GOOGLE
    assert s.google_scope_mode is GoogleScopeMode.APP_CREATED
    assert s.confirm_deletes_above == 5
    assert s.min_seconds_between_calls == 120
    assert s.max_calls_per_day == 50
    assert s.keep_images_days == 30
    assert s.anthropic_api_key is None
    assert s.calendar_id is None


def test_env_example_loads_unchanged(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    shutil.copy(REPO_ROOT / ".env.example", env)
    s = load_settings(env)
    assert s.frame_source is FrameSourceKind.WEBCAM
    assert s.pixel_threshold is None
    assert s.board_crop is None
    assert s.anthropic_api_key is None


def test_every_env_example_key_is_a_setting() -> None:
    """Guards against .env.example and Settings drifting apart."""
    keys = re.findall(r"^([A-Z][A-Z0-9_]*)=", (REPO_ROOT / ".env.example").read_text(), re.M)
    assert keys, "no keys found in .env.example"
    known = set()
    for name, field in Settings.model_fields.items():
        alias = field.validation_alias
        known.add(alias if isinstance(alias, str) else f"WBCAL_{name.upper()}")
    assert sorted(set(keys) - known) == []


def test_env_vars_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WBCAL_SENSITIVITY", "high")
    monkeypatch.setenv("WBCAL_CALENDAR_BACKEND", "memory")
    monkeypatch.setenv("WBCAL_PIXEL_THRESHOLD", "25")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    s = load_settings(env_file=None)
    assert s.sensitivity is Sensitivity.HIGH
    assert s.calendar_backend is CalendarBackendKind.MEMORY
    assert s.pixel_threshold == 25
    assert s.anthropic_api_key is not None
    assert "sk-test-not-real" not in repr(s)


def test_blank_values_fall_back_to_defaults(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("WBCAL_SENSITIVITY=\nWBCAL_TIMEZONE=\n")
    s = load_settings(env)
    assert s.sensitivity is Sensitivity.MEDIUM
    assert s.timezone == "America/Phoenix"


@pytest.mark.parametrize(("raw", "expected"), [("12:00", time(12, 0)), ("7:05", time(7, 5))])
def test_daily_read_time_parses(monkeypatch: pytest.MonkeyPatch, raw: str, expected: time) -> None:
    monkeypatch.setenv("WBCAL_DAILY_READ_TIME", raw)
    assert load_settings(env_file=None).daily_read_time == expected


def test_daily_read_time_whitespace_disables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WBCAL_DAILY_READ_TIME", "  ")
    assert load_settings(env_file=None).daily_read_time is None


def test_board_crop_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WBCAL_BOARD_CROP", "10, 20, 640, 480")
    assert load_settings(env_file=None).board_crop == (10, 20, 640, 480)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("WBCAL_TIMEZONE", "Mars/Olympus_Mons"),
        ("WBCAL_SENSITIVITY", "extreme"),
        ("WBCAL_EFFORT_FAST", "turbo"),
        ("WBCAL_UNCERTAIN_BELOW", "1.5"),
        ("WBCAL_BOARD_CROP", "1,2,3"),
        ("WBCAL_BOARD_CROP", "0,0,0,10"),
        ("WBCAL_DAILY_READ_TIME", "noon"),
        ("WBCAL_DAILY_READ_TIME", "25:00"),
        ("WBCAL_PIXEL_THRESHOLD", "300"),
    ],
)
def test_invalid_values_are_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        load_settings(env_file=None)


def test_tz_property() -> None:
    assert load_settings(env_file=None).tz.key == "America/Phoenix"
