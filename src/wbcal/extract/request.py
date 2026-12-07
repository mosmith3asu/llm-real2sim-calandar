"""Build the Claude request for one board read (docs/extraction.md, step 2).

The request is laid out so its first part is byte-identical on every call and gets cached: the
system prompt (with its worked example) carries the cache breakpoint. Today's date, the timezone,
the image and any alignment feedback come after it.

Structured outputs: the ``WhiteboardReading`` JSON Schema goes in ``output_config.format``,
transformed by the SDK's own helper exactly as ``client.messages.parse`` does. The extractor then
parses the text with the SDK's ``parse_response`` *after* checking ``stop_reason``.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from functools import cache
from typing import Any

from anthropic.lib._parse._transform import transformed_json_schema
from pydantic import TypeAdapter

from wbcal.config import Effort
from wbcal.contract import SCHEMA_VERSION, WhiteboardReading
from wbcal.extract.image import BoardImage
from wbcal.prompts import DEFAULT_PROMPT, prompt_digest, system_prompt

MAX_TOKENS = 32_000
"""Room for adaptive thinking plus a large board's JSON. Requests are streamed, so a high cap
does not risk an HTTP timeout; ``stop_reason == "max_tokens"`` is still handled."""


@cache
def output_schema() -> dict[str, Any]:
    """The contract as the JSON Schema structured outputs accepts."""
    return transformed_json_schema(TypeAdapter(WhiteboardReading))


@cache
def schema_digest() -> str:
    text = json.dumps(output_schema(), sort_keys=True)
    return hashlib.sha256(f"{SCHEMA_VERSION}:{text}".encode()).hexdigest()[:12]


def date_context(today: dt.date, timezone: str) -> str:
    return (
        f"Today is {today.isoformat()} ({today.strftime('%A')}). "
        f"Timezone: {timezone}. Read the whiteboard calendar in this photo."
    )


@dataclass(frozen=True)
class ClaudeRequest:
    """Everything that determines one call. Two equal requests get the same answer key."""

    model: str
    effort: Effort
    image: BoardImage
    today: dt.date
    timezone: str
    prompt_version: str = DEFAULT_PROMPT
    feedback: str | None = None
    """Alignment mismatches from the previous attempt, for the one retry."""
    sample: int = 0
    """Repeat number, so repeated reads of one board (agreement evals) get their own fixture."""
    max_tokens: int = MAX_TOKENS

    @property
    def key(self) -> str:
        """Stable identity of the request: the fixture key and the batch ``custom_id``."""
        parts = {
            "model": self.model,
            "effort": self.effort,
            "max_tokens": self.max_tokens,
            "prompt": f"{self.prompt_version}:{prompt_digest(self.prompt_version)}",
            "schema": schema_digest(),
            "image": self.image.sha256,
            "today": self.today.isoformat(),
            "timezone": self.timezone,
            "feedback": self.feedback or "",
            "sample": self.sample,
        }
        return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()

    def describe(self) -> dict[str, Any]:
        """A secret-free summary stored next to each recorded response."""
        return {
            "model": self.model,
            "effort": self.effort,
            "max_tokens": self.max_tokens,
            "prompt_version": self.prompt_version,
            "prompt_digest": prompt_digest(self.prompt_version),
            "schema_digest": schema_digest(),
            "image_sha256": self.image.sha256,
            "today": self.today.isoformat(),
            "timezone": self.timezone,
            "feedback": self.feedback,
            "sample": self.sample,
        }

    def params(self) -> dict[str, Any]:
        """Keyword arguments for ``client.messages.create`` / ``stream`` / a batch request.

        No ``temperature``/``top_p``/``top_k``/``thinking`` (CLAUDE.md): thinking stays at the
        model's adaptive default and ``effort`` is the cost lever.
        """
        text = date_context(self.today, self.timezone)
        if self.feedback:
            text += (
                "\n\nA previous reading of this same photo failed the date check. Look at the "
                "grid again and fix these problems:\n" + self.feedback
            )
        image_block = {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": self.image.media_type,
                "data": base64.standard_b64encode(self.image.data).decode("ascii"),
            },
        }
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": [
                {
                    "type": "text",
                    "text": system_prompt(self.prompt_version),
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "messages": [
                {"role": "user", "content": [image_block, {"type": "text", "text": text}]}
            ],
            "output_config": {
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": output_schema()},
            },
        }
