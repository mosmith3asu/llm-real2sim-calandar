"""Eval cases and scoring."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from tests.extract_helpers import RULES
from wbcal.evals.cases import EventView, load_cases, real_case
from wbcal.evals.metrics import Totals, agreement, match_events, score_case
from wbcal.rules import Tag

REPO = Path(__file__).resolve().parents[2]
D = dt.date(2026, 11, 3)


def ev(title: str, day: dt.date = D, tag: Tag | None = Tag.CLEAR, **kw: object) -> EventView:
    return EventView(title=title, tag=tag, start_date=day, last_date=kw.pop("last", day), **kw)  # type: ignore[arg-type]


def test_real_case_loads_the_sample_board() -> None:
    case = real_case(REPO / "tests/data/real/sample_board_2026-11.truth.yaml", RULES)
    assert case.kind == "real"
    assert case.image.is_file()
    assert case.today == dt.date(2026, 11, 20)
    assert min(case.dates) == dt.date(2026, 11, 1)
    assert max(case.dates) == dt.date(2027, 1, 9)
    assert len(case.dates) == 70
    assert len(case.events) == 25  # 28 labelled, 3 printed holiday labels skipped (R8)
    unreadable = [e for e in case.events if e.tag is Tag.UNREADABLE]
    assert unreadable == [
        EventView(
            "",
            Tag.UNREADABLE,
            dt.date(2026, 12, 25),
            dt.date(2026, 12, 25),
            dt.time(5, 25),
            dt.time(8, 45),
        )
    ]
    scott = next(e for e in case.events if e.title == "Scott BDAY")
    assert (scott.start_time, scott.end_time) == (dt.time(19), dt.time(20))
    assert sum(e.tag is None for e in case.events) == 3  # `check: true` items


def test_all_checked_in_cases_load() -> None:
    cases = load_cases([REPO / "tests/data/real", REPO / "tests/data/synthetic"], RULES)
    assert len(cases) == 51
    assert all(c.events or c.kind == "synthetic" for c in cases)
    assert all(min(c.dates) <= c.today <= max(c.dates) for c in cases)


def test_matching_needs_the_same_date_and_a_similar_title() -> None:
    predicted = [ev("Dentist apt"), ev("Gym", D.replace(day=4)), ev("Random")]
    expected = [ev("Dentist appt"), ev("Gym"), ev("Party")]
    pairs = match_events(predicted, expected)
    assert [(i, j) for i, j, _ in pairs] == [(0, 0)]


def test_wrong_date_is_counted() -> None:
    score = score_case(
        [ev("Gym", D.replace(day=4)), ev("Dentist")],
        [ev("Gym"), ev("Dentist")],
        frozenset({D}),
        frozenset({D}),
    )
    assert (score.true_positives, score.false_positives, score.false_negatives) == (1, 1, 1)
    assert score.wrong_date == 1
    assert score.date_accuracy == 0.5
    assert score.dates_exact


def test_unreadable_items_match_on_their_date() -> None:
    score = score_case(
        [ev("", tag=Tag.UNREADABLE, start_time=dt.time(5, 25), end_time=dt.time(8, 45))],
        [ev("", tag=Tag.UNREADABLE, start_time=dt.time(5, 25), end_time=dt.time(8, 45))],
        frozenset(),
        frozenset(),
    )
    assert score.true_positives == 1
    assert score.times_correct == score.times_total == 1


def test_anchor_scores() -> None:
    board = frozenset({D, D.replace(day=4)})
    score = score_case([], [], frozenset({D, D.replace(day=9)}), board)
    assert score.anchor_recall == 0.5
    assert score.anchor_precision == 0.5
    assert not score.dates_exact


def test_tag_calibration() -> None:
    totals = Totals()
    totals.add(
        score_case(
            [
                ev("A", tag=Tag.UNCERTAIN),
                ev("B", tag=Tag.UNCERTAIN),
                ev("C"),
                ev("D", tag=Tag.UNCERTAIN),
            ],
            [ev("A", tag=Tag.UNCERTAIN), ev("B"), ev("C", tag=Tag.UNCERTAIN), ev("D", tag=None)],
            frozenset(),
            frozenset(),
        )
    )
    precision, recall = totals.tag_calibration()
    assert precision == pytest.approx(0.5)  # A deserved its tag, B did not; D's truth unknown
    assert recall == pytest.approx(0.5)  # A got its tag, C did not
    assert totals.f1 == 1.0


def test_agreement() -> None:
    a = [ev("A"), ev("B")]
    assert agreement(a, a) == 1.0
    assert agreement(a, [ev("A")]) == pytest.approx(2 / 3)
    assert agreement([], []) == 1.0


def test_a_misread_clear_item_deserves_its_tag() -> None:
    totals = Totals()
    totals.add(
        score_case(
            [ev("Order Dremen Present", tag=Tag.UNCERTAIN), ev("Gym", tag=Tag.UNCERTAIN)],
            [ev("Order Brennan Present"), ev("Gym", start_time=dt.time(18))],
            frozenset(),
            frozenset(),
        )
    )
    assert totals.tag_calibration() == (1.0, 1.0)
