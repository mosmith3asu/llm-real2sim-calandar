from __future__ import annotations

from wbcal.vision.detector import PRESETS, Reason
from wbcal.vision.tune import Fire, PresetResult, format_report, match_edits, preset_table


def _fire(t: float, reason: Reason = Reason.CHANGE) -> Fire:
    return Fire(t, reason, 0.01)


def test_each_edit_owns_reads_until_the_next_edit() -> None:
    fires = [_fire(5, Reason.INITIAL), _fire(25), _fire(70), _fire(75)]
    caught, missed, extra = match_edits(fires, [20, 40, 60])
    assert caught == [0, 2]
    assert missed == [1]
    assert extra == [_fire(75)]


def test_reads_before_the_first_edit_are_extra() -> None:
    caught, missed, extra = match_edits([_fire(5), _fire(30)], [20])
    assert caught == [0]
    assert missed == []
    assert extra == [_fire(5)]


def test_without_edit_times_every_change_is_extra() -> None:
    _, _, extra = match_edits([_fire(3, Reason.INITIAL), _fire(9)], [])
    assert extra == [_fire(9)]


def test_report_lists_every_preset() -> None:
    table = preset_table()
    assert list(table) == ["low", "medium", "high"]
    result = PresetResult(name="medium", params=PRESETS[next(iter(PRESETS))])
    result.fires = [_fire(1, Reason.INITIAL), _fire(30)]
    result.caught = [0]
    text = format_report([result], [20])
    assert "1/1" in text
    assert "1* 30" in text
    assert result.calls == 2
    assert result.change_calls == 1
