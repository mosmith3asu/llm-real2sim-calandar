"""``status.json``: what the live loop is doing, for ``wbcal status`` (spec O1).

The loop rewrites the file after every reading and every change in health, so the status is
available even when Google is unreachable and the warning event can't be written.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class LoopStatus:
    started_at: str
    calendar: str
    dry_run: bool = False
    updated_at: str = ""
    state: str = "starting"
    """``starting``, ``ok``, ``failing`` (failures below the warning threshold) or ``down``."""
    reason: str | None = None
    warning_error: str | None = None
    """Why the warning event could not be written, if it couldn't (Google unreachable)."""
    consecutive_failures: int = 0
    last_read_at: str | None = None
    last_read_trigger: str | None = None
    last_outcome: str | None = None
    last_summary: str | None = None
    reads: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, text: str) -> LoopStatus:
        data = json.loads(text)
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


def now_iso(now: dt.datetime) -> str:
    return now.isoformat(timespec="seconds")


def write_status(path: Path, status: LoopStatus) -> None:
    """Write atomically, so ``wbcal status`` never reads half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(status.to_json(), encoding="utf-8")
    tmp.replace(path)


def read_status(path: Path) -> LoopStatus | None:
    try:
        return LoopStatus.from_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
