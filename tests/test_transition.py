"""TR-R1/TR-R2 interpolation between keyframes on the fuji_sunset camera defaults."""

import copy
import json

import pytest

from lapse.core.transition import interpolate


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
