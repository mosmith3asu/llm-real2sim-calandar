from __future__ import annotations

import langsmith
import pytest
from langchain_core.tracers.langchain import LangChainTracer

from wbcal.config import Settings
from wbcal.pipeline import tracing_callbacks


def test_tracing_is_off_by_default() -> None:
    assert tracing_callbacks(Settings(_env_file=None)) == []


def test_tracing_needs_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    assert tracing_callbacks(Settings(_env_file=None)) == []


class OfflineClient:
    """Stands in for ``langsmith.Client`` so the test never reaches the network."""

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key


def test_tracing_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(langsmith, "Client", OfflineClient)
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2-test-not-real")
    monkeypatch.setenv("LANGSMITH_PROJECT", "wbcal-test")
    (tracer,) = tracing_callbacks(Settings(_env_file=None))
    assert isinstance(tracer, LangChainTracer)
    assert tracer.project_name == "wbcal-test"
    assert tracer.client.api_key == "lsv2-test-not-real"  # pragma: allowlist secret
