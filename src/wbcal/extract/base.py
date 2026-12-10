"""The ``Extractor`` protocol and what an extraction returns.

An extractor turns one board image into a :class:`WhiteboardReading` (CLAUDE.md rule 1: the
LLM reads, code decides). Implementations: :class:`wbcal.extract.claude.ClaudeExtractor` (the
real two-tier reader, live or replayed) and the fakes in :mod:`wbcal.extract.fakes`.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol, runtime_checkable

from wbcal.alignment import AlignmentReport
from wbcal.budget import TokenUsage
from wbcal.contract import WhiteboardReading
from wbcal.extract.image import BoardImage
from wbcal.rules import RenderedReading


class Tier(StrEnum):
    """Model tiers (spec M1-M2)."""

    FAST = "fast"
    STRONG = "strong"


class TierMode(StrEnum):
    """Which tiers a read may use. The live loop always uses ``TIERED``; evals compare all three."""

    TIERED = "tiered"
    FAST_ONLY = "fast"
    STRONG_ONLY = "strong"


@dataclass(frozen=True)
class Attempt:
    """One Claude call."""

    tier: Tier
    model: str
    effort: str
    request_key: str
    stop_reason: str | None
    usage: TokenUsage
    cost_usd: float
    latency_s: float
    replayed: bool = False
    batch: bool = False
    with_feedback: bool = False
    alignment_ok: bool | None = None
    """``None`` when the call produced no usable reading."""


@dataclass(frozen=True)
class Extraction:
    """The reading used for one board image, and how it was obtained."""

    reading: WhiteboardReading
    rendered: RenderedReading
    """The reading after the item rules (titles, tags, window). Used for escalation and evals."""
    tier: Tier
    model: str
    prompt_version: str
    image_sha256: str
    attempts: tuple[Attempt, ...] = ()
    escalation_reasons: tuple[str, ...] = ()
    from_cache: bool = False
    fast_rendered: RenderedReading | None = field(default=None, compare=False)
    """The fast tier's reading when it was replaced by an escalation (for evals)."""
    fast_reading: WhiteboardReading | None = field(default=None, compare=False)
    """The fast tier's raw reading when it was replaced by an escalation (``--show-tiers``)."""

    @property
    def alignment(self) -> AlignmentReport:
        return self.rendered.alignment

    @property
    def escalated(self) -> bool:
        return bool(self.escalation_reasons)

    @property
    def cost_usd(self) -> float:
        return sum(a.cost_usd for a in self.attempts)

    @property
    def latency_s(self) -> float:
        return sum(a.latency_s for a in self.attempts)

    @property
    def usage(self) -> TokenUsage:
        total = TokenUsage()
        for attempt in self.attempts:
            total = total + attempt.usage
        return total


class ExtractionError(RuntimeError):
    """No usable reading came back. The caller keeps the previous reading (docs/extraction.md)."""

    def __init__(self, message: str, attempts: tuple[Attempt, ...] = ()) -> None:
        super().__init__(message)
        self.attempts = attempts


class RefusalError(ExtractionError):
    """``stop_reason == "refusal"``."""


class TruncatedError(ExtractionError):
    """``stop_reason == "max_tokens"``: the JSON was cut off."""


class InvalidOutputError(ExtractionError):
    """The text did not validate against the contract."""


class Extractor(Protocol):
    def extract(self, image: BoardImage, today: dt.date) -> Extraction:
        """Read one board image. ``today`` is in the configured timezone."""
        ...


@runtime_checkable
class EscalatingExtractor(Extractor, Protocol):
    """An extractor with a stronger tier the pipeline can ask for (spec M2)."""

    def escalate(self, image: BoardImage, today: dt.date, reason: str) -> Extraction:
        """Re-read ``image`` with the strong tier because of ``reason``."""
        ...
