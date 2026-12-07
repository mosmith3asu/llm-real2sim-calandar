"""The WhiteboardReading contract."""

from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from tests.factories import board_event, sample_board_reading
from wbcal.contract import SCHEMA_VERSION, BoardEvent, Weekday, WhiteboardReading


def test_round_trips_through_json() -> None:
    reading = sample_board_reading()
    again = WhiteboardReading.model_validate_json(reading.model_dump_json())
    assert again == reading
    assert again.schema_version == SCHEMA_VERSION == "1.0"


def test_schema_fields_are_ordered_layout_anchors_events() -> None:
    schema = WhiteboardReading.model_json_schema()
    assert list(schema["properties"])[:4] == ["schema_version", "layout", "anchors", "events"]


def test_every_field_has_a_description_for_the_model() -> None:
    schema = WhiteboardReading.model_json_schema()
    for name, definition in schema["$defs"].items():
        for field_name, prop in definition.get("properties", {}).items():
            assert prop.get("description"), f"{name}.{field_name} has no description"


def test_schema_has_no_tuples() -> None:
    """Tuples become prefixItems, which structured outputs may not support."""
    assert "prefixItems" not in str(WhiteboardReading.model_json_schema())


@pytest.mark.parametrize("confidence", [-0.1, 1.1])
def test_confidence_is_bounded(confidence: float) -> None:
    with pytest.raises(ValidationError):
        board_event("x", dt.date(2026, 11, 2), confidence=confidence)


def test_unknown_fields_are_rejected() -> None:
    data = board_event("x", dt.date(2026, 11, 2)).model_dump()
    data["surprise"] = 1
    with pytest.raises(ValidationError):
        BoardEvent.model_validate(data)


def test_end_before_start_is_accepted_by_the_contract() -> None:
    """One odd item must not reject the whole reading; rules.py handles it."""
    event = board_event("x", dt.date(2026, 11, 5), dt.date(2026, 11, 3))
    assert event.end_date < event.start_date


def test_weekday_helpers() -> None:
    assert Weekday.of(dt.date(2026, 11, 1)) is Weekday.SUNDAY
    assert Weekday.MONDAY.iso_index == 0
    assert Weekday.SUNDAY.iso_index == 6
