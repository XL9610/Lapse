"""VIS-R3 score and VIS-R6 to R8 deflicker LUTs on synthetic frames; VIS-R5 on render_bands.csv."""

import csv

import numpy as np
import pytest
from PIL import Image

from lapse.core.visual import (
    DEFAULT_THRESHOLD,
    RADIUS,
    _fit_channel,
    _isotonic,
    _smooth,
    apply_lut,
    band_residuals,
    band_scores,
    end_trend,
    fit_lut,
    fit_luts,
    flagged,
    level_offsets,
    luma,
    luma_scores,
    recheck,
    window_bounds,
)


def _scores(fixtures_dir, name):
    with open(fixtures_dir / "footage" / name / "render_bands.csv", encoding="utf-8") as f:
        return [float(row["score"]) for row in csv.DictReader(f)]


def _gray(value, shape=(20, 20)):
    return np.full((*shape, 3), value, dtype=np.uint8)


def _regions(values, counts, side=100):
    """A side x side gray frame filled row-major with ``counts[k]`` pixels of ``values[k]``."""
    flat = np.repeat(np.array(values, dtype=np.uint8), counts)
    assert len(flat) == side * side
    return np.repeat(flat.reshape(side, side, 1), 3, axis=2)


def test_vis_ac1_fuji_sunset_does_not_trigger(fixtures_dir):
    """VIS-AC1: the fuji sunset scores stay at or under the default T."""
    assert flagged(_scores(fixtures_dir, "fuji_sunset")) == (False, [])


def test_vis_ac2_skytree_sunrise_triggers(fixtures_dir):
    """VIS-AC2: the skytree sunrise scores trigger and flag frames 292 and 293."""
    triggered, frames = flagged(_scores(fixtures_dir, "skytree_sunrise"))
    assert triggered
    assert {292, 293} <= set(frames)
    assert frames == sorted(frames)


def test_flagged_honours_threshold(fixtures_dir):
    """VIS-R5: T is a parameter and a score equal to T does not trigger."""
    assert DEFAULT_THRESHOLD == 0.04
    assert flagged(_scores(fixtures_dir, "skytree_sunrise"), threshold=0.2) == (False, [])
    assert flagged([0.01, 0.04, 0.05], threshold=0.04) == (True, [2])
    assert flagged([0.1, 0.1], threshold=0.1) == (False, [])


def test_window_shifts_inward_at_the_ends():
    """VIS-R3 step 2: at both ends the reference of the shifted window is moved to the frame."""
    n = 20
    values = [100 + i for i in range(n)]
    result = band_scores([_gray(v) for v in values])
    assert result.residuals.shape == (n, 7)
    band3 = result.residuals[:, 2]
    np.testing.assert_allclose(band3, 0, atol=1e-5)
    assert np.isnan(np.delete(result.residuals, 2, axis=1)).all()
    np.testing.assert_allclose(result.score, band3)


@pytest.mark.parametrize(("small", "kept"), [(100, False), (199, False), (200, True)])
def test_band_skipping(small, kept):
    """VIS-R3 step 3: band 0 and bands under 2% of the pixels never set the score."""
    base = _regions([10, 100, 200], [3000, 7000 - small, small])
    jump = _regions([30, 100, 240], [3000, 7000 - small, small])
    frames = [base] * 15
    frames[7] = jump
    result = band_scores(frames)
    assert result.residuals.shape == (15, 7)
    row = result.residuals[7]
    assert row[2] == pytest.approx(0.0, abs=1e-5)
    expected = abs(np.log2(241) - np.log2(201))
    if kept:
        assert row[5] == pytest.approx(expected, abs=1e-5)
        assert result.score[7] == pytest.approx(expected, abs=1e-5)
    else:
        assert np.isnan(row[5])
        assert result.score[7] == pytest.approx(0.0, abs=1e-5)
    assert np.isnan(np.delete(row, [2, 5])).all()


def test_score_is_max_of_bands():
    """VIS-R3 step 5: the score is the larger residual of two changed bands."""
    base = _regions([100, 170], [5000, 5000])
    jump = _regions([108, 175], [5000, 5000])
    frames = [base] * 15
    frames[7] = jump
    result = band_scores(frames)
    r3 = abs(np.log2(109) - np.log2(101))
    r5 = abs(np.log2(176) - np.log2(171))
    assert result.residuals[7, 2] == pytest.approx(r3, abs=1e-6)
    assert result.residuals[7, 4] == pytest.approx(r5, abs=1e-6)
    assert result.score[7] == pytest.approx(max(r3, r5), abs=1e-6)
    assert result.score[0] == pytest.approx(0.0, abs=1e-6)


def test_all_dark_scores_zero():
    """Every band skipped: the score is 0.0."""
    result = band_scores([_gray(5 + i) for i in range(16)])
    assert np.isnan(result.residuals).all()
    assert (result.score == 0.0).all()


def test_luma_downscales_to_long_edge():
    """VIS-R3 step 1: long edge shrinks to 480, never upscales; Y on the 8-bit scale."""
    assert luma(np.zeros((960, 1440, 3), np.uint8)).shape == (320, 480)
    assert luma(np.zeros((480, 300, 3), np.uint8)).shape == (480, 300)
    assert luma(np.zeros((40, 60, 3), np.uint8)).shape == (40, 60)
    rgb = np.zeros((2, 2, 3), np.uint8)
    rgb[..., 0], rgb[..., 1], rgb[..., 2] = 100, 200, 50
    expected = 0.2126 * 100 + 0.7152 * 200 + 0.0722 * 50
    np.testing.assert_allclose(luma(rgb), expected, rtol=1e-6)


def _gradient(shape=(540, 960), top=255.0):
    """A smooth horizontal gray gradient from 0 to ``top``, as float RGB."""
    row = np.linspace(0, top, shape[1])
    return np.repeat(np.broadcast_to(row, shape)[..., None], 3, axis=2)


def _ac3_frames(bumped_at=(9, 10, 11)):
    """21 identical gradients; in the ``bumped_at`` frames the 100-150 pixels are raised by 8%."""
    base = np.rint(_gradient()).astype(np.uint8)
    bumped = base.astype(float)
    band = (base >= 100) & (base <= 150)
    bumped[band] *= 1.08
    bumped = np.clip(np.rint(bumped), 0, 255).astype(np.uint8)
    return [bumped if i in bumped_at else base for i in range(21)]


def test_vis_ac3_deflicker_removes_the_jump():
    """VIS-AC3: the 3 bumped frames score over 0.04 before and under 0.02 after the fit."""
    frames = _ac3_frames()
    before, after = recheck(frames, fit_luts(frames))
    jumped = [9, 10, 11]
    others = [i for i in range(21) if i not in jumped]
    assert (before.score[jumped] > 0.04).all()
    assert (before.score[others] < 0.01).all()
    assert (after.score[jumped] < 0.02).all()


@pytest.mark.parametrize("d", [0.013, 0.045])
def test_vis_ac4_an_even_change_is_not_flattened(d):
    """VIS-AC4: 0.013 EV per frame is the fastest real sunset; 0.045 EV shows the limit."""
    n, r = 30, RADIUS
    base = _gradient(top=100.0)
    frames = [np.rint(base * 2 ** (d * i)).astype(np.uint8) for i in range(n)]
    assert max(f.max() for f in frames) < 255
    luts = fit_luts(frames)
    change = np.array(
        [
            abs(np.log2(luma(apply_lut(f, lut)).mean()) - np.log2(luma(f).mean()))
            for f, lut in zip(frames, luts, strict=True)
        ]
    )
    gap = np.array([max(r - i, i - (n - 1 - r), 0) for i in range(n)])
    assert (change[gap == 0] <= 0.005).all(), change
    assert (change <= (0.01 if d < 0.02 else d * gap / 3 + 0.005)).all(), change


def test_vis_ac5_luts_are_monotonic():
    """VIS-AC5: every LUT is non-decreasing, even where the raw per-level fit is not."""
    rng = np.random.default_rng(0)
    gradient = np.rint(_gradient((200, 256))).astype(np.uint8)
    inverted = 255 - gradient
    frames = [inverted, inverted, gradient, inverted, inverted]
    raw = np.arange(256) + level_offsets(gradient[..., 0], inverted[..., 0])
    assert (np.diff(raw) < 0).any()
    noisy = [rng.integers(0, 256, (60, 80, 3), dtype=np.uint8) for _ in range(9)]
    for sequence in (frames, noisy):
        luts = fit_luts(sequence)
        assert np.all(np.diff(luts, axis=2) >= 0)


def test_vis_ac5_strength_zero_is_identity():
    """VIS-AC5: at 0% strength every frame comes out pixel for pixel unchanged."""
    frames = _ac3_frames()
    luts = fit_luts(frames, strength=0)
    for frame, lut in zip(frames, luts, strict=True):
        assert np.array_equal(apply_lut(frame, lut), frame)


@pytest.mark.parametrize("bumped", [(18, 19, 20), (0, 1, 2)])
def test_vis_ac13_deflicker_removes_the_jump_at_the_ends(bumped):
    """VIS-AC13: 3 bumped frames at either end score over 0.04 before and under 0.02 after."""
    frames = _ac3_frames(bumped)
    before, after = recheck(frames, fit_luts(frames))
    assert (before.score[list(bumped)] > 0.04).all()
    assert (after.score[list(bumped)] < 0.02).all()


def test_end_frames_are_fitted_and_a_single_frame_is_identity():
    """VIS-R6 step 1: the window is not shortened, so end LUTs move; one frame stays identity."""
    identity = np.broadcast_to(np.arange(256.0), (3, 256))
    frames = _ac3_frames()[8:13]
    assert not np.array_equal(frames[0], frames[1])
    assert not np.array_equal(frames[-1], frames[-2])
    luts = fit_luts(frames)
    assert np.abs(luts[0] - identity).max() > 1
    assert np.abs(luts[-1] - identity).max() > 1
    single = fit_luts([frames[1]])
    assert single.shape == (1, 3, 256)
    np.testing.assert_allclose(single[0], identity, atol=1e-6)


def test_level_offsets_weights_and_interpolation():
    """VIS-R6 step 3: 200 pixels take the full offset, 100 take half, under 20 are interpolated."""
    values = np.repeat(np.array([50, 75, 100], np.uint8), [200, 10, 100])
    reference = np.full(values.shape, 128.0)
    offsets = level_offsets(values, reference)
    full = 128 - 50
    half = (128 - 100) * 0.5
    assert offsets[50] == pytest.approx(full)
    assert offsets[100] == pytest.approx(half)
    assert offsets[75] == pytest.approx((full + half) / 2)
    assert offsets[0] == pytest.approx(full)
    assert offsets[255] == pytest.approx(half)
    assert (level_offsets(values[200:210], reference[200:210]) == 0).all()


def _ac15_channel():
    """One channel: clipped pixels at levels 0 and 1 over a big level 3, the rest identity."""
    levels = [0, 1, *range(2, 255)]
    counts = [450, 300, *[32000 if v == 3 else 200 for v in range(2, 255)]]
    means = {0: 27.0, 1: 18.0, 3: 3.3}
    values = np.repeat(np.array(levels, np.uint8), counts)
    reference = np.repeat(np.array([means.get(v, float(v)) for v in levels]), counts)
    return values, reference


def _old_fit(values, reference):
    """The pre-KI-8 step 4: unweighted edge-padded 9-level mean, then a running maximum."""
    offset = level_offsets(values, reference)
    smooth = np.convolve(np.pad(offset, 4, mode="edge"), np.full(9, 1 / 9), mode="valid")
    return np.maximum.accumulate(np.clip(np.arange(256) + smooth, 0, 255))


def test_vis_ac15_clipped_pixels_do_not_drag_the_low_levels():
    """VIS-AC15: a few clipped pixels at levels 0 and 1 leave level 3 and levels 0-8 low."""
    values, reference = _ac15_channel()
    old = _old_fit(values, reference)
    assert old[3] >= 16.5
    lut = _fit_channel(values, reference, 100.0)
    assert lut[3] <= 4.5
    assert lut[0:9].max() <= 9
    assert (np.diff(lut) >= 0).all()


def test_levels_0_and_255_copy_the_correction_of_their_neighbour():
    """VIS-R6 step 4: levels 0 and 255 take no part and get the corrections of 1 and 254."""
    rng = np.random.default_rng(1)
    values = rng.integers(0, 256, 60000).astype(np.uint8)
    reference = np.clip(values + 5.0 + rng.normal(0, 3, values.shape), 0, 255)
    lut = _fit_channel(values, reference, 100.0)
    assert lut[1] - 1 > 0
    assert lut[0] == pytest.approx(lut[1] - 1)
    assert lut[255] == pytest.approx(min(lut[254] + 1, 255))


def test_levels_beyond_the_populated_range_keep_the_nearest_correction():
    """VIS-R6 step 3-4: no pixels above or below the fitted levels keeps a flat correction."""
    rng = np.random.default_rng(2)
    values = rng.integers(20, 181, 60000).astype(np.uint8)
    reference = values + 5.0
    lut = _fit_channel(values, reference, 100.0)
    for level in (0, 10, 190, 200, 230, 250):
        assert lut[level] - level == pytest.approx(5, abs=0.5)
    assert (np.diff(lut) >= 0).all()


def test_smoothing_keeps_the_offset_without_pixels_and_isotonic_is_weighted():
    """VIS-R6 step 4: an empty window keeps its offset; 5 (w 1) then 3 (w 3) pool to 3.5."""
    offset = np.arange(256.0)
    weight = np.zeros(256)
    weight[100:103] = 1.0
    smooth = _smooth(offset, weight)
    assert smooth[200] == 200.0
    assert smooth[101] == pytest.approx(101.0)
    assert smooth[96] == pytest.approx(100.0)
    pooled = _isotonic(np.array([5.0, 3.0]), np.array([1.0, 3.0]))
    np.testing.assert_allclose(pooled, [3.5, 3.5])
    assert np.maximum.accumulate([5.0, 3.0])[1] == 5.0


def _sunset(n, ev_per_frame=0.01, jump=None, ev=0.0):
    """A textured scene that gets steadily darker; frame ``jump`` is ``ev`` brighter."""
    scene = 60 + 120 * np.random.default_rng(4).random((120, 160, 3))
    ev_of = [ev * (i == jump) - ev_per_frame * i for i in range(n)]
    return [np.rint(scene * 2.0**e).astype(np.uint8) for e in ev_of]


def test_a_steady_change_is_no_flicker_at_the_ends():
    """VIS-AC16: a steady change scores nothing, and its ends are not pulled inward."""
    frames = _sunset(30)
    luts = fit_luts(frames)
    assert band_scores(frames).score.max() < 0.01
    for i in (0, 29):
        kept = np.mean([luts[i][c][frames[i][..., c]].mean() for c in range(3)])
        assert np.log2(kept / frames[i].mean()) == pytest.approx(0, abs=0.01)


@pytest.mark.parametrize("jump", [0, 2, 15, 27, 29])
def test_a_jump_in_a_steady_change_is_found_and_corrected_anywhere(jump):
    frames = _sunset(30, jump=jump, ev=0.1)
    before, after = recheck(frames, fit_luts(frames))
    assert before.score.argmax() == jump
    assert before.score[jump] == pytest.approx(0.1, abs=0.02)
    assert np.delete(before.score, jump).max() < 0.02
    assert after.score.max() < 0.03


def test_apply_lut_at_any_resolution():
    """VIS-R7: LUTs fitted on small frames map an image of another size, rounded per pixel."""
    rng = np.random.default_rng(1)
    frames = [rng.integers(0, 256, (40, 60, 3), dtype=np.uint8) for _ in range(5)]
    lut = fit_luts(frames)[2]
    image = rng.integers(0, 256, (123, 77, 3), dtype=np.uint8)
    out = apply_lut(image, lut)
    assert out.shape == image.shape
    assert out.dtype == np.uint8
    for c in range(3):
        expected = np.clip(np.rint(lut[c][image[..., c]]), 0, 255)
        assert np.array_equal(out[..., c], expected)
    with pytest.raises(ValueError):
        apply_lut(image[..., 0], lut)
    with pytest.raises(ValueError):
        apply_lut(image, lut[:2])


@pytest.mark.parametrize("kwargs", [{"radius": -1}, {"strength": -1}, {"strength": 101}])
def test_fit_luts_rejects_bad_parameters(kwargs):
    """fit_luts refuses a negative radius and a strength outside 0-100."""
    with pytest.raises(ValueError):
        fit_luts([_gray(100)], **kwargs)


def test_fit_luts_rejects_no_frames():
    with pytest.raises(ValueError):
        fit_luts([])


@pytest.mark.parametrize("n", [3, 9, 21])
def test_per_frame_functions_equal_the_whole_set_functions(n):
    rng = np.random.default_rng(n)
    frames = [rng.integers(40, 200, (30, 40, 3), dtype=np.uint8) for _ in range(n)]
    luts = fit_luts(frames, 2, 70)
    scores = band_scores(frames, 2)
    lumas = [luma(f) for f in frames]
    assert np.array_equal(luma_scores(lumas, 2).residuals, scores.residuals, equal_nan=True)
    for i in range(n):
        lo, hi = window_bounds(i, n, 2)
        assert hi - lo == min(n, 5)
        lut = fit_lut(frames[lo:hi], i - lo, 70, end_trend(frames, i, n, 2))
        assert np.array_equal(lut, luts[i])
        row = band_residuals(lumas[lo:hi], i - lo, end_trend(lumas, i, n, 2))
        assert np.array_equal(row, scores.residuals[i], equal_nan=True)


def test_vis_r3_pictures_of_other_sizes_are_scored_and_fitted_at_one_size():
    """VIS-AC16: a crop that changes between key frames; one row less must not change the result."""
    frames = [f.transpose(1, 0, 2) for f in _ac3_frames()]  # the gradient runs down the picture
    odd = [np.asarray(Image.fromarray(f).resize((540, 960 - i % 2))) for i, f in enumerate(frames)]
    assert band_scores(odd).score == pytest.approx(band_scores(frames).score, abs=0.01)
    luts, equal = fit_luts(odd), fit_luts(frames)
    # the levels the pictures have; the others are carried on from them
    assert np.abs(luts - equal)[:, :, 20:230].mean() < 0.3
    wide = [f if i % 2 else f[60:480] for i, f in enumerate(frames)]  # 540x960 beside 540x420
    assert np.isfinite(band_scores(wide).score).all()
