# ruff: noqa: F401, F811
"""UI-AC24 (UI-R25): the reference region and the transition set in the window. Session and state
only, no Qt; the keys, the drag and the layout are `tests/test_ui_region_gui.py`."""

import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from lapse.core.project import to_dict
from lapse.core.workflow import Change
from lapse.project import read_project
from lapse.sequence_cache import GRID_FILE
from lapse.ui_state import build_state
from tests import test_run
from tests.test_load_folder import CONFIG, Rig, all_modules, make_folder, refuse, rig
from tests.test_range_choice import _reset_guard, file_hash, mark_done, stale

cli_rig = test_run.rig  # the `lapse run` stand-in rig, under another name
COUNT = 6
BOX = (0.01, 0.0, 1.0, 0.5)  # what the CLI test uses: aligned to (0, 0, 1, 0.5)
BOX_TEXT = "0.01,0.0,1.0,0.5"
TOO_SMALL = "参考区域太小，至少要 2×2 格"


class TwoTone:
    """A decoder whose top half is bright and bottom half dark, so a region changes `lum`."""

    def __init__(self):
        self.calls = 0

    def __call__(self, path):
        self.calls += 1
        index = int(Path(path).stem[1:])
        lin = np.full((96, 128, 3), 0.02 + 0.001 * (index % 3), np.float32)
        lin[:48] = 0.3 + 0.01 * (index % 5)
        return lin, [2.0, 1.0, 1.5, 1.0]


@pytest.fixture
def tone(tmp_path):
    rig = Rig(tmp_path, decoder=TwoTone())
    yield rig
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


def opened(rig, tmp_path, count=COUNT):
    folder = make_folder(tmp_path, "a", count)
    assert rig.session.load_folder(folder)
    rig.settle()
    return folder, rig.session


def stored(project) -> dict:
    """What `project.json` holds of the two settings: the values and the recorded inputs."""
    data = to_dict(project, with_footage=False)
    inputs = data["workflow"]["inputs"]
    return {
        "region": data["region"],
        "curve": data["curve"],
        "inputs": {"REGION": inputs["REGION"], "CURVE": inputs["CURVE"]},
    }


def whole_and_region(session):
    return [round(v, 9) for v in session._base.lum]


def csv_lums(project_dir):
    """The per-frame `lum` a `lapse run` stored in its project folder."""
    import csv

    with (project_dir / "frames.csv").open(encoding="utf-8", newline="") as f:
        return [round(float(row["lum"]), 9) for row in csv.DictReader(f)]


def region_state(session):
    return session.state(CONFIG)["region"]


# ---- the same as `lapse run --region --curve`


@pytest.fixture
def twin(tmp_path, cli_rig):
    """A window session and the CLI rig on two copies of one folder, the same two-tone decoder."""
    test_run._two_tone(cli_rig)
    copy = tmp_path / "copy"
    shutil.copytree(cli_rig.footage, copy)
    rig = Rig(tmp_path, decoder=cli_rig.decoder)
    rig.session.reader = cli_rig.reader
    assert rig.session.load_folder(copy)
    rig.settle()
    yield cli_rig, rig.session
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


def test_the_window_stores_what_lapse_run_region_and_curve_store(twin, tmp_path, capsys):
    cli, session = twin
    assert test_run.go(cli, tmp_path, "--to", "4", "--region", BOX_TEXT, "--curve", "smooth") == 0
    assert test_run.go(cli, tmp_path, "--to", "4", project=tmp_path / "whole") == 0
    capsys.readouterr()
    from_cli = stored(test_run.load_project(tmp_path))
    whole = csv_lums(tmp_path / "whole")
    with_region = csv_lums(tmp_path / "proj")
    assert from_cli["region"] == {"$tuple": [0.0, 0.0, 1.0, 0.5]}
    assert from_cli["curve"] == "smooth" and from_cli["inputs"]["CURVE"] == "smooth"
    assert with_region != whole
    first, last = test_run.load_project(tmp_path).clip_range  # the CLI keeps the clip's rows

    def clip(values):
        return values[first : last + 1]

    assert clip(whole_and_region(session)) == whole
    assert session.set_region(BOX) and session.set_curve("smooth")
    folder_project = read_project(session.project_dir)
    assert stored(folder_project) == from_cli == stored(session.project)
    assert clip(whole_and_region(session)) == with_region  # the same per-frame lum, no decoding
    assert session.clear_region()  # `--region none`
    assert session.project.region is None and read_project(session.project_dir).region is None
    assert clip(whole_and_region(session)) == whole
    assert stored(read_project(session.project_dir))["inputs"]["REGION"] is None


def test_a_set_region_decodes_nothing(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    calls = tone.decoder.calls
    before = whole_and_region(session)
    assert session.set_region((0.0, 0.0, 1.0, 0.5))
    assert whole_and_region(session) != before
    assert session.clear_region()
    assert whole_and_region(session) == before and tone.decoder.calls == calls == COUNT


def test_the_state_follows_the_table(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    rev = session.state(CONFIG)["project"]["rev"]
    cells = session.state(CONFIG)["project"]["table"]["cells"]["raw"]
    assert session.set_region((0.0, 0.0, 1.0, 0.5))
    state = session.state(CONFIG)
    assert state["project"]["rev"] != rev
    assert state["project"]["table"]["cells"]["raw"] != cells
    assert state["region"]["current"] == [0.0, 0.0, 1.0, 0.5]
    assert state["region"]["small"] == "已设"


def test_the_same_region_again_writes_nothing(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    assert session.set_region((0.01, 0.0, 1.0, 0.5))
    before = file_hash(folder)
    assert session.set_region((0.0, 0.0, 1.0, 0.5)) is True  # the aligned one it already is
    assert file_hash(folder) == before
    assert session.set_curve("linear") is True and file_hash(folder) == before  # the default


# ---- refusals


REFUSED_BOXES = [
    ((0.0, 0.0, 0.03, 0.03), TOO_SMALL),
    ((0.3, 0.3, 0.32, 0.9), TOO_SMALL),
    ("abc", "参考区域需要是四个 0 到 1 之间的数"),
    ((0.0, 0.0, 1.0), "参考区域需要是四个 0 到 1 之间的数"),
    ((0.0, 0.0, 1.0, "1"), "参考区域需要是四个 0 到 1 之间的数"),
    ((0.0, 0.0, True, 1.0), "参考区域需要是四个 0 到 1 之间的数"),
    ((0.0, 0.0, float("nan"), 1.0), "参考区域需要是四个 0 到 1 之间的数"),
    ((-0.1, 0.0, 1.0, 1.0), "参考区域需要是四个 0 到 1 之间的数"),
    ((0.0, 0.0, 1.5, 1.0), "参考区域需要是四个 0 到 1 之间的数"),
    ((0.6, 0.0, 0.4, 1.0), "参考区域需要是四个 0 到 1 之间的数"),
    ((0.0, 0.5, 1.0, 0.5), TOO_SMALL),  # flat drags: too small, not an invalid value
    ((0.4, 0.0, 0.4, 1.0), TOO_SMALL),
]


@pytest.mark.parametrize(("box", "reason"), REFUSED_BOXES)
def test_a_wrong_or_too_small_box_is_refused_and_nothing_changes(tone, tmp_path, box, reason):
    folder, session = opened(tone, tmp_path)
    before, kept = file_hash(folder), stored(session.project)
    lums = whole_and_region(session)
    session.notice = None
    assert session.set_region(box) is False
    assert session.notice["title"] == "设置没有改" and reason in session.notice["text"]
    assert file_hash(folder) == before and stored(session.project) == kept
    assert whole_and_region(session) == lums


def test_a_wrong_curve_is_refused_and_nothing_changes(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    before = file_hash(folder)
    for value in ("cubic", "", None, True, 1, ["smooth"]):
        session.notice = None
        assert session.set_curve(value) is False
        assert (
            session.notice["title"] == "设置没有改"
            and "过渡方式需要是直线或平滑" in session.notice["text"]
        )
        assert file_hash(folder) == before and session.project.curve == "linear"


def test_set_curve_writes_what_lapse_run_curve_writes(twin, tmp_path, capsys):
    cli, session = twin
    assert test_run.go(cli, tmp_path, "--to", "4", "--curve", "smooth") == 0
    capsys.readouterr()
    from_cli = stored(test_run.load_project(tmp_path))
    assert session.set_curve("smooth")
    assert stored(read_project(session.project_dir)) == from_cli
    assert session.set_curve("linear")
    assert stored(read_project(session.project_dir))["curve"] == "linear"
    assert stored(read_project(session.project_dir))["inputs"]["CURVE"] == "linear"


# ---- stale and reopen


def test_steps_4_5_6_go_stale_with_their_reasons_and_come_back(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    mark_done(session, 4, 5, 6)
    assert stale(session) == []
    for change, reason, set_it, set_back in (
        (
            Change.REGION,
            "参考区域有改动",
            lambda: session.set_region((0.0, 0.0, 1.0, 0.5)),
            session.clear_region,
        ),
        (
            Change.CURVE,
            "过渡方式有改动",
            lambda: session.set_curve("smooth"),
            lambda: session.set_curve("linear"),
        ),
    ):
        assert set_it()
        assert stale(session) == [4, 5, 6]
        assert all(session.project.workflow.stale_causes(n) == [change] for n in (4, 5, 6))
        tip = session.state(CONFIG)["steps"][3]["tip"]
        assert reason in tip
        assert set_back()
        assert stale(session) == []


def test_the_stale_reasons_in_english(tone, tmp_path, english):
    folder, session = opened(tone, tmp_path)
    mark_done(session, 4, 5, 6)
    assert session.set_region((0.0, 0.0, 1.0, 0.5)) and session.set_curve("smooth")
    assert "Reference changed" in session.state(CONFIG)["steps"][3]["tip"]
    assert "Transition changed" in session.state(CONFIG)["steps"][3]["tip"]


def test_both_settings_survive_closing_and_opening(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    assert session.set_region((0.0, 0.0, 1.0, 0.5)) and session.set_curve("smooth")
    lums = whole_and_region(session)
    session.close()
    assert session.load_folder(folder)
    tone.settle()
    assert session.project.region == (0.0, 0.0, 1.0, 0.5) and session.project.curve == "smooth"
    assert whole_and_region(session) == lums
    state = session.state(CONFIG)
    assert state["region"]["current"] == [0.0, 0.0, 1.0, 0.5] and state["region"]["active"] is False


# ---- old projects


def drop_grid(folder):
    (folder / ".lapse" / GRID_FILE).unlink()


def test_a_project_with_a_grid_enters_the_selection_mode(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    session.set_source("visual")
    assert session.enter_region() is True
    assert session.source == "browse"
    state = region_state(session)
    assert state["active"] is True and state["clear"] is False and state["note"] is None
    assert state["needs_remeter"] is False and session.notice is None
    assert session.set_region((0.0, 0.0, 1.0, 0.5))
    state = region_state(session)
    assert state["clear"] is True and state["note"] == (
        "在 LightCraft 里裁切或旋转过画面时，框对应的不是同一块画面"
    )
    assert session.set_source("browse") and region_state(session)["active"] is True
    assert session.set_source("visual") and region_state(session)["active"] is False
    assert session.enter_region()
    session.leave_region()
    assert region_state(session)["active"] is False and session.project.region is not None


def test_leaving_never_changes_the_project(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    assert session.enter_region()
    before = file_hash(folder)
    session.leave_region()
    assert file_hash(folder) == before


def test_an_old_project_gets_the_remeter_notice_then_remeters(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    session.close()
    drop_grid(folder)
    calls = tone.decoder.calls
    assert session.load_folder(folder)
    tone.settle()
    assert tone.decoder.calls == calls  # reopening does not decode
    before = file_hash(folder)
    assert session.enter_region() is False
    assert session.notice == {
        "title": "需要重新测光",
        "text": "这个项目是旧版本测的光，设参考区域前要重新测光一次。已有的浏览图沿用。",
        "action": {"label": "重新测光", "key": "remeter"},
    }
    state = session.state(CONFIG)
    assert state["region"]["active"] is False and state["region"]["needs_remeter"] is True
    assert state["notice"]["action"] == {"label": "重新测光", "key": "remeter"}
    assert session.set_region((0.0, 0.0, 1.0, 0.5)) is False  # a drag cannot get round it
    assert file_hash(folder) == before
    assert session.remeter() is True and session.running == 1
    tone.settle()
    assert tone.decoder.calls == calls + COUNT
    assert session.notice is None and region_state(session)["needs_remeter"] is False
    assert (folder / ".lapse" / GRID_FILE).is_file()
    assert session.enter_region() is True
    assert session.set_region((0.0, 0.0, 1.0, 0.5)) and session.project.region is not None


def test_remeter_only_decodes_what_has_no_grid(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    calls = tone.decoder.calls
    assert session.remeter() is True
    tone.settle()
    assert tone.decoder.calls == calls  # every frame has its grid: nothing to decode


def test_the_remeter_notice_comes_from_a_drag_too_and_can_be_dismissed(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    drop_grid(folder)
    assert session.set_region((0.0, 0.0, 1.0, 0.5)) is False
    assert session.notice["title"] == "需要重新测光"
    session.dismiss()
    assert session.notice is None and region_state(session)["needs_remeter"] is False


def test_the_remeter_notice_in_english(tone, tmp_path, english):
    folder, session = opened(tone, tmp_path)
    drop_grid(folder)
    assert session.enter_region() is False
    assert session.notice["title"] == "Metering needed"
    assert session.notice["action"]["label"] == "Meter again"
    state = session.state(CONFIG)["region"]
    assert (state["label"], state["small"]) == ("Region", "Whole")


# ---- not editable


def refusal_cases(session):
    return [
        lambda: session.set_region((0.0, 0.0, 1.0, 0.5)),
        session.clear_region,
        lambda: session.set_curve("smooth"),
        session.enter_region,
        session.remeter,
    ]


def test_a_running_task_refuses_everything(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    before, kept = file_hash(folder), stored(session.project)
    session.running = 5
    state = session.state(CONFIG)
    assert state["region"]["can_edit"] is False
    assert state["region"]["reason"] == "步骤 5 视觉预览 正在运行"
    assert state["region"]["tip"].splitlines()[1] == "步骤 5 视觉预览 正在运行"
    assert state["region"]["tip_alert"] is True
    assert state["steps"][3]["display"]["parameters"] == []  # step 4 hides them while it is busy
    for refused in refusal_cases(session):
        session.notice = None
        assert refused() is False
        assert session.notice["title"] == "设置没有改" and "正在运行" in session.notice["text"]
    session.running = None
    assert file_hash(folder) == before and stored(session.project) == kept
    assert not session._region_active


def test_browse_only_refuses_everything_silently(tone, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", COUNT)
    calls = []
    refuse(monkeypatch, calls, all_modules())
    assert tone.session.load_folder(folder)
    tone.settle()
    session = tone.session
    assert session.browse_only
    calls.clear()
    kept, notice = stored(session.project), session.notice
    state = session.state(CONFIG)["region"]
    assert state["can_edit"] is False and state["reason"] == "这个文件夹不能写入，只能浏览"
    for refused in refusal_cases(session):
        assert refused() is False
    assert calls == [] and session.notice == notice and stored(session.project) == kept


def test_step_1_not_done_refuses_everything(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    mark_done(session, 4)
    session.project.workflow.reset_to_available(1)
    before = file_hash(folder)
    state = session.state(CONFIG)["region"]
    assert state["can_edit"] is False and state["reason"] == "步骤 1 还没完成，还不能设参考区域"
    for refused in refusal_cases(session):
        session.notice = None
        assert refused() is False
        assert session.notice["text"] == "步骤 1 还没完成，还不能设参考区域"
    assert file_hash(folder) == before


def test_a_damaged_or_held_folder_refuses_everything(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    before = file_hash(folder)
    session.damaged = []
    state = session.state(CONFIG)["region"]
    assert (
        state["can_edit"] is False and state["reason"] == session.state(CONFIG)["region"]["reason"]
    )
    assert all(refused() is False for refused in refusal_cases(session))
    session.damaged = None
    session.held = (4242, "cli")
    state = session.state(CONFIG)["region"]
    assert state["can_edit"] is False and "4242" in state["reason"]
    assert all(refused() is False for refused in refusal_cases(session))
    session.held = None
    assert file_hash(folder) == before and not session._region_active


def test_no_folder_changes_nothing(tone):
    session = tone.session
    assert session.state(CONFIG)["region"] is None
    session.notice = None
    for refused in refusal_cases(session):
        assert refused() is False
    assert session.notice["title"] == "设置没有改"


def test_selection_mode_ends_when_the_state_stops_allowing_it(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    assert session.enter_region()
    session.running = 5
    assert region_state(session)["active"] is False
    session.running = None
    assert region_state(session)["active"] is True
    session.close()
    assert session._region_active is False


def test_selection_mode_ends_with_a_task_or_a_source_change(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    assert session.enter_region()
    session.source = "visual"  # as `_show_key_frames` sets it after step 4
    assert region_state(session)["active"] is False
    session.source = "browse"
    assert region_state(session)["active"] is True
    session._launch(session._step_job(4))  # a task start ends the mode, whatever the source
    assert session._region_active is False
    session.source = "browse"
    assert region_state(session)["active"] is False
    tone.release.set()
    tone.settle()


def test_the_remeter_notice_makes_every_execute_key_plain():
    from lapse.ui_session import remeter_notice
    from lapse.ui_state import region_view
    from tests.test_ui_state import CONFIGURED
    from tests.test_ui_state import opened as project_state

    project = project_state(1)
    quiet = build_state(project, CONFIGURED)
    assert any(s["execute"]["style"] == "orange" for s in quiet["steps"])
    view = region_view(True, None, False, None, True)
    state = build_state(project, CONFIGURED, notice=remeter_notice(), region=view)
    assert [s["execute"]["style"] for s in state["steps"]].count("orange") == 0


# ---- the state


def parameters(state):
    return state["steps"][3]["display"]["parameters"]


def test_step_4_lists_the_transition_third_and_minus_plus_toggle(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    mark_done(session, 4)
    assert session.add_key()
    shown = parameters(session.state(CONFIG))
    assert [p["key"] for p in shown] == ["level_enabled", "level_strength", "curve"]
    curve = shown[2]
    assert (curve["label"], curve["text"], curve["value"]) == ("过渡", "直线", "linear")
    assert (curve["minus"], curve["plus"], curve["enabled"]) == ("smooth", "smooth", True)
    assert curve["tip"].splitlines()[1] == "直线" and curve["tip_alert"] is False
    assert session.set_curve(curve["plus"])
    curve = parameters(session.state(CONFIG))[2]
    assert (curve["text"], curve["value"], curve["minus"], curve["plus"]) == (
        "平滑",
        "smooth",
        "linear",
        "linear",
    )


def test_the_transition_is_not_pressable_while_it_cannot_be_set():
    from lapse.ui_state import region_view
    from tests.test_ui_state import CONFIGURED
    from tests.test_ui_state import opened as project_state

    view = region_view(False, "这个文件夹不能写入，只能浏览", False, None, False)
    state = build_state(project_state(1, 4, 5, keyframes={"a.ARW": {}}), CONFIGURED, region=view)
    curve = parameters(state)[2]
    assert curve["enabled"] is False and curve["tip_alert"] is True
    assert curve["tip"].splitlines()[1] == "这个文件夹不能写入，只能浏览"
    assert parameters(state)[0].get("enabled") is None  # the others are unchanged


def test_the_state_is_the_same_twice_and_serialisable(tone, tmp_path):
    folder, session = opened(tone, tmp_path)
    assert session.set_region((0.0, 0.0, 1.0, 0.5))
    first = json.dumps(session.state(CONFIG), sort_keys=True, ensure_ascii=False)
    assert first == json.dumps(session.state(CONFIG), sort_keys=True, ensure_ascii=False)
    assert json.loads(first)["region"]["current"] == [0.0, 0.0, 1.0, 0.5]
    assert list(region_state(session)) == [
        "can_edit",
        "reason",
        "active",
        "current",
        "clear",
        "needs_remeter",
        "note",
        "label",
        "small",
        "clear_label",
        "tip",
        "tip_alert",
        "clear_tip",
        "remeter_tip",
    ]


def test_a_state_built_without_a_session_still_has_the_keys_and_cannot_set(tone, tmp_path):
    from tests.test_ui_state import CONFIGURED
    from tests.test_ui_state import opened as project_state

    state = build_state(project_state(1, 4, 5, keyframes={"a.ARW": {}}), CONFIGURED)
    assert state["region"]["can_edit"] is False and state["region"]["label"] == "参考区域"
    assert state["region"]["small"] == "整帧"
    assert parameters(state)[2]["enabled"] is False
    assert build_state(None, CONFIGURED)["region"] is None


def test_the_tables_hold_every_new_text_in_both_languages(tone, tmp_path, english):
    folder, session = opened(tone, tmp_path)
    assert session.add_key()
    assert session.enter_region() and session.set_region((0.0, 0.0, 1.0, 0.5))
    state = session.state(CONFIG)
    region = state["region"]
    assert region["label"] == "Region" and region["clear_label"] == "Clear"
    assert region["small"] == "Set" and region["tip"].splitlines()[0].startswith("Reference region")
    assert region["note"].startswith("If the picture was cropped")
    assert (parameters(state)[2]["label"], parameters(state)[2]["text"]) == ("Transition", "Linear")
    session.notice = None
    assert session.set_region((0.0, 0.0, 0.03, 0.03)) is False
    assert session.notice["text"] == "The region is too small: it needs at least 2×2 cells"
