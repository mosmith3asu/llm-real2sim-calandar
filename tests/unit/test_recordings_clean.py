"""Committed recordings must hold no credentials (CLAUDE.md rule 7).

detect-secrets skips tests/data/recorded/ because digests and thinking signatures look like
secrets to it, so this test is the check for real ones.
"""

import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RECORDED = Path(__file__).resolve().parents[2] / "tests/data/recorded"
CREDENTIAL = re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}|Bearer\s+\S{8,}", re.IGNORECASE)
SECRET_KEYS = {"authorization", "x-api-key", "api_key", "headers", "cookie"}


def _keys(value: object) -> set[str]:
    if isinstance(value, dict):
        found = {str(k).lower() for k in value}
        for item in value.values():
            found |= _keys(item)
        return found
    if isinstance(value, list):
        return set().union(*(_keys(item) for item in value)) if value else set()
    return set()


def test_recordings_hold_no_credentials() -> None:
    files = sorted(RECORDED.rglob("*.json"))
    assert files, "expected committed recordings"
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not CREDENTIAL.search(text), f"credential-like text in {path.name}"
        assert not (_keys(json.loads(text)) & SECRET_KEYS), f"header-like key in {path.name}"
