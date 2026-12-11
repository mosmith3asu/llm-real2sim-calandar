"""The image filter layer: off by default, each filter does what it says, the file round-trips."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from wbcal.extract.image import prepare_image
from wbcal.vision.filters import (
    FilterFileError,
    ImageFilters,
    apply_filters,
    load_filters,
    save_filters,
)

pytestmark = pytest.mark.unit


def board(seed: int = 0) -> np.ndarray:
    """A whiteboard-ish image: a light gradient with a warm cast and some dark strokes."""
    rng = np.random.default_rng(seed)
    h, w = 120, 160
    gradient = np.linspace(150, 240, w, dtype=np.float32)[np.newaxis, :].repeat(h, axis=0)
    image = np.stack([gradient * 0.85, gradient * 0.95, gradient], axis=2)  # BGR: warm cast
    image[40:44, 20:140] = (40, 40, 160)  # a red stroke
    image[70:74, 20:140] = (30, 30, 30)  # a black stroke
    image += rng.normal(0, 4, image.shape).astype(np.float32)
    return np.clip(image, 0, 255).astype(np.uint8)


def test_every_filter_is_off_by_default() -> None:
    filters = ImageFilters()
    assert filters.is_identity
    assert filters.active() == {}
    assert "none" in filters.describe()
    image = board()
    assert apply_filters(image, filters) is image


def test_no_filters_keep_the_exact_bytes_recordings_are_keyed_on() -> None:
    image = board()
    plain = prepare_image(image, find_board=False)
    assert prepare_image(image, find_board=False, filters=ImageFilters()).data == plain.data
    assert plain.filters == ""


def test_filters_change_the_image_and_say_so() -> None:
    image = board()
    filters = ImageFilters(white_balance=True, sharpen=1.0)
    prepared = prepare_image(image, find_board=False, filters=filters)
    assert prepared.sha256 != prepare_image(image, find_board=False).sha256
    assert prepared.filters == "white_balance=on, sharpen=1"
    assert (prepared.width, prepared.height) == (160, 120)


@pytest.mark.parametrize(
    "filters",
    [
        ImageFilters(denoise=30),
        ImageFilters(flatten_background=8.0),
        ImageFilters(white_balance=True),
        ImageFilters(clahe=2.0),
        ImageFilters(gamma=1.5),
        ImageFilters(saturation=1.5),
        ImageFilters(sharpen=1.0),
    ],
)
def test_each_filter_keeps_shape_and_type_and_changes_pixels(filters: ImageFilters) -> None:
    image = board()
    out = apply_filters(image, filters)
    assert out.shape == image.shape and out.dtype == np.uint8
    assert not np.array_equal(out, image)


def test_flatten_background_evens_out_a_lighting_gradient() -> None:
    image = board()
    out = apply_filters(image, ImageFilters(flatten_background=8.0))
    bare = np.r_[0:30, 90:120]  # rows with no strokes
    before = image[bare].mean(axis=(0, 2))
    after = out[bare].mean(axis=(0, 2))
    assert np.ptp(after) < np.ptp(before) / 3
    # The strokes stay dark.
    assert out[70:74, 30:130].mean() < 80


def test_white_balance_removes_the_colour_cast_but_keeps_marker_colour() -> None:
    out = apply_filters(board(), ImageFilters(white_balance=True)).astype(float)
    bright = out[0:30].reshape(-1, 3).mean(axis=0)
    assert np.ptp(bright) < 4
    red = out[40:44, 30:130].reshape(-1, 3).mean(axis=0)
    assert red[2] > red[0] + 60  # still red (BGR)


def test_gamma_above_one_darkens_faint_writing() -> None:
    faint = np.full((10, 10, 3), 180, dtype=np.uint8)
    assert apply_filters(faint, ImageFilters(gamma=1.5)).mean() < 160


def test_out_of_range_values_are_rejected() -> None:
    with pytest.raises(ValidationError):
        ImageFilters(gamma=0.0)
    with pytest.raises(ValidationError):
        ImageFilters(sharpen=-1.0)
    with pytest.raises(ValidationError):
        ImageFilters.model_validate({"blur": 3})


def test_a_missing_file_means_no_filters(tmp_path: Path) -> None:
    assert load_filters(tmp_path / "nope.json").is_identity


def test_saved_filters_load_back(tmp_path: Path) -> None:
    filters = ImageFilters(flatten_background=4.0, clahe=1.5)
    path = save_filters(tmp_path / "f" / "filters.json", filters, {"queries_used": 12})
    assert load_filters(path) == filters
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["tuning"]["queries_used"] == 12
    assert data["active"] == "flatten_background=4, clahe=1.5"


@pytest.mark.parametrize("text", ["not json", '{"version": 1}', '{"filters": {"gamma": 99}}', "[]"])
def test_a_broken_file_is_a_clear_error(tmp_path: Path, text: str) -> None:
    path = tmp_path / "filters.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(FilterFileError, match="not a usable image filter file"):
        load_filters(path)
