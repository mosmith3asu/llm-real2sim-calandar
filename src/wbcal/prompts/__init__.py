"""Versioned prompts (CLAUDE.md: prompts live here as files, not inline strings).

A prompt version names a system prompt file and its worked example. Changing either file's
text means a new version (``extract_v2``), so recorded fixtures and eval reports always say
which prompt produced them, and the cached prefix stays byte-identical within a version.
"""

from __future__ import annotations

import hashlib
from functools import cache
from importlib import resources

from wbcal.contract import WhiteboardReading

DEFAULT_PROMPT = "extract_v2"
EXAMPLE_SLOT = "{example}"


@cache
def system_prompt(version: str = DEFAULT_PROMPT) -> str:
    """The full system prompt for ``version``, with its worked example filled in.

    The example is validated against the contract on load, so a stale example fails loudly.
    """
    folder = resources.files(__package__)
    template = folder.joinpath(f"{version}.md").read_text(encoding="utf-8")
    example_file = folder.joinpath(f"{version}_example.json")
    if EXAMPLE_SLOT in template:
        example = WhiteboardReading.model_validate_json(example_file.read_text(encoding="utf-8"))
        template = template.replace(EXAMPLE_SLOT, example.model_dump_json())
    return template


def prompt_digest(version: str = DEFAULT_PROMPT) -> str:
    """Short hash of the rendered prompt, logged with every read."""
    return hashlib.sha256(system_prompt(version).encode()).hexdigest()[:12]
