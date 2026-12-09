"""Running unattended: heartbeat file, systemd notifications and performance samples.

``wbcal run`` on a Raspberry Pi runs as the systemd service ``wbcal.service`` (or in Docker).
This module lets the outside world see that the loop is alive and how hard it works
(docs/implementation-plan.md, Phase 6; ADR 0009):

- **Heartbeat.** Every ``WBCAL_HEARTBEAT_SECONDS`` the loop rewrites ``heartbeat.json`` with
  the time, frame rate, CPU and memory. ``wbcal health`` (Docker's ``HEALTHCHECK``) fails when
  the file is stale. Writing it only every minute or so spares the Pi's SD card.
- **systemd.** With ``Type=notify`` the service tells systemd when it is ready and pings the
  watchdog with each heartbeat, so a loop stuck on a hung camera is restarted.
- **Metrics.** One line per reading and one sample per hour go to ``metrics.jsonl``, which
  ``wbcal report`` turns into the per-day numbers the README asks for (FPS, CPU, memory,
  detections, Claude calls, cost).

Nothing here may stop the loop: write and socket errors are logged and ignored.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import socket
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from wbcal.live.status import now_iso
from wbcal.log import get_logger
from wbcal.pipeline.state import RunResult

log = get_logger(__name__)

SAMPLE_SECONDS = 3600.0
"""How often a performance sample is appended to ``metrics.jsonl``."""


# ---------------------------------------------------------------------------- systemd


class SystemdNotifier:
    """``sd_notify`` without a C dependency: datagrams to ``$NOTIFY_SOCKET``.

    Without a socket (not started by systemd, or on Windows) every call does nothing.
    """

    def __init__(self, address: str | None) -> None:
        self.address = address if address and hasattr(socket, "AF_UNIX") else None

    @property
    def enabled(self) -> bool:
        return self.address is not None

    def notify(self, **fields: str) -> bool:
        """Send ``KEY=value`` lines, e.g. ``notify(READY="1")``. Returns whether it was sent."""
        if self.address is None:
            return False
        target = self.address
        if target.startswith("@"):
            target = "\0" + target[1:]  # abstract namespace socket
        payload = "\n".join(f"{key}={value}" for key, value in fields.items()).encode()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
                sock.connect(target)
                sock.sendall(payload)
        except OSError as exc:
            log.warning("systemd_notify_failed", error=str(exc))
            return False
        return True


# ---------------------------------------------------------------------------- process stats


def _rss_mb_linux(statm: Path = Path("/proc/self/statm")) -> float | None:
    try:
        resident_pages = int(statm.read_text(encoding="ascii").split()[1])
        page_size = os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        return None
    return resident_pages * page_size / 1_048_576


class ProcessSampler:
    """CPU use (percent of one core) between calls, and resident memory."""

    def __init__(
        self,
        *,
        cpu_time: Callable[[], float] = time.process_time,
        wall: Callable[[], float] = time.monotonic,
        rss_mb: Callable[[], float | None] = _rss_mb_linux,
    ) -> None:
        self.cpu_time = cpu_time
        self.wall = wall
        self.rss_mb = rss_mb
        self._cpu = cpu_time()
        self._wall = wall()

    def sample(self) -> tuple[float | None, float | None]:
        """``(cpu_percent, rss_mb)`` since the previous call."""
        cpu, wall = self.cpu_time(), self.wall()
        elapsed = wall - self._wall
        percent = (cpu - self._cpu) / elapsed * 100 if elapsed > 0 else None
        self._cpu, self._wall = cpu, wall
        rss = self.rss_mb()
        return (
            round(percent, 1) if percent is not None else None,
            round(rss, 1) if rss is not None else None,
        )


# ---------------------------------------------------------------------------- heartbeat


@dataclass
class Pulse:
    """What ``heartbeat.json`` holds."""

    at: str
    pid: int
    frames: int
    detections: int
    reads: int
    fps: float | None
    cpu_percent: float | None
    rss_mb: float | None
    state: str = "ok"

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, text: str) -> Pulse:
        data = json.loads(text)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


def read_pulse(path: Path) -> Pulse | None:
    try:
        return Pulse.from_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None


@dataclass
class _Window:
    wall: float
    frames: int = 0
    detections: int = 0
    reads: int = 0


class Heartbeat:
    """Called by the live loop on every frame and reading; acts on its own schedule."""

    def __init__(
        self,
        path: Path | None,
        metrics_path: Path | None,
        *,
        interval: float = 60.0,
        sample_interval: float = SAMPLE_SECONDS,
        notifier: SystemdNotifier | None = None,
        sampler: ProcessSampler | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        pid: int | None = None,
    ) -> None:
        self.path = path
        self.metrics_path = metrics_path
        self.interval = interval
        self.sample_interval = sample_interval
        self.notifier = notifier or SystemdNotifier(None)
        self.sampler = sampler or ProcessSampler()
        self.sample_sampler = ProcessSampler(
            cpu_time=self.sampler.cpu_time, wall=self.sampler.wall, rss_mb=self.sampler.rss_mb
        )
        self.monotonic = monotonic
        self.pid = os.getpid() if pid is None else pid
        start = monotonic()
        self._beat = _Window(start)
        self._sample = _Window(start)
        self._last_beat: float | None = None
        self.state = "ok"

    # ------------------------------------------------------------------ loop hooks

    def ready(self, calendar: str) -> None:
        """The loop is about to watch the board (systemd ``READY=1``)."""
        self.notifier.notify(READY="1", STATUS=f"watching the board; syncing to {calendar}")

    def stopping(self) -> None:
        self.notifier.notify(STOPPING="1")

    def frame(self, now: dt.datetime, *, detected: bool) -> None:
        for window in (self._beat, self._sample):
            window.frames += 1
            window.detections += detected
        mono = self.monotonic()
        if self._last_beat is None or mono - self._last_beat >= self.interval:
            self._pulse(now, mono)
        if mono - self._sample.wall >= self.sample_interval:
            self._append_sample(now, mono)

    def reading(self, now: dt.datetime, trigger: str, result: RunResult) -> None:
        for window in (self._beat, self._sample):
            window.reads += 1
        plan = dict(result.plan) if result.plan is not None else None
        self._append(
            {
                "kind": "reading",
                "at": now_iso(now),
                "run_id": result.run_id,
                "trigger": trigger,
                "outcome": result.outcome.value,
                "plan": plan,
                "applied": dict(result.applied) if result.applied is not None else None,
                "escalated": result.escalated,
                "calls": result.calls,
                "cost_usd": round(result.cost_usd, 6),
            }
        )

    # ------------------------------------------------------------------ internals

    def _pulse(self, now: dt.datetime, mono: float) -> None:
        window = self._beat
        elapsed = mono - window.wall
        cpu, rss = self.sampler.sample()
        pulse = Pulse(
            at=now_iso(now),
            pid=self.pid,
            frames=window.frames,
            detections=window.detections,
            reads=window.reads,
            fps=round(window.frames / elapsed, 2) if elapsed > 0 else None,
            cpu_percent=cpu,
            rss_mb=rss,
            state=self.state,
        )
        self._beat = _Window(mono)
        self._last_beat = mono
        if self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(pulse.to_json(), encoding="utf-8")
                tmp.replace(self.path)
            except OSError as exc:
                log.warning("heartbeat_not_written", error=str(exc))
        self.notifier.notify(WATCHDOG="1")

    def _append_sample(self, now: dt.datetime, mono: float) -> None:
        window = self._sample
        elapsed = mono - window.wall
        cpu, rss = self.sample_sampler.sample()
        self._append(
            {
                "kind": "sample",
                "at": now_iso(now),
                "seconds": round(elapsed, 1),
                "frames": window.frames,
                "detections": window.detections,
                "reads": window.reads,
                "fps": round(window.frames / elapsed, 2) if elapsed > 0 else None,
                "cpu_percent": cpu,
                "rss_mb": rss,
            }
        )
        self._sample = _Window(mono)

    def _append(self, entry: dict[str, Any]) -> None:
        if self.metrics_path is None:
            return
        try:
            self.metrics_path.parent.mkdir(parents=True, exist_ok=True)
            with self.metrics_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, sort_keys=True) + "\n")
        except OSError as exc:
            log.warning("metrics_not_written", error=str(exc))


def read_metrics(path: Path) -> Iterator[dict[str, Any]]:
    """Entries of ``metrics.jsonl``; unreadable lines are skipped."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield entry


def heartbeat_age(path: Path, now: dt.datetime) -> dt.timedelta | None:
    """How old the last heartbeat is, or ``None`` if there is none."""
    pulse = read_pulse(path)
    if pulse is None:
        return None
    try:
        at = dt.datetime.fromisoformat(pulse.at)
    except ValueError:
        return None
    return now - at
