from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from wbcal import __version__
from wbcal.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"wbcal {__version__}"


def test_no_args_shows_help() -> None:
    result = runner.invoke(app, [])
    assert "doctor" in result.output


def test_doctor_fresh_setup_warns_but_passes() -> None:
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0, result.output
    assert "[warn] claude credentials" in result.output
    assert "ant auth login" in result.output


def test_doctor_strict_fails_on_warnings() -> None:
    assert runner.invoke(app, ["doctor", "--strict"]).exit_code == 1


def test_doctor_fails_on_invalid_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WBCAL_SENSITIVITY", "extreme")
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "[FAIL] settings" in result.output
    assert "WBCAL_SENSITIVITY" in result.output


def test_doctor_all_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    Path(".env").write_text("WBCAL_CALENDAR_BACKEND=memory\n")
    # A video source: a webcam would be looked for in /dev, which CI machines don't have.
    monkeypatch.setenv("WBCAL_FRAME_SOURCE", "video")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    result = runner.invoke(app, ["doctor", "--strict"])
    assert result.exit_code == 0, result.output
    assert "All checks passed." in result.output
