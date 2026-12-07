"""Scenario tests for the change detector (docs/implementation-plan.md, Phase 2).

At each preset the detector must read the board exactly once per edit and never for a
passer-by or a lighting change. A preset may miss an edit only in a scenario that lists it
under ``may_miss``: the single-digit scenario lets ``low`` and ``medium`` miss it (the plan's
preset table promises single digits only at ``high``); ``high`` may never miss.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from wbcal.config import Sensitivity
from wbcal.synth.scene import Scenario, SyntheticSceneSource
from wbcal.vision.board import RegionSource, find_board, quad_iou
from wbcal.vision.detector import Reason
from wbcal.vision.tune import preset_table, replay

pytestmark = pytest.mark.integration

SCENARIOS = sorted((Path(__file__).resolve().parents[1] / "data" / "scenarios").glob("*.yaml"))
TEST_FPS = 1.0
"""One frame a second is plenty for the stability windows and keeps the suite fast."""


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_one_read_per_edit_at_every_preset(path: Path) -> None:
    scenario = Scenario.load(path).model_copy(update={"fps": TEST_FPS})
    source = SyntheticSceneSource(scenario)
    edit_times = [e.applied_at for e in source.edits]

    def region(image: object) -> object:
        found = find_board(image)  # type: ignore[arg-type]
        assert found is not None
        assert found.source is RegionSource.DETECTED
        assert quad_iou(found, source.region, *scenario.size) > 0.85
        return found

    results = replay(source.frames(), preset_table(), region, edit_times)  # type: ignore[arg-type]
    for result in results:
        initial = [f for f in result.fires if f.reason is Reason.INITIAL]
        assert len(initial) == 1, (result.name, result.fires)
        assert not result.extra, f"{result.name}: unexpected reads {result.extra}"
        if result.name not in scenario.may_miss:
            assert not result.missed, f"{result.name} missed edits {result.missed}"


def test_high_catches_the_single_digit_that_low_may_miss() -> None:
    scenario = Scenario.load(next(p for p in SCENARIOS if p.stem == "single_digit"))
    assert Sensitivity.LOW.value in scenario.may_miss
    assert Sensitivity.HIGH.value not in scenario.may_miss


def test_scenarios_cover_the_required_cases() -> None:
    names = {p.stem for p in SCENARIOS}
    assert {"add_event", "add_sticky", "erase_event", "single_digit", "distractions"} <= names
