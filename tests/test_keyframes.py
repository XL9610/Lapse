"""KF-R1 suggested keyframes on synthetic luminance."""

import numpy as np
import pytest

from lapse.core.keyframes import suggest_keyframes


def test_kf_ac1_linear_ramp():
    """KF-AC1."""
    result = suggest_keyframes(np.linspace(0, 6, 300), 0, 299)
    assert len(result) == 4
    assert result[0] == 0
    assert result[-1] == 299
    assert abs(result[1] - 100) <= 1
    assert abs(result[2] - 200) <= 1


@pytest.mark.parametrize(
    "lum",
    [
        np.linspace(0, 2.9, 300),
        np.full(300, 5.0),
        np.concatenate([np.linspace(0, -1.4, 150), np.linspace(-1.4, 0, 151)[1:]]),
    ],
    ids=["ramp_2_9", "flat", "fall_rise_1_4"],
)
def test_kf_ac2_under_3_ev(lum):
    """KF-AC2."""
    assert suggest_keyframes(lum, 0, len(lum) - 1) == [0, len(lum) - 1]


def test_kf_ac5_fall_then_rise():
    """KF-AC5."""
    lum = np.concatenate([np.linspace(0, -4, 201), np.linspace(-4, 0, 200)[1:]])
    assert len(lum) == 400
    result = suggest_keyframes(lum, 0, 399)
    assert len(result) == 5
    assert result[0] == 0
    assert result[-1] == 399
    assert any(abs(i - 200) <= 3 for i in result)


def test_range_offset():
    """KF-R1 clip range offset: indices are absolute (job spec criterion 4; no KF-AC id)."""
    expected = suggest_keyframes(np.linspace(0, 6, 300), 0, 299)
    lum = np.full(400, np.nan)
    lum[50:350] = np.linspace(0, 6, 300)
    assert suggest_keyframes(lum, 50, 349) == [i + 50 for i in expected]


def test_one_frame_range():
    """KF-R1 one-frame range (job spec criterion 5; no KF-AC id)."""
    assert suggest_keyframes([1.0], 0, 0) == [0]


def test_two_frame_jump():
    """KF-R1 two-frame range is not smoothed (job spec criterion 5; no KF-AC id)."""
    assert suggest_keyframes([0.0, 10.0], 0, 1) == [0, 1]


def test_short_ramp_uses_smaller_window():
    """KF-R1 window 19 for a 20-frame range (job spec criterion 5; no KF-AC id)."""
    result = suggest_keyframes(np.linspace(0, 6, 20), 0, 19)
    assert len(result) == 4
    assert result == sorted(set(result))
    assert result[0] == 0
    assert result[-1] == 19


@pytest.mark.parametrize(
    ("lum", "first", "last"),
    [
        (np.zeros(10), 5, 4),
        (np.zeros(10), 0, 10),
        (np.zeros(10), -1, 5),
        (np.zeros((2, 5)), 0, 1),
        (np.array([0.0, 1.0, np.nan, 3.0]), 0, 3),
    ],
    ids=["last_before_first", "last_past_end", "first_negative", "two_d", "nan_in_range"],
)
def test_invalid_input(lum, first, last):
    """KF-R1 invalid input raises ValueError (job spec criterion 6; no KF-AC id)."""
    with pytest.raises(ValueError):
        suggest_keyframes(lum, first, last)
