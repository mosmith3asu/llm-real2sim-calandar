"""Heartbeat file, systemd notifications, metrics and ``wbcal report`` (Phase 6)."""

from __future__ import annotations

import datetime as dt
import json
import socket
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from wbcal.budget import LedgerEntry, Purpose
from wbcal.live.report import daily_stats, format_readings, format_table
from wbcal.live.service import (
    Heartbeat,
    ProcessSampler,
    SystemdNotifier,
    heartbeat_age,
    read_metrics,
    read_pulse,
)
from wbcal.pipeline.state import Outcome, RunResult

TZ = ZoneInfo("America/Phoenix")
START = dt.datetime(2026, 12, 9, 8, 0, tzinfo=TZ)

needs_unix = pytest.mark.skipif(
    not hasattr(socket, "AF_UNIX") or sys.platform == "win32", reason="needs Unix sockets"
)


class Mono:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class Recorder(SystemdNotifier):
    def __init__(self) -> None:
        super().__init__(None)
        self.sent: list[dict[str, str]] = []

    def notify(self, **fields: str) -> bool:
        self.sent.append(fields)
        return True


def result(outcome: Outcome = Outcome.APPLIED, created: int = 2) -> RunResult:
    return RunResult(
        run_id="r1",
        outcome=outcome,
        reason=None,
        error=None,
        plan={"creates": created, "updates": 0, "deletes": 1, "unchanged": 3},  # type: ignore[typeddict-item]
        applied={"created": created, "updated": 0, "deleted": 1, "missing": 0},
        model="claude-haiku-5-5",
        tier="fast",
        escalation_reasons=(),
        calls=1,
        cost_usd=0.0071,
    )


# ----------------------------------------------------------------------------- systemd


@needs_unix
def test_notifier_sends_datagrams_to_the_systemd_socket() -> None:
    with tempfile.TemporaryDirectory() as tmp:  # short path: Unix socket names are limited
        path = str(Path(tmp) / "n.sock")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as server:
            server.bind(path)
            notifier = SystemdNotifier(path)
            assert notifier.enabled
            assert notifier.notify(READY="1", STATUS="watching")
            assert server.recv(100) == b"READY=1\nSTATUS=watching"


@needs_unix
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="abstract sockets are Linux-only")
def test_notifier_supports_abstract_sockets() -> None:
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as server:
        server.bind("\0wbcal-test-notify")
        assert SystemdNotifier("@wbcal-test-notify").notify(WATCHDOG="1")
        assert server.recv(100) == b"WATCHDOG=1"


def test_notifier_without_systemd_does_nothing(tmp_path: Path) -> None:
    assert not SystemdNotifier(None).enabled
    assert not SystemdNotifier(None).notify(READY="1")


@needs_unix
def test_a_dead_socket_never_raises(tmp_path: Path) -> None:
    assert not SystemdNotifier(str(tmp_path / "gone.sock")).notify(READY="1")


# ----------------------------------------------------------------------------- sampler


def test_process_sampler_reports_cpu_share_and_memory() -> None:
    cpu, wall = [0.0], [0.0]
    sampler = ProcessSampler(cpu_time=lambda: cpu[0], wall=lambda: wall[0], rss_mb=lambda: 81.26)
    cpu[0], wall[0] = 3.0, 60.0
    assert sampler.sample() == (5.0, 81.3)
    assert sampler.sample() == (None, 81.3)  # no time passed


def test_default_memory_reading_works_or_is_unknown() -> None:
    _, rss = ProcessSampler().sample()
    assert rss is None or rss > 1


# ----------------------------------------------------------------------------- heartbeat


def make_heartbeat(tmp_path: Path, mono: Mono) -> tuple[Heartbeat, Recorder]:
    notifier = Recorder()
    cpu = [0.0]
    sampler = ProcessSampler(cpu_time=lambda: cpu[0], wall=mono, rss_mb=lambda: 120.0)
    beat = Heartbeat(
        tmp_path / "heartbeat.json",
        tmp_path / "metrics.jsonl",
        interval=60,
        sample_interval=3600,
        notifier=notifier,
        sampler=sampler,
        monotonic=mono,
        pid=42,
    )
    return beat, notifier


def test_heartbeat_is_written_on_its_interval_and_pings_the_watchdog(tmp_path: Path) -> None:
    mono = Mono()
    beat, notifier = make_heartbeat(tmp_path, mono)
    beat.ready("Whiteboard")
    assert notifier.sent[0]["READY"] == "1"
    now = START
    for _ in range(240):  # two minutes at 2 fps
        mono.t += 0.5
        now += dt.timedelta(seconds=0.5)
        beat.frame(now, detected=False)
    pings = [s for s in notifier.sent if s.get("WATCHDOG")]
    assert len(pings) == 2  # first frame, then once a minute
    pulse = read_pulse(tmp_path / "heartbeat.json")
    assert pulse is not None
    assert (pulse.pid, pulse.state, pulse.rss_mb) == (42, "ok", 120.0)
    assert pulse.fps == pytest.approx(2.0, abs=0.05)
    age = heartbeat_age(tmp_path / "heartbeat.json", now + dt.timedelta(seconds=10))
    assert age is not None
    assert 10 <= age.total_seconds() < 75
    beat.stopping()
    assert notifier.sent[-1] == {"STOPPING": "1"}


def test_hourly_samples_and_readings_go_to_the_metrics_file(tmp_path: Path) -> None:
    mono = Mono()
    beat, _ = make_heartbeat(tmp_path, mono)
    now = START
    for i in range(3600 * 2 + 2):  # a bit over two hours at 1 fps
        mono.t += 1
        now += dt.timedelta(seconds=1)
        beat.frame(now, detected=i == 10)
        if i == 20:
            beat.reading(now, "change", result())
    entries = list(read_metrics(tmp_path / "metrics.jsonl"))
    samples = [e for e in entries if e["kind"] == "sample"]
    readings = [e for e in entries if e["kind"] == "reading"]
    assert len(samples) == 2
    assert samples[0]["detections"] == 1 and samples[1]["detections"] == 0
    assert samples[0]["reads"] == 1
    assert samples[0]["fps"] == pytest.approx(1.0, abs=0.01)
    assert readings[0]["trigger"] == "change"
    assert readings[0]["applied"]["created"] == 2


def test_unwritable_files_never_stop_the_loop(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    beat = Heartbeat(blocker / "heartbeat.json", blocker / "metrics.jsonl", interval=1)
    beat.frame(START, detected=True)
    beat.reading(START, "change", result())


def test_bad_lines_in_metrics_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "metrics.jsonl"
    path.write_text('{"kind": "sample"}\nnot json\n[1]\n')
    assert list(read_metrics(path)) == [{"kind": "sample"}]
    assert list(read_metrics(tmp_path / "missing.jsonl")) == []
    assert heartbeat_age(tmp_path / "missing.json", START) is None


# ----------------------------------------------------------------------------- report


def metrics_lines() -> list[dict[str, object]]:
    day1 = START.replace(hour=10)
    day2 = day1 + dt.timedelta(days=1)
    return [
        {"kind": "sample", "at": day1.isoformat(), "seconds": 3600, "frames": 7200,
         "detections": 2, "reads": 1, "cpu_percent": 10.0, "rss_mb": 150.0},
        {"kind": "sample", "at": (day1 + dt.timedelta(hours=1)).isoformat(), "seconds": 3600,
         "frames": 7200, "detections": 0, "reads": 0, "cpu_percent": 20.0, "rss_mb": 170.0},
        {"kind": "reading", "at": day1.isoformat(), "trigger": "change", "outcome": "applied",
         "applied": {"created": 3, "updated": 1, "deleted": 0}, "cost_usd": 0.007},
        {"kind": "reading", "at": day2.isoformat(), "trigger": "daily", "outcome": "no_change",
         "applied": None, "cost_usd": 0.0},
        {"kind": "reading", "at": "garbage", "trigger": "change"},
    ]  # fmt: skip


def ledger_entries() -> list[LedgerEntry]:
    def entry(at: dt.datetime, cost: float, purpose: Purpose = Purpose.LIVE) -> LedgerEntry:
        return LedgerEntry(at, "claude-haiku-5-5", purpose, cost, 1, 1, 0, 0)

    noon = START.replace(hour=12)
    return [
        entry(noon, 0.007),
        entry(noon, 0.25),
        entry(noon, 1.0, Purpose.EVAL),  # evals are not part of the live numbers
        entry(noon + dt.timedelta(days=1), 0.006),
    ]


def test_daily_stats_join_metrics_and_the_ledger() -> None:
    first = START.date()
    rows = daily_stats(
        metrics_lines(), ledger_entries(), TZ, first=first, last=first + dt.timedelta(days=2)
    )
    assert [r.day for r in rows] == [first + dt.timedelta(days=i) for i in range(3)]
    d1, d2, d3 = rows
    assert (d1.fps, d1.cpu_percent, d1.peak_rss_mb) == (2.0, 15.0, 170.0)
    assert (d1.detections, d1.readings, d1.created, d1.updated) == (2, 1, 3, 1)
    assert (d1.calls, round(d1.cost_usd, 3)) == (2, 0.257)
    assert (d2.readings, d2.calls, d2.fps) == (1, 1, None)
    assert (d3.readings, d3.calls) == (0, 0)


def test_report_table_and_reading_list() -> None:
    first = START.date()
    rows = daily_stats(
        metrics_lines(), ledger_entries(), TZ, first=first, last=first + dt.timedelta(days=1)
    )
    table = format_table(rows)
    assert "| Wed 2026-12-09 | 2.0 | 2.00 | 15.0 | 170 | 2 | 1 | +3 ~1 -0 | 2 | $0.257 |" in table
    assert "**Total (2 days)**" in table
    assert "$0.263 ($0.132/day)" in table
    assert "Readings by trigger: change 1, daily 1." in table
    listing = format_readings(metrics_lines(), TZ, first)
    assert listing.splitlines()[0].startswith("Wed 12-09 10:00  change  applied   +3 ~1 -0")
    assert len(listing.splitlines()) == 2
    assert format_readings([], TZ, first) == "No readings in this period."


def test_report_rows_are_written_as_json_lines(tmp_path: Path) -> None:
    path = tmp_path / "m.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in metrics_lines()))
    assert len(list(read_metrics(path))) == 5
