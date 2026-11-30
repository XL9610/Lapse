"""UI-R5 (quick-preview labels), UI-R20 items 4, 6 and 8, UI-AC18, SEQ-R12: the monitor labels while
step 1 runs, the finished import (cursor, detection text, status line) and `project.focus`; no Qt,
no display, a stub decoder held by a semaphore."""

import json

import numpy as np
import pytest

from lapse.project import read_project, save
from lapse.ui_state import state_json
from tests import test_load_folder as base
from tests.test_import_fill import Held, Window
from tests.test_load_folder import CONFIG, Rig, all_modules, make_folder, refuse
from tests.test_range_choice import COUNT, SUGGESTED, gapped_reader, mark_done

LINE = "已读取 10 张照片 · 数据保存在这个文件夹的 .lapse 里"
NAMES = [("browse", "浏览图"), ("visual", "视觉预览"), ("deflick", "去闪后")]


def quick(path):
    return np.full((4, 6, 3), 90, np.uint8)


@pytest.fixture
def held(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "reader", gapped_reader)
    rig = Rig(tmp_path, decoder=Held(), quick=quick)
    yield rig
    rig.decoder.permit(10000)
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "reader", gapped_reader)
    rig = Rig(tmp_path, quick=quick)
    yield rig
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


def project_of(session):
    return session.state(CONFIG)["project"]


def start_held(held, tmp_path):
    folder = make_folder(tmp_path, "a", COUNT)
    assert held.session.load_folder(folder)
    held.drain_until(lambda: held.session.loaded is not None)
    return folder, held.session


def finish(held):
    held.decoder.permit(10000)
    held.settle()


def done_session(rig, tmp_path):
    folder = make_folder(tmp_path, "a", COUNT)
    assert rig.session.load_folder(folder)
    rig.settle()
    return folder, rig.session


def test_the_sources_and_the_monitor_while_a_load_meters_and_after(held, tmp_path):
    _, session = start_held(held, tmp_path)
    project = project_of(session)
    assert [(s["id"], s["name"], s["state"]) for s in project["sources"]] == [
        ("browse", "浏览图", "快速预览"),
        ("visual", "视觉预览", "未生成"),
        ("deflick", "去闪后", "未生成"),
    ]
    monitor = project["monitor"]
    assert monitor["source"] == "快速预览" and monitor["note"] == "测光后换成浏览图"
    assert monitor["image"] is not None and monitor["missing"] is None
    for source, reason in (("visual", "视觉预览还没有生成。"), ("deflick", "视觉去闪还没有执行。")):
        assert session.set_source(source)
        monitor = project_of(session)["monitor"]
        assert monitor["source"] == dict(NAMES)[source]
        assert monitor["note"] is None and monitor["image"] is None
        assert monitor["missing"] == "未生成"
        assert monitor["reason"] == reason + "步骤 1 正在运行。"
    assert session.set_source("browse")
    finish(held)
    project = project_of(session)
    assert [(s["name"], s["state"]) for s in project["sources"]][0] == ("浏览图", "正常")
    assert project["monitor"]["source"] == "浏览图" and project["monitor"]["note"] is None


def test_a_file_of_an_earlier_run_is_not_shown_while_step_1_runs_again(rig, tmp_path):
    folder, session = done_session(rig, tmp_path)
    mark_done(session, 5)
    preview = folder / ".lapse" / "preview"
    preview.mkdir()
    (preview / "F000.jpg").write_bytes(
        b"\xff\xd8\xff\xe0" + b"\x00" * 10
    )  # a name only: unreadable, so it is never drawn either way
    assert session.set_source("visual")
    assert project_of(session)["monitor"]["note"] is None
    assert session.run_step(1)
    monitor = project_of(session)["monitor"]
    assert monitor["image"] is None and monitor["missing"] == "未生成"
    assert monitor["reason"].endswith("步骤 1 正在运行。")
    states = [s["state"] for s in project_of(session)["sources"]]
    assert states == ["快速预览", "未生成", "未生成"]
    rig.release.set()
    rig.settle()
    assert project_of(session)["sources"][0]["state"] == "正常"
    assert "正在运行" not in (project_of(session)["monitor"]["reason"] or "")


def test_a_continued_step_1_counts_as_the_same_import(rig, tmp_path):
    _, session = done_session(rig, tmp_path)
    assert session.run_step(1)
    assert session.imported and not session._cursor_moved
    assert project_of(session)["monitor"]["note"] == "测光后换成浏览图"
    rig.release.set()
    rig.settle()
    assert project_of(session)["monitor"]["note"] is None


def test_browse_only_keeps_its_labels_and_has_no_note(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", COUNT)
    refuse(monkeypatch, [], all_modules())
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert session.browse_only
    project = project_of(session)
    assert (project["sources"][0]["name"], project["sources"][0]["state"]) == ("快速预览", "正常")
    assert project["monitor"]["source"] == "快速预览" and project["monitor"]["note"] is None
    assert session.state(CONFIG)["status_line"] == "只能浏览 · 结果不会保存"


def test_the_finished_load_has_the_status_line_and_the_detection_text(held, tmp_path):
    _, session = start_held(held, tmp_path)
    steps = session.state(CONFIG)["steps"]
    assert steps[0]["display"]["text"] == "测光和生成浏览图"
    assert not session.state(CONFIG)["status_line"].startswith("已读取")
    finish(held)
    state = session.state(CONFIG)
    assert state["status_line"] == LINE
    gaps, stray = session.detection_counts()
    assert (gaps, stray) == (1, 3)
    assert state["steps"][0]["display"]["text"] == "断档 1 处 · 疑似乱帧 3 张 · 建议剪辑 0003–0009"
    # the next task takes the line back; a new load of the folder reads 就绪
    assert session.run_step(6)
    assert not session.imported
    assert not session.state(CONFIG)["status_line"].startswith("已读取")
    held.release.set()
    held.settle()
    assert session.state(CONFIG)["status_line"].startswith("就绪")


def test_a_reloaded_folder_reads_ready_and_shows_the_detection(rig, tmp_path):
    folder, session = done_session(rig, tmp_path)
    session.close()
    assert not session.imported
    assert session.load_folder(folder) and session.running is None
    state = session.state(CONFIG)
    assert state["status_line"] == "就绪"
    assert state["steps"][0]["display"]["text"] == "断档 1 处 · 疑似乱帧 3 张 · 建议剪辑 0003–0009"


def test_the_cursor_jumps_to_the_suggested_range_once(held, tmp_path):
    _, session = start_held(held, tmp_path)
    assert session.frame == 0
    finish(held)
    assert session.frame == SUGGESTED[0]
    assert project_of(session)["frame"] == SUGGESTED[0]
    assert session.state(CONFIG) and session.frame == SUGGESTED[0]  # later states never move it
    assert session.set_frame(1) and session.frame == 1


def test_a_cursor_moved_during_the_import_is_not_pulled_back(held, tmp_path):
    _, session = start_held(held, tmp_path)
    assert session.set_frame(1)
    finish(held)
    assert session.frame == 1 and project_of(session)["frame"] == 1


def test_playing_during_the_import_counts_as_moving_the_cursor(held, tmp_path):
    _, session = start_held(held, tmp_path)
    assert session.play() and session.pause() is None
    moved = session.frame
    finish(held)
    assert session.frame == moved


def test_a_cancelled_import_does_not_move_the_cursor(held, tmp_path):
    _, session = start_held(held, tmp_path)
    assert session.cancel_step(1)
    finish(held)
    assert session.frame == 0 and session.cancelled.get(1, "x") != "x"


def test_a_restored_folder_starts_at_the_clip_ranges_first_frame(rig, tmp_path):
    folder, session = done_session(rig, tmp_path)
    session.close()
    project = read_project(folder / ".lapse")
    project.clip_range = (4, 8)
    project.range_chosen = True
    save(folder / ".lapse", project)
    assert session.load_folder(folder)
    assert session.frame == 4 and project_of(session)["frame"] == 4
    session.close()
    assert session.frame == 0
    assert session.open_dir(folder / ".lapse")
    assert session.frame == 4


def focus(session):
    return project_of(session)["focus"]


def test_focus_names_step_1_for_a_load_and_a_later_step_for_a_restored_folder(rig, tmp_path):
    folder = make_folder(tmp_path, "a", COUNT)
    session = rig.session
    before = focus(session) if session.project else None
    assert before is None  # nothing is open: no project, no key
    assert session.load_folder(folder)
    fresh = focus(session)
    assert fresh["step"] == 1 and fresh["token"] > 0 and fresh["refine"] is False
    rig.settle()
    assert focus(session)["token"] == fresh["token"]  # the end of the run does not make a new one
    assert focus(session)["step"] == 1  # the range choice is pending
    assert session.adopt_suggested_range() or session.keep_all_frames()
    session.close()
    assert session.load_folder(folder) and session.running is None
    restored = focus(session)
    assert restored["token"] > fresh["token"] and restored["step"] == 2
    assert session.load_folder(folder)  # the open folder again: nothing is loaded
    assert focus(session)["token"] == restored["token"]


def test_focus_does_not_change_with_a_tick_a_played_frame_or_set_frame(held, tmp_path):
    _, session = start_held(held, tmp_path)
    first = focus(session)
    held.decoder.permit(3)
    held.drain_until(lambda: session.metering is not None and session.metering[0] >= 1)
    assert focus(session) == first
    assert session.set_frame(2) and focus(session) == first
    assert session.toggle_play() and session.tick() and focus(session) == first


def test_the_scores_landing_makes_one_refine_token_for_a_restored_folder_only(rig, tmp_path):
    folder, session = done_session(rig, tmp_path)
    token = focus(session)["token"]
    session.close()
    assert session.load_folder(folder)
    restored = focus(session)
    assert restored["token"] > token
    rig.drain_until(lambda: focus(session)["token"] > restored["token"])
    refined = focus(session)
    assert refined["refine"] is True and refined["token"] == restored["token"] + 1
    session._refresh_scores()
    rig.drain_until(lambda: not session._score_task or session._score_task.state.name != "RUNNING")
    assert focus(session)["token"] == refined["token"]  # only the first time
    session.close()


def test_a_dropped_score_result_never_makes_a_late_refine_token(rig, tmp_path):
    folder, session = done_session(rig, tmp_path)
    session.close()
    assert session.load_folder(folder)
    token = focus(session)["token"]
    session._refresh_scores()  # an edit measures again before the load's own result lands
    rig.drain_until(
        lambda: session._score_task is None or session._score_task.state.name != "RUNNING"
    )
    rig.dispatcher.drain()
    assert focus(session)["token"] == token and focus(session)["refine"] is False
    session.close()


def test_a_task_started_before_the_scores_land_drops_the_refine_token(rig, tmp_path):
    folder, session = done_session(rig, tmp_path)
    session.close()
    assert session.load_folder(folder)
    token = focus(session)["token"]
    assert session.run_step(6)
    rig.release.set()
    rig.settle()
    rig.dispatcher.drain()
    assert focus(session)["token"] == token
    session.close()


def test_a_load_that_meters_never_gets_a_refine_token(held, tmp_path):
    _, session = start_held(held, tmp_path)
    first = focus(session)
    finish(held)
    assert focus(session)["token"] == first["token"] and focus(session)["refine"] is False


def test_the_patches_of_a_held_load_apply_to_the_complete_state_and_stay_small(held, tmp_path):
    window = Window(held.session)
    start_held(held, tmp_path)
    held.decoder.permit(3)
    held.drain_until(lambda: held.session.metering is not None and held.session.metering[0] >= 1)
    finish(held)
    session = held.session
    assert window.sent == json.loads(state_json(session.state(CONFIG)))
    patches = [t for t, loaded, full in window.pushes if loaded and not full]
    assert patches
    ticks = [t for t in patches if '"color"' not in t]
    assert ticks and all(len(t.encode()) <= 2048 for t in ticks)
    for text in patches[: len(patches) - 2]:  # the last ones carry the end of the import
        assert '"sources"' not in text and '"focus"' not in text
    assert window.sent["project"]["monitor"]["note"] is None
    assert window.sent["status_line"] == LINE
