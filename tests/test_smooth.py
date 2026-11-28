"""TR-R9 smooth transition: TR-AC11 (values), TR-AC12 (storage, staleness), TR-AC13 recipe."""

import copy
import importlib.util
import json
from pathlib import Path

import pytest
from scipy.interpolate import PchipInterpolator

from lapse import guard
from lapse.core.project import Project, from_dict, to_dict
from lapse.core.transition import interpolate
from lapse.core.workflow import STALE_TABLE, Change, Status, Workflow
from lapse.project import create, open_project, save

ROOT = Path(__file__).resolve().parent.parent


def _p(exposure, temp=5000.0, profile="a", **extra):
    return {"light": {"exposure": exposure}, "wb": {"temp": temp}, "profile": profile, **extra}


def _exposure_keys():
    return [(0, _p(0.0)), (100, _p(1.0)), (200, _p(1.0))]


def _exposure(keys, position, curve):
    return interpolate(keys, position, curve)["light"]["exposure"]


def test_tr_ac11_exposure_no_overshoot():
    keys = _exposure_keys()
    smooth = [_exposure(keys, p, "smooth") for p in range(201)]
    assert [smooth[0], smooth[100], smooth[200]] == [0.0, 1.0, 1.0]
    assert all(v == pytest.approx(1.0) and v <= 1.0 for v in smooth[100:])
    assert all(b >= a for a, b in zip(smooth[:101], smooth[1:101], strict=False))
    assert smooth[50] > 0.5
    linear = [_exposure(keys, p, "linear") for p in range(201)]
    # linear is flat after 100 (step 0), so only the step into 100 can be strictly smaller
    assert abs(smooth[101] - smooth[100]) <= abs(linear[101] - linear[100])
    assert abs(smooth[100] - smooth[99]) < abs(linear[100] - linear[99])


def test_tr_ac11_temperature_in_mired_within_segments():
    keys = [(0, _p(0, 3000.0)), (40, _p(0, 4000.0)), (100, _p(0, 6000.0))]
    mired = PchipInterpolator([0, 40, 100], [1 / 3000.0, 1 / 4000.0, 1 / 6000.0])
    kelvin = PchipInterpolator([0, 40, 100], [3000.0, 4000.0, 6000.0])
    for p in range(101):
        value = interpolate(keys, p, "smooth")["wb"]["temp"]
        assert value == pytest.approx(1 / float(mired(p)))
        lo, hi = (3000.0, 4000.0) if p <= 40 else (4000.0, 6000.0)
        assert lo - 1e-9 <= value <= hi + 1e-9
    assert interpolate(keys, 20, "smooth")["wb"]["temp"] != pytest.approx(float(kelvin(20)))


def test_tr_ac11_two_keyframes_equal_linear():
    a = _p(0.0, 3000.0, "a", mask=[1, 2], extra={"x": 1.0, "y": 2.0})
    b = _p(1.0, 6000.0, "b", mask=[3], extra={"x": 5.0, "y": 2.0})
    keys = [(10, a), (50, b)]
    for p in range(0, 61):
        assert interpolate(keys, p, "smooth") == interpolate(keys, p, "linear")


def test_non_numeric_hold_and_fresh_copy():
    keys = [
        (10, _p(0.0, profile="first", mask=[1])),
        (20, _p(2.0, profile="second", mask=[2])),
        (40, _p(3.0, profile="third", mask=[3])),
    ]
    before = copy.deepcopy(keys)
    assert interpolate(keys, 15, "smooth")["profile"] == "first"
    assert interpolate(keys, 15, "smooth")["mask"] == [1]
    assert interpolate(keys, 30, "smooth")["profile"] == "second"
    assert interpolate(keys, 0, "smooth") == keys[0][1]
    assert interpolate(keys, 99, "smooth") == keys[-1][1]
    for p in (0, 15, 30, 99):
        out = interpolate(keys, p, "smooth")
        out["light"]["exposure"] = 99
        out["mask"].append(9)
    assert keys == before


def test_smooth_stays_between_neighbours_and_keeps_keys():
    keys = [(0, _p(0.0)), (10, _p(5.0)), (20, _p(1.0)), (30, _p(1.5))]
    for (p0, a), (p1, b) in zip(keys, keys[1:], strict=False):
        lo, hi = sorted((a["light"]["exposure"], b["light"]["exposure"]))
        for p in range(p0, p1 + 1):
            assert lo - 1e-9 <= _exposure(keys, p, "smooth") <= hi + 1e-9
    for p, params in keys:
        assert interpolate(keys, p, "smooth") == params


def test_key_missing_from_one_keyframe_behaves_like_linear():
    keys = [(0, _p(0.0)), (10, {"light": {"exposure": 1.0}}), (20, _p(2.0))]
    out = interpolate(keys, 5, "smooth")
    assert out["wb"] == {"temp": 5000.0} and out["light"]["exposure"] == pytest.approx(0.5, abs=0.3)
    assert interpolate(keys, 15, "smooth")["wb"] == {"temp": 5000.0}


def test_unknown_curve_is_refused():
    with pytest.raises(ValueError, match="curve"):
        interpolate(_exposure_keys(), 5, "wobbly")


def test_linear_default_is_the_explicit_linear():
    keys = _exposure_keys()
    for p in range(0, 201, 7):
        assert interpolate(keys, p) == interpolate(keys, p, "linear")


# TR-AC12 storage


@pytest.fixture
def footage(tmp_path):
    folder = tmp_path / "footage"
    folder.mkdir()
    guard.init([folder])
    yield folder
    guard.reset()


def test_curve_round_trips(footage, tmp_path):
    project = Project(footage=footage, curve="smooth")
    assert from_dict(json.loads(json.dumps(to_dict(project)))).curve == "smooth"
    project_dir = tmp_path / "proj"
    create(project_dir, footage)
    opened = open_project(project_dir).project
    assert opened.curve == "linear"
    opened.curve = "smooth"
    save(project_dir, opened)
    assert open_project(project_dir).project.curve == "smooth"


def test_old_project_loads_linear_and_is_not_rewritten(footage, tmp_path):
    project_dir = tmp_path / "proj"
    create(project_dir, footage)
    file = project_dir / "project.json"
    data = json.loads(file.read_text(encoding="utf-8"))
    del data["curve"]
    del data["workflow"]["inputs"]["CURVE"]
    file.write_text(json.dumps(data), encoding="utf-8")
    before = file.read_bytes()
    assert open_project(project_dir).project.curve == "linear"
    assert file.read_bytes() == before


# TR-AC12 staleness


def _done() -> Workflow:
    wf = Workflow()
    wf.set_input(Change.CURVE, "linear")
    for step in (4, 5, 6):
        wf.complete(step)
    return wf


def test_curve_change_stales_steps_4_5_6_and_back():
    assert STALE_TABLE[Change.CURVE] == frozenset({4, 5, 6})
    wf = _done()
    wf.set_input(Change.CURVE, "smooth")
    assert wf.stale_steps() == {4, 5, 6}
    assert wf.stale_causes(4) == [Change.CURVE]
    wf.set_input(Change.CURVE, "linear")
    assert wf.stale_steps() == set()


def _old_workflow(footage, tmp_path) -> Workflow:
    """Steps 4, 5, 6 done in a project.json written before the curve existed."""
    wf = Workflow()
    for step in (4, 5, 6):
        wf.complete(step)
    project_dir = tmp_path / "old"
    create(project_dir, footage)
    project = open_project(project_dir).project
    project.workflow = wf
    data = to_dict(project)
    del data["curve"]
    del data["workflow"]["inputs"]["CURVE"]
    for record in data["workflow"]["steps"].values():
        record["basis"].pop("CURVE", None)
    return from_dict(json.loads(json.dumps(data))).workflow


def test_old_project_is_not_stale_and_stays_so_for_linear(footage, tmp_path):
    wf = _old_workflow(footage, tmp_path)
    assert wf.status(4) is Status.DONE and wf.stale_steps() == set()
    wf.adopt_unrecorded(Change.CURVE, "linear")
    wf.set_input(Change.CURVE, "linear")
    assert wf.stale_steps() == set()


def test_old_project_switched_to_smooth_is_stale(footage, tmp_path):
    wf = _old_workflow(footage, tmp_path)
    wf.adopt_unrecorded(Change.CURVE, "linear")
    wf.set_input(Change.CURVE, "smooth")
    assert wf.stale_steps() == {4, 5, 6}
    wf.set_input(Change.CURVE, "linear")
    assert wf.stale_steps() == set()


# TR-AC13 recipe registration


def test_tr_ac13_is_registered_and_needs_the_footage(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("review", ROOT / "tools" / "review.py")
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    monkeypatch.setattr(review.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    monkeypatch.setenv("LAPSE_FOOTAGE_FUJI_SUNSET", "")
    assert "TR-AC13" in review.RECIPES
    assert "TR-AC13" in review.__doc__
    with pytest.raises(SystemExit, match="needs LAPSE_FOOTAGE_FUJI_SUNSET"):
        review.main(["TR-AC13"])
    monkeypatch.setenv("LAPSE_FOOTAGE_FUJI_SUNSET", str(tmp_path / "f"))
    with pytest.raises(SystemExit, match="needs --project"):
        review.main(["TR-AC13"])
    assert list(tmp_path.iterdir()) == []
