"""``wbcal health``, ``report`` and ``capture``, and the Pi install files (Phase 6)."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from typer.testing import CliRunner

from wbcal.cli import app
from wbcal.config import FrameSourceKind, load_settings
from wbcal.doctor import Status, check_camera
from wbcal.live.service import Pulse

runner = CliRunner()
REPO_ROOT = Path(__file__).resolve().parents[2]


def write_pulse(age_seconds: float, state: str = "ok") -> None:
    settings = load_settings(env_file=None)
    at = dt.datetime.now(settings.tz) - dt.timedelta(seconds=age_seconds)
    pulse = Pulse(at.isoformat(timespec="seconds"), 1, 120, 0, 0, 2.0, 4.5, 160.0, state)
    settings.heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
    settings.heartbeat_path.write_text(pulse.to_json())


# ----------------------------------------------------------------------------- health


def test_health_without_a_heartbeat_fails() -> None:
    result = runner.invoke(app, ["health"])
    assert result.exit_code == 1
    assert "no heartbeat" in result.output


def test_health_with_a_fresh_heartbeat() -> None:
    write_pulse(30)
    result = runner.invoke(app, ["health"])
    assert result.exit_code == 0, result.output
    assert "healthy: heartbeat" in result.output
    assert "2.0 fps, CPU 4.5%, 160.0 MB" in result.output


def test_health_with_a_stale_heartbeat_fails() -> None:
    write_pulse(1000)
    result = runner.invoke(app, ["health"])
    assert result.exit_code == 1
    assert "older than 900s" in result.output
    assert runner.invoke(app, ["health", "--max-age", "2000"]).exit_code == 0


def test_health_fails_while_the_sync_is_down() -> None:
    write_pulse(5, state="down")
    result = runner.invoke(app, ["health"])
    assert result.exit_code == 1
    assert "wbcal status" in result.output


# ----------------------------------------------------------------------------- report


def test_report_before_any_metrics() -> None:
    result = runner.invoke(app, ["report", "--days", "2", "--readings"])
    assert result.exit_code == 0, result.output
    assert "No metrics yet" in result.output
    assert "**Total (2 days)**" in result.output
    assert "No readings in this period." in result.output


def test_report_reads_this_machines_metrics() -> None:
    settings = load_settings(env_file=None)
    now = dt.datetime.now(settings.tz)
    settings.metrics_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        {"kind": "sample", "at": now.isoformat(), "seconds": 3600, "frames": 7200,
         "detections": 1, "reads": 1, "cpu_percent": 6.0, "rss_mb": 180.0},
        {"kind": "reading", "at": now.isoformat(), "trigger": "change", "outcome": "applied",
         "applied": {"created": 1, "updated": 0, "deleted": 0}, "cost_usd": 0.007},
    ]  # fmt: skip
    settings.metrics_path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    result = runner.invoke(app, ["report", "--days", "1", "--readings"])
    assert result.exit_code == 0, result.output
    assert "| 1.0 | 2.00 | 6.0 | 180 | 1 | 1 | +1 ~0 -0 | 0 | $0.000 |" in result.output
    assert re.search(r"change\s+applied\s+\+1 ~0 -0", result.output)


# ----------------------------------------------------------------------------- capture


def photo_folder(tmp_path: Path, count: int) -> Path:
    folder = tmp_path / "frames"
    folder.mkdir()
    for i in range(count):
        cv2.imwrite(str(folder / f"{i:03d}.png"), np.full((24, 32, 3), i * 10, dtype=np.uint8))
    return folder


def test_capture_one_photo_after_the_warmup(tmp_path: Path) -> None:
    out = tmp_path / "board.jpg"
    result = runner.invoke(
        app, ["capture", str(out), "--source", str(photo_folder(tmp_path, 5)), "--warmup", "2"]
    )
    assert result.exit_code == 0, result.output
    assert "wbcal calibrate" in result.output
    image = cv2.imread(str(out))
    assert image is not None
    assert abs(int(image.mean()) - 20) <= 2  # the third frame


def test_capture_a_recording_for_tune(tmp_path: Path) -> None:
    out = tmp_path / "clip"
    folder = photo_folder(tmp_path, 10)
    result = runner.invoke(
        app, ["capture", str(out), "--source", str(folder), "--seconds", "4", "--warmup", "0"]
    )
    assert result.exit_code == 0, result.output
    assert len(list(out.glob("*.jpg"))) == 5  # frames at 0..4 s
    assert f"wbcal tune --source {out} --interval 0.5" in result.output


def test_capture_from_an_empty_source_fails(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    result = runner.invoke(app, ["capture", str(tmp_path / "x.jpg"), "--source", str(empty)])
    assert result.exit_code == 1
    assert "no frames" in result.output


def test_capture_reports_camera_errors(tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["capture", str(tmp_path / "x.jpg"), "--source", str(tmp_path / "nope.mp4")]
    )
    assert result.exit_code == 1
    assert "not found" in result.output


# ----------------------------------------------------------------------------- doctor


def test_doctor_checks_picamera2_only_for_the_pi_camera() -> None:
    settings = load_settings(env_file=None)
    assert check_camera(settings, platform="darwin") is None
    pi = settings.model_copy(update={"frame_source": FrameSourceKind.PICAMERA})
    missing = check_camera(pi, installed=lambda name: False)
    assert missing is not None and missing.status is Status.FAIL
    assert "python3-picamera2" in (missing.hint or "")
    ok = check_camera(pi, installed=lambda name: name == "picamera2")
    assert ok is not None and ok.status is Status.OK


# ----------------------------------------------------------------------------- install files


def render_unit(workdir: Path) -> str:
    template = (REPO_ROOT / "deploy/systemd/wbcal.service.in").read_text()
    return (
        template.replace("@USER@", "pi")
        .replace("@GROUP@", "pi")
        .replace("@WORKDIR@", str(workdir))
        .replace("@WATCHDOG@", "30min")
    )


def test_unit_template_has_the_essentials(tmp_path: Path) -> None:
    unit = render_unit(tmp_path)
    assert "@" not in re.sub(r"(?m)^#.*$", "", unit)
    for line in (
        "Type=notify",
        "Restart=always",
        "WatchdogSec=30min",
        "After=network-online.target time-sync.target",
        f"ExecStart={tmp_path}/.venv/bin/wbcal run",
        "Environment=WBCAL_LOG_FORMAT=json",
        "SupplementaryGroups=video",
    ):
        assert line in unit.splitlines(), line


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="needs systemd-analyze")
def test_unit_passes_systemd_analyze(tmp_path: Path) -> None:
    exe = tmp_path / ".venv/bin/wbcal"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    unit = tmp_path / "wbcal.service"
    unit.write_text(
        render_unit(tmp_path).replace("User=pi", "User=root").replace("Group=pi", "Group=root")
    )
    done = subprocess.run(  # noqa: S603
        ["systemd-analyze", "verify", str(unit)],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None, reason="needs bash")
def test_install_script_dry_run_changes_nothing(tmp_path: Path) -> None:
    script = REPO_ROOT / "scripts/install-pi.sh"
    assert os.access(script, os.X_OK), "install-pi.sh must be executable"
    done = subprocess.run(  # noqa: S603
        ["bash", str(script), "--dry-run", "--skip-os-check"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    assert done.returncode == 0, done.stderr
    out = done.stdout
    for expected in (
        "apt-get install -y --no-install-recommends python3-picamera2 v4l-utils",
        "==> Checking the camera",
        "venv --python /usr/bin/python3 --system-site-packages",
        "UV_PYTHON_PREFERENCE=only-system",
        "sync --locked --no-dev",
        "| Type=notify",
        "systemctl enable systemd-time-wait-sync.service",
        "systemctl enable wbcal.service",
    ):
        assert expected in out, expected
    assert f"| WorkingDirectory={REPO_ROOT}" in out
    assert not (tmp_path / "data").exists()
