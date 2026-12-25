# ruff: noqa: F811
"""TR-R3, KF-R6, TR-AC19: a key frame that was not graded, and the first frame when no key frame
takes part, use their photo's OWN as-shot white balance (kelvin scale), not the base's (the first
photo of the folder). Read once, kept in the project, never a reason to call a key frame graded."""

import copy
import csv
import json

import pytest
from test_run import BASE, FOLDER_FRAMES, SUGGESTED, go, load_project, rig, stale_steps  # noqa: F401

from lapse import headless
from lapse.core.workflow import Change
from lapse.i18n import t
from lapse.project import open_project
from tests.test_lc_base_end_to_end import _reset_guard, lib_rig, ui  # noqa: F401

FIRST_KEY, LAST_KEY = f"DSC{SUGGESTED[0]:04d}.ARW", f"DSC{SUGGESTED[1]:04d}.ARW"
BASE_WB = (BASE["wb"]["temp"], BASE["wb"]["tint"])
SHOT = {FIRST_KEY: (8328.0, 0.0), LAST_KEY: (7090.0, -10.0), "DSC0010.ARW": (5100.0, 3.0)}
NONE_GRADED = t("run.keys_none_graded")


@pytest.fixture(params=[(), ("--no-fixed-look",)], ids=["profile", "no-fixed-look"])
def profile(request):
    """The arguments of the two routes: with the fixed camera profile and without it. The base's
    white balance reached the frames on both (LC-R6 writes a key frame's as-shot as custom)."""
    return request.param


def csv_wb(tmp_path):
    with (tmp_path / "proj" / "frames.csv").open(encoding="utf-8", newline="") as file:
        return {
            int(r["position"]): (float(r["temperature"]), float(r["tint"]))
            for r in csv.DictReader(file)
        }


def csv_rows(folder):
    with (folder / "frames.csv").open(encoding="utf-8", newline="") as file:
        return {
            r["file"]: (float(r["temperature"]), float(r["tint"])) for r in csv.DictReader(file)
        }


def written(tmp_path):
    """The temperature, tint, mode and scale of every settings file the previews were made from."""
    out = {}
    for path in sorted((tmp_path / "proj" / "settings").glob("DSC*.json")):
        wb = json.loads(path.read_text(encoding="utf-8"))["wb"]
        out[path.stem] = (wb["temp"], wb["tint"], wb["mode"], wb.get("scale"))
    return out


def test_ungraded_key_frames_use_their_photos_own_white_balance(rig, profile, tmp_path):
    rig.as_shot = dict(SHOT)
    assert go(rig, tmp_path, *profile, "--to", "5", "--level", "0") == 0
    wb = csv_wb(tmp_path)
    first, last = SUGGESTED
    assert wb[first] == SHOT[FIRST_KEY] and wb[last] == SHOT[LAST_KEY]
    assert wb[first] != BASE_WB  # not the first photo of the folder
    middle = wb[(first + last) // 2]
    assert SHOT[LAST_KEY][0] < middle[0] < SHOT[FIRST_KEY][0]  # in between, not the base's
    for temp, _tint, mode, scale in written(tmp_path).values():  # LC-R17 item 7 writes it out
        assert (mode, scale) == ("custom", "kelvin") and temp != BASE_WB[0]
    project = load_project(tmp_path)
    assert project.own_wb == {FIRST_KEY: list(SHOT[FIRST_KEY]), LAST_KEY: list(SHOT[LAST_KEY])}
    assert rig.probed == [[FIRST_KEY, LAST_KEY]]  # read once, both in one import


def test_with_no_key_frame_in_the_range_the_first_frame_of_the_range_is_used(
    rig, profile, tmp_path
):
    rig.as_shot = dict(SHOT)
    assert go(rig, tmp_path, *profile, "--range", "10,20", "--to", "1") == 0
    project = load_project(tmp_path)
    project.keyframes = {FIRST_KEY: copy.deepcopy(BASE)}  # outside 10 to 20: takes no part
    project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
    headless.save(tmp_path / "proj", project)
    assert go(rig, tmp_path, *profile, "--range", "10,20", "--to", "5", "--level", "0") == 0
    assert set(csv_wb(tmp_path).values()) == {SHOT["DSC0010.ARW"]}
    assert {w[:2] for w in written(tmp_path).values()} == {SHOT["DSC0010.ARW"]}
    assert load_project(tmp_path).own_wb == {"DSC0010.ARW": list(SHOT["DSC0010.ARW"])}
    assert rig.probed == [["DSC0010.ARW"]]


def test_a_relative_scale_is_left_as_it_was_byte_for_byte(rig, tmp_path):
    relative = copy.deepcopy(BASE)
    del relative["wb"]["scale"]
    rig.default_grading = relative
    assert go(rig, tmp_path, "--no-fixed-look", "--to", "5", "--level", "0") == 0
    before = {p.name: p.read_bytes() for p in (tmp_path / "proj").glob("frames.csv")}
    before |= {p.name: p.read_bytes() for p in (tmp_path / "proj" / "settings").glob("*.json")}
    rig.as_shot = dict(SHOT)  # would change every frame if it were used
    assert go(rig, tmp_path, "--no-fixed-look", "--from", "3", "--to", "5", "--level", "0") == 0
    after = {p.name: p.read_bytes() for p in (tmp_path / "proj").glob("frames.csv")}
    after |= {p.name: p.read_bytes() for p in (tmp_path / "proj" / "settings").glob("*.json")}
    assert after == before and rig.probed == []
    assert "own_wb" not in json.loads((tmp_path / "proj" / "project.json").read_text("utf-8"))


def test_an_own_white_balance_does_not_make_a_key_frame_graded(rig, profile, tmp_path, capsys):
    rig.as_shot = dict(SHOT)
    assert go(rig, tmp_path, *profile, "--to", "4") == 0
    project = load_project(tmp_path)
    assert all(params == BASE for params in project.keyframes.values())  # as written by step 3
    assert set(project.own_wb) == {FIRST_KEY, LAST_KEY}  # kept beside them, not in them
    assert rig.result.keyframes_note == NONE_GRADED
    assert project.workflow.inputs[Change.LC_GRADES] is None
    # one is graded: the other is left out, so its own white balance is not even needed
    rig.catalog = {FIRST_KEY: 11}
    graded = copy.deepcopy(BASE)
    graded["light"]["exposure"] = 1.5
    rig.gradings = {11: graded}
    rig.probed.clear()
    assert go(rig, tmp_path, *profile, "--from", "3", "--to", "4") == 0
    project = load_project(tmp_path)
    assert project.keyframes[FIRST_KEY] == graded and project.keyframes[LAST_KEY] == {}
    assert project.own_wb == {}
    assert rig.probed == [[FIRST_KEY]]  # only the migration's fresh import of the graded one
    assert LAST_KEY in rig.result.keyframes_note


def test_a_second_run_reads_nothing_and_stales_nothing(rig, profile, tmp_path):
    rig.as_shot = dict(SHOT)
    assert go(rig, tmp_path, *profile) == 0
    assert len(rig.probed) == 1
    states = stale_steps(tmp_path)
    assert go(rig, tmp_path, *profile) == 0
    assert len(rig.probed) == 1 and stale_steps(tmp_path) == states
    assert not any(stale for _, stale in states.values())


def test_a_new_key_frame_reads_only_its_own_photo(rig, profile, tmp_path):
    rig.as_shot = dict(SHOT)
    assert go(rig, tmp_path, *profile) == 0
    project = load_project(tmp_path)
    project.keyframes["DSC0010.ARW"] = copy.deepcopy(BASE)
    project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
    headless.save(tmp_path / "proj", project)
    rig.probed.clear()
    assert go(rig, tmp_path, *profile, "--from", "4", "--to", "5", "--level", "0") == 0
    assert rig.probed == [["DSC0010.ARW"]]
    assert set(load_project(tmp_path).own_wb) == {FIRST_KEY, LAST_KEY, "DSC0010.ARW"}
    assert csv_wb(tmp_path)[10] == SHOT["DSC0010.ARW"]


def test_a_clip_range_changed_then_step_4_reads_what_the_new_range_needs(rig, profile, tmp_path):
    """The values depend on the range, which is a step 4 input: `--from 4` (MCP too) reads them."""
    rig.as_shot = dict(SHOT)
    assert go(rig, tmp_path, *profile, "--to", "5") == 0
    project = load_project(tmp_path)
    project.clip_range = (10, 20)  # outside it both key frames: the first frame's own is wanted
    project.workflow.set_input(Change.CLIP_RANGE, project.clip_range)
    headless.save(tmp_path / "proj", project)
    rig.probed.clear()
    assert go(rig, tmp_path, *profile, "--from", "4", "--to", "5", "--level", "0") == 0
    assert rig.probed == [["DSC0010.ARW"]]
    assert set(csv_wb(tmp_path).values()) == {SHOT["DSC0010.ARW"]}
    assert load_project(tmp_path).own_wb == {"DSC0010.ARW": list(SHOT["DSC0010.ARW"])}


def test_a_step_4_made_without_the_values_is_out_of_date_when_a_later_step_needs_them(
    rig, profile, tmp_path, capsys
):
    """A project whose frames were built before the values were kept (an old build): `--from 5`
    reads them, marks step 4 stale and is refused naming step 4, as a stale profile is; running
    step 4 then writes the frames with them."""
    rig.as_shot = dict(SHOT)
    assert go(rig, tmp_path, *profile) == 0
    project = load_project(tmp_path)
    project.own_wb = {}
    headless.save(tmp_path / "proj", project)
    assert not load_project(tmp_path).workflow.is_stale(4)
    rig.probed.clear()
    capsys.readouterr()
    assert go(rig, tmp_path, *profile, "--from", "7") == 2
    assert "步骤 4" in capsys.readouterr().err
    assert rig.probed == [[FIRST_KEY, LAST_KEY]] and load_project(tmp_path).workflow.is_stale(4)
    rig.probed.clear()
    assert go(rig, tmp_path, *profile, "--from", "4", "--to", "5", "--level", "0") == 0
    assert rig.probed == []  # read once
    assert written(tmp_path)[f"DSC{SUGGESTED[0]:04d}"][:2] == SHOT[FIRST_KEY]
    assert not load_project(tmp_path).workflow.is_stale(4)


def test_without_a_lightcraft_step_4_says_so_and_does_not_blame_a_photo(
    rig, profile, tmp_path, monkeypatch, capsys
):
    rig.as_shot = dict(SHOT)
    assert go(rig, tmp_path, *profile, "--to", "5") == 0
    project = load_project(tmp_path)
    project.clip_range = (10, 20)  # a value is missing now: DSC0010's
    project.workflow.set_input(Change.CLIP_RANGE, project.clip_range)
    headless.save(tmp_path / "proj", project)
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI")
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_APP", raising=False)
    # the run loads `.env.local` again, which would bring a configured LightCraft back
    monkeypatch.setattr("lapse.env.ENV_LOCAL", tmp_path / "no.env.local")
    capsys.readouterr()
    assert go(rig, tmp_path, *profile, "--from", "4", "--to", "4") == 1
    err = capsys.readouterr().err
    assert "未配置" in err and "DSC0010" not in err and "临时图库" not in err


def test_a_lightcraft_that_is_too_old_at_step_4_gives_the_version_message(
    rig, profile, tmp_path, capsys
):
    rig.as_shot = dict(SHOT)
    assert go(rig, tmp_path, *profile, "--to", "5") == 0
    rig.version = "0.21.1"
    capsys.readouterr()
    assert go(rig, tmp_path, *profile, "--from", "4", "--to", "4") == 1
    assert "请升级 LightCraft" in capsys.readouterr().err


def test_a_probe_that_is_not_kelvin_when_the_base_is_is_an_error_naming_the_photo(
    rig, profile, tmp_path, capsys
):
    rig.probe_relative = {LAST_KEY}
    assert go(rig, tmp_path, *profile) == 1
    assert LAST_KEY in capsys.readouterr().err
    assert load_project(tmp_path).own_wb == {}
    assert not (tmp_path / "proj" / "lightcraft-migrate-tmp").exists()


def test_another_lightcraft_reads_the_values_again(rig, profile, tmp_path):
    """The camera defaults were made again (a new version): so are the as-shot values."""
    rig.as_shot = dict(SHOT)
    assert go(rig, tmp_path, *profile) == 0
    rig.version, rig.as_shot = "0.24.0", {FIRST_KEY: (9000.0, 1.0), LAST_KEY: (7000.0, -5.0)}
    rig.probed.clear()
    assert go(rig, tmp_path, *profile) == 0
    assert rig.probed == [[FIRST_KEY, LAST_KEY]]
    assert load_project(tmp_path).own_wb == {FIRST_KEY: [9000.0, 1.0], LAST_KEY: [7000.0, -5.0]}


def test_a_photo_that_cannot_be_read_is_named_and_leaves_no_temporary_library(
    rig, profile, tmp_path, capsys
):
    rig.probe_fail = {LAST_KEY}
    assert go(rig, tmp_path, *profile) == 1
    assert LAST_KEY in capsys.readouterr().err
    assert not (tmp_path / "proj" / "lightcraft-migrate-tmp").exists()
    assert load_project(tmp_path).own_wb == {}


def test_the_window_uses_the_same_code(lib_rig, ui):
    """Step 4 of the window runs `run_headless`: its key frames get their own white balance too."""
    shot = {"DSC0000.ARW": (8328.0, 0.0), LAST_KEY: (7090.0, -10.0), FIRST_KEY: (6000.0, 5.0)}
    lib_rig.as_shot = dict(shot)
    ui.press(3)
    ui.press(4)
    project = open_project(lib_rig.project_dir).project
    assert project.own_wb == {name: list(shot[name]) for name in project.keyframes if name in shot}
    assert "DSC0000.ARW" in project.own_wb
    rows = csv_rows(lib_rig.project_dir)
    for name, pair in shot.items():
        if name in project.own_wb:
            assert rows[name] == pair
    assert ui.session.notice["text"] == NONE_GRADED  # still "not graded yet"


def test_a_graded_key_frame_keeps_its_own_read_back(rig, profile, tmp_path):
    rig.as_shot = dict(SHOT)
    rig.catalog = {FIRST_KEY: 11, LAST_KEY: 12}
    graded = copy.deepcopy(BASE)
    graded["wb"]["temp"], graded["wb"]["tint"] = 6000.0, 2.0
    rig.gradings = {11: graded, 12: copy.deepcopy(graded)}
    assert go(rig, tmp_path, *profile, "--to", "5", "--level", "0") == 0
    wb = csv_wb(tmp_path)
    assert wb[SUGGESTED[0]] == (6000.0, 2.0) and wb[SUGGESTED[1]] == (6000.0, 2.0)
    assert load_project(tmp_path).own_wb == {}
    assert rig.probed == [[FIRST_KEY, LAST_KEY]]  # only the migration's fresh import of the graded
