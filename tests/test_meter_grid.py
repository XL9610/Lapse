"""SEQ-AC16: the metering grid and the reference region (SEQ-R9); VIS-R2 with a region."""

import math

import numpy as np
import pytest

from lapse.core import meter
from lapse.core.meter import align_region, lum_ev, meter_grid, meter_lum_grid, region_lum
from lapse.core.visual import brightness_curve, mean_log_brightness


def _split_image(rows=640, cols=960):
    rng = np.random.default_rng(3)
    img = np.empty((rows, cols, 3), np.float32)
    img[: rows // 2] = rng.uniform(0.3, 0.6, (rows // 2, cols, 1))
    img[rows // 2 :] = rng.uniform(0.01, 0.05, (rows - rows // 2, cols, 1))
    return img


def test_seq_ac16_half_images_match_lum_ev_of_the_half():
    img = _split_image()
    grid = meter_grid(img)
    top = region_lum(grid, (0.0, 0.0, 1.0, 0.5))
    bottom = region_lum(grid, (0.0, 0.5, 1.0, 1.0))
    assert top == pytest.approx(lum_ev(img[:320]), abs=0.001)
    assert bottom == pytest.approx(lum_ev(img[320:]), abs=0.001)
    assert top - bottom > 2


@pytest.mark.parametrize("shape", [(640, 960), (900, 600), (100, 150), (500, 500)])
def test_seq_ac16_whole_frame_region_matches_lum_ev(shape):
    img = _split_image(*shape)
    assert region_lum(meter_grid(img), (0, 0, 1, 1)) == pytest.approx(lum_ev(img), abs=0.001)


def test_seq_ac16_clipped_and_black_pixels_are_left_out():
    img = np.full((320, 480, 3), 0.25, np.float32)
    img[:, 240:] = 1.0
    img[100:200, :120] = 0.0
    assert region_lum(meter_grid(img), (0, 0, 1, 1)) == pytest.approx(-2.0, abs=0.001)
    assert math.isnan(region_lum(meter_grid(img), (0.5, 0.0, 1.0, 1.0)))


@pytest.mark.parametrize(
    ("shape", "expected"),
    [((640, 960), (32, 48)), ((600, 600), (32, 48)), ((960, 640), (48, 32))],
)
def test_seq_ac16_grid_shape_follows_orientation(shape, expected):
    grid = meter_grid(np.full((*shape, 3), 0.25, np.float32))
    assert grid.shape == (2, *expected) and grid.dtype == np.float32


def test_seq_ac16_counts_are_the_valid_pixels():
    img = np.full((64, 96, 3), 0.25, np.float32)
    assert meter_grid(img)[1].sum() == 64 * 96


def test_seq_ac16_align_region_snaps_to_the_nearest_line():
    x0, y0, x1, y1 = align_region((0.26, 0.11, 0.74, 0.9), 32, 48)
    assert (x0, x1) == (12 / 48, 36 / 48)
    assert (y0, y1) == (4 / 32, 29 / 32)
    assert align_region((0, 0, 1, 1), 32, 48) == (0, 0, 1, 1)
    # portrait: 32 columns, 48 rows
    assert align_region((0.26, 0.26, 0.74, 0.74), 48, 32) == (8 / 32, 12 / 48, 24 / 32, 36 / 48)


@pytest.mark.parametrize(
    "region",
    [(0.1, 0.1, 0.11, 0.9), (0.1, 0.1, 0.9, 0.11), (0.5, 0.1, 0.4, 0.9), (0.1, 0.9, 0.9, 0.1)]
    + [(-0.1, 0, 1, 1), (0, 0, 1.5, 1), (0, 0, 0, 1), (0.1, 0.1, 0.1, 0.9), (0, 0, math.nan, 1)],
)
def test_seq_ac16_align_region_refuses_bad_boxes(region):
    with pytest.raises(ValueError, match="参考区域"):
        align_region(region, 32, 48)


def test_vis_r2_region_crops_the_preview():
    frame = np.empty((64, 96, 3), np.uint8)
    frame[:32] = 200
    frame[32:] = 40
    top = mean_log_brightness(frame[:32])
    assert mean_log_brightness(frame, (0, 0, 1, 0.5)) == top
    assert mean_log_brightness(frame, (0.25, 0.5, 0.75, 1.0)) == mean_log_brightness(
        frame[32:, 24:72]
    )
    assert mean_log_brightness(frame, None) == mean_log_brightness(frame)
    curve = brightness_curve([frame, None], (0, 0, 1, 0.5))
    assert curve[0] == top and math.isnan(curve[1])
    assert np.array_equal(brightness_curve([frame]), [mean_log_brightness(frame)])


def _old_lum_ev(lin):
    """`lum_ev` as it was before the grid existed (a private copy)."""
    y = meter._resize_linear(lin, meter.METER_MAX_SIDE) @ meter._WEIGHTS
    valid = y[(y > 1e-5) & (y < 0.98)]
    return float(np.mean(np.log2(valid))) if valid.size else float("nan")


def _images():
    rng = np.random.default_rng(7)
    return [
        rng.random((1500, 2200, 3), dtype=np.float32) ** 3,
        rng.random((900, 600, 3), dtype=np.float32),
        np.full((64, 96, 3), 0.25, np.float32),
        np.zeros((200, 300, 3), np.float32),
        np.ones((200, 300, 3), np.float32),
        (rng.random((1100, 1100, 3), dtype=np.float32) * 1.2).clip(0, 1),
    ]


def test_lum_ev_without_a_region_is_bit_for_bit_the_old_computation():
    for img in _images():
        old = _old_lum_ev(img)
        new = lum_ev(img)
        assert (np.isnan(old) and np.isnan(new)) or old == new
        pair = meter_lum_grid(img)[0]
        assert (np.isnan(old) and np.isnan(pair)) or old == pair


def test_metering_resizes_to_1024_once_per_frame(monkeypatch):
    calls = []
    real = meter._resize_linear
    monkeypatch.setattr(meter, "_resize_linear", lambda *a: calls.append(a[1]) or real(*a))
    meter_lum_grid(np.full((1500, 2200, 3), 0.25, np.float32))
    assert calls == [1024]


def test_float32_grid_whole_frame_error_is_far_below_the_limits():
    worst = 0.0
    for img in _images():
        grid = meter_grid(img)
        assert grid.dtype == np.float32
        old = _old_lum_ev(img)
        if np.isnan(old):
            assert np.isnan(region_lum(grid, (0, 0, 1, 1)))
            continue
        worst = max(worst, abs(region_lum(grid, (0, 0, 1, 1)) - old))
    assert worst < 1e-4
