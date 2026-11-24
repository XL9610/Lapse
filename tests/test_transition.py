"""TR-R1/TR-R2 interpolation and TR-R4 level on the fuji_sunset camera defaults."""

import copy
import json

import pytest

from lapse.core.transition import apply_level, interpolate


@pytest.fixture
def defaults(fixtures_dir):
    path = fixtures_dir / "lightcraft" / "camera_defaults_fuji_sunset.json"
    return json.loads(path.read_text(encoding="utf-8"))["result"]


def _params(defaults, **overrides):
    """Deep copy of ``defaults`` with ``section__key=value`` overrides."""
    params = copy.deepcopy(defaults)
    for name, value in overrides.items():
        section, key = name.split("__")
        params[section][key] = value
    return params


def test_tr_ac1_exposure(defaults):
    """TR-AC1."""
    keys = [
        (0, _params(defaults, light__exposure=0.0)),
        (10, _params(defaults, light__exposure=1.0)),
    ]
    assert interpolate(keys, 5)["light"]["exposure"] == pytest.approx(0.5)


def test_tr_ac1_temperature_mired(defaults):
    """TR-AC1."""
    keys = [
        (0, _params(defaults, wb__temp=3000.0)),
        (10, _params(defaults, wb__temp=6000.0)),
    ]
    temp = interpolate(keys, 5)["wb"]["temp"]
    assert temp == pytest.approx(4000.0)
    assert temp != pytest.approx(4500.0)


def test_tr_ac2_non_numeric_take_earlier(defaults):
    """TR-AC2."""
    a = _params(
        defaults,
        profile__id="lc.color",
        enhance__raw_details=False,
        curve__master=[[0, 0], [255, 255]],
        wb__mode="asShot",
    )
    b = _params(
        defaults,
        profile__id="lc.mono",
        enhance__raw_details=True,
        curve__master=[[0, 20], [255, 235]],
        wb__mode="custom",
    )
    result = interpolate([(0, a), (10, b)], 5)
    assert result["profile"]["id"] == a["profile"]["id"]
    assert result["enhance"]["raw_details"] == a["enhance"]["raw_details"]
    assert result["curve"]["master"] == a["curve"]["master"]
    assert result["wb"]["mode"] == a["wb"]["mode"]


def test_tr_ac2_outside_keyframes_hold(defaults):
    """TR-AC2."""
    a = _params(defaults, light__exposure=-1.0)
    b = _params(defaults, light__exposure=2.0)
    keys = [(10, a), (20, b)]
    assert interpolate(keys, 0) == a
    assert interpolate(keys, 9) == a
    assert interpolate(keys, 25) == b


def test_tr_r2_single_keyframe(defaults):
    """TR-R2 single keyframe applies to every frame (job spec criterion 5; no TR-AC id)."""
    a = _params(defaults, light__exposure=0.7)
    keys = [(7, a)]
    for position in (0, 7, 100):
        assert interpolate(keys, position) == a


def test_on_keyframe(defaults):
    """TR-R1 position on a middle keyframe (job spec criterion 6; no TR-AC id)."""
    keys = [
        (0, _params(defaults, light__exposure=0.0)),
        (10, _params(defaults, light__exposure=1.3, wb__temp=4200.0)),
        (20, _params(defaults, light__exposure=2.0)),
    ]
    assert interpolate(keys, 10) == keys[1][1]


@pytest.mark.parametrize("position", [-3, 0, 5, 10, 12])
def test_fresh_copy(defaults, position):
    """TR-R1 result shares nothing with the inputs (job spec criterion 7; no TR-AC id)."""
    keys = [
        (0, _params(defaults, light__exposure=0.0, curve__master=[[0, 0]])),
        (10, _params(defaults, light__exposure=1.0, curve__master=[[0, 10]])),
    ]
    before = copy.deepcopy(keys)
    result = interpolate(keys, position)
    result["light"]["exposure"] = 99
    result["curve"]["master"].append(1)
    result["wb"]["mode"] = "changed"
    assert keys == before


@pytest.mark.parametrize("side", [0, 1])
def test_key_in_one_side_only(defaults, side):
    """TR-R1 key present in one keyframe only (job spec criterion 8; no TR-AC id)."""
    params = [
        _params(defaults, light__exposure=0.0),
        _params(defaults, light__exposure=1.0),
    ]
    params[side]["light"]["extra"] = {"nested": [1, 2]}
    params[side]["extra_section"] = "only here"
    result = interpolate([(0, params[0]), (10, params[1])], 5)
    assert result["light"]["extra"] == {"nested": [1, 2]}
    assert result["extra_section"] == "only here"
    assert result["light"]["exposure"] == pytest.approx(0.5)
    result["light"]["extra"]["nested"].append(3)
    assert params[side]["light"]["extra"] == {"nested": [1, 2]}


@pytest.mark.parametrize(
    "positions",
    [[], [10, 0], [0, 0], [0, 10, 10], [0, 20, 10]],
    ids=["empty", "unsorted", "duplicate", "duplicate_last", "unsorted_middle"],
)
def test_invalid_keys(defaults, positions):
    """TR-R1 invalid keyframes (job spec criterion 9; no TR-AC id)."""
    keys = [(p, copy.deepcopy(defaults)) for p in positions]
    with pytest.raises(ValueError):
        interpolate(keys, 0)


def test_tr_ac6_strength_zero(defaults):
    """TR-AC6."""
    params = _params(defaults, light__exposure=0.7)
    result = apply_level(params, 0.25, strength=0)
    assert result["light"]["exposure"] == 0.7
    assert result == params


def test_tr_r4_strength(defaults):
    """TR-R4 default, full and intermediate strength (job spec criterion 2; no TR-AC id)."""
    params = _params(defaults, light__exposure=0.7)
    default = apply_level(params, 0.25)["light"]["exposure"]
    assert default == pytest.approx(0.7 + 0.25)
    assert apply_level(params, 0.25, strength=100)["light"]["exposure"] == default
    assert apply_level(params, 0.25, strength=40)["light"]["exposure"] == pytest.approx(0.7 + 0.1)


def test_tr_r4_disabled(defaults):
    """TR-R4 level off (job spec criterion 3; no TR-AC id)."""
    params = _params(defaults, light__exposure=0.7)
    result = apply_level(params, 0.25, enabled=False)
    assert result == params
    assert result["light"]["exposure"] == 0.7


def test_tr_r4_no_clamp(defaults):
    """TR-R4 no exposure clamp (job spec requirement 7; no TR-AC id)."""
    params = _params(defaults, light__exposure=4.5)
    assert apply_level(params, 1.0)["light"]["exposure"] == pytest.approx(5.5)


def test_tr_r4_fresh_copy(defaults):
    """TR-R4 input not mutated, result shares nothing (job spec criterion 4; no TR-AC id)."""
    params = _params(defaults, light__exposure=0.7, curve__master=[[0, 0]])
    before = copy.deepcopy(params)
    result = apply_level(params, 0.25)
    assert params == before
    expected = copy.deepcopy(params)
    expected["light"]["exposure"] = result["light"]["exposure"]
    assert result == expected
    result["light"]["exposure"] = 99
    result["curve"]["master"].append(1)
    result["wb"]["mode"] = "changed"
    assert params == before


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("strength", [-1, 100.5, float("nan")])
def test_tr_r4_invalid_strength(defaults, strength, enabled):
    """TR-R4 strength outside 0-100 (job spec criterion 5; no TR-AC id)."""
    with pytest.raises(ValueError, match="strength"):
        apply_level(defaults, 0.25, enabled=enabled, strength=strength)


@pytest.mark.parametrize("strength", [0, 100])
def test_tr_r4_strength_bounds(defaults, strength):
    """TR-R4 strength bounds accepted (job spec criterion 5; no TR-AC id)."""
    apply_level(defaults, 0.25, strength=strength)


@pytest.mark.parametrize("corr", [float("nan"), float("inf")])
def test_tr_r4_non_finite_corr(defaults, corr):
    """TR-R4 non-finite corr (job spec criterion 6; no TR-AC id)."""
    with pytest.raises(ValueError, match="corr"):
        apply_level(defaults, corr)
