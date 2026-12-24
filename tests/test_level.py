"""TR-R5 to TR-R7 level on the fixture frames.csv luminance and camera exposure."""

import csv
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from lapse.core.frames import FrameMeta, camera_exposure
from lapse.core.level import confirmed_steps, level
from lapse.core.sequence import FrameExposure, detect_gaps

SETS = ["fuji_sunset", "skytree_sunrise", "fuji_moonset"]


def _load(fixtures_dir, name):
    with open(fixtures_dir / "footage" / name / "frames.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    frames = [
        FrameMeta(
            path=Path(row["file"]),
            capture_time=None,
            shutter_s=float(row["shutter_s"]),
            aperture=float(row["aperture"]),
            iso=float(row["iso"]),
            exposure_mode=None,
            camera_model=None,
            metadata_missing=False,
            camera_ev=0.0,
        )
        for row in rows
    ]
    lum = np.array([float(row["lum_ev"]) for row in rows])
    return lum, np.array(camera_exposure(frames))


def _clip(fixtures_dir, name):
    """The SEQ-R7 suggested clip range, which is the frames level runs on."""
    with open(fixtures_dir / "footage" / name / "frames.csv", encoding="utf-8") as f:
        frames = [
            FrameExposure(
                capture_time=datetime.fromisoformat(row["capture_time"]),
                shutter_s=float(row["shutter_s"]),
                aperture=float(row["aperture"]),
                iso=float(row["iso"]),
            )
            for row in csv.DictReader(f)
        ]
    first, last = detect_gaps(frames).suggested
    return slice(first, last + 1)


def _injected(fixtures_dir):
    lum, exp = _load(fixtures_dir, "fuji_sunset")
    lum[120:] += 1 / 3
    exp[120:] += 1 / 3
    return lum, exp


def test_tr_ac3_injected_step(fixtures_dir):
    """TR-AC3."""
    lum, exp = _injected(fixtures_dir)
    steps = confirmed_steps(lum, exp)
    assert np.flatnonzero(np.diff(steps)).tolist() == [119]
    result = level(lum, exp)
    assert np.max(np.abs(np.diff(lum + result.corr))) < 0.03


@pytest.mark.parametrize("name", SETS)
def test_tr_ac4_no_false_steps(fixtures_dir, name):
    """TR-AC4, on the suggested clip: fuji_moonset's stray frames 0-96 are test shots."""
    clip = _clip(fixtures_dir, name)
    lum, exp = (a[clip] for a in _load(fixtures_dir, name))
    assert np.any(np.abs(np.diff(exp)) > 1e-6)
    assert np.all(confirmed_steps(lum, exp) == 0)


def test_tr_ac5_fuji_sunset_correction(fixtures_dir):
    """TR-AC5."""
    lum, exp = _load(fixtures_dir, "fuji_sunset")
    assert np.max(np.abs(level(lum, exp).corr)) <= 0.05


def test_tr_r7_missing_evidence_not_confirmed(fixtures_dir):
    """TR-R7: filled frames are flagged and never evidence for a step."""
    lum, exp = _injected(fixtures_dir)
    lum[119:123] = np.nan
    result = level(lum, exp)
    assert np.flatnonzero(result.filled).tolist() == [119, 120, 121, 122]
    assert np.isfinite(result.corr).all()
    assert np.isfinite(result.target).all()
    filled = lum.copy()
    filled[119:123] = np.interp(np.arange(119, 123), [118, 123], [lum[118], lum[123]])
    assert np.all(confirmed_steps(filled, exp, valid=~result.filled) == 0)
    # With no step confirmed, level's result does not depend on E at all.
    np.testing.assert_array_equal(result.corr, level(filled, np.zeros_like(exp)).corr)


def test_tr_r7_missing_exposure_not_evidence(fixtures_dir):
    """TR-R7: a frame with E = NaN at the injected step is filled and is not evidence."""
    lum, exp = _injected(fixtures_dir)
    exp[120] = np.nan
    result = level(lum, exp)
    assert np.flatnonzero(result.filled).tolist() == [120]
    assert np.isfinite(result.corr).all()
    np.testing.assert_array_equal(result.corr, level(lum, np.zeros_like(exp)).corr)


def test_tr_r7_missing_interpolated(fixtures_dir):
    """TR-R7: a NaN frame is filled from its neighbours."""
    lum, exp = _load(fixtures_dir, "fuji_sunset")
    holed = lum.copy()
    holed[500] = np.nan
    result = level(holed, exp)
    assert result.filled.tolist() == [i == 500 for i in range(len(lum))]
    expected = (lum[499] + lum[501]) / 2
    assert result.target[500] - result.corr[500] == pytest.approx(expected)


def test_tr_ac10_missing_exposure_in_clip(fixtures_dir):
    """TR-AC10."""
    lum, exp = _injected(fixtures_dir)
    holed = exp.copy()
    holed[600] = np.nan
    result = level(lum, holed)
    assert result.filled.tolist() == [i == 600 for i in range(len(lum))]
    replaced = exp.copy()
    replaced[600] = (exp[599] + exp[601]) / 2
    expected = level(lum, replaced)
    np.testing.assert_array_equal(result.corr, expected.corr)


@pytest.mark.parametrize("at", [1, 2, 38, 39])
def test_tr_r5_change_near_ends_not_confirmed(at):
    """TR-R5: an EXIF change below index 3 or within 2 frames of the end is not confirmed."""
    lum = np.zeros(40)
    exp = np.zeros(40)
    lum[at:] += 1.0
    exp[at:] += 1.0
    assert np.all(confirmed_steps(lum, exp) == 0)


def test_tr_r5_change_confirmed_inside():
    """TR-R5: the same step away from the ends is confirmed (control for the edge case)."""
    lum = np.zeros(40)
    exp = np.zeros(40)
    lum[3:] += 1.0
    exp[3:] += 1.0
    assert confirmed_steps(lum, exp)[-1] == pytest.approx(1.0)


def test_tr_r5_short_sequence():
    """TR-R5: fewer than 31 frames use a smaller window."""
    lum = np.linspace(0.0, 1.0, 10) + np.tile([0.02, -0.02], 5)
    result = level(lum, np.zeros(10))
    assert np.isfinite(result.corr).all()
    assert np.any(result.corr != 0)


@pytest.mark.parametrize("n", [1, 2])
def test_tr_r5_tiny_sequence(n):
    """TR-R5: one or two frames are not smoothed."""
    result = level(np.arange(n, dtype=float), np.zeros(n))
    assert result.corr.tolist() == [0.0] * n


@pytest.mark.parametrize(
    ("lum", "exp"),
    [
        (np.zeros(5), np.zeros(4)),
        (np.zeros((2, 3)), np.zeros((2, 3))),
        (np.zeros(0), np.zeros(0)),
        (np.full(5, np.nan), np.zeros(5)),
    ],
    ids=["length", "2d", "empty", "lum_all_nan"],
)
def test_tr_r5_invalid_input(lum, exp):
    """TR-R5 input checks."""
    with pytest.raises(ValueError):
        level(lum, exp)


def test_tr_r7_no_known_exposure_levels_as_a_constant_one():
    """TR-AC18: without any EXIF exposure there are no steps; every frame is flagged."""
    lum = np.linspace(-5, -4, 40) + 0.02 * (np.arange(40) % 2)
    got, constant = level(lum, np.full(40, np.nan)), level(lum, np.zeros(40))
    assert np.array_equal(got.corr, constant.corr)
    assert got.filled.all()


def test_tr_r5_confirmed_steps_length_mismatch():
    """TR-R5 input check on the public step function."""
    with pytest.raises(ValueError):
        confirmed_steps(np.zeros(5), np.zeros(4))
