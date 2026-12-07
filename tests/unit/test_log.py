from __future__ import annotations

import json

import pytest
import structlog

from wbcal.log import bind_run_id, configure_logging, get_logger, new_run_id


def test_run_ids_are_unique_and_short() -> None:
    ids = {new_run_id() for _ in range(100)}
    assert len(ids) == 100
    assert all(len(i) == 12 for i in ids)


def test_json_logs_carry_run_id(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(json=True)
    structlog.contextvars.clear_contextvars()
    rid = bind_run_id()
    get_logger(__name__).info("hello", tokens=3)
    line = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert line["event"] == "hello"
    assert line["run_id"] == rid
    assert line["tokens"] == 3
    assert line["level"] == "info"
    structlog.contextvars.clear_contextvars()


def test_level_filters(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="WARNING", json=True)
    get_logger().info("quiet")
    assert capsys.readouterr().err == ""
