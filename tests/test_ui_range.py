# ruff: noqa: F401, F811
"""UI-AC22 (UI-R24): the clip range set in the window. Session and state only, no Qt; the grips,
the keys and the layout are `tests/test_ui_range_gui.py`."""

import json
import math
from pathlib import Path

import pytest

from lapse.core.project import Project, to_dict
from lapse.core.workflow import Change
from lapse.project import read_project
from lapse.ui_state import build_state
from tests import test_run
from tests.test_load_folder import CONFIG, Rig, all_modules, make_folder, refuse
from tests.test_range_choice import (
    COUNT,
    ORIGINAL_READER,
    SUGGESTED,
    _reset_guard,
    base,
    file_hash,
    loaded,
    mark_done,
    rig,
    stale,
    step1,
)
from tests.test_ui_details import CONFIGURED, with_steps

cli_rig = test_run.rig  # the `lapse run` stand-in rig, under another name
EDIT = {"can_edit": True, "reason": None}


def stored(project: Project) -> dict:
    """What `project.json` holds of the clip range: the range, the flag and the recorded input."""
    data = to_dict(project, with_footage=False)
    return {
        "clip_range": data["clip_range"],
        "range_chosen": data["range_chosen"],
        "input": data["workflow"]["inputs"]["CLIP_RANGE"],
    }


def seconds(frames: int, fps: int) -> str:
    return f"{math.floor(frames / fps * 10 + 0.5) / 10:.1f}"


def test_the_window_stores_what_lapse_run_range_stores(rig, cli_rig, tmp_path, capsys):
    assert test_run.go(cli_rig, tmp_path, "--range", "2,7", "--to", "1") == 0
    capsys.readouterr()
    from_cli = stored(test_run.load_project(tmp_path))
    folder, session = loaded(rig, tmp_path)
    assert session.set_clip_ends(2, 7)
    assert stored(read_project(folder / ".lapse")) == from_cli
    assert stored(session.project) == from_cli
    assert from_cli == {
        "clip_range": {"$tuple": [2, 7]},
        "range_chosen": True,
        "input": {"$tuple": [2, 7]},
    }


def test_the_range_survives_closing_and_opening(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.set_clip_ends(2, 7)
    session.close()
    assert session.load_folder(folder)
    rig.settle()
    assert session.project.clip_range == (2, 7) and session.project.range_chosen
    assert step1(session)["display"]["range"]["text"].startswith("6 帧 · 成片")


REFUSED = [
    ((7, 2), "入点不能在出点之后"),
    ((4, 4), "剪辑范围至少要 2 帧"),
    ((-1, 5), "入点和出点要落在这组照片的帧号之内"),
    ((2, COUNT), "入点和出点要落在这组照片的帧号之内"),
    ((2.0, 5), "剪辑范围需要是两个整数帧号"),
    ((True, 5), "剪辑范围需要是两个整数帧号"),
    (("2", 5), "剪辑范围需要是两个整数帧号"),
]


@pytest.mark.parametrize(("ends", "reason"), REFUSED)
def test_a_wrong_range_is_refused_and_nothing_changes(rig, tmp_path, ends, reason):
    folder, session = loaded(rig, tmp_path)
    before, kept = file_hash(folder), stored(session.project)
    session.notice = None
    assert session.set_clip_ends(*ends) is False
    assert session.notice["title"] == "设置没有改"
    assert reason in session.notice["text"]
    assert file_hash(folder) == before and stored(session.project) == kept


def test_a_running_task_refuses(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    before, kept = file_hash(folder), stored(session.project)
    session.running = 5
    session.notice = None
    assert session.state(CONFIG)["range"] == {
        "can_edit": False,
        "reason": "步骤 5 视觉预览 正在运行",
        "min_frames": 2,
        "fps": 30,
        "keyframe_outside": [],
    }
    assert session.set_clip_ends(2, 7) is False and session.set_range_from_cursor("in") is False
    assert session.notice["title"] == "设置没有改" and "正在运行" in session.notice["text"]
    session.running = None
    assert file_hash(folder) == before and stored(session.project) == kept


def test_browse_only_refuses_silently(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", COUNT)
    calls = []
    refuse(monkeypatch, calls, all_modules())
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert session.browse_only
    calls.clear()
    kept, notice = stored(session.project), session.notice
    assert session.range_edit_state()["can_edit"] is False
    assert session.set_clip_ends(2, 7) is False and session.set_range_from_cursor("out") is False
    assert calls == [] and session.notice == notice and stored(session.project) == kept
    step = session.state(CONFIG)["steps"][0]
    assert step["display"]["parameters"] == []


def test_step_1_not_done_refuses(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    before = file_hash(folder)
    session.project.workflow.reset_to_available(1)
    assert session.range_edit_state() == {
        "can_edit": False,
        "reason": "步骤 1 还没完成，还不能设剪辑范围",
    }
    session.notice = None
    assert session.set_clip_ends(2, 7) is False
    assert "步骤 1 还没完成" in session.notice["text"] and file_hash(folder) == before
    assert session.project.clip_range == (0, COUNT - 1)
    assert session.state(CONFIG)["steps"][0]["display"]["parameters"] == []


def test_a_damaged_or_held_folder_refuses(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    before = file_hash(folder)
    session.damaged = []
    assert session.range_edit_state()["can_edit"] is False
    assert session.set_clip_ends(2, 7) is False
    session.damaged = None
    session.held = (4242, "cli")
    state = session.range_edit_state()
    assert state["can_edit"] is False and "4242" in state["reason"]
    assert session.set_clip_ends(2, 7) is False
    session.held = None
    assert file_hash(folder) == before and session.project.clip_range == (0, COUNT - 1)


def test_no_folder_changes_nothing(rig):
    session = rig.session
    assert session.range_edit_state() == {"can_edit": False, "reason": None}
    assert session.set_clip_ends(2, 7) is False and session.set_range_from_cursor("in") is False


def test_the_same_range_again_writes_nothing(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.set_clip_ends(2, 7)
    before = file_hash(folder)
    assert session.set_clip_ends(2, 7) is True and file_hash(folder) == before


def test_steps_4_5_6_go_stale_and_come_back_with_the_original_range(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    mark_done(session, 2, 3, 4, 5, 6)
    assert session.set_clip_ends(2, 7)
    assert stale(session) == [4, 5, 6]
    assert not any(session.project.workflow.is_stale(n) for n in (1, 2, 3, 7))
    assert session.set_clip_ends(0, COUNT - 1)  # the range it had
    assert stale(session) == []
    assert read_project(folder / ".lapse").clip_range == (0, COUNT - 1)


def test_i_o_and_use_current_frame_share_one_entry(rig, tmp_path, monkeypatch):
    folder, session = loaded(rig, tmp_path)
    session.set_clip_ends(2, 8)
    session.set_frame(5)
    seen = []
    real = session.set_clip_ends
    monkeypatch.setattr(session, "set_clip_ends", lambda *ends: seen.append(ends) or real(*ends))
    assert session.set_range_from_cursor("in")  # what I and 用当前帧 on 入点 send
    assert session.set_range_out(7) and session.set_range_in(4)  # the step 1 parameters
    session.set_frame(6)
    assert session.set_range_from_cursor("out")  # O and 用当前帧 on 出点
    assert seen == [(5, 8), (5, 7, "out"), (4, 7), (4, 6, "out")]
    assert session.project.clip_range == (4, 6)
    assert session.set_range_from_cursor("sideways") is False


def test_the_three_paths_store_the_same(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    session.set_frame(4)
    assert session.set_range_from_cursor("in")
    by_cursor = stored(session.project)
    assert session.set_clip_ends(0, COUNT - 1) and session.set_range_in(4)
    assert stored(session.project) == by_cursor
    assert by_cursor["clip_range"] == {"$tuple": [4, COUNT - 1]} and by_cursor["range_chosen"]


def test_a_cursor_on_the_wrong_side_or_leaving_one_frame_changes_nothing(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.set_clip_ends(2, 5)
    before, kept = file_hash(folder), stored(session.project)
    for end, frame, reason in (
        ("in", 8, "入点不能在出点之后"),
        ("out", 0, "出点不能在入点之前"),
        ("in", 5, "剪辑范围至少要 2 帧"),
        ("out", 2, "剪辑范围至少要 2 帧"),
    ):
        session.set_frame(frame)
        session.notice = None
        assert session.set_range_from_cursor(end) is False
        assert session.notice["text"] == reason
        assert file_hash(folder) == before and stored(session.project) == kept


def keys_at(session, *frames):
    for frame in frames:
        session.set_frame(frame)
        assert session.add_key()


def test_key_frames_outside_the_range_are_kept_marked_and_not_counted(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    keys_at(session, 1, 5, 8)
    assert session.set_clip_ends(4, 9)
    assert len(session.project.keyframes) == 3
    state = session.state(CONFIG)
    project = state["project"]
    assert project["keyframe_frames"] == [1, 5, 8] and state["range"]["keyframe_outside"] == [1]
    assert project["table"]["cells"]["key"][:9] == [
        "",
        "◆",
        "",
        "",
        "",
        "◆",
        "",
        "",
        "◆",
    ]  # the page draws the one outside as ◇
    assert state["steps"][1]["display"]["text"] == (
        "2 个关键帧 · 在当前帧按 1 添加、0 移除 · 范围外 1 个"
    )
    assert state["tips"]["legend"]["keys"]["text"].splitlines()[1] == "2 个关键帧"
    assert read_project(folder / ".lapse").keyframes.keys() == session.project.keyframes.keys()


def test_no_key_frame_in_the_range_reads_like_no_key_frames(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    keys_at(session, 1, 2)
    assert session.set_clip_ends(4, 9)
    step2 = session.state(CONFIG)["steps"][1]
    assert step2["display"]["text"] == (
        "建议 · 还没有关键帧 · 可以采用建议，或在当前帧按 1 自己添加 · 范围外 2 个"
    )
    assert step2["execute"]["label"] == "采用建议关键帧" and step2["execute"]["enabled"]
    assert session.set_clip_ends(0, 9)
    assert session.state(CONFIG)["range"]["keyframe_outside"] == []


def test_range_keys_follow_the_suggestion(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.adopt_suggested_range()  # the suggestion
    assert step1(session)["display"]["choice"] is None
    assert session.set_clip_ends(1, 6)  # neither the suggestion nor all frames
    step = step1(session)
    assert step["execute"]["label"] == "改回建议范围" and step["execute"]["enabled"]
    assert step["display"]["choice"]["label"] == "保留全部"
    assert step["display"]["choice"]["action"] == "keep_all"
    assert session.keep_all_frames() and session.project.clip_range == (0, COUNT - 1)
    assert step1(session)["display"]["choice"] is None
    assert session.adopt_suggested_range() and session.project.clip_range == SUGGESTED


def test_while_the_suggestion_is_pending_the_scan_text_stays_and_the_parameters_show(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    display = step1(session)["display"]
    assert display["undecided"] and display["range"]["undecided"]
    assert display["text"] == "断档 1 处 · 疑似乱帧 3 张 · 建议剪辑 0003–0009"
    assert [p["key"] for p in display["parameters"]] == ["range_in", "range_out"]
    assert display["choice"] is not None
    assert session.adopt_suggested_range()
    display = step1(session)["display"]
    assert not display["range"]["undecided"] and "undecided" not in display
    assert display["range"]["text"].startswith("7 帧 · 成片")
    assert session.keep_all_frames()  # chosen: all frames, and 保留全部 is gone
    assert not step1(session)["display"]["range"]["undecided"]


def test_when_all_frames_are_suggested_only_keep_all_is_offered(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "reader", ORIGINAL_READER)
    rig = Rig(tmp_path)
    try:
        folder, session = loaded(rig, tmp_path, 4)
        assert session.suggested_range() == (0, 3)
        assert session.set_clip_ends(1, 3)
        step = step1(session)
        assert step["execute"]["label"] == "已完成" and not step["execute"]["enabled"]
        assert step["display"]["choice"]["label"] == "保留全部"
        assert session.adopt_suggested_range() is False
        assert session.keep_all_frames() and session.project.clip_range == (0, 3)
        assert step1(session)["display"]["choice"] is None
        assert session.keep_all_frames() is False
    finally:
        rig.release.set()
        rig.session.close()
        rig.scheduler.shutdown()


@pytest.mark.parametrize("fps", [24, 25, 30])
@pytest.mark.parametrize("clip", [(12, 284), (5, 5), (5, 6), (0, 284)])
def test_the_step_1_display_follows_the_range_and_the_frame_rate(fps, clip):
    project = with_steps(1)
    project.clip_range = clip
    project.export.fps = fps
    state = build_state(project, CONFIGURED, frame_count=285, range_edit=EDIT)
    display = state["steps"][0]["display"]
    frames = clip[1] - clip[0] + 1
    word = "1 帧" if frames == 1 else f"{frames} 帧"
    assert display["text"] == "已完成 · 285 张 ARW"  # the scan text stays, as the range line's tip
    assert display["scan"] == display["text"]
    assert display["range"]["text"] == (f"{word} · 成片 {seconds(frames, fps)} 秒")
    assert display["range"]["frames"] == frames and display["range"]["fps"] == fps
    assert state["range"]["fps"] == fps
    whole = clip == (0, 284)
    clip_text = "" if whole else f" · 剪辑 {clip[0]:04d}–{clip[1]:04d}"
    assert state["project"]["caption"] == f"{frames} 帧{clip_text}"


def test_the_quoted_example():
    project = with_steps(1)
    project.clip_range = (12, 284)
    state = build_state(project, CONFIGURED, frame_count=285, range_edit=EDIT)
    assert state["steps"][0]["display"]["range"]["text"] == "273 帧 · 成片 9.1 秒"


def test_the_parameters_move_one_frame_and_keep_two_frames():
    project = with_steps(1)
    project.clip_range = (12, 284)
    state = build_state(project, CONFIGURED, frame_count=285, range_edit=EDIT)
    first, last = state["steps"][0]["display"]["parameters"]
    assert (first["key"], first["label"], first["text"]) == ("range_in", "入点", "0012")
    assert (first["value"], first["minus"], first["plus"]) == (12, 11, 13)
    assert (last["key"], last["label"], last["text"]) == ("range_out", "出点", "0284")
    assert (last["value"], last["minus"], last["plus"]) == (284, 283, 284)
    project.clip_range = (0, 1)
    first, last = build_state(project, CONFIGURED, frame_count=285, range_edit=EDIT)["steps"][0][
        "display"
    ]["parameters"]
    assert (first["minus"], first["plus"]) == (0, 0) and (last["minus"], last["plus"]) == (1, 2)
    project.clip_range = (5, 6)
    first, last = build_state(project, CONFIGURED, frame_count=285, range_edit=EDIT)["steps"][0][
        "display"
    ]["parameters"]
    assert (first["minus"], first["plus"]) == (4, 5) and (last["minus"], last["plus"]) == (6, 7)


def test_without_the_right_to_edit_there_are_no_parameters():
    project = with_steps(1)
    project.clip_range = (12, 284)
    reason = {"can_edit": False, "reason": "步骤 5 视觉预览 正在运行"}
    state = build_state(project, CONFIGURED, frame_count=285, range_edit=reason)
    assert state["steps"][0]["display"]["parameters"] == []
    assert state["range"]["reason"] == "步骤 5 视觉预览 正在运行"
    assert (
        build_state(with_steps(), CONFIGURED, frame_count=285)["steps"][0]["display"]["parameters"]
        == []
    )


def test_english(rig, english, tmp_path):
    folder, session = loaded(rig, tmp_path)
    keys_at(session, 1, 5)
    assert session.set_clip_ends(3, 9)
    state = session.state(CONFIG)
    step = state["steps"][0]
    fps = session.project.export.fps
    assert step["display"]["range"]["text"] == (f"7 frames · {seconds(7, fps)} s")
    assert [p["label"] for p in step["display"]["parameters"]] == ["In", "Out"]
    assert state["steps"][1]["display"]["text"] == (
        "1 keyframe · press 1 to add, 0 to remove · Outside range: 1"
    )
    assert state["strings"]["web.range.use_current"] == "Use current"
    assert state["strings"]["web.hint.in"] == "In" and state["strings"]["web.hint.out"] == "Out"
    assert state["project"]["caption"] == "7 frames · clip 0003–0009 · 00:05–00:05"
    session.notice = None
    session.set_frame(0)
    assert session.set_range_from_cursor("out") is False
    assert session.notice["text"] == "The out-point cannot come before the in-point"
    session.set_frame(3)
    assert session.set_range_from_cursor("out") is False
    assert session.notice["text"] == "The clip range needs at least 2 frames"
    session.project.workflow.reset_to_available(1)
    assert session.range_edit_state()["reason"] == (
        "Step 1 is not finished, so the clip range cannot be set yet"
    )


def test_the_gui_test_helpers_build_their_states(tmp_path):
    """The helpers of `tests/test_ui_range_gui.py` run here, where the Qt-free ones can."""
    from tests import test_ui_range_gui as gui

    state = gui.edit_state(clip=(100, 900), suggested=(17, 1061), keys=(5, 500))
    project = state["project"]
    assert state["range"]["keyframe_outside"] == [5] and state["range"]["can_edit"]
    keys = project["table"]["cells"]["key"]
    assert keys[5] == "◆" and keys[500] == "◆"
    step = state["steps"][0]["display"]
    assert step["choice"]["label"] == "保留全部" and len(step["parameters"]) == 2
    assert (
        gui.edit_state(can_edit=False, reason="x", chosen=False)["steps"][0]["display"][
            "parameters"
        ]
        == []
    )
    project_dir = gui.prepare_folder(tmp_path, count=12, clip=(2, 9))
    assert read_project(project_dir).clip_range == (2, 9)
    assert gui.stored_bytes(project_dir) and gui.digest(b"x")
    box = {"l": 10.0, "t": 20.0, "w": 4.0, "h": 6.0}
    assert gui.center(box) == (12.0, 23.0)
    geometry = {"plot": {"l": 0.0, "t": 0.0, "w": 590.0, "h": 100.0}}
    assert gui.plot_x(geometry, 59) == 590.0 and gui.plot_y(geometry) == 50.0
