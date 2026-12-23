"""SEQ-R11, SEQ-AC23, UI-AC18 (completion part): 采用建议范围 / 保留全部 in the UI session."""

import hashlib
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from lapse.core.project import Project, from_dict, to_dict
from lapse.core.workflow import Change, Status
from lapse.project import PROJECT_FILE, read_project, save
from lapse.sequence_cache import CacheDiff
from lapse.ui_session import BROWSE_ONLY_REASON, reconcile_project
from tests import test_load_folder as base
from tests.test_load_folder import CONFIG, Rig, all_modules, make_folder, refuse

COUNT = 10
AFTER_GAP = 3  # frames 0-2, a long pause, then frames 3-9: the suggestion is 3-9
SUGGESTED = (3, 9)
ORIGINAL_READER = base.reader


def gapped_reader(path):
    i = int(Path(path).stem[1:])
    when = datetime(2026, 1, 1) + timedelta(seconds=5 * i + (300 if i >= AFTER_GAP else 0))
    tags = ORIGINAL_READER(path)
    return tags | {"EXIF DateTimeOriginal": when.strftime("%Y:%m:%d %H:%M:%S")}


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "reader", gapped_reader)
    rig = Rig(tmp_path)
    yield rig
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    base.guard.reset()


def loaded(rig, tmp_path, count=COUNT):
    folder = make_folder(tmp_path, "a", count)
    assert rig.session.load_folder(folder)
    rig.settle()
    return folder, rig.session


def step1(session):
    return session.state(CONFIG)["steps"][0]


def file_hash(folder):
    return hashlib.sha256((folder / ".lapse" / PROJECT_FILE).read_bytes()).hexdigest()


def mark_done(session, *steps):
    """Steps that were finished, as a run would leave them (the stand-in tasks write nothing)."""
    for step in steps:
        session.project.workflow.complete(step)


def stale(session):
    return [s for s in (4, 5, 6) if session.project.workflow.is_stale(s)]


def test_step1_keeps_all_frames_and_asks(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.project.clip_range == (0, COUNT - 1)
    assert session.project.range_chosen is False
    assert session.suggested_range() == SUGGESTED
    step = step1(session)
    assert step["state"] == "已完成"
    execute = step["execute"]
    assert (execute["label"], execute["style"], execute["action"]) == (
        "采用建议范围",
        "orange",
        "adopt_range",
    )
    assert execute["sub"] == "0003–0009 · 7 帧"
    assert execute["enabled"] and execute["tip_alert"]
    assert execute["tip"].splitlines()[1] == "采用建议范围 · 剪辑范围改为 0003–0009（7 帧）"
    choice = step["display"]["choice"]
    assert (choice["label"], choice["enabled"], choice["action"]) == ("保留全部", True, "keep_all")
    assert choice["tip"].splitlines()[1] == "保留全部 · 剪辑范围保持 0000–0009（10 帧）"
    state = session.state(CONFIG)
    others = [s["display"]["choice"] for s in state["steps"][1:]]
    assert others == [None] * 6
    assert choice["tip_alert"] is False  # the choice key is plain: the page draws one orange key
    assert read_project(folder / ".lapse").range_chosen is False


def test_adopt_then_keep_all_switch_and_stale_steps(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    mark_done(session, 4, 5, 6)
    assert stale(session) == []
    assert session.adopt_suggested_range()
    assert session.project.clip_range == SUGGESTED and session.project.range_chosen
    stored = read_project(folder / ".lapse")
    assert stored.clip_range == SUGGESTED and stored.range_chosen
    assert '"range_chosen": true' in (folder / ".lapse" / PROJECT_FILE).read_text("utf-8")
    assert stale(session) == [4, 5, 6]
    step = step1(session)
    assert step["execute"]["label"] == "改为保留全部"
    assert step["execute"]["style"] != "orange" and step["execute"]["sub"] == "0000–0009 · 10 帧"
    assert step["display"]["choice"] is None and step["execute"]["action"] == "keep_all"
    mark_done(session, 4, 5, 6)
    assert session.keep_all_frames()
    assert session.project.clip_range == (0, COUNT - 1) and session.project.range_chosen
    assert stale(session) == [4, 5, 6]
    step = step1(session)
    assert (
        step["execute"]["label"] == "改回建议范围" and step["execute"]["sub"] == "0003–0009 · 7 帧"
    )
    assert step["execute"]["action"] == "adopt_range" and step["execute"]["style"] != "orange"
    mark_done(session, 4, 5, 6)
    before = file_hash(folder)
    assert session.keep_all_frames()  # the same choice again: nothing more changes
    assert stale(session) == [] and file_hash(folder) == before


def test_keep_all_on_a_not_chosen_project_saves_only_the_flag(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    mark_done(session, 4, 5, 6)
    assert session.keep_all_frames()
    assert session.project.range_chosen and session.project.clip_range == (0, COUNT - 1)
    assert stale(session) == []
    assert read_project(folder / ".lapse").range_chosen is True
    assert step1(session)["execute"]["label"] == "改回建议范围"


def test_reload_and_rerun_keep_the_choice(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.adopt_suggested_range()
    session.close()
    assert session.load_folder(folder)
    rig.settle()
    assert session.project.range_chosen and session.project.clip_range == SUGGESTED
    assert session.suggested_range() == SUGGESTED  # read back from frames.csv
    assert step1(session)["execute"]["label"] == "改为保留全部"
    assert step1(session)["display"]["choice"] is None
    session.close()
    stored = read_project(folder / ".lapse")  # step 1 not finished on disk: the load runs it
    stored.workflow.reset_to_available(1)
    base.guard.init([folder])
    save(folder / ".lapse", stored)
    assert session.load_folder(folder)
    assert session.running == 1
    rig.settle()
    assert read_project(folder / ".lapse").workflow.status(1) is Status.DONE
    assert session.project.range_chosen and session.project.clip_range == SUGGESTED
    assert read_project(folder / ".lapse").range_chosen is True


def test_a_photo_removed_while_open_offers_no_choice(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    (folder / f"F{COUNT - 1:03d}.ARW").unlink()
    session._counts.clear()  # the folder listing is read again
    before = file_hash(folder)
    assert session.suggested_range() is None
    step = step1(session)
    assert step["execute"]["label"] == "已完成" and step["display"]["choice"] is None
    assert not session.adopt_suggested_range() and not session.keep_all_frames()
    assert file_hash(folder) == before and session.project.clip_range == (0, COUNT - 1)


def test_a_range_that_does_not_fit_is_a_notice_not_an_error(rig, tmp_path, monkeypatch):
    folder, session = loaded(rig, tmp_path)
    monkeypatch.setattr(session, "suggested_range", lambda: (3, COUNT + 4))
    before = file_hash(folder)
    session.notice = None
    assert session.adopt_suggested_range() is False
    assert session.notice == {
        "title": "设置没有改",
        "text": "剪辑范围和文件夹里的照片对不上，请重新载入这个文件夹",
    }
    assert file_hash(folder) == before and session.project.range_chosen is False


def test_a_lock_held_by_another_process_refuses_both_keys(rig, tmp_path, monkeypatch):
    folder, session = loaded(rig, tmp_path)
    session._locked = False

    def held(project_dir, opener):
        raise base.lock.ProjectLocked(4242, "cli")

    monkeypatch.setattr(base.lock, "acquire", held)
    before = file_hash(folder)
    for press in (session.adopt_suggested_range, session.keep_all_frames):
        session.notice = None
        assert press() is False
        assert session.notice["title"] == "没有写入" and "4242" in session.notice["text"]
    assert file_hash(folder) == before
    assert session.project.range_chosen is False and session.project.clip_range == (0, COUNT - 1)


def test_after_a_reconcile_replaced_the_range_the_key_stays_and_sets_only_the_flag(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    session.close()
    stored = read_project(folder / ".lapse")
    stored.clip_range, stored.range_chosen = (2, 5), False
    base.guard.init([folder])
    save(folder / ".lapse", stored)
    (folder / "F002.ARW").unlink()  # the in point's photo is gone: the suggestion replaces it
    assert session.load_folder(folder)
    rig.settle()
    suggested = session.suggested_range()
    assert session.project.clip_range == suggested and suggested == (2, 8)
    assert session.project.range_chosen is False
    step = step1(session)
    assert step["execute"]["label"] == "采用建议范围" and step["execute"]["style"] == "orange"
    assert step["execute"]["tip"].splitlines()[1] == "采用建议范围 · 剪辑范围保持 0002–0008（7 帧）"
    mark_done(session, 4, 5, 6)
    before = session.project.clip_range
    assert session.adopt_suggested_range()
    assert session.project.clip_range == before and session.project.range_chosen is True
    assert stale(session) == []
    assert read_project(folder / ".lapse").range_chosen is True


def test_all_frames_suggested_means_no_choice(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "reader", ORIGINAL_READER)  # a steady pace: one run of all frames
    rig = Rig(tmp_path)
    try:
        folder, session = loaded(rig, tmp_path, 4)
        assert session.suggested_range() == (0, 3)
        step = step1(session)
        assert step["execute"]["label"] == "已完成" and not step["execute"]["enabled"]
        assert step["display"]["choice"] is None
        before = file_hash(folder)
        assert not session.adopt_suggested_range() and not session.keep_all_frames()
        assert file_hash(folder) == before and session.project.range_chosen is False
    finally:
        rig.release.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_busy_session_refuses_and_keeps_the_range(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    before = file_hash(folder)
    session.running = 5  # a step 5 task is running
    state_step = step1(session)
    assert state_step["execute"]["enabled"] is False
    assert state_step["display"]["choice"]["enabled"] is False
    assert state_step["execute"]["label"] == "采用建议范围"
    reason = "步骤 5 " in state_step["execute"]["tip"].splitlines()[1]
    assert reason and "正在运行" in state_step["display"]["choice"]["tip"]
    for press in (session.adopt_suggested_range, session.keep_all_frames):
        session.notice = None
        assert press() is False
        assert session.notice["title"] == "设置没有改"
    assert session.project.clip_range == (0, COUNT - 1) and file_hash(folder) == before
    session.running = None


def test_step1_running_shows_stop_and_no_choice(rig, tmp_path):
    folder = make_folder(tmp_path, "a", COUNT)
    session = rig.session
    assert session.load_folder(folder)
    step = step1(session)
    assert step["execute"]["label"] == "停止测光" and step["display"]["choice"] is None
    rig.settle()


def test_browse_only_shows_dead_keys_and_writes_nothing(rig, tmp_path, monkeypatch):
    """PRJ-AC11: the clip range cannot be changed."""
    folder = make_folder(tmp_path, "a", COUNT)
    calls = []
    refuse(monkeypatch, calls, all_modules())
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert session.browse_only
    step = step1(session)
    assert step["execute"]["label"] == "采用建议范围" and step["execute"]["enabled"] is False
    assert step["execute"]["tip"].splitlines()[1] == BROWSE_ONLY_REASON
    assert step["display"]["choice"]["enabled"] is False
    calls.clear()
    notice = session.notice
    assert not session.adopt_suggested_range() and not session.keep_all_frames()
    assert calls == [] and session.notice == notice
    assert session.project.clip_range == (0, COUNT - 1)


def test_codec_round_trip_and_old_files():
    project = Project(footage=Path("f"), clip_range=(1, 4), range_chosen=True)
    data = to_dict(project)
    assert data["schema_version"] == 1 and data["range_chosen"] is True
    assert from_dict(data).range_chosen is True
    del data["range_chosen"]
    assert from_dict(data).range_chosen is True  # an old file with a range: settled
    data["clip_range"] = None
    assert from_dict(data).range_chosen is False
    assert to_dict(Project(footage=Path("f")))["range_chosen"] is False


def test_workflow_ignores_the_flag():
    assert "range_chosen" not in {c.name.lower() for c in Change}


def test_reconcile_leaves_the_flag(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    frames = base.load_folder(folder, gapped_reader).frames
    for chosen in (True, False):
        project = read_project(folder / ".lapse")
        project.clip_range, project.range_chosen = (2, 5), chosen
        order = {2: "gone.ARW", 5: "F005.ARW"}  # the in point's photo is not in the folder
        diff = CacheDiff(order=order)
        reconcile_project(project, frames, diff)
        assert project.clip_range == SUGGESTED and project.range_chosen is chosen


def test_saved_project_keeps_flag_through_save(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    project = read_project(folder / ".lapse")
    project.range_chosen = True
    base.guard.init([folder])
    save(folder / ".lapse", project)
    assert read_project(folder / ".lapse").range_chosen is True
