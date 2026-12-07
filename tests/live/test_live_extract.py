"""Live reads of the sample board (``pytest --run-live``; costs about $0.01 with Haiku).

Skipped by default and in CI. Needs `ant auth login` or ANTHROPIC_API_KEY.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from anthropic import Anthropic

from wbcal.budget import BudgetLedger, Limits, Purpose
from wbcal.config import Settings
from wbcal.doctor import Status, check_anthropic
from wbcal.evals.cases import EventView, real_case
from wbcal.evals.metrics import score_case
from wbcal.extract import ClaudeExtractor, ExtractorConfig, TierMode, prepare_image
from wbcal.extract.transport import SDKTransport
from wbcal.rules import RuleConfig

REPO = Path(__file__).resolve().parents[2]
SAMPLE = REPO / "tests/data/real/sample_board_2026-11.truth.yaml"

pytestmark = pytest.mark.live_llm


@pytest.fixture
def settings() -> Settings:
    s = Settings(_env_file=REPO / ".env")  # type: ignore[call-arg]
    if check_anthropic(s).status is not Status.OK:
        pytest.skip("no Claude credentials (run `ant auth login`)")
    return s


def test_fast_tier_reads_the_sample_board_dates(settings: Settings) -> None:
    rules = RuleConfig.from_settings(settings)
    case = real_case(SAMPLE, rules)
    key = settings.anthropic_api_key
    extractor = ClaudeExtractor(
        SDKTransport(Anthropic(api_key=key.get_secret_value()) if key else Anthropic()),
        ExtractorConfig.from_settings(settings),
        rules,
        ledger=BudgetLedger(
            settings.budget_ledger_path, Limits(monthly_budget_usd=settings.monthly_budget_usd)
        ),
        purpose=Purpose.EVAL,
        mode=TierMode.FAST_ONLY,
    )
    result = extractor.extract(prepare_image(case.image), case.today)
    predicted = [EventView.of_desired(e) for e in result.rendered.events]
    score = score_case(predicted, case.events, result.rendered.window, case.dates)
    assert result.attempts[0].stop_reason == "end_turn"
    assert score.anchor_recall > 0.9
    assert score.true_positives >= len(case.events) // 2
