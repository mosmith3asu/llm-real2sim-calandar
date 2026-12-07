from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest

from wbcal.alignment import check_alignment
from wbcal.contract import Legibility, WhiteboardReading
from wbcal.synth.board import (
    BoardFormat,
    ItemKind,
    design_board,
    extra_item,
    photo_style,
    render_board,
    render_photo,
    truth_reading,
)
from wbcal.synth.dataset import load_dataset, write_board

REPO = Path(__file__).resolve().parents[2]
DATASET = REPO / "tests" / "data" / "synthetic"


def _digest(array: np.ndarray) -> str:
    return hashlib.sha256(array.tobytes()).hexdigest()


def test_same_seed_same_board() -> None:
    a, b = design_board(11), design_board(11)
    assert a == b
    assert _digest(np.asarray(render_board(a))) == _digest(np.asarray(render_board(b)))


def test_different_seeds_differ() -> None:
    assert design_board(1) != design_board(2)


@pytest.mark.parametrize("seed", range(40))
def test_truth_passes_the_alignment_check(seed: int) -> None:
    reading = truth_reading(design_board(seed))
    report = check_alignment(reading)
    assert report.ok, report.feedback()
    assert reading.layout.columns == len(reading.layout.column_weekdays) == 7


@pytest.mark.parametrize("seed", range(40))
def test_events_sit_on_anchored_cells(seed: int) -> None:
    reading = truth_reading(design_board(seed))
    anchored = {(a.row, a.column): a.date for a in reading.anchors}
    for event in reading.events:
        assert event.anchors, event
        first, last = event.anchors[0], event.anchors[-1]
        assert anchored[(first.row, first.column)] == event.start_date
        assert anchored[(last.row, last.column)] == event.end_date
        assert event.start_date <= event.end_date


def test_items_do_not_overlap_within_a_cell() -> None:
    for seed in range(30):
        design = design_board(seed)
        boxes = [
            (i, it)
            for i, it in enumerate(design.items)
            if it.kind.is_event and it.kind is not ItemKind.HOLIDAY
        ]
        for i, a in boxes:
            for j, b in boxes:
                if j <= i or a.row != b.row:
                    continue
                cols_overlap = a.col <= b.end_col and b.col <= a.end_col
                rows_overlap = a.extent[1] < b.extent[3] and b.extent[1] < a.extent[3]
                assert not (cols_overlap and rows_overlap), (seed, a, b)


def test_every_format_and_item_kind_appears() -> None:
    designs = [design_board(seed) for seed in range(50)]
    assert {d.format for d in designs} == set(BoardFormat)
    kinds = {it.kind for d in designs for it in d.items}
    assert kinds >= {
        ItemKind.TEXT,
        ItemKind.STICKY,
        ItemKind.BAR,
        ItemKind.HOLIDAY,
        ItemKind.SCRIBBLE,
        ItemKind.DOODLE,
        ItemKind.GHOST,
    }
    assert any(it.crossed_out for d in designs for it in d.items)
    assert any(it.start_time_text for d in designs for it in d.items)


def test_unreadable_scribbles_and_holidays_in_truth() -> None:
    events = [e for seed in range(50) for e in truth_reading(design_board(seed)).events]
    unreadable = [e for e in events if e.legibility is Legibility.UNREADABLE]
    assert unreadable
    assert all(e.title == "" for e in unreadable)
    assert any(e.is_holiday_label for e in events)
    assert any(e.end_date > e.start_date for e in events)


def test_visible_subset_changes_pixels_and_truth() -> None:
    design = design_board(3)
    events = [i for i, it in enumerate(design.items) if it.kind.is_event]
    hidden = events[0]
    visible = [i for i in range(len(design.items)) if i != hidden]
    full = np.asarray(render_board(design))
    partial = np.asarray(render_board(design, visible))
    assert _digest(full) != _digest(partial)
    assert len(truth_reading(design, visible).events) == len(truth_reading(design).events) - 1


@pytest.mark.parametrize("kind", [ItemKind.TEXT, ItemKind.STICKY, ItemKind.MARK])
def test_extra_item_fits_free_space(kind: ItemKind) -> None:
    design = design_board(3)
    item = extra_item(
        design, seed=1, kind=kind, text="Dentist" if kind is not ItemKind.MARK else "7"
    )
    x0, y0, x1, y1 = design.cell_box(item.row, item.col)
    assert x0 <= item.extent[0] and item.extent[2] <= x1
    assert y0 <= item.extent[1] and item.extent[3] <= y1
    for other in design.items:
        if other.row == item.row and other.col <= item.col <= other.end_col:
            assert item.extent[1] >= other.extent[3] or item.extent[3] <= other.extent[1]


def test_extra_item_raises_when_board_is_full() -> None:
    design = design_board(3)
    with pytest.raises(ValueError, match="no free space"):
        for n in range(500):
            new = extra_item(design, seed=n)
            design = type(design)(**{**design.__dict__, "items": (*design.items, new)})


def test_photo_is_deterministic_and_sized() -> None:
    design = design_board(5)
    style = photo_style(5, (640, 480), board_size=design.size)
    board = render_board(design)
    a = render_photo(board, style, noise_seed=1)
    b = render_photo(board, style, noise_seed=1)
    assert a.shape == (480, 640, 3)
    assert a.dtype == np.uint8
    assert _digest(a) == _digest(b)


def test_clean_photo_has_no_defects() -> None:
    style = photo_style(5, clean=True)
    assert style.glare is None
    assert style.noise_sigma == 0
    assert style.blur_sigma == 0
    assert style.gradient == (1.0, 1.0)


def test_checked_in_dataset_matches_the_generator(tmp_path: Path) -> None:
    pairs = load_dataset(DATASET)
    assert len(pairs) == 50
    for photo, truth in pairs:
        assert photo.is_file()
        assert isinstance(truth.reading, WhiteboardReading)
    # The truth for a seed is reproducible (pixels may differ slightly across platforms).
    for photo, truth in pairs[:3]:
        fresh = write_board(tmp_path / photo.parent.name, truth.seed, truth.image_size)
        assert fresh == truth
