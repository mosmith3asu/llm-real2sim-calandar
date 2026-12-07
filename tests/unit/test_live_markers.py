"""The default test run must never call paid or real-account APIs (CLAUDE.md)."""

from __future__ import annotations

import shutil

import pytest

from tests.conftest import REPO_ROOT

LIVE_TESTS = """
import pytest

@pytest.mark.live_llm
def test_claude():
    raise AssertionError("must not run without --run-live")

@pytest.mark.live_google
def test_google():
    raise AssertionError("must not run without --run-live")

def test_plain():
    pass
"""


@pytest.fixture
def suite(pytester: pytest.Pytester) -> pytest.Pytester:
    shutil.copy(REPO_ROOT / "tests" / "conftest.py", pytester.path / "conftest.py")
    shutil.copy(REPO_ROOT / "pyproject.toml", pytester.path / "pyproject.toml")
    (pytester.path / "tests").mkdir()
    (pytester.path / "tests" / "test_live.py").write_text(LIVE_TESTS)
    return pytester


def test_live_tests_skipped_by_default(suite: pytest.Pytester) -> None:
    result = suite.runpytest("-p", "no:cacheprovider")
    result.assert_outcomes(passed=1, skipped=2)


def test_live_tests_run_with_flag(suite: pytest.Pytester) -> None:
    result = suite.runpytest("-p", "no:cacheprovider", "--run-live")
    result.assert_outcomes(passed=1, failed=2)
