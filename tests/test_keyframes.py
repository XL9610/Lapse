"""KF-R1 suggested keyframes on synthetic luminance; KF-R3 to KF-R5 keyframe model."""

import copy
import json

import numpy as np
import pytest

import lapse.core.keyframes as keyframes_module
from lapse import guard
from lapse.core.keyframes import (
    frame_params,
    resolve_keyframes,
    suggest_keyframes,
    transition_keys,
)
from lapse.core.transition import interpolate
from lapse.core.transition_frames import transition_frames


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


def _kf_ac7_series():
    lum = np.linspace(0, 6, 300)
    lum[[0, 50, 150]] = np.nan
    return lum


def test_kf_ac7_nan_in_range_filled():
    """KF-AC7."""
    result = suggest_keyframes(_kf_ac7_series(), 0, 299)
    assert len(result) == 4
    assert result[0] == 0
    assert result[-1] == 299
    assert abs(result[1] - 100) <= 1
    assert abs(result[2] - 200) <= 1


def test_kf_ac7_range_offset():
    """KF-AC7 with NaN outside the range and at its first frame (job spec criterion 5)."""
    expected = suggest_keyframes(_kf_ac7_series(), 0, 299)
    lum = np.full(400, np.nan)
    lum[50:350] = _kf_ac7_series()
    assert suggest_keyframes(lum, 50, 349) == [i + 50 for i in expected]


def test_kf_ac7_all_nan_range():
    """KF-AC7 fewer than 2 valid values: only the range ends (job spec criterion 2)."""
    assert suggest_keyframes(np.full(10, np.nan), 0, 9) == [0, 9]


def test_kf_ac7_one_valid_value():
    """KF-AC7 fewer than 2 valid values: only the range ends (job spec criterion 3)."""
    lum = np.full(10, np.nan)
    lum[4] = 2.0
    assert suggest_keyframes(lum, 0, 9) == [0, 9]


def test_kf_ac7_one_frame_nan():
    """KF-AC7 one-frame range whose only value is NaN (job spec criterion 4)."""
    assert suggest_keyframes([np.nan], 0, 0) == [0]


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
    ],
    ids=["last_before_first", "last_past_end", "first_negative", "two_d"],
)
def test_invalid_input(lum, first, last):
    """KF-R1 invalid input raises ValueError (job spec criterion 6; no KF-AC id)."""
    with pytest.raises(ValueError):
        suggest_keyframes(lum, first, last)


NAMES = [f"F{i:02d}.ARW" for i in range(10)]
EXPOSURES = {"F02.ARW": -3.0, "F05.ARW": 1.0, "F08.ARW": 2.0}


@pytest.fixture
def base(fixtures_dir):
    path = fixtures_dir / "lightcraft" / "camera_defaults_fuji_sunset.json"
    return json.loads(path.read_text(encoding="utf-8"))["result"]


@pytest.fixture
def keyframes(base):
    out = {}
    for name, ev in EXPOSURES.items():
        params = copy.deepcopy(base)
        params["light"]["exposure"] = ev
        out[name] = params
    return out


def test_kf_ac3_same_files_after_range_change(keyframes):
    """KF-AC3."""
    for first, last in [(0, 9), (3, 9)]:
        result = resolve_keyframes(keyframes, NAMES, first, last)
        assert {k.name for k in result} == set(EXPOSURES)
        for k in result:
            assert k.position == NAMES.index(k.name)
    in_range = {k.name: k.in_range for k in resolve_keyframes(keyframes, NAMES, 3, 9)}
    assert in_range == {"F02.ARW": False, "F05.ARW": True, "F08.ARW": True}


def test_kf_ac3_out_of_range_keyframes_excluded(keyframes, base):
    """KF-AC3."""
    keys = transition_keys(keyframes, NAMES, 3, 9)
    assert [p for p, _ in keys] == [5, 8]
    without_f02 = [(5, keyframes["F05.ARW"]), (8, keyframes["F08.ARW"])]
    result = frame_params(keyframes, NAMES, 3, 9, base)
    assert result == [interpolate(without_f02, p) for p in range(3, 10)]
    assert [r["light"]["exposure"] for r in result[:3]] == [1.0, 1.0, 1.0]
    assert all(r["light"]["exposure"] != -3.0 for r in result)

    assert [p for p, _ in transition_keys(keyframes, NAMES, 0, 9)] == [2, 5, 8]
    widened = frame_params(keyframes, NAMES, 0, 9, base)
    assert [r["light"]["exposure"] for r in widened[:3]] == [-3.0, -3.0, -3.0]


def test_kf_r5_resorted_frames(keyframes):
    """KF-R5 (job spec criterion 3; no KF-AC id)."""
    for names in [NAMES[::-1], [NAMES[i] for i in (7, 2, 9, 0, 5, 1, 8, 3, 6, 4)]]:
        for k in resolve_keyframes(keyframes, names, 0, 9):
            assert k.position == names.index(k.name)
        positions = [p for p, _ in transition_keys(keyframes, names, 0, 9)]
        assert positions == sorted(positions)
        assert len(positions) == 3


def test_kf_r3_missing_file(keyframes, base):
    """KF-R3 (job spec criterion 4; no KF-AC id)."""
    keyframes = {**keyframes, "A_GONE.ARW": copy.deepcopy(base)}
    result = resolve_keyframes(keyframes, NAMES, 0, 9)
    assert len(result) == 4
    assert result[-1].name == "A_GONE.ARW"
    assert result[-1].position is None
    assert result[-1].in_range is False
    assert all(k.position is not None for k in result[:-1])
    assert [p for p, _ in transition_keys(keyframes, NAMES, 0, 9)] == [2, 5, 8]
    assert len(frame_params(keyframes, NAMES, 0, 9, base)) == 10


@pytest.mark.parametrize(
    ("kf_names", "first", "last"),
    [([], 2, 6), (["F00.ARW", "F01.ARW", "F09.ARW"], 2, 6)],
    ids=["empty", "all_out_of_range"],
)
def test_kf_r4_no_keyframes_uses_base(base, monkeypatch, kf_names, first, last):
    """KF-R4 (job spec criterion 5; no KF-AC id)."""
    keyframes = {name: {"light": {"exposure": 9.0}} for name in kf_names}
    original = copy.deepcopy(base)

    def fail(*args, **kwargs):
        raise AssertionError("interpolate must not be called")

    monkeypatch.setattr(keyframes_module, "interpolate", fail)
    result = frame_params(keyframes, NAMES, first, last, base)
    assert len(result) == last - first + 1
    assert all(r == base for r in result)
    result[0]["light"]["exposure"] = 5.0
    assert base == original
    assert all(r == base for r in result[1:])


@pytest.mark.parametrize("func", [resolve_keyframes, transition_keys, frame_params])
@pytest.mark.parametrize(
    ("names", "first", "last"),
    [
        (NAMES, 5, 4),
        (NAMES, -1, 5),
        (NAMES, 0, 10),
        (["F00.ARW", "F01.ARW", "F00.ARW"], 0, 2),
    ],
    ids=["last_before_first", "first_negative", "last_past_end", "duplicate_names"],
)
def test_model_invalid_input(func, names, first, last, keyframes, base):
    """KF-R3 range validation (job spec criterion 6; no KF-AC id)."""
    args = (keyframes, names, first, last) + ((base,) if func is frame_params else ())
    with pytest.raises(ValueError):
        func(*args)


@pytest.mark.parametrize("windows", [True, False])
def test_a_case_only_rename_keeps_the_keyframe(keyframes, monkeypatch, windows):
    monkeypatch.setattr(guard, "WINDOWS", windows)  # the match does not depend on the platform
    names = [n.replace("ARW", "arw") if n == "F05.ARW" else n for n in NAMES]
    found = {k.name: k for k in resolve_keyframes(keyframes, names, 2, 8)}
    assert found["F05.ARW"].position == 5 and found["F05.ARW"].in_range
    assert found["F05.ARW"].name == "F05.ARW"  # the stored spelling, so keyframes[k.name] works
    # step 3's file list: the stored names of the in-range keyframes
    listed = resolve_keyframes(dict.fromkeys(keyframes, {}), names, 2, 8)
    assert [k.name for k in listed if k.in_range] == ["F02.ARW", "F05.ARW", "F08.ARW"]
    keys = transition_keys(keyframes, names, 2, 8)
    assert [p for p, _ in keys] == [2, 5, 8]


def test_a_case_only_rename_keeps_the_keyframe_in_the_transition_frames(keyframes, monkeypatch):
    monkeypatch.setattr(guard, "WINDOWS", True)
    names = [n.replace("ARW", "arw") if n == "F05.ARW" else n for n in NAMES]
    frames = transition_frames(keyframes, names, [0.0] * 10, [0.0] * 10, 0, 9, keyframes["F02.ARW"])
    assert [f.is_keyframe for f in frames] == [i in (2, 5, 8) for i in range(10)]
    assert frames[5].params["light"]["exposure"] == 1.0


def test_an_exact_name_wins_and_an_ambiguous_case_match_is_none(keyframes, monkeypatch):
    monkeypatch.setattr(guard, "WINDOWS", True)
    names = [*NAMES[:5], "F05.arw", "F05.Arw", *NAMES[7:]]
    found = {k.name: k for k in resolve_keyframes(keyframes, names, 0, 9)}
    assert found["F05.ARW"].position is None and not found["F05.ARW"].in_range  # two candidates
    assert found["F02.ARW"].position == 2
    exact = [*NAMES[:5], "F05.ARW", "F05.arw", *NAMES[7:]]
    found = {k.name: k for k in resolve_keyframes(keyframes, exact, 0, 9)}
    assert found["F05.ARW"].position == 5
    frames = transition_frames(keyframes, names, [0.0] * 10, [0.0] * 10, 0, 9, {})
    assert [f.is_keyframe for f in frames] == [i in (2, 8) for i in range(10)]  # nothing guessed
