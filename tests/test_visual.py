"""VIS-R3 jump score on synthetic frames and VIS-R5 threshold on the fixture render_bands.csv."""

import csv

import numpy as np
import pytest

from lapse.core.visual import DEFAULT_THRESHOLD, RADIUS, band_scores, flagged, luma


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
    """VIS-R3 step 2: the 15-frame window keeps its length and shifts inward at both ends."""
    n = 20
    values = [100 + i for i in range(n)]
    result = band_scores([_gray(v) for v in values])
    assert result.residuals.shape == (n, 7)
    band3 = result.residuals[:, 2]
    head = np.median(values[: 2 * RADIUS + 1])
    tail = np.median(values[n - 2 * RADIUS - 1 :])
    for i in range(RADIUS + 1):
        assert band3[i] == pytest.approx(abs(np.log2(values[i] + 1) - np.log2(head + 1)), abs=1e-5)
    for i in range(n - RADIUS - 1, n):
        assert band3[i] == pytest.approx(abs(np.log2(values[i] + 1) - np.log2(tail + 1)), abs=1e-5)
    assert band3[RADIUS] == pytest.approx(0.0, abs=1e-5)
    assert band3[n - 1 - RADIUS] == pytest.approx(0.0, abs=1e-5)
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
