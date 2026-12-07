from __future__ import annotations

import numpy as np
import pytest
from pydantic import ValidationError

from wbcal.synth.scene import Edit, Scenario, SceneEvent, SyntheticSceneSource


def _scenario(**events: object) -> Scenario:
    return Scenario.model_validate({"name": "t", "board_seed": 3, "duration": 30, **events})


def test_edit_needs_exactly_one_action() -> None:
    with pytest.raises(ValidationError):
        Edit()
    with pytest.raises(ValidationError):
        Edit(add="text", erase=0)


def test_event_needs_exactly_one_kind() -> None:
    with pytest.raises(ValidationError):
        SceneEvent.model_validate({"at": 1})
    with pytest.raises(ValidationError):
        SceneEvent.model_validate({"at": 1, "walk": {}, "lights": {"level": 0.5}})


def test_edits_change_the_truth_halfway_through_the_write() -> None:
    source = SyntheticSceneSource(
        _scenario(
            events=[{"at": 5, "write": {"seconds": 6, "edit": {"add": "text", "text": "Yoga"}}}]
        )
    )
    (edit,) = source.edits
    assert edit.applied_at == 5 + 2 + 3
    assert edit.complete_at == 5 + 2 + 6 + 2
    before = source.reading_at(edit.applied_at - 0.1)
    after = source.reading_at(edit.applied_at)
    assert len(after.events) == len(before.events) + 1
    assert after.events[-1].title == "Yoga"


def test_erase_removes_an_event() -> None:
    source = SyntheticSceneSource(_scenario(events=[{"at": 1, "write": {"edit": {"erase": 0}}}]))
    assert len(source.reading_at(29).events) == len(source.reading_at(0).events) - 1


def test_erasing_from_an_empty_board_fails() -> None:
    events = [{"at": i * 30, "write": {"edit": {"erase": 0}}} for i in range(40)]
    with pytest.raises(ValueError, match="nothing left to erase"):
        SyntheticSceneSource(_scenario(events=events))


def test_people_and_lights_change_frames() -> None:
    source = SyntheticSceneSource(
        _scenario(
            noise_sigma=0,
            events=[
                {"at": 2, "walk": {"seconds": 4}},
                {"at": 10, "lights": {"level": 0.5, "seconds": 0}},
                {"at": 15, "write": {"seconds": 4, "still": True}},
            ],
        )
    )
    empty = source.frame_at(0).astype(int)
    assert np.abs(source.frame_at(4).astype(int) - empty).mean() > 1  # someone walking past
    dim = source.frame_at(12).astype(int)
    assert dim.mean() < empty.mean() * 0.6
    assert np.abs(source.frame_at(18).astype(int) - dim).mean() > 1  # someone standing there


def test_frames_follow_fps_and_duration() -> None:
    source = SyntheticSceneSource(_scenario(fps=0.5, duration=10))
    frames = list(source.frames())
    assert [f.timestamp for f in frames] == [0, 2, 4, 6, 8, 10]
    assert frames[0].image.shape == (480, 640, 3)
