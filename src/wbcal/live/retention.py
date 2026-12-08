"""Automatic clean-up of local data (spec O2).

Board photos (and with them the readings Claude made of them) are kept for
``WBCAL_KEEP_IMAGES_DAYS`` and then deleted. The pipeline's SQLite checkpoints hold the readings
too, so old checkpoints are dropped as well; the newest ones are kept because they carry the
state the next reading needs (a held plan, what the app last wrote). The history of applied
plans (``history.jsonl``) is plain text and is kept.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

from wbcal.log import get_logger

log = get_logger(__name__)

KEEP_CHECKPOINTS = 20
"""Checkpoints kept per pipeline thread: a few runs' worth, enough to resume and to debug."""


def prune_images(folder: Path, keep_days: int, now: dt.datetime) -> int:
    """Delete photos in ``folder`` last modified more than ``keep_days`` ago. Returns the count."""
    if not folder.is_dir():
        return 0
    cutoff = (now - dt.timedelta(days=keep_days)).timestamp()
    removed = 0
    for path in folder.iterdir():
        if path.is_file() and path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)
            removed += 1
    if removed:
        log.info("old_photos_deleted", count=removed, keep_days=keep_days)
    return removed


def prune_checkpoints(conn: sqlite3.Connection, keep_last: int = KEEP_CHECKPOINTS) -> int:
    """Keep the newest ``keep_last`` checkpoints of each thread. Returns the number deleted.

    LangGraph checkpoint IDs are time-ordered (UUID v6), so the newest sort last.
    """
    with conn:
        threads = [row[0] for row in conn.execute("SELECT DISTINCT thread_id FROM checkpoints")]
        removed = 0
        for thread in threads:
            cursor = conn.execute(
                """
                DELETE FROM checkpoints
                WHERE thread_id = ? AND checkpoint_id NOT IN (
                    SELECT checkpoint_id FROM checkpoints WHERE thread_id = ?
                    ORDER BY checkpoint_id DESC LIMIT ?
                )
                """,
                (thread, thread, keep_last),
            )
            removed += cursor.rowcount
            conn.execute(
                """
                DELETE FROM writes WHERE thread_id = ? AND checkpoint_id NOT IN (
                    SELECT checkpoint_id FROM checkpoints WHERE thread_id = ?
                )
                """,
                (thread, thread),
            )
    if removed:
        log.info("old_checkpoints_deleted", count=removed)
    return removed
