"""Editing .env in place keeps comments, order and other values."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from wbcal.config import guess_timezone
from wbcal.envfile import quote, read_value, set_values


def test_set_values_replaces_in_place_and_appends_new_keys(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("# Google\nWBCAL_CALENDAR_ID=\n# keep me\nWBCAL_TIMEZONE=UTC\n")
    set_values(env, {"WBCAL_CALENDAR_ID": "abc@group.calendar.google.com", "NEW_KEY": "a b"})
    assert env.read_text() == (
        "# Google\nWBCAL_CALENDAR_ID=abc@group.calendar.google.com\n# keep me\n"
        'WBCAL_TIMEZONE=UTC\n\nNEW_KEY="a b"\n'
    )
    assert read_value(env, "WBCAL_CALENDAR_ID") == "abc@group.calendar.google.com"
    assert read_value(env, "NEW_KEY") == "a b"
    assert read_value(env, "MISSING") is None


def test_set_values_starts_from_the_template(tmp_path: Path) -> None:
    template = tmp_path / ".env.example"
    template.write_text("# comment\nWBCAL_TIMEZONE=America/Phoenix\n")
    env = tmp_path / ".env"
    set_values(env, {"WBCAL_TIMEZONE": "Europe/Berlin"}, template=template)
    assert env.read_text() == "# comment\nWBCAL_TIMEZONE=Europe/Berlin\n"
    assert template.read_text().endswith("America/Phoenix\n")


def test_commented_keys_are_not_replaced(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("# WBCAL_CALENDAR_ID=old\n")
    set_values(env, {"WBCAL_CALENDAR_ID": "new"})
    assert env.read_text() == "# WBCAL_CALENDAR_ID=old\n\nWBCAL_CALENDAR_ID=new\n"


def test_quote() -> None:
    assert quote("abc@group.calendar.google.com") == "abc@group.calendar.google.com"
    assert quote('say "hi"') == '"say \\"hi\\""'


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need admin rights on Windows")
def test_guess_timezone_reads_the_localtime_link(tmp_path: Path) -> None:
    zone = tmp_path / "usr" / "share" / "zoneinfo" / "Europe" / "Berlin"
    zone.parent.mkdir(parents=True)
    zone.write_text("")
    link = tmp_path / "localtime"
    link.symlink_to(zone)
    assert guess_timezone(link) == "Europe/Berlin"
    assert guess_timezone(tmp_path / "missing") == "America/Phoenix"
