"""The date-alignment check, using the sample board's real anchors."""

from __future__ import annotations

import datetime as dt

from tests.factories import (
    SAMPLE_FIRST_SUNDAY,
    SUNDAY_FIRST,
    board_event,
    reading,
    sample_board_reading,
)
from wbcal.alignment import check_alignment
from wbcal.contract import CellRef, DateAnchor, GridLayout, WhiteboardReading


def _with_anchor(r: WhiteboardReading, index: int, anchor: DateAnchor) -> WhiteboardReading:
    anchors = list(r.anchors)
    anchors[index] = anchor
    return r.model_copy(update={"anchors": anchors})


def test_sample_board_aligns() -> None:
    report = check_alignment(sample_board_reading())
    assert report.ok, report.mismatches
    assert not report.bad_dates
    assert not report.bad_events


def test_sample_board_anchor_facts() -> None:
    anchors = {(a.row, a.column): a.date for a in sample_board_reading().anchors}
    assert anchors[(1, 1)] == dt.date(2026, 11, 1)  # 1 Nov 2026 is a Sunday
    assert anchors[(5, 3)] == dt.date(2026, 12, 1)  # the row after 30 Nov carries on into Dec
    assert anchors[(9, 6)] == dt.date(2027, 1, 1)  # 1 Jan resolves to 2027
    assert anchors[(10, 7)] == dt.date(2027, 1, 9)


def test_wrong_year_for_january_is_caught() -> None:
    r = sample_board_reading()
    index = next(i for i, a in enumerate(r.anchors) if a.date == dt.date(2027, 1, 1))
    bad = r.anchors[index].model_copy(update={"date": dt.date(2026, 1, 1)})
    report = check_alignment(_with_anchor(r, index, bad))
    assert not report.ok
    assert dt.date(2026, 1, 1) in report.bad_dates
    assert any("Thursday" in m and "Friday" in m for m in report.mismatches)
    # the Travis BDAY event on 1 Jan 2027 is no longer anchored
    travis = next(i for i, e in enumerate(r.events) if e.title == "Travis BDAY")
    assert travis in report.bad_events


def test_day_number_must_match_the_date() -> None:
    r = reading([])
    bad = r.anchors[3].model_copy(update={"day_number": 5})
    report = check_alignment(_with_anchor(r, 3, bad))
    assert any("day number 5" in m for m in report.mismatches)


def test_shifted_row_is_caught() -> None:
    """Anchoring a whole row one day late fails the weekday check and the row step check."""
    r = reading([])
    anchors = list(r.anchors)
    anchors[8] = anchors[8].model_copy(
        update={"date": dt.date(2026, 11, 10), "day_number": 10}
    )  # row 2 col 2 should be 9 Nov
    report = check_alignment(r.model_copy(update={"anchors": anchors}))
    assert not report.ok
    assert any("is anchored twice" in m for m in report.mismatches)
    assert any("row 2" in m and "column" in m for m in report.mismatches)


def test_row_step_mismatch_alone() -> None:
    """Right weekdays but a skipped week inside a row is still caught."""
    r = reading([], rows=1)
    anchors = list(r.anchors)
    anchors[6] = DateAnchor(row=1, column=7, day_number=14, date=dt.date(2026, 11, 14))
    report = check_alignment(r.model_copy(update={"anchors": anchors}))
    assert report.mismatches == ("row 1: column 6 is 2026-11-06 but column 7 is 2026-11-14",)
    assert report.bad_dates == {dt.date(2026, 11, 14)}


def test_layout_weekday_count_and_cells_outside_the_grid() -> None:
    r = WhiteboardReading(
        layout=GridLayout(description="x", columns=7, rows=1, column_weekdays=SUNDAY_FIRST[:6]),
        anchors=[DateAnchor(row=1, column=7, day_number=7, date=dt.date(2026, 11, 7))],
        events=[],
    )
    report = check_alignment(r)
    assert "7 columns but 6 column weekdays" in report.mismatches[0]
    assert "outside" in report.mismatches[1]


def test_event_problems() -> None:
    fs = SAMPLE_FIRST_SUNDAY
    events = [
        board_event("off board", dt.date(2026, 12, 25)),
        board_event(
            "wrong cell",
            dt.date(2026, 11, 3),
            first_sunday=fs,
        ).model_copy(update={"anchors": [CellRef(row=1, column=5)]}),
        board_event("no cell", dt.date(2026, 11, 4)),
        board_event("unknown cell", dt.date(2026, 11, 4)).model_copy(
            update={"anchors": [CellRef(row=9, column=9)]}
        ),
        board_event("fine", dt.date(2026, 11, 5), first_sunday=fs),
    ]
    report = check_alignment(reading(events))
    assert report.bad_events == {0, 1}
    assert "not one of the anchored dates" in report.mismatches[0]
    assert "does not match its first cell's date 2026-11-05" in report.mismatches[1]


def test_event_on_a_bad_date_is_flagged_without_its_own_mismatch() -> None:
    r = reading([board_event("party", dt.date(2026, 11, 3))])
    bad = r.anchors[2].model_copy(update={"day_number": 4})
    report = check_alignment(_with_anchor(r, 2, bad))
    assert report.bad_events == {0}
    assert len(report.mismatches) == 1


def test_feedback_lists_each_mismatch() -> None:
    r = reading([])
    bad = r.anchors[0].model_copy(update={"day_number": 2})
    text = check_alignment(_with_anchor(r, 0, bad)).feedback()
    assert text.splitlines()[0].startswith("The date alignment did not check out")
    assert text.splitlines()[1].startswith("- row 1, column 1")
