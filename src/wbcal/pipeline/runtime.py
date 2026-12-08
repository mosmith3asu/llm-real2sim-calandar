"""Run-time pieces of the pipeline: the SQLite checkpointer and optional tracing."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.sqlite import SqliteSaver

from wbcal.config import Settings
from wbcal.log import get_logger

log = get_logger(__name__)


@contextmanager
def sqlite_checkpointer(path: Path) -> Iterator[SqliteSaver]:
    """A SQLite checkpointer at ``path`` (created if missing), closed on exit.

    One file holds every checkpoint of the pipeline thread, so a crash or power cut resumes the
    interrupted run, and a held plan (S5) or the edit-tracking state (S3) survives a restart.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, check_same_thread=False)) as conn:
        saver = SqliteSaver(conn)
        saver.setup()
        yield saver


def tracing_callbacks(settings: Settings) -> list[BaseCallbackHandler]:
    """LangSmith tracing for each graph run, when ``LANGSMITH_TRACING=true`` and a key is set.

    Off by default. Traces hold board readings (event titles), so they are opt-in.
    """
    if not settings.langsmith_tracing:
        return []
    if settings.langsmith_api_key is None:
        log.warning("langsmith_tracing_needs_a_key", hint="set LANGSMITH_API_KEY")
        return []
    from langchain_core.tracers.langchain import LangChainTracer
    from langsmith import Client

    client = Client(api_key=settings.langsmith_api_key.get_secret_value())
    log.info("langsmith_tracing_on", project=settings.langsmith_project)
    return [LangChainTracer(project_name=settings.langsmith_project, client=client)]
