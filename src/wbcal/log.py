"""Structured logging with a per-run ID (CLAUDE.md: structlog with a ``run_id``)."""

from __future__ import annotations

import logging
import sys
import uuid

import structlog


def new_run_id() -> str:
    """Return a short, unique ID for one pipeline run or CLI invocation."""
    return uuid.uuid4().hex[:12]


def configure_logging(*, level: str = "INFO", json: bool = False) -> None:
    """Configure structlog once per process.

    ``json=True`` emits one JSON object per line (for journald on the Pi); otherwise logs are
    rendered for a terminal. Logs go to stderr so command output on stdout stays clean.
    """
    renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping()[level]),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
        cache_logger_on_first_use=False,
    )


def bind_run_id(run_id: str | None = None) -> str:
    """Attach a run ID to every log line in this context and return it."""
    rid = run_id or new_run_id()
    structlog.contextvars.bind_contextvars(run_id=rid)
    return rid


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a logger; use module ``__name__`` as the name."""
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name)
    return logger
