"""EXP-R8: a fallback film depends on step 1, the clip range, the level and the region only;
the film records its engine, and a changed engine makes step 7 stale."""

import json
from pathlib import Path

import pytest

import lapse.__main__ as entry
from lapse.core.export_settings import update_export_settings
from lapse.core.project import SCHEMA_VERSION, Project, from_dict, to_dict
from lapse.core.workflow import Change, Workflow
from lapse.lightcraft import LightCraftConfig
from lapse.project import open_project, save
from lapse.sequence_cache import cache_names
from lapse.ui_state import build_state
from tests.test_fallback_run import (  # noqa: F401  (the fixture)
    _reset_guard,  # noqa: F401
    bench,
    cli,
)
from tests.test_run import load_project
from tests.test_workflow import INITIAL, all_done

SETTINGS = (1080, 25, 18, False, "fallback", "film.mp4")


def fallback_film() -> Workflow:
    wf = Workflow()
    for change, value in INITIAL.items():
        wf.set_input(change, value)
    wf.set_input(Change.EXPORT_SETTINGS, SETTINGS)
    wf.complete(1)
    wf.complete(7, engine="fallback")
    return wf


def test_fallback_film_records_only_its_inputs():
    wf = fallback_film()
    assert wf.exported == {1: wf.runs[1]}
    assert set(wf.steps[7].basis) == {Change.CLIP_RANGE, Change.LEVEL, Change.REGION}
    assert not wf.is_stale(7) and wf.stale_causes(7) == [] and wf.export_cause() is None


@pytest.mark.parametrize("change", [Change.CLIP_RANGE, Change.LEVEL, Change.REGION])
def test_fallback_film_goes_stale_with_its_inputs_and_recovers(change):
    wf = fallback_film()
    old = wf.inputs[change]
    wf.set_input(change, [1, 2, 3] if old is None else {"changed": 1})
    assert wf.is_stale(7) and change in wf.stale_causes(7)
    wf.set_input(change, old)
    assert not wf.is_stale(7)


def test_export_settings_count_for_a_fallback_film_as_for_a_lightcraft_film():
    wf = fallback_film()
    wf.set_input(Change.EXPORT_SETTINGS, (1080, 30, 18, False, "fallback", "other.mp4"))
    assert not wf.is_stale(7)


@pytest.mark.parametrize(
    "change",
    [Change.KEYFRAMES, Change.LC_GRADES, Change.CURVE, Change.DEFLICKER_PARAMS],
)
def test_fallback_film_ignores_what_it_does_not_use(change):
    wf = fallback_film()
    wf.set_input(change, "changed")
    for step in (4, 5, 6):
        wf.complete(step)
    wf.reset_to_available(5)
    wf.mark_not_needed(6)
    assert not wf.is_stale(7)


def test_completing_step_1_again_makes_the_fallback_film_rerun():
    wf = fallback_film()
    wf.complete(1)
    assert wf.export_cause() == (1, "rerun") and wf.is_stale(7)


def test_engine_change_makes_either_film_stale_until_changed_back():
    wf = fallback_film()
    wf.set_input(Change.EXPORT_SETTINGS, (*SETTINGS[:4], "lightcraft", SETTINGS[5]))
    assert wf.is_stale(7) and Change.EXPORT_SETTINGS in wf.stale_causes(7)
    wf.set_input(Change.EXPORT_SETTINGS, SETTINGS)
    assert not wf.is_stale(7)

    lc = all_done()
    assert not lc.is_stale(7)
    lc.set_input(Change.EXPORT_SETTINGS, SETTINGS)
    assert lc.is_stale(7) and Change.EXPORT_SETTINGS in lc.stale_causes(7)
    lc.set_input(Change.EXPORT_SETTINGS, {"fps": 25, "deflicker": True})
    assert not lc.is_stale(7)


def test_lightcraft_complete_is_unchanged():
    wf = all_done()
    assert wf.exported == {4: 1, 5: 1, 6: 1} and wf.film_engine == "lightcraft"
    lc = Workflow()
    lc.set_input(Change.EXPORT_SETTINGS, (1080, 25, 18, False, "lightcraft", "a.mp4"))
    for step in (1, 4, 5, 6, 7):
        lc.complete(step)
    lc.set_input(Change.EXPORT_SETTINGS, (1080, 24, 18, False, "lightcraft", "b.mp4"))
    assert not lc.is_stale(7)


def test_the_engine_accessor_reads_what_update_export_settings_writes():
    p = Project(footage=Path("footage"))
    assert p.workflow.chosen_engine() == "lightcraft"
    for engine in ("fallback", "lightcraft"):
        update_export_settings(p, engine=engine)
        assert p.workflow.chosen_engine() == engine


def test_codec_keeps_lightcraft_bytes_and_round_trips_a_fallback_film():
    p = Project(footage=Path("footage"))
    p.workflow.set_input(Change.EXPORT_SETTINGS, SETTINGS)
    for step in (1, 4, 5, 6, 7):
        p.workflow.complete(step)
    assert "film_engine" not in to_dict(p)["workflow"]
    p.workflow = Workflow()
    p.workflow.set_input(Change.EXPORT_SETTINGS, SETTINGS)
    p.workflow.complete(1)
    p.workflow.complete(7, engine="fallback")
    data = json.loads(json.dumps(to_dict(p)))
    assert data["workflow"]["film_engine"] == "fallback"
    q = from_dict(data)
    assert q.workflow.film_engine == "fallback" and not q.workflow.is_stale(7)
    del data["workflow"]["film_engine"]
    assert from_dict(data).workflow.film_engine == "lightcraft"
    assert SCHEMA_VERSION == 1


def status_of(tmp, capsys):
    code = entry.main(["status", str(tmp / "proj"), "--json"])
    assert code == 0
    return {s["step"]: s["state"] for s in json.loads(capsys.readouterr().out)["steps"]}


def set_engine(tmp, engine):
    opened = open_project(tmp / "proj")
    update_export_settings(opened.project, engine=engine)
    save(tmp / "proj", opened.project)


def test_cli_status_after_fallback_film_and_what_makes_it_stale(bench, capsys):  # noqa: F811
    footage, tmp = bench
    code, _, captured = cli(bench, capsys)
    assert code == 0, captured.err
    states = status_of(tmp, capsys)
    assert states[7] == "已完成" and states[1] == "已完成"
    assert all(states[s] == "未执行" for s in range(2, 7))
    config = LightCraftConfig(cli=None, app=None, missing=("x",))
    state = build_state(load_project(tmp), config, name="a", frame_count=10)
    assert state["steps"][6]["state"] == "已完成"
    # an export setting
    base = ["run", str(footage), "--project", str(tmp / "proj"), "-o", str(tmp / "out.mp4")]
    code = entry.main([*base, "--from", "7", "--to", "7", "--engine", "fallback", "--fps", "24"])
    assert code == 0
    capsys.readouterr()
    assert status_of(tmp, capsys)[7] == "已完成"
    # keyframes and a stored curve
    opened = open_project(tmp / "proj")
    name = cache_names(tmp / "proj")[3]
    opened.project.keyframes[name] = {}
    opened.project.workflow.set_input(Change.KEYFRAMES, [3])
    opened.project.curve = "smooth"
    save(tmp / "proj", opened.project)
    assert status_of(tmp, capsys)[7] == "已完成"
    # the engine
    set_engine(tmp, "lightcraft")
    assert status_of(tmp, capsys)[7] == "已过期"
    set_engine(tmp, "fallback")
    assert status_of(tmp, capsys)[7] == "已完成"
    # step 1 again
    assert entry.main([*base, "--from", "1", "--to", "1"]) == 0
    capsys.readouterr()
    assert status_of(tmp, capsys)[7] == "已过期"


def test_level_with_from_7_is_allowed_for_the_fallback_only(bench, capsys):  # noqa: F811
    footage, tmp = bench
    code, _, captured = cli(bench, capsys)
    assert code == 0, captured.err
    base = ["run", str(footage), "--project", str(tmp / "proj"), "-o", str(tmp / "out.mp4")]
    code = entry.main([*base, "--from", "7", "--to", "7", "--level", "50", "--engine", "fallback"])
    assert code == 0, capsys.readouterr().err
    assert load_project(tmp).level.strength == 50
    capsys.readouterr()
    code = entry.main([*base, "--from", "7", "--level", "20", "--engine", "lightcraft"])
    assert code == 2 and "属于步骤 4" in capsys.readouterr().err
    assert load_project(tmp).level.strength == 50


def test_cli_status_after_a_level_change_makes_the_fallback_film_stale(bench, capsys):  # noqa: F811
    _, tmp = bench
    code, _, captured = cli(bench, capsys)
    assert code == 0, captured.err
    assert status_of(tmp, capsys)[7] == "已完成"
    opened = open_project(tmp / "proj")
    old = opened.project.workflow.inputs[Change.LEVEL]
    opened.project.workflow.set_input(Change.LEVEL, {"changed": 1})
    save(tmp / "proj", opened.project)
    assert status_of(tmp, capsys)[7] == "已过期"
    opened = open_project(tmp / "proj")
    opened.project.workflow.set_input(Change.LEVEL, old)
    save(tmp / "proj", opened.project)
    assert status_of(tmp, capsys)[7] == "已完成"
