"""Structured logging with a per-run ID (CLAUDE.md: structlog with a ``run_id``)."""

from __future__ import annotations

import logging
import sys
import uuid

import structlog


def new_run_id() -> str:
    """Return a short, unique ID for one pipeline run or CLI invocation."""
    return uuid.uuid4().hex[:12]


def _stderr_logger(*_args: object) -> structlog.PrintLogger:
    return structlog.PrintLogger(file=sys.stderr)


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
        # Look up sys.stderr per logger, not once: test runners swap and close it.
        logger_factory=_stderr_logger,
        cache_logger_on_first_use=False,
    )


def bind_run_id(run_id: str | None = None) -> str:
    """Attach a run ID to every log line in this context and return it."""
    rid = run_id or new_run_id()
    structlog.contextvars.bind_contextvars(run_id=rid)
    return rid


def current_run_id() -> str:
    """The run ID bound by :func:`bind_run_id` in this context, or ``""``."""
    return str(structlog.contextvars.get_contextvars().get("run_id", ""))


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a logger; use module ``__name__`` as the name."""
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name)
    return logger
