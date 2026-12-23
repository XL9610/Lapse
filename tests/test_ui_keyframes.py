"""WF-R6a, WF-AC21, UI-R15 (#218): the window never stores suggested key frames by itself; step 2 is
adopted with the orange key or recorded by the first manual add; steps 3 and 4 need key frames."""

import copy
import os
from pathlib import Path

import pytest

from lapse.core.keyframes import suggest_keyframes
from lapse.core.project import Project
from lapse.core.workflow import Change, Status, StepRecord
from lapse.headless import first_blocking_step
from lapse.lightcraft import LightCraftConfig
from lapse.project import PROJECT_FILE, read_project
from lapse.ui_state import build_state
from tests.test_load_folder import Rig, make_folder
from tests.test_ui_state import step

LC = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
NO_KEYS = "还没有关键帧"


@pytest.fixture(autouse=True)
def _reset_guard():
    from lapse import guard

    yield
    guard.reset()


@pytest.fixture
def rig(tmp_path):
    rig = Rig(tmp_path)
    yield rig
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


def loaded(rig, tmp_path, count=60):
    folder = make_folder(tmp_path, "a", count)
    assert rig.session.load_folder(folder)
    rig.settle()
    return folder, rig.session


def snapshot(folder):
    return {
        str(p.relative_to(folder)): (p.stat().st_mtime_ns, p.stat().st_size)
        for p in folder.rglob("*")
    }


def execute(state, n):
    e = step(state, n)["execute"]
    return e["label"], e["sub"], e["enabled"], e["style"], e["action"]


def test_loading_and_step_one_store_no_key_frame_and_leave_step_two_unrecorded(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.project.keyframes == {}
    assert session.project.workflow.runs.get(2, 0) == 0
    saved = read_project(folder / ".lapse")
    assert saved.keyframes == {} and saved.workflow.runs.get(2, 0) == 0
    assert saved.workflow.status(1) is Status.DONE


def test_the_adopt_key_shows_the_suggestion_and_leads_the_focus(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    state = session.state(LC)
    count = len(session.suggested_keyframes())
    assert execute(state, 2) == ("采用建议关键帧", f"{count} 个", True, "orange", "adopt_keys")
    two = step(state, 2)
    assert two["suggested"] and two["lamp"] == "amber" and NO_KEYS in two["display"]["text"]
    assert two["execute"]["tip_alert"]
    assert state["project"]["focus"]["step"] == 2  # the range is settled: step 2 leads


def test_adopting_stores_the_suggestion_and_records_step_two(rig, tmp_path):
    """UI-AC17: 采用建议关键帧 stores the KF-R1 suggestion; step 2 is done, its key dead."""
    folder, session = loaded(rig, tmp_path)
    first, last = session.project.clip_range
    lum = session._base.lum
    names = session._base.files
    expected = {names[i] for i in suggest_keyframes(lum, first, last)}
    rev = session.state(LC)["project"]["rev"]
    assert session.adopt_suggested_keyframes()
    assert set(session.project.keyframes) == expected
    saved = read_project(folder / ".lapse")
    assert set(saved.keyframes) == expected
    assert saved.workflow.status(2) is Status.DONE and saved.workflow.runs[2] == 1
    state = session.state(LC)
    assert state["project"]["rev"] != rev
    assert execute(state, 2) == ("—", "", False, "plain", None)
    assert f"{len(expected)} 个关键帧" in step(state, 2)["display"]["text"]
    assert not session.adopt_suggested_keyframes()  # keys exist now


def test_adopting_marks_finished_later_steps_stale_only(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    session.project.workflow.complete(4)
    session.project.workflow.complete(5)
    assert session.adopt_suggested_keyframes()
    workflow = session.project.workflow
    assert workflow.is_stale(4) and workflow.is_stale(5)
    assert not workflow.is_stale(1) and not workflow.is_stale(2) and not workflow.is_stale(3)
    assert workflow.status(6) is not Status.DONE


def test_adopt_is_refused_while_a_task_runs(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.run_step(5)
    before = snapshot(folder)
    assert not session.adopt_suggested_keyframes()
    assert session.project.keyframes == {} and snapshot(folder) == before
    state = session.state(LC)
    assert execute(state, 2)[0] == "采用建议关键帧" and not execute(state, 2)[2]
    assert "步骤 5" in step(state, 2)["execute"]["tip"]


def test_the_first_manual_add_records_step_two_and_later_edits_do_not_change_it(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.set_frame(3) and session.add_key()
    workflow = session.project.workflow
    assert workflow.status(2) is Status.DONE and workflow.runs[2] == 1
    assert read_project(folder / ".lapse").workflow.runs[2] == 1
    assert session.set_frame(9) and session.add_key()
    assert session.remove_key()
    assert session.set_frame(3) and session.remove_key()
    assert session.project.keyframes == {}
    workflow = session.project.workflow
    assert workflow.status(2) is Status.DONE and workflow.runs[2] == 1
    assert not any(workflow.is_stale(n) for n in (1, 2, 3))
    state = session.state(LC)  # all removed: led back to the suggestion
    assert step(state, 2)["suggested"]
    assert execute(state, 2)[4] == "adopt_keys"
    assert session.adopt_suggested_keyframes()
    assert session.project.workflow.runs[2] == 1


def test_no_keys_and_step_two_unrecorded_blocks_three_and_four(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    state = session.state(LC)
    for n in (3, 4):
        assert step(state, n)["blocked"] == 2
        assert step(state, n)["display"]["text"] == "需要先完成步骤 2 关键帧"
        assert execute(state, n)[2] is False
    before = snapshot(folder)
    assert not session.run_step(4) and not session.run_step(3)
    assert snapshot(folder) == before and rig.jobs == []


def test_step_two_recorded_with_no_keys_gives_a_plain_notice(rig, tmp_path):
    folder, session = loaded(rig, tmp_path)
    assert session.set_frame(3) and session.add_key() and session.remove_key()
    state = session.state(LC)
    for n in (3, 4):
        assert step(state, n)["blocked"] is None
    before = snapshot(folder)
    for n in (4, 3):
        assert not session.run_step(n)
        notice = session.state(LC)["notice"]
        assert notice["title"] == NO_KEYS
        assert "关键帧" in notice["text"] and "添加" in notice["text"]
        assert "需要先执行步骤" not in notice["text"]
    assert snapshot(folder) == before and rig.jobs == []


def test_old_project_with_keys_and_no_step_two_is_healed_when_step_three_or_four_starts(
    rig, tmp_path
):
    folder, session = loaded(rig, tmp_path)
    assert session.set_frame(3) and session.add_key() and session.set_frame(9) and session.add_key()
    session.close()
    # the old window's project: key frames, step 2 never recorded
    saved = read_project(folder / ".lapse")
    saved.workflow.runs.pop(2, None)
    saved.workflow.steps[2] = StepRecord()
    from lapse import guard
    from lapse.project import save

    guard.init([folder])
    save(folder / ".lapse", saved)
    guard.reset()
    keys = dict(saved.keyframes)
    for step_number in (4, 3):
        session = rig.session
        assert session.load_folder(folder)
        rig.settle()
        before = snapshot(folder)
        assert session.project.workflow.runs.get(2, 0) == 0
        state = session.state(LC)
        assert step(state, step_number)["blocked"] is None  # not 还不能做
        assert snapshot(folder) == before  # loading and showing write nothing
        assert session.run_step(step_number)
        project = read_project(folder / ".lapse")
        assert project.workflow.status(2) is Status.DONE and project.keyframes == keys
        assert first_blocking_step(project.workflow, 3) is None
        rig.release.set()
        rig.settle()
        rig.release.clear()
        session.close()
        stale = read_project(folder / ".lapse")
        stale.workflow.runs.pop(2, None)
        stale.workflow.steps[2] = StepRecord()
        guard.init([folder])
        save(folder / ".lapse", stale)
        guard.reset()


@pytest.mark.parametrize("keys", [False, True])
@pytest.mark.parametrize("recorded", [False, True])
@pytest.mark.parametrize("n", [3, 4])
def test_a_lit_key_for_step_three_or_four_never_ends_in_not_ready(keys, recorded, n):
    project = Project(footage=Path("footage"), clip_range=(0, 9))
    project.workflow.complete(1)
    if keys:
        project.keyframes = {"F000.ARW": {}}
        project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
    if recorded:
        project.workflow.complete(2)
    state = build_state(project, LC, frame_count=10)
    entry = step(state, n)
    if not keys and not recorded:
        assert entry["blocked"] == 2 and not entry["execute"]["enabled"]
        assert entry["display"]["text"] == "需要先完成步骤 2 关键帧"
        return
    assert entry["blocked"] is None and entry["execute"]["enabled"]
    if keys:  # the heal records step 2 first: the prerequisite check then passes
        healed = copy.deepcopy(project.workflow)
        if not recorded:
            healed.complete(2)
        assert first_blocking_step(healed, 3) is None


def test_state_without_keys_and_with_keys():
    """UI-AC17: the orange key with the count, dead once there are key frames."""
    project = Project(footage=Path("footage"), clip_range=(0, 9))
    project.workflow.complete(1)
    state = build_state(project, LC, frame_count=10, suggested_keys=4)
    assert execute(state, 2) == ("采用建议关键帧", "4 个", True, "orange", "adopt_keys")
    assert step(state, 2)["suggested"] and NO_KEYS in step(state, 2)["display"]["text"]
    assert state["project"]["focus"]["step"] == 2
    orange = [s["step"] for s in state["steps"] if s["execute"]["style"] == "orange"]
    assert orange == [2, 7]  # step 3 is blocked; 7 is the export dialog's key, always there
    project.keyframes = {"F000.ARW": {}, "F009.ARW": {}}
    state = build_state(project, LC, frame_count=10, suggested_keys=None)
    assert execute(state, 2) == ("—", "", False, "plain", None)
    assert "2 个关键帧" in step(state, 2)["display"]["text"]
    assert not step(state, 2)["suggested"]


def test_a_pending_range_choice_comes_before_step_two_in_the_focus():
    project = Project(footage=Path("footage"), clip_range=(0, 9))
    project.workflow.complete(1)
    state = build_state(project, LC, frame_count=10, suggested=(2, 7), suggested_keys=3)
    assert execute(state, 1)[3] == "orange" and state["project"]["focus"]["step"] == 1
    project.range_chosen = True
    state = build_state(project, LC, frame_count=10, suggested=(2, 7), suggested_keys=3)
    assert state["project"]["focus"]["step"] == 2


def test_browse_only_and_held_folders_show_the_key_dead_and_write_nothing(rig, tmp_path):
    """UI-AC17: the key is dead in a browse-only or held folder."""
    folder, session = loaded(rig, tmp_path)
    before = snapshot(folder)
    session.browse_only = True
    state = session.state(LC)
    assert execute(state, 2)[:1] == ("采用建议关键帧",) and not execute(state, 2)[2]
    assert not session.adopt_suggested_keyframes()
    session.browse_only = False
    session.held = (12345, "命令行")
    state = session.state(LC)
    assert not execute(state, 2)[2]
    assert not session.adopt_suggested_keyframes()
    assert snapshot(folder) == before
    assert os.path.exists(folder / ".lapse" / PROJECT_FILE)
    session.held = None


def test_headless_step_one_alone_does_not_suggest():
    from lapse.ui_state import HEADLESS_STEPS

    assert HEADLESS_STEPS[1] == (1, 1)
