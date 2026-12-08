"""Shared pytest setup.

The default run is offline and free (CLAUDE.md, testing rules). Tests marked ``live_llm`` or
``live_google`` are skipped unless ``--run-live`` is passed. Tests without an explicit marker
under ``tests/unit`` are marked ``unit`` automatically.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]

LIVE_MARKERS = ("live_llm", "live_google")
REPO_ROOT = Path(__file__).resolve().parent.parent


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-live",
        action="store_true",
        default=False,
        help="Run live_llm / live_google tests (cost money or touch real accounts).",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    run_live = config.getoption("--run-live")
    skip_live = pytest.mark.skip(reason="live test: pass --run-live to run it")
    for item in items:
        if any(item.get_closest_marker(m) for m in LIVE_MARKERS):
            if not run_live:
                item.add_marker(skip_live)
        elif "tests/unit/" in item.nodeid and not item.get_closest_marker("integration"):
            item.add_marker(pytest.mark.unit)


@pytest.fixture(autouse=True)
def isolated_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, request: pytest.FixtureRequest
) -> Iterator[Path]:
    """Keep the developer's real config and credentials out of every test.

    Removes ``WBCAL_*``, ``ANTHROPIC_*`` and ``LANGSMITH_*`` variables, points HOME at an empty
    directory (so no ``ant auth login`` profile is found) and runs the test in ``tmp_path`` (so
    no ``.env`` is picked up). Live tests (only run with ``--run-live``) keep the credentials.
    """
    if any(request.node.get_closest_marker(m) for m in LIVE_MARKERS):
        monkeypatch.chdir(tmp_path)
        yield tmp_path
        return
    for name in list(os.environ):
        if name.startswith(("WBCAL_", "ANTHROPIC_", "LANGSMITH_")):
            monkeypatch.delenv(name)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(tmp_path)
    yield tmp_path
