"""Item rules and title rendering (spec R1-R11, S1)."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.factories import (
    CONFIG,
    CONTEXT,
    TZ,
    board_event,
    reading,
    render,
    sample_board_reading,
)
from wbcal.config import Settings
from wbcal.contract import Legibility
from wbcal.rules import (
    UNREADABLE_TITLE,
    RenderedReading,
    RuleConfig,
    SkipReason,
    Tag,
    clean_title,
    event_key,
    normalize_title,
    parse_time,
    render_event,
    render_title,
)

NOV6 = dt.date(2026, 11, 6)


def _one(event_kwargs: dict[str, object] | None = None, **kw: object) -> RenderedReading:
    return render(reading([board_event(**(event_kwargs or {}), **kw)]))  # type: ignore[arg-type]


def _at(hour: int, minute: int = 0, day: dt.date = NOV6) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=TZ)


# ----------------------------------------------------------------------------- R4 times


@pytest.mark.parametrize(
    ("text", "expected", "written"),
    [
        ("1:00", dt.time(13, 0), False),
        ("1:30", dt.time(13, 30), False),
        ("6:59", dt.time(18, 59), False),
        ("7:00", dt.time(7, 0), False),
        ("11:59", dt.time(11, 59), False),
        ("12:15", dt.time(12, 15), False),
        ("7", dt.time(7, 0), False),
        ("3", dt.time(15, 0), False),
        ("7.30", dt.time(7, 30), False),
        ("19:00", dt.time(19, 0), False),
        ("0:30", dt.time(0, 30), False),
        ("7:00PM", dt.time(19, 0), True),
        ("7:00 pm", dt.time(19, 0), True),
        ("7 p.m.", dt.time(19, 0), True),
        ("5:25AM", dt.time(5, 25), True),
        ("12am", dt.time(0, 0), True),
        ("12pm", dt.time(12, 0), True),
        ("2p", dt.time(14, 0), True),
        ("Noon", dt.time(12, 0), True),
        ("midnight", dt.time(0, 0), True),
        # Written without a colon (seen in the first live eval, where these were all-day [?]).
        ("530", dt.time(17, 30), False),
        ("600", dt.time(18, 0), False),
        ("1045", dt.time(10, 45), False),
        ("1230", dt.time(12, 30), False),
        ("230am", dt.time(2, 30), True),
        ("145pm", dt.time(13, 45), True),
        ("615 AM", dt.time(6, 15), True),
        # A round letter o read in place of a zero.
        ("6oo", dt.time(18, 0), False),
        ("23o", dt.time(14, 30), False),
        ("7:3O", dt.time(7, 30), False),
    ],
)
def test_parse_time(text: str, expected: dt.time, written: bool) -> None:
    parsed = parse_time(text)
    assert parsed is not None
    assert parsed.value == expected
    assert parsed.am_pm_written is written


@pytest.mark.parametrize(
    "text", ["", "soon", "25:00", "7:75", "13pm", "0am", "7:5", "12345", "975", "o", "oo"]
)
def test_unparseable_times(text: str) -> None:
    assert parse_time(text) is None


# ----------------------------------------------------------------------------- R5-R7 timing


def test_no_time_is_all_day() -> None:  # R6
    (event,) = _one(title="Mud run", start=NOV6).events
    assert event.fields.all_day
    assert (event.fields.start, event.fields.end) == (NOV6, dt.date(2026, 11, 7))


def test_start_time_only_lasts_default_duration() -> None:  # R5 + R4
    (event,) = _one(title="Indy Vet", start=NOV6, time="1:30").events
    assert not event.fields.all_day
    assert (event.fields.start, event.fields.end) == (_at(13, 30), _at(14, 30))
    assert event.tag is Tag.CLEAR  # R4 times are not tagged [?]


def test_default_duration_comes_from_config() -> None:
    config = RuleConfig(tz=TZ, default_duration_minutes=30)
    (event,) = render(reading([board_event("x", NOV6, time="9")]), config).events
    assert event.fields.end == _at(9, 30)


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("5:25AM", "8:45AM", (_at(5, 25), _at(8, 45))),
        ("1:30", "3", (_at(13, 30), _at(15, 0))),
        ("6", "8", (_at(18, 0), _at(20, 0))),  # 8 after 6 PM is 8 PM, not 8 AM
        ("11", "1", (_at(11, 0), _at(13, 0))),
        ("10am", "2pm", (_at(10, 0), _at(14, 0))),
    ],
)
def test_time_ranges(start: str, end: str, expected: tuple[dt.datetime, dt.datetime]) -> None:
    (event,) = _one(title="x", start=NOV6, time=start, end_time=end).events
    assert (event.fields.start, event.fields.end) == expected
    assert event.tag is Tag.CLEAR


@pytest.mark.parametrize("text", ["5:25AM-8:45AM", "5:25AM - 8:45AM", "5:25AM to 8:45AM"])
def test_range_written_in_the_start_field_is_split(text: str) -> None:
    (event,) = _one(title="x", start=NOV6, time=text).events
    assert (event.fields.start, event.fields.end) == (_at(5, 25), _at(8, 45))


def test_unreadable_time_becomes_all_day_and_uncertain() -> None:
    (event,) = _one(title="Party", start=NOV6, time="evening-ish").events
    assert event.fields.all_day
    assert event.tag is Tag.UNCERTAIN
    assert event.fields.title == "[?] Party"
    assert "could not read the time 'evening-ish'" in event.fields.description


@pytest.mark.parametrize("end", ["later", "7:00AM"])
def test_bad_end_time_keeps_default_duration_and_tags(end: str) -> None:
    (event,) = _one(title="Party", start=NOV6, time="7:00PM", end_time=end).events
    assert event.fields.end == _at(20, 0)
    assert event.tag is Tag.UNCERTAIN
    assert "could not read the end time" in event.fields.description


def test_multi_day_bar_is_one_all_day_event_with_times_in_description() -> None:  # R7
    (event,) = _one(
        title="In San Diego",
        start=dt.date(2026, 11, 12),
        end=dt.date(2026, 11, 14),
        time="7:00PM",
    ).events
    assert event.fields.all_day
    assert (event.fields.start, event.fields.end) == (dt.date(2026, 11, 12), dt.date(2026, 11, 15))
    assert "Times on board: 7:00PM" in event.fields.description


def test_multi_day_without_times_has_no_times_note() -> None:
    (event,) = _one(title="Trip", start=NOV6, end=dt.date(2026, 11, 8)).events
    assert "Times on board" not in event.fields.description


def test_end_before_start_is_clamped_and_tagged() -> None:
    (event,) = _one(title="Trip", start=NOV6, end=dt.date(2026, 11, 2)).events
    assert (event.fields.start, event.fields.end) == (NOV6, dt.date(2026, 11, 7))
    assert event.tag is Tag.UNCERTAIN


# ----------------------------------------------------------------------------- R1/R2 titles


def test_clear_title() -> None:
    (event,) = _one(title="  Mud   run ", start=NOV6).events
    assert event.fields.title == "Mud run"
    assert event.tag is Tag.CLEAR


def test_uncertain_legibility_is_tagged() -> None:  # R2
    (event,) = _one(title="Bren's Party", start=NOV6, legibility=Legibility.UNCERTAIN).events
    assert event.fields.title == "[?] Bren's Party"


def test_low_confidence_is_tagged() -> None:  # R2
    (event,) = _one(title="Backpacking", start=NOV6, confidence=0.69).events
    assert event.fields.title == "[?] Backpacking"
    (event,) = _one(title="Backpacking", start=NOV6, confidence=0.7).events
    assert event.fields.title == "Backpacking"


def test_unreadable_item() -> None:  # R1
    (event,) = _one(
        title="", start=NOV6, time="5:25AM", legibility=Legibility.UNREADABLE, confidence=0.2
    ).events
    assert event.fields.title == UNREADABLE_TITLE == "[!] Unreadable Event"
    assert event.fields.start == _at(5, 25)
    assert event.tag is Tag.UNREADABLE


def test_empty_title_counts_as_unreadable() -> None:
    (event,) = _one(title="   ", start=NOV6).events
    assert event.fields.title == UNREADABLE_TITLE


def test_model_cannot_tag_its_own_titles() -> None:
    """Rule 5: tags come from code only, so any the model wrote are stripped."""
    (event,) = _one(title="[?] Mud run", start=NOV6).events
    assert event.fields.title == "Mud run"
    (event,) = _one(title="[!] [?]Mud run", start=NOV6, legibility=Legibility.UNCERTAIN).events
    assert event.fields.title == "[?] Mud run"
    (event,) = _one(title="[!] Unreadable Event", start=NOV6).events
    assert event.fields.title == "Unreadable Event"


def test_render_title_and_clean_title() -> None:
    assert render_title("x", Tag.CLEAR) == "x"
    assert render_title("x", Tag.UNCERTAIN) == "[?] x"
    assert render_title("x", Tag.UNREADABLE) == UNREADABLE_TITLE
    assert clean_title(" [?]  a  b ") == "a b"


def test_misaligned_item_is_uncertain() -> None:
    item = board_event("Party", NOV6)
    event = render_event(item, 0, CONFIG, CONTEXT, misaligned=True)
    assert event.fields.title == "[?] Party"
    assert "alignment check" in event.fields.description


def test_misaligned_reading_tags_the_affected_item() -> None:
    r = reading([board_event("Party", dt.date(2026, 11, 3)), board_event("Fine", NOV6)])
    anchors = list(r.anchors)
    anchors[2] = anchors[2].model_copy(update={"day_number": 4})
    rendered = render(r.model_copy(update={"anchors": anchors}))
    assert [e.fields.title for e in rendered.events] == ["[?] Party", "Fine"]
    assert not rendered.alignment.ok


# ----------------------------------------------------------------------------- R8/R10, S1


def test_crossed_out_and_holiday_labels_are_skipped() -> None:
    r = reading(
        [
            board_event("Gone", NOV6, crossed_out=True),
            board_event("Veteran's Day", dt.date(2026, 11, 11), is_holiday_label=True),
            board_event("Kept", NOV6),
        ]
    )
    rendered = render(r)
    assert [e.fields.title for e in rendered.events] == ["Kept"]
    assert [s.reason for s in rendered.skipped] == [
        SkipReason.CROSSED_OUT,
        SkipReason.HOLIDAY_LABEL,
    ]


def test_holiday_labels_can_be_included() -> None:
    config = RuleConfig(tz=TZ, include_holiday_labels=True)
    r = reading([board_event("Veteran's Day", dt.date(2026, 11, 11), is_holiday_label=True)])
    assert [e.fields.title for e in render(r, config).events] == ["Veteran's Day"]


def test_items_outside_the_window_are_skipped() -> None:  # S1
    rendered = _one(title="Far away", start=dt.date(2027, 3, 1))
    assert rendered.events == ()
    assert rendered.skipped[0].reason is SkipReason.OUTSIDE_WINDOW


def test_window_and_list_range() -> None:
    rendered = render(reading([], rows=2))
    assert len(rendered.window) == 14
    assert rendered.list_range() == (dt.date(2026, 11, 1), dt.date(2026, 11, 15))
    assert render(reading([], anchors=[])).list_range() is None


# ----------------------------------------------------------------------------- R11, keys


def test_description_records_provenance() -> None:  # R11
    (event,) = _one(
        title="Get swaggy costumes", start=NOV6, color="orange", medium="orange sticky note"
    ).events
    text = event.fields.description
    assert "Board text: Get swaggy costumes" in text
    assert "Medium: orange sticky note" in text
    assert "confidence 0.95" in text
    assert "Model: test-model, run run-test" in text


def test_key_ignores_case_punctuation_and_tags() -> None:
    a = board_event("Bren's Party", NOV6)
    b = board_event("[?] brens  party", NOV6, legibility=Legibility.UNCERTAIN)
    c = board_event("Bren's Party", dt.date(2026, 11, 7))
    assert event_key(a) == event_key(b)
    assert event_key(a) != event_key(c)
    assert normalize_title("Café  Déjà-vu!") == "cafe deja vu"


def test_unreadable_key_uses_colour_and_time() -> None:
    def unreadable(color: str, time: str | None) -> str:
        return event_key(
            board_event("", NOV6, time=time, color=color, legibility=Legibility.UNREADABLE)
        )

    assert unreadable("green", "5:25AM") == unreadable("Green", "5:25 AM")
    assert unreadable("green", "5:25AM") != unreadable("pink", "5:25AM")
    assert unreadable("green", None) != unreadable("green", "5:25AM")


def test_same_title_in_two_colours_gets_two_keys() -> None:  # R3
    r = reading([board_event("Dinner", NOV6, color="red"), board_event("Dinner", NOV6)])
    keys = [e.key for e in render(r).events]
    assert len(set(keys)) == 2
    assert keys[1] == f"{keys[0]}#2"


def test_item_hash_ignores_run_details_but_not_the_board() -> None:
    base = board_event("Dinner", NOV6, time="6")
    first = render_event(base, 0, CONFIG, CONTEXT)
    rerun = render_event(
        base.model_copy(update={"confidence": 0.9, "raw_text": "dinner"}),
        3,
        CONFIG,
        CONTEXT.__class__(model="other", run_id="r2"),
    )
    moved = render_event(base.model_copy(update={"start_time_text": "7"}), 0, CONFIG, CONTEXT)
    assert first.item_hash == rerun.item_hash
    assert first.item_hash != moved.item_hash


def test_tagged_ratio() -> None:
    r = reading(
        [
            board_event("a", NOV6),
            board_event("b", NOV6, legibility=Legibility.UNCERTAIN),
            board_event("", NOV6, legibility=Legibility.UNREADABLE),
            board_event("d", NOV6),
        ]
    )
    assert render(r).tagged_ratio == 0.5
    assert render(reading([])).tagged_ratio == 0.0


def test_rule_config_from_settings() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        uncertain_below=0.5,
        default_duration_minutes=45,
        include_holiday_labels=True,
        timezone="Europe/London",
    )
    config = RuleConfig.from_settings(settings)
    assert config == RuleConfig(
        tz=settings.tz,
        uncertain_below=0.5,
        default_duration_minutes=45,
        include_holiday_labels=True,
    )


# ----------------------------------------------------------------------------- sample board


def test_sample_board_renders_like_the_draft_truth() -> None:
    rendered = render(sample_board_reading())
    titles = {(e.start_date.isoformat(), e.fields.title) for e in rendered.events}
    assert ("2026-11-01", "[?] Backpacking") in titles
    assert ("2026-11-12", "[?] Bren's Party") not in titles
    assert ("2026-12-12", "[?] Bren's Party") in titles
    assert ("2026-12-25", UNREADABLE_TITLE) in titles
    assert not any("Christmas Day" in t for _, t in titles)
    assert not any("Veteran" in t for _, t in titles)
    by_title = {e.fields.title: e for e in rendered.events}
    assert by_title["Scott BDAY"].fields.start == _at(19, 0)
    assert by_title["Indy Vet"].fields.start == _at(13, 30, dt.date(2026, 11, 20))
    assert by_title["In San Diego"].fields.end == dt.date(2026, 12, 28)
    assert by_title[UNREADABLE_TITLE].fields.end == _at(8, 45, dt.date(2026, 12, 25))
    assert len(rendered.events) == 25  # 28 items minus 3 printed holiday labels
