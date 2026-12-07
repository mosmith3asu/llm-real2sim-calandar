from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from wbcal.synth.dataset import load_dataset
from wbcal.vision.board import (
    BoardRegion,
    RegionSource,
    find_board,
    order_corners,
    quad_iou,
    resolve_region,
    warp_board,
)
from wbcal.vision.frames import read_image

REPO = Path(__file__).resolve().parents[2]
DATASET = REPO / "tests" / "data" / "synthetic"
SAMPLE = REPO / "tests" / "data" / "real" / "sample_board_2026-11.jpg"


def test_finds_every_synthetic_board() -> None:
    """No markers: the largest bright quadrilateral is the board on all 50 synthetic photos."""
    scores = []
    for photo, truth in load_dataset(DATASET):
        found = find_board(read_image(photo))
        assert found is not None, photo
        assert found.source is RegionSource.DETECTED
        c = truth.board_corners
        expected = BoardRegion(corners=(c[0], c[1], c[2], c[3]), source=RegionSource.MANUAL)
        scores.append(quad_iou(found, expected, *truth.image_size))
    assert min(scores) >= 0.88, scores


def test_white_board_on_white_wall_falls_back_to_full_frame() -> None:
    """The sample photo's wall is as bright as the board, so cropping could cut writing off."""
    image = read_image(SAMPLE)
    assert find_board(image) is None
    region = resolve_region(image)
    assert region.source is RegionSource.FULL_FRAME
    assert region.bounding_crop() == (0, 0, image.shape[1], image.shape[0])


def test_manual_crop_wins() -> None:
    image = np.zeros((100, 200, 3), dtype=np.uint8)
    region = resolve_region(image, (10, 20, 30, 40))
    assert region.source is RegionSource.MANUAL
    assert region.bounding_crop() == (10, 20, 30, 40)


def test_dark_frame_has_no_board() -> None:
    image = np.full((300, 400, 3), 40, dtype=np.uint8)
    assert find_board(image) is None
    assert resolve_region(image).source is RegionSource.FULL_FRAME


def test_small_bright_patch_is_not_a_board() -> None:
    image = np.full((300, 400, 3), 60, dtype=np.uint8)
    image[10:40, 10:40] = 250
    assert find_board(image) is None


def test_finds_a_plain_bright_rectangle() -> None:
    image = np.full((300, 400, 3), 70, dtype=np.uint8)
    image[50:250, 60:340] = 240
    image[150, 60:340] = 20  # a grid line must not split the board
    found = find_board(image)
    assert found is not None
    expected = BoardRegion.from_crop((60, 50, 280, 200))
    assert quad_iou(found, expected, 400, 300) > 0.95


@pytest.mark.parametrize("shuffle", [[0, 1, 2, 3], [2, 0, 3, 1], [3, 2, 1, 0]])
def test_order_corners(shuffle: list[int]) -> None:
    pts = np.array([(10, 10), (90, 12), (95, 80), (5, 85)], dtype=np.float64)
    assert order_corners(pts[shuffle]) == ((10, 10), (90, 12), (95, 80), (5, 85))


def test_warp_keeps_aspect_ratio() -> None:
    image = np.zeros((300, 400, 3), dtype=np.uint8)
    region = BoardRegion.from_crop((0, 0, 400, 200))
    assert warp_board(image, region, 640).shape == (320, 640, 3)


def test_iou_of_disjoint_regions_is_zero() -> None:
    a = BoardRegion.from_crop((0, 0, 10, 10))
    b = BoardRegion.from_crop((50, 50, 10, 10))
    assert quad_iou(a, b, 100, 100) == 0.0
    assert quad_iou(a, a, 100, 100) == 1.0
