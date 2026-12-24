"""UI-R11, UI-R13, PRJ-R7: the recent list and the open flow, with no Qt."""

import copy
import errno
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from lapse import guard, lock, recent, ui_session
from lapse.core.frames import LoadSummary
from lapse.core.grading import GradeChange
from lapse.core.project import Project
from lapse.core.workflow import Change, Status
from lapse.headless import RunCancelledError
from lapse.i18n import t
from lapse.lightcraft import LightCraftConfig
from lapse.project import create, open_project, save
from lapse.tasks import QueueDispatcher, TaskScheduler, TaskState
from lapse.ui_session import OPENER_NAMES, Session, colors_job, deflick_job
from lapse.ui_state import build_state, list_folders
from tests.lc_info import info_reply, no_profile
from tests.lc_libraries import catalog_answer
from tests.test_run import RECORDED

CONFIG = LightCraftConfig(cli=None, app=None, missing=())
FAILED = {"title": "步骤没有完成", "text": "打开文件夹没有完成：boom。可以再运行一次"}


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture(autouse=True)
def _photos_root(tmp_path, monkeypatch):
    root = tmp_path / "photos"
    root.mkdir()
    monkeypatch.setenv("LAPSE_PHOTOS_DIR", str(root))
    return root


@pytest.fixture
def made(tmp_path):
    """A footage folder and a saved project; the guard is left initialised for it."""
    footage = tmp_path / "footage"
    footage.mkdir()
    project_dir = footage / ".lapse"  # PRJ-R1: the UI opens only a photo folder's .lapse
    guard.init([footage])
    create(project_dir, footage)
    guard.reset()
    return footage, project_dir


def test_ui_command_with_a_missing_folder_exits_2_and_opens_no_window(tmp_path, capsys):
    from lapse import __main__ as entry

    assert entry.main(["ui", str(tmp_path / "missing")]) == 2
    assert capsys.readouterr().err


def listing(folder):
    return {p.name: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def without_lock(files):
    return {name: data for name, data in files.items() if name != lock.LOCK_FILE}


def sleeper():
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])


def test_push_moves_to_front_and_truncates():
    def entry(path):  # PRJ-R10: an entry is a photo folder with its count and load time
        return {"path": path, "count": 1, "loaded": "2026-01-01T00:00:00+00:00"}

    when = "2026-01-01T00:00:00+00:00"
    assert recent.push([entry("a"), entry("b"), entry("c")], "b", 1, when) == [
        entry("b"),
        entry("a"),
        entry("c"),
    ]
    full = [entry(f"p{n}") for n in range(8)]
    assert recent.push(full, "new", 1, when) == [entry("new"), *full[:7]]


def test_load_and_save(tmp_path):
    file = tmp_path / "sub" / "recent.json"
    assert recent.load(file) == []
    file.parent.mkdir()
    file.write_text("not json", encoding="utf-8")
    assert recent.load(file) == []
    file.write_text('{"a": 1}', encoding="utf-8")
    assert recent.load(file) == []
    guard.init([tmp_path / "footage"])
    entries = [
        {"path": "x", "count": 3, "loaded": "2026-01-01T00:00:00+00:00"},
        {"path": "y", "count": 4, "loaded": "2026-01-02T00:00:00+00:00"},
    ]
    recent.save(file, entries)
    assert recent.load(file) == entries


def test_opener_names_are_the_ui_wording():
    assert OPENER_NAMES == {"ui": "界面", "cli": "命令行", "mcp": "MCP 服务"}
    assert set(OPENER_NAMES) == set(lock.OPENERS)


def test_locked_folder_loads_and_the_first_write_is_refused_with_the_notice(made, tmp_path):
    _, project_dir = made
    for opener in lock.OPENERS:
        other = sleeper()
        try:
            (project_dir / lock.LOCK_FILE).write_text(
                json.dumps({"pid": other.pid, "opener": opener}), encoding="utf-8"
            )
            before = listing(project_dir)
            session = Session(tmp_path / "recent.json")
            assert session.open_dir(project_dir)  # PRJ-R7: loading takes no lock
            assert not session.set_level_strength(50)
            state = session.state(CONFIG)
            assert state["project"] is not None  # PRJ-R7: loading takes no lock
            assert state["notice"] == {
                "title": "没有写入",
                "text": f"这个文件夹正被 {OPENER_NAMES[opener]} 使用（进程 {other.pid}），"
                "请先关掉它再改",
            }
            assert listing(project_dir) == before
            session.close()
            assert (project_dir / lock.LOCK_FILE).exists()  # the other process's lock stays
        finally:
            other.kill()
            other.wait()


def test_stale_lock_is_cleared_and_release_removes_it(made, tmp_path):
    _, project_dir = made
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    (project_dir / lock.LOCK_FILE).write_text(
        json.dumps({"pid": child.pid, "opener": "cli"}), encoding="utf-8"
    )
    guard.reset()
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(project_dir)
    assert lock.check(project_dir) is None  # PRJ-R7: no lock at load
    assert session.set_level_strength(50)
    data = json.loads((project_dir / lock.LOCK_FILE).read_text(encoding="utf-8"))
    assert data == {"pid": os.getpid(), "opener": "ui"}
    state = session.state(CONFIG)
    assert state["project"]["name"] == session.project.footage.name
    assert state["notice"] is None
    session.close()
    assert not (project_dir / lock.LOCK_FILE).exists()


def test_recent_file_is_outside_footage_and_starts_with_the_project(made, tmp_path):
    footage, project_dir = made
    file = tmp_path / "home" / "recent.json"
    session = Session(file)
    assert session.open_dir(project_dir)
    assert [e["path"] for e in recent.load(file)] == [str(footage)]  # PRJ-R10: the photo folder
    assert footage.resolve() not in file.resolve().parents
    session.close()


def test_recent_file_inside_footage_is_refused(made):
    footage, project_dir = made
    session = Session(footage / "recent.json")
    with pytest.raises(guard.FootageWriteError):
        session.open_dir(project_dir)
    assert not (footage / "recent.json").exists()
    session.close()


def test_switching_releases_the_previous_lock_and_a_locked_folder_still_loads(made, tmp_path):
    footage, first = made
    footage2 = tmp_path / "footage2"
    footage2.mkdir()
    second = footage2 / ".lapse"
    guard.init([footage2])
    create(second, footage2)
    guard.reset()
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(first)
    assert session.set_level_strength(50)
    assert (first / lock.LOCK_FILE).exists()
    assert session.create(footage, tmp_path / "proj3")
    assert not (first / lock.LOCK_FILE).exists()
    assert session.open_dir(second)
    assert not (second / lock.LOCK_FILE).exists()
    assert session.set_level_strength(50)
    assert (second / lock.LOCK_FILE).exists()
    other = sleeper()
    try:
        (first / lock.LOCK_FILE).write_text(
            json.dumps({"pid": other.pid, "opener": "mcp"}), encoding="utf-8"
        )
        assert session.open_dir(first)  # PRJ-R7: a held folder still loads
        assert session.project_dir == first
        assert not (second / lock.LOCK_FILE).exists()
        assert lock.check(first) == (other.pid, "mcp")
    finally:
        other.kill()
        other.wait()
    session.close()


def test_open_failures_become_notices(tmp_path):
    session = Session(tmp_path / "recent.json")
    assert not session.open_dir(tmp_path / "missing")
    state = session.state(CONFIG)
    assert state["project"] is None
    assert state["notice"]


def test_failed_create_keeps_the_open_projects_footage_guarded(made, tmp_path):
    footage, first = made
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(first)
    other = tmp_path / "other_footage"
    other.mkdir()
    assert not session.create(other, other / "proj")
    assert session.notice
    assert session.project_dir == first
    with pytest.raises(PermissionError):
        guard.check_write(footage / "x.txt")
    session.close()


def test_lock_write_failure_keeps_the_open_projects_footage_guarded(made, tmp_path, monkeypatch):
    footage, first = made
    second = tmp_path / "proj2"
    other = tmp_path / "other_footage"
    other.mkdir()
    guard.init([other])
    create(second, other)
    guard.reset()
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(first)

    def fail(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(lock, "acquire", fail)
    assert not session.open_dir(second)
    assert session.notice
    assert session.project_dir == first
    with pytest.raises(PermissionError):
        guard.check_write(footage / "x.txt")
    session.close()


class Rig:
    """A session over a `QueueDispatcher` scheduler and a stub task body that waits for a flag."""

    def __init__(self, tmp_path, config=CONFIG):
        self.release = threading.Event()
        self.started = threading.Event()
        self.dispatcher = QueueDispatcher()
        self.scheduler = TaskScheduler(self.dispatcher)
        self.jobs: list = []
        self.changes = 0
        self.session = Session(tmp_path / "recent.json", self.scheduler, self.work, lambda: config)
        self.session.on_change = self.changed

    def changed(self):
        self.changes += 1

    def work(self, job, context):
        self.jobs.append(job)
        self.started.set()
        context.publish(40)
        while not self.release.is_set():
            if context.cancelled():
                raise RunCancelledError(job.step, "stub")
            time.sleep(0.01)

    def settle(self):
        deadline = time.monotonic() + 5
        while self.session.running is not None and time.monotonic() < deadline:
            self.dispatcher.drain()
            time.sleep(0.01)
        self.dispatcher.drain()

    def drain_until(self, condition):
        deadline = time.monotonic() + 5
        while not condition() and time.monotonic() < deadline:
            self.dispatcher.drain()
            time.sleep(0.01)


@pytest.fixture
def rig(made, tmp_path):
    rig = Rig(tmp_path)
    assert rig.session.open_dir(made[1])
    yield rig
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


def test_run_step_marks_running_with_progress_then_finishes(rig):
    session = rig.session
    assert session.run_step(5)
    assert rig.started.wait(5)
    rig.drain_until(lambda: session.percent == 40)
    step = session.state(CONFIG)["steps"][4]
    assert (step["state"], step["progress"]) == ("运行中", 40)
    assert step["execute"]["action"] == "cancel"
    assert rig.jobs[0].step == 5 and rig.jobs[0].project_dir == session.project_dir
    rig.release.set()
    rig.settle()
    assert session.state(CONFIG)["steps"][4]["state"] == "可用"
    assert rig.changes >= 2


def test_second_run_during_a_run_is_refused(rig):
    assert rig.session.run_step(5)
    assert rig.started.wait(5)
    assert not rig.session.run_step(6)
    assert not rig.session.run_step(5)
    assert len(rig.jobs) == 1


def test_cancel_returns_to_available_and_keeps_finished_output(rig):
    session = rig.session
    session.project.workflow.complete(1)
    session.project.keyframes = {"DSC0001.ARW": {}}  # steps 3 and 4 need key frames (WF-R6a)
    session.project.workflow.complete(2)
    save(session.project_dir, session.project)
    before = listing(session.project_dir)
    assert session.run_step(4)
    assert rig.started.wait(5)
    assert not session.cancel_step(5)
    assert session.cancel_step(4)
    rig.settle()
    state = session.state(CONFIG)
    assert [s["state"] for s in state["steps"]][:6] == [
        "已完成",
        "已完成",
        "可用",
        "未完成",
        "可用",
        "可用",
    ]
    assert state["steps"][3]["cancelled"] == 40 and state["steps"][3]["small"] == "未完成 40%"
    assert state["steps"][3]["execute"]["label"] == "运行步骤 4"
    assert without_lock(listing(session.project_dir)) == before  # PRJ-R7: the run took the lock
    rig.release.set()
    assert session.run_step(4)
    rig.settle()
    assert len(rig.jobs) == 2


def test_refused_steps_start_nothing(made, tmp_path):
    rig = Rig(tmp_path)
    assert not rig.session.run_step(1)
    assert rig.session.open_dir(made[1])
    for step in (0, 2, 7, 8):
        assert not rig.session.run_step(step)
    assert not rig.session.cancel_step(1)
    assert rig.jobs == []
    rig.session.close()
    rig.scheduler.shutdown()


def test_unconfigured_lightcraft_steps_start_nothing(made, tmp_path):
    unconfigured = LightCraftConfig(cli=None, app=None, missing=("LAPSE_LIGHTCRAFT_CLI",))
    rig = Rig(tmp_path, unconfigured)
    assert rig.session.open_dir(made[1])
    for step in (3, 4, 5):
        assert not rig.session.run_step(step)
    assert rig.session.run_step(6)
    rig.release.set()
    rig.settle()
    assert [job.step for job in rig.jobs] == [6]
    rig.session.close()
    rig.scheduler.shutdown()


def test_failure_becomes_the_notice_and_ends_the_run(made, tmp_path):
    rig = Rig(tmp_path)

    def failing(job, context):
        raise ValueError("boom")

    rig.session.work = failing
    assert rig.session.open_dir(made[1])
    assert rig.session.run_step(1)
    rig.settle()
    assert rig.session.notice == FAILED
    assert rig.session.state(CONFIG)["steps"][0]["state"] == "可用"
    rig.session.close()
    rig.scheduler.shutdown()


def grades_rig(tmp_path, made, changes):
    rig = Rig(tmp_path)

    def work(job, context):
        context.publish(("grades", changes))

    rig.session.work = work
    assert rig.session.open_dir(made[1])
    for step in (1, 2, 3):
        rig.session.project.workflow.complete(step)
    rig.session.project.keyframes = {"DSC0001.ARW": {}}  # steps 3 and 4 need key frames (WF-R6a)
    save(rig.session.project_dir, rig.session.project)
    return rig


@pytest.mark.parametrize("changes", [[GradeChange("DSC0004.ARW", ("light.exposure",))], []])
def test_grades_partial_is_kept_without_a_notice_and_reset(made, tmp_path, changes):
    rig = grades_rig(tmp_path, made, changes)
    session = rig.session
    assert session.grade_changes is None
    assert session.run_step(4)
    rig.settle()
    assert session.grade_changes == changes and session.notice is None
    step = session.state(CONFIG)["steps"][3]
    assert step["tip"].splitlines()[1].startswith("读回：")
    assert "读回" in step["display"]["text"]
    assert session.run_step(4)
    assert session.grade_changes is None
    rig.settle()
    session.close()
    assert session.grade_changes is None
    rig.scheduler.shutdown()


def test_opening_another_folder_resets_the_grades(made, tmp_path):
    rig = grades_rig(tmp_path, made, [])
    session = rig.session
    assert session.run_step(4)
    rig.settle()
    assert session.grade_changes == []
    other = tmp_path / "other"
    other.mkdir()
    guard.init([other])
    create(other / ".lapse", other)
    guard.reset()
    assert session.open_dir(other / ".lapse")
    assert session.grade_changes is None
    session.close()
    rig.scheduler.shutdown()


def test_a_failure_notice_stays_beside_the_grades(made, tmp_path):
    rig = Rig(tmp_path)

    def work(job, context):
        context.publish(("grades", []))
        raise ValueError("boom")

    rig.session.work = work
    assert rig.session.open_dir(made[1])
    assert rig.session.run_step(4)
    rig.settle()
    assert rig.session.notice == {**FAILED, "text": "读回并过渡没有完成：boom。可以再运行一次"}
    assert rig.session.grade_changes == []
    rig.session.close()
    rig.scheduler.shutdown()


def test_open_and_create_are_refused_while_a_step_runs(made, tmp_path, rig):
    session = rig.session
    first = session.project_dir
    other = tmp_path / "other"
    guard.init([made[0]])
    create(other, made[0])
    assert session.run_step(5)
    assert rig.started.wait(5)
    assert not session.open_dir(other)
    assert "步骤 5" in session.notice["text"] and "正在运行" in session.notice["text"]
    assert not session.create(made[0], tmp_path / "new")
    assert not (tmp_path / "new").exists()
    assert session.project_dir == first and session.running == 5
    assert lock.check(first) is not None
    assert lock.check(other) is None


def test_close_waits_for_the_task_before_releasing_the_lock(rig):
    session = rig.session
    project_dir = session.project_dir
    seen = []
    original = rig.work

    def work(job, context):
        try:
            original(job, context)
        finally:
            time.sleep(0.1)
            seen.append(lock.check(project_dir) is not None)

    session.work = work
    assert session.run_step(5)
    assert rig.started.wait(5)
    session.close()
    assert seen == [True]
    assert lock.check(project_dir) is None
    assert session.running is None and session.percent is None and session.project is None
    rig.dispatcher.drain()
    assert session.running is None


def test_step_one_runs_headless_step_one_only_and_suggests_nothing(made, tmp_path, monkeypatch):
    from lapse import ui_session
    from lapse.headless import NotReady, RunOptions, check_ready

    session = Session(tmp_path / "recent.json", None)
    assert session.create(made[0], tmp_path / "ui-proj")
    calls = []

    def fake_run(options, **kwargs):
        calls.append((options.from_step, options.to_step))
        project = session.project
        project.workflow.complete(1)
        save(session.project_dir, project)
        return SimpleNamespace(loaded=loaded, damaged=[])

    monkeypatch.setattr(ui_session, "run_headless", fake_run)
    job = ui_session.StepJob(1, made[0], session.project_dir, None, ())
    published = []
    context = SimpleNamespace(cancelled=lambda: False, publish=published.append)
    loaded = LoadSummary(3, "capture_time", 0)
    ui_session.run_job(job, context)
    assert calls == [(1, 1)]  # WF-R6a: the window never stores a suggestion by itself
    assert published == []
    loaded = LoadSummary(3, "filename", 2, missing_time=2)  # SEQ-R1: a stopped step 1 carried on
    ui_session.run_job(job, context)
    [(kind, notice)] = published
    assert kind == "notice" and notice["text"].startswith("有 2 张照片没有拍摄时间")
    options = RunOptions(
        footage=made[0],
        project=session.project_dir,
        output=tmp_path / "e.mp4",
        from_step=3,
        to_step=4,
    )
    with pytest.raises(NotReady) as refused:
        check_ready(options)
    assert refused.value.step == 2
    session.close()


def test_cancelled_rerun_of_a_completed_step_goes_back_to_available(rig):
    session = rig.session
    previews = session.project_dir / "preview"
    previews.mkdir(exist_ok=True)
    for n in range(10):
        guard.write_bytes(previews / f"{n:04d}.jpg", b"x")
    for step in (1, 2, 3, 4, 5):
        session.project.workflow.complete(step)
    save(session.project_dir, session.project)
    assert session.state(CONFIG)["steps"][4]["state"] == "已完成"
    original = rig.work

    def work(job, context):
        try:
            original(job, context)
        finally:
            for n in range(4):  # the re-run removed some previews before it stopped
                (previews / f"{n:04d}.jpg").unlink()

    session.work = work
    assert session.run_step(5)
    assert rig.started.wait(5)
    assert session.cancel_step(5)
    rig.settle()
    state = session.state(CONFIG)
    assert [s["state"] for s in state["steps"][:6]] == ["已完成"] * 4 + ["未完成", "可用"]
    assert state["steps"][4]["execute"]["label"] == "重跑步骤 5"
    assert open_project(session.project_dir).project.workflow.status(5) is Status.NOT_DONE


def test_cancelled_rerun_marks_finished_downstream_steps_and_survives_reopening(rig):
    session = rig.session
    for step in (1, 2, 3, 4, 5, 6, 7):
        session.project.workflow.complete(step)
    session.project.keyframes = {"DSC0001.ARW": {}}  # steps 3 and 4 need key frames (WF-R6a)
    save(session.project_dir, session.project)
    session.work = rig.work
    assert session.run_step(5)
    assert rig.started.wait(5)
    assert session.cancel_step(5)
    rig.settle()
    reopened = open_project(session.project_dir).project
    for state in (session.state(CONFIG), build_state(reopened, CONFIG)):
        steps = state["steps"]
        assert steps[3]["state"] == "已完成"
        assert steps[4]["state"] == "未完成"
        for step in (steps[5], steps[6]):
            assert (step["state"], step["detail"]) == ("过期", "视觉预览没有跑完")


def test_cancelled_step_3_changes_nothing_downstream(rig):
    session = rig.session
    for step in (1, 2, 3, 4, 5, 6, 7):
        session.project.workflow.complete(step)
    session.project.keyframes = {"DSC0001.ARW": {}}  # steps 3 and 4 need key frames (WF-R6a)
    save(session.project_dir, session.project)
    session.work = rig.work
    assert session.run_step(3)
    assert rig.started.wait(5)
    assert session.cancel_step(3)
    rig.settle()
    assert [s["state"] for s in session.state(CONFIG)["steps"]] == ["已完成"] * 7


def test_closing_during_a_rerun_resets_the_step_and_reopening_shows_it(rig):
    session = rig.session
    project_dir = session.project_dir
    previews = project_dir / "preview"
    previews.mkdir(exist_ok=True)
    for n in range(10):
        guard.write_bytes(previews / f"{n:04d}.jpg", b"x")
    for step in (1, 2, 3, 4, 5):
        session.project.workflow.complete(step)
    session.project.keyframes = {"DSC0001.ARW": {}}  # steps 3 and 4 need key frames (WF-R6a)
    save(project_dir, session.project)
    original = rig.work

    def work(job, context):
        try:
            original(job, context)
        finally:
            for n in range(4):
                (previews / f"{n:04d}.jpg").unlink()

    session.work = work
    assert session.run_step(5)
    assert rig.started.wait(5)
    session.close()
    assert session.open_dir(project_dir)
    state = session.state(CONFIG)
    assert state["steps"][4]["state"] == "未完成"
    assert open_project(project_dir).project.workflow.status(5) is Status.NOT_DONE


def test_step_three_opens_the_same_project_twice(made, tmp_path, monkeypatch):
    from lapse import ui_session

    footage, _ = made
    cli, app = Path("/opt/lc/cli"), Path("/opt/lc/app")
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(cli))
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(app))
    frames = [
        type("M", (), {"path": footage / n, "camera_model": "ILCE"}) for n in ("a.ARW", "b.ARW")
    ]
    monkeypatch.setattr(ui_session, "load_folder", lambda *a: type("F", (), {"frames": frames})())
    dup = {"existing": 1, "path": "X:\\footage\\A0001.ARW", "reason": "path"}
    imports = [
        {"imported": [1, 2], "duplicates": [], "failed": [], "scanned": 2, "sidecars": 0},
        {
            "duplicates": [dup, {**dup, "existing": 2}],
            "failed": [],
            "imported": [],
            "scanned": 2,
            "sidecars": 0,
        },
    ]
    calls = []

    def fake_run(args, **kwargs):
        info = info_reply(args)
        if info is not None:
            return info
        calls.append(args[0] if args[0] == app else args[4])
        if args[0] == app:
            return subprocess.CompletedProcess(args, 0, b"", b"")
        result = {"autoWrite": False} if args[4] == "library.xmpPreferences" else {}
        if args[4] == "catalog.query":
            result = catalog_answer([], json.loads(args[5]) if len(args) > 5 else {})
        if args[4] == "library.import":
            result = imports.pop(0)
        out = json.dumps({"ok": True, "result": result}) + "\n"
        return subprocess.CompletedProcess(args, 0, out.encode(), b"")

    monkeypatch.setattr(ui_session.guard, "run", fake_run)
    no_profile(monkeypatch)
    guard.init([footage])
    context = type(
        "Context", (), {"cancelled": lambda self: False, "publish": lambda self, p: None}
    )()
    create(tmp_path / "proj", footage)
    (tmp_path / "proj" / "base.json").write_text("{}", encoding="utf-8")  # step 3 reads it first
    job = ui_session.StepJob(3, footage, tmp_path / "proj", None, ("a.ARW", "b.ARW"))
    ui_session.run_job(job, context)
    first = list(calls)
    calls.clear()
    ui_session.run_job(job, context)
    assert first.count("develop.reset") == 1 and first[-1] == app
    assert calls.count("library.import") == 1 and "develop.reset" not in calls
    assert calls[-1] == app


@pytest.mark.parametrize("xmp", [False, True])
@pytest.mark.parametrize("fail", [False, True])
def test_step_three_notices_rating_failed_and_xmp_ignored_once(
    made, tmp_path, monkeypatch, fail, xmp
):
    """LC-AC43: two XMP files beside the photos are told once, after the first step 3."""
    from lapse import ui_session

    footage, project_dir = made
    guard.init([footage])
    if xmp:
        for name in ("a.xmp", "b.XMP"):
            (footage / name).write_text("x")
    cli, app = Path("/opt/lc/cli"), Path("/opt/lc/app")
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(cli))
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(app))
    frames = [
        type("M", (), {"path": footage / n, "camera_model": "ILCE"}) for n in ("a.ARW", "b.ARW")
    ]
    monkeypatch.setattr(ui_session, "load_folder", lambda *a: type("F", (), {"frames": frames})())

    def fake_run(args, **kwargs):
        info = info_reply(args)
        if info is not None:
            return info
        if args[0] == app:
            return subprocess.CompletedProcess(args, 0, b"", b"")
        result = {"autoWrite": False} if args[4] == "library.xmpPreferences" else {}
        if args[4] == "library.import":
            result = {"imported": [1], "duplicates": [], "failed": [], "scanned": 1, "sidecars": 0}
        if args[4] == "catalog.query":
            listed = [{"id": 1, "fileName": "a.ARW"}]
            result = catalog_answer(listed, json.loads(args[5]) if len(args) > 5 else {})
        if args[4] == "develop.get":
            result = RECORDED
        # the rating of the key frames fails, not the clearing of the stars of an import (rating 0)
        rating4 = args[4] == "photo.rate" and json.loads(args[5])["rating"] == 4
        code = 1 if fail and rating4 else 0
        out = json.dumps({"ok": True, "result": result}) + "\n"
        return subprocess.CompletedProcess(args, code, out.encode(), b"")

    monkeypatch.setattr(ui_session.guard, "run", fake_run)
    no_profile(monkeypatch)
    guard.init([footage])
    published = []
    context = type(
        "Context",
        (),
        {"cancelled": lambda self: False, "publish": lambda self, p: published.append(p)},
    )()
    (project_dir / "base.json").write_text("{}", encoding="utf-8")
    job = ui_session.StepJob(3, footage, project_dir, None, ("a.ARW", "b.ARW"))
    rating = {"title": "星级没有标上", "text": t("notice.rating.text")}
    ignored = {"title": "XMP 已忽略", "text": t("lc.xmp_notice.other", count=2)}
    both = {**rating, "text": f"{rating['text']}\n{ignored['text']}"}
    ui_session.run_job(job, context)
    first = [p[1] for p in published if p[0] == "notice"]
    assert (
        first
        == {
            (False, False): [],
            (True, False): [rating],
            (False, True): [ignored],
            (True, True): [both],
        }[fail, xmp]
    )
    published.clear()
    ui_session.run_job(job, context)  # nothing about the XMP files the second time
    assert [p[1] for p in published if p[0] == "notice"] == ([rating] if fail else [])
    assert open_project(project_dir).project.xmp_told is xmp


def test_cancelled_or_closed_step_three_stays_completed(rig):
    session = rig.session
    project_dir = session.project_dir
    for step in (1, 2, 3):
        session.project.workflow.complete(step)
    session.project.keyframes = {"DSC0001.ARW": {}}  # steps 3 and 4 need key frames (WF-R6a)
    save(project_dir, session.project)
    assert session.run_step(3)
    assert rig.started.wait(5)
    assert session.cancel_step(3)
    rig.settle()
    assert session.state(CONFIG)["steps"][2]["state"] == "已完成"
    rig.started.clear()
    assert session.run_step(3)
    assert rig.started.wait(5)
    session.close()
    assert open_project(project_dir).project.workflow.status(3) is Status.DONE


def test_running_refusal_notice_clears_when_the_task_ends_but_a_failure_stays(made, tmp_path, rig):
    session = rig.session
    assert session.run_step(5)
    assert rig.started.wait(5)
    assert not session.open_dir(tmp_path / "elsewhere")
    assert "正在运行" in session.notice["text"]
    assert session.cancel_step(5)
    rig.settle()
    assert session.notice is None
    # finishing clears it too
    assert session.run_step(5)
    assert rig.started.wait(5)
    assert not session.open_dir(tmp_path / "elsewhere")
    rig.release.set()
    rig.settle()
    assert session.notice is None

    def failing(job, context):
        raise ValueError("boom")

    session.work = failing
    assert session.run_step(1)
    rig.settle()
    assert session.notice == FAILED


def test_a_failed_run_keeps_its_own_notice_over_a_refusal(made, tmp_path):
    rig = Rig(tmp_path)
    started = threading.Event()

    def failing(job, context):
        started.set()
        while not rig.release.is_set():
            time.sleep(0.01)
        raise ValueError("boom")

    rig.session.work = failing
    assert rig.session.open_dir(made[1])
    assert rig.session.run_step(1)
    assert started.wait(5)
    assert not rig.session.open_dir(tmp_path / "elsewhere")
    rig.release.set()
    rig.settle()
    assert rig.session.notice == FAILED
    rig.session.close()
    rig.scheduler.shutdown()


# Settings (UI-R8, UI-R9) and advice (VIS-R4).
def done_project(session, steps=(4, 5, 6)):
    for step in steps:
        session.project.workflow.set_input(Change.LEVEL, (True, 100.0))
        session.project.workflow.set_input(Change.DEFLICKER_PARAMS, (0.04, 7, 100.0))
        session.project.workflow.complete(step)
    save(session.project_dir, session.project)


def write_frames(project_dir, names, first=0):
    """A step 4 `frames.csv` with the given file names in project order, positions from `first`."""
    rows = "".join(f"{first + i},{name}\n" for i, name in enumerate(names))
    (project_dir / "frames.csv").write_text("position,file\n" + rows, encoding="utf-8")


def step_states(session):
    return [s["state"] for s in session.state(CONFIG)["steps"]]


def test_defaults_are_ui_ac7_values(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    done_project(session, (1, 4, 5))
    controls = {
        c["key"]: c["value"]
        for n in (4, 6)
        for c in session.state(CONFIG)["steps"][n - 1]["display"]["parameters"]
    }
    assert controls == {
        "level_enabled": True,
        "level_strength": 100.0,
        "curve": "linear",
        "threshold": 0.04,
        "radius": 7,
        "strength": 100.0,
    }


BAD_NUMBERS = [-1, 100.5, float("nan"), float("inf"), True, "50", None]
BAD = [
    ("set_level_strength", BAD_NUMBERS),
    ("set_deflicker_strength", BAD_NUMBERS),
    ("set_deflicker_radius", [0, 16, 7.5, True, "7", None, float("nan")]),
    ("set_deflicker_threshold", [0, 0.004, 0.21, True, "0.05", None, float("nan")]),
    ("set_level_enabled", [1, 0, "on", None]),
]
GOOD = [
    ("set_level_strength", [0, 100, 37]),
    ("set_deflicker_strength", [0, 100, 37.5]),
    ("set_deflicker_radius", [1, 15]),
    ("set_deflicker_threshold", [0.005, 0.2]),
    ("set_level_enabled", [False]),
]


@pytest.mark.parametrize(("setter", "values"), BAD)
def test_out_of_range_or_wrong_type_changes_nothing_and_sets_a_notice(
    made, tmp_path, setter, values
):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    before = (session.project_dir / "project.json").read_bytes()
    level, deflicker = (
        copy.deepcopy(session.project.level),
        copy.deepcopy(session.project.deflicker),
    )
    for value in values:
        session.notice = None
        assert getattr(session, setter)(value) is False
        assert session.notice
        assert (session.project_dir / "project.json").read_bytes() == before
        assert (session.project.level, session.project.deflicker) == (level, deflicker)


@pytest.mark.parametrize(("setter", "values"), GOOD)
def test_boundary_values_are_accepted(made, tmp_path, setter, values):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    for value in values:
        assert getattr(session, setter)(value) is True
    assert session.notice is None
    assert open_project(session.project_dir).project == session.project


def test_level_change_makes_four_five_six_stale_and_back_again(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    done_project(session, (1, 2, 3, 4, 5, 6))
    assert step_states(session)[3:6] == ["已完成"] * 3
    assert session.set_level_strength(50)
    state = session.state(CONFIG)
    assert step_states(session)[3:6] == ["过期"] * 3
    assert all(state["steps"][n]["detail"] == "亮度平滑设置有改动" for n in (3, 4, 5))
    assert state["steps"][3]["execute"]["label"] == "重跑步骤 4"
    assert state["steps"][3]["execute"]["sub"] == "亮度平滑设置有改动"
    assert open_project(session.project_dir).project.level.strength == 50.0
    assert session.set_level_strength(100)
    assert step_states(session)[3:6] == ["已完成"] * 3


def test_deflicker_change_makes_only_step_six_stale(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    done_project(session)
    assert session.set_deflicker_radius(9)
    assert step_states(session)[3:6] == ["已完成", "已完成", "过期"]
    assert session.state(CONFIG)["steps"][5]["detail"] == "去闪参数有改动"
    assert open_project(session.project_dir).project.deflicker.radius == 9
    assert session.set_deflicker_radius(7)
    assert session.set_deflicker_threshold(0.05)
    assert step_states(session)[5] == "已完成"


def test_steps_never_completed_do_not_become_stale(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    assert session.set_level_strength(50) and session.set_deflicker_threshold(0.05)
    assert "过期" not in step_states(session)


def test_equal_value_saves_nothing_and_on_change_runs(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    calls = []
    session.on_change = lambda: calls.append(1)
    before = listing(session.project_dir)
    assert session.set_level_strength(100) is True
    assert listing(session.project_dir) == before
    assert session.set_level_strength(-1) is False
    assert len(calls) == 2


def test_save_failure_keeps_the_old_settings(made, tmp_path, monkeypatch):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr("lapse.ui_session.save", fail)
    assert session.set_level_strength(50) is False
    assert session.project.level.strength == 100.0 and "disk full" in session.notice["text"]
    assert not session.project.workflow.inputs.get(Change.LEVEL)


def test_a_permission_refused_save_goes_browse_only_and_keeps_the_old_settings(
    made, tmp_path, monkeypatch
):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])

    def fail(*args):
        raise PermissionError(errno.EACCES, "denied")

    monkeypatch.setattr("lapse.ui_session.save", fail)
    assert session.set_level_strength(50) is False
    assert session.project.level.strength == 100.0 and session.browse_only
    assert session.notice["title"] == "只能浏览"
    assert not session.project.workflow.inputs.get(Change.LEVEL)


def test_setters_are_refused_without_a_project(tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.set_level_strength(50) is False and session.notice


def test_controls_lock_while_a_step_runs_and_an_edit_after_it_survives(rig):
    session = rig.session
    before = listing(session.project_dir)
    assert session.run_step(5) and rig.started.wait(5)
    for setter, value in [
        (session.set_level_enabled, False),
        (session.set_level_strength, 50),
        (session.set_deflicker_threshold, 0.05),
        (session.set_deflicker_radius, 9),
        (session.set_deflicker_strength, 50),
    ]:
        assert setter(value) is False
    assert without_lock(listing(session.project_dir)) == before  # PRJ-R7: the run took the lock
    assert "步骤 5" in session.notice["text"]
    state = session.state(CONFIG)
    assert all(state["steps"][n]["display"]["parameters"] == [] for n in (3, 5))
    rig.release.set()
    rig.settle()
    assert session.notice is None
    assert session.set_level_strength(50)
    assert open_project(session.project_dir).project.level.strength == 50.0
    assert session.project.level.strength == 50.0


def test_scores_are_computed_when_step_five_is_done_and_drive_the_advice(made, tmp_path):
    write_frames(made[1], [f"F{i}.ARW" for i in range(4)])
    seen = []

    def score_fn(project_dir, files):
        seen.append(files)
        return [0.01, 0.05, 0.02, 0.06]

    session = Session(tmp_path / "recent.json", score_fn=score_fn)
    assert session.open_dir(made[1])
    assert seen == [] and session.state(CONFIG)["steps"][5]["advice"] is None
    done_project(session, (5,))
    session.close()
    assert session.open_dir(made[1])
    assert seen == [["F0.ARW", "F1.ARW", "F2.ARW", "F3.ARW"]]
    step = session.state(CONFIG)["steps"][5]
    assert step["state"] == "可用" and step["advice"]["frames"] == [1, 3]
    assert session.set_deflicker_radius(9)
    assert len(seen) == 1  # VIS-R3: always 15 frames, so the radius changes no score
    assert session.set_deflicker_threshold(0.06)
    assert session.state(CONFIG)["steps"][5]["state"] == "不需要"


def test_scores_are_computed_on_the_preview_lane_and_a_stale_result_is_dropped(made, tmp_path):
    write_frames(made[1], ["F0.ARW"])
    gate, started = threading.Event(), threading.Event()
    results = iter([[0.5], [0.01]])

    def score_fn(project_dir, files):
        started.set()
        gate.wait(5)
        return next(results)

    dispatcher = QueueDispatcher()
    scheduler = TaskScheduler(dispatcher)
    session = Session(tmp_path / "recent.json", scheduler, score_fn=score_fn)
    try:
        assert session.open_dir(made[1])
        session.project.workflow.complete(5)
        session._refresh_scores()
        assert started.wait(5)
        session._refresh_scores()  # the first result is for an older request
        gate.set()
        deadline = time.monotonic() + 5
        while session.scores != [0.01] and time.monotonic() < deadline:
            dispatcher.drain()
            time.sleep(0.01)
        assert session.scores != [0.5]
        time.sleep(0.2)
        dispatcher.drain()
        assert session.scores == [0.01]
    finally:
        gate.set()
        session.close()
        scheduler.shutdown()


def test_a_result_is_not_committed_once_a_newer_one_was_asked_for(made, tmp_path):
    """UI-R1b, UI-AC5: the commit compares the number of its request with the newest one; the old
    result is dropped whatever the scheduler does."""
    write_frames(made[1], ["F0.ARW"])
    started, gate = threading.Event(), threading.Event()
    seen = []

    def score_fn(project_dir, files):
        if not started.is_set():
            started.set()
            gate.wait(5)
            return [0.5]
        return [0.01]

    dispatcher = QueueDispatcher()
    scheduler = TaskScheduler(dispatcher)
    session = Session(tmp_path / "recent.json", scheduler, score_fn=score_fn)
    session.on_change = lambda: seen.append(session.scores)
    try:
        assert session.open_dir(made[1])
        session.project.workflow.complete(5)
        session._refresh_scores()
        assert started.wait(5)
        session._refresh_scores()  # while the older one is measured
        gate.set()
        deadline = time.monotonic() + 5
        while session.scores != [0.01] and time.monotonic() < deadline:
            dispatcher.drain()
            time.sleep(0.01)
        dispatcher.drain()
        assert session.scores == [0.01]
        assert [0.5] not in seen
    finally:
        gate.set()
        session.close()
        scheduler.shutdown()


def test_score_job_returns_none_when_a_preview_is_missing(tmp_path):
    from lapse.ui_session import score_job

    assert score_job(tmp_path, ["A.ARW"]) is None


def test_scores_follow_the_project_order_not_the_name_order(made, tmp_path):
    """A counter rolling over 9999 -> 0001: the files are scored as shot, not as sorted."""
    shot = ["DSC09998.ARW", "DSC09999.ARW", "DSC00001.ARW", "DSC00002.ARW"]
    for name in sorted(shot):
        (made[0] / name).write_bytes(b"x")
    write_frames(made[1], shot, first=10)
    seen = []

    def score_fn(project_dir, files):
        seen.append(files)
        return [0.01, 0.01, 0.09, 0.01]

    session = Session(tmp_path / "recent.json", score_fn=score_fn)
    assert session.open_dir(made[1])
    session.project.clip_range = (10, 13)
    done_project(session, (5,))
    session.close()
    assert session.open_dir(made[1])
    assert seen == [shot]
    assert session.state(CONFIG)["steps"][5]["advice"]["frames"] == [12]


def test_scores_are_dropped_when_frames_csv_does_not_match_the_clip_range(made, tmp_path):
    write_frames(made[1], ["A.ARW", "B.ARW"])
    session = Session(tmp_path / "recent.json", score_fn=lambda *a: [0.5, 0.5])
    assert session.open_dir(made[1])
    session.project.clip_range = (0, 5)
    done_project(session, (5,))
    session.close()
    assert session.open_dir(made[1])
    assert session.scores is None


def test_threshold_accepts_the_bounds_up_to_point_two(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    for value in (0.2, 0.005):
        assert session.set_deflicker_threshold(value) is True
    before = (session.project_dir / "project.json").read_bytes()
    for value in (0.21, 0.004, True, "0.1"):
        assert session.set_deflicker_threshold(value) is False
        assert "0.005 到 0.2 之间的数" in session.notice["text"]
    assert (session.project_dir / "project.json").read_bytes() == before
    done_project(session, (1, 4, 5))
    first = session.state(CONFIG)["steps"][5]["display"]["parameters"][0]
    assert first["key"] == "threshold" and first["plus"] == 0.01


def test_advice_frames_are_the_positions_of_frames_csv(made, tmp_path):
    names = ["A.ARW", "B.ARW", "C.ARW", "D.ARW"]
    for name in names:
        (made[0] / name).write_bytes(b"x")
    (made[1] / "frames.csv").write_text(
        "position,file\n"
        + "".join(f"{p},{n}\n" for p, n in zip((10, 11, 14, 15), names, strict=True)),
        encoding="utf-8",
    )
    session = Session(tmp_path / "recent.json", score_fn=lambda *a: [0.01, 0.09, 0.01, 0.09])
    assert session.open_dir(made[1])
    session.project.clip_range = (10, 13)
    done_project(session, (5,))
    session.close()
    assert session.open_dir(made[1])
    assert session.state(CONFIG)["steps"][5]["advice"]["frames"] == [11, 15]


def test_no_advice_while_step_five_is_stale_in_the_session(made, tmp_path):
    write_frames(made[1], ["A.ARW", "B.ARW"])
    session = Session(tmp_path / "recent.json", score_fn=lambda *a: [0.01, 0.5])
    assert session.open_dir(made[1])
    session.project.clip_range = (0, 1)
    done_project(session, (5,))
    session.close()
    assert session.open_dir(made[1])
    assert session.state(CONFIG)["steps"][5]["advice"] is not None
    assert session.set_level_strength(50)
    assert session.state(CONFIG)["steps"][5]["advice"] is None


# A setting changed back returns the step to 已完成 (WF-R2), also for a project whose steps never
# recorded the input.
REVERT = [
    ("set_level_enabled", False, True, (3, 4, 5)),
    ("set_level_strength", 50, 100, (3, 4, 5)),
    ("set_deflicker_threshold", 0.05, 0.04, ()),
    ("set_deflicker_radius", 9, 7, (5,)),
    ("set_deflicker_strength", 80, 100, (5,)),
]


def legacy_project(session, record_level):
    """Steps 4 to 6 finished before the inputs were recorded: their basis entries are None."""
    workflow = session.project.workflow
    if record_level:
        workflow.set_input(Change.LEVEL, (True, 100.0))
    for step in (4, 5, 6):
        workflow.complete(step)
    save(session.project_dir, session.project)


def revert_project(session, legacy, level):
    if not legacy:
        done_project(session)
    elif level:
        legacy_project(session, record_level=False)
    else:
        legacy_project(session, record_level=True)


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize(("setter", "changed", "back", "stale"), REVERT)
def test_setting_changed_back_returns_to_done(made, tmp_path, setter, changed, back, stale, legacy):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    revert_project(session, legacy, setter.startswith("set_level"))
    assert step_states(session)[3:6] == ["已完成"] * 3
    assert getattr(session, setter)(changed)
    assert [n for n in range(3, 6) if step_states(session)[n] == "过期"] == list(stale)
    again = Session(tmp_path / "recent2.json")
    session.close()
    assert again.open_dir(made[1])
    assert getattr(again, setter)(back)
    state = again.state(CONFIG)
    assert step_states(again)[3:6] == ["已完成"] * 3
    assert all("有改动" not in (state["steps"][n]["detail"] or "") for n in (3, 4, 5))
    assert open_project(again.project_dir).project.workflow.stale_steps() == set()


def test_legacy_deflicker_basis_is_adopted_not_stale(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    legacy_project(session, record_level=True)
    assert session.set_deflicker_strength(80)
    assert step_states(session)[5] == "过期"
    assert session.state(CONFIG)["steps"][5]["detail"] == "去闪参数有改动"
    assert session.set_deflicker_strength(100)
    assert step_states(session)[5] == "已完成"


def test_recorded_different_basis_stays_stale_after_a_setter_call(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    done_project(session)
    workflow = session.project.workflow
    workflow.steps[6].basis[Change.DEFLICKER_PARAMS] = (0.04, 7, 50.0)
    save(session.project_dir, session.project)
    assert step_states(session)[5] == "过期"
    assert session.set_deflicker_radius(9)
    assert session.set_deflicker_radius(7)
    assert step_states(session)[5] == "过期"


def test_basis_spelled_as_int_in_project_json_is_not_stale(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    done_project(session)
    path = session.project_dir / "project.json"
    text = path.read_text(encoding="utf-8")
    assert "100.0" in text
    session.close()
    guard.init([made[0]])
    guard.write_text(path, text.replace("100.0", "100"))
    guard.reset()
    reopened = Session(tmp_path / "recent2.json")
    assert reopened.open_dir(made[1])
    assert reopened.set_deflicker_strength(80)
    assert reopened.set_deflicker_strength(100)
    assert step_states(reopened)[3:6] == ["已完成"] * 3


def test_legacy_stale_deflicker_stays_stale_after_changing_and_back(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    legacy_project(session, record_level=True)
    session.project.workflow.set_input(Change.DEFLICKER_PARAMS, (0.04, 7, 80.0))
    save(session.project_dir, session.project)
    assert step_states(session)[5] == "过期"
    assert session.set_deflicker_strength(90)
    assert session.set_deflicker_strength(80)
    assert step_states(session)[5] == "过期"


def test_threshold_change_leaves_an_old_three_value_record_done(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    workflow = session.project.workflow
    workflow.inputs[Change.LEVEL] = (True, 100.0)
    workflow.inputs[Change.DEFLICKER_PARAMS] = (0.04, 7, 100.0)
    for step in (4, 5, 6):
        workflow.complete(step)
    assert workflow.steps[6].basis[Change.DEFLICKER_PARAMS] == (0.04, 7, 100.0)
    save(session.project_dir, session.project)
    saved = json.loads((session.project_dir / "project.json").read_text(encoding="utf-8"))
    triple = json.dumps({"$tuple": [0.04, 7, 100.0]})
    assert json.dumps(saved["workflow"]["inputs"]).count(triple) == 1
    assert json.dumps(saved["workflow"]["steps"]["6"]).count(triple) == 1
    session.close()
    again = Session(tmp_path / "recent2.json")
    assert again.open_dir(made[1])
    assert step_states(again)[3:6] == ["已完成"] * 3
    assert again.set_deflicker_threshold(0.06)
    assert step_states(again)[3:6] == ["已完成"] * 3
    assert open_project(again.project_dir).project.deflicker.threshold == 0.06
    for setter, changed, back in [
        (again.set_deflicker_radius, 9, 7),
        (again.set_deflicker_strength, 80, 100),
    ]:
        assert setter(changed)
        assert step_states(again)[5] == "过期"
        assert again.state(CONFIG)["steps"][5]["detail"] == "去闪参数有改动"
        assert setter(back)
        assert step_states(again)[5] == "已完成"
    assert open_project(again.project_dir).project.deflicker.threshold == 0.06


def test_threshold_saved_and_drives_the_advice(made, tmp_path):
    """VIS-AC9: raising the threshold clears the advice."""
    write_frames(made[1], [f"F{i}.ARW" for i in range(4)])
    session = Session(tmp_path / "recent.json", score_fn=lambda *_: [0.01, 0.05, 0.02, 0.06])
    assert session.open_dir(made[1])
    done_project(session, (5,))
    session.close()
    assert session.open_dir(made[1])
    assert session.set_deflicker_threshold(0.09)
    assert session.state(CONFIG)["steps"][5]["state"] == "不需要"
    assert open_project(session.project_dir).project.deflicker.threshold == 0.09
    assert session.set_deflicker_threshold(0.015)
    assert session.state(CONFIG)["steps"][5]["advice"]["frames"] == [1, 2, 3]
    assert open_project(session.project_dir).project.deflicker.threshold == 0.015


def test_legacy_unrecorded_project_reverts_and_ignores_the_threshold(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    legacy_project(session, record_level=True)
    session.close()
    again = Session(tmp_path / "recent2.json")
    assert again.open_dir(made[1])
    assert again.set_deflicker_threshold(0.06)
    assert step_states(again)[5] == "已完成"
    assert again.set_deflicker_strength(80)
    assert step_states(again)[5] == "过期"
    assert again.set_deflicker_strength(100)
    assert step_states(again)[5] == "已完成"
    saved = open_project(again.project_dir).project
    assert saved.workflow.inputs[Change.DEFLICKER_PARAMS] == (0.06, 7, 100.0)
    assert saved.workflow.steps[6].basis[Change.DEFLICKER_PARAMS] == (0.04, 7, 100.0)
    assert saved.workflow.stale_steps() == set()


def test_set_frame_clamps_keeps_memory_only_and_pushes_the_state(made, tmp_path):
    footage = made[0]
    for n in range(10):
        (footage / f"F{n}.ARW").write_bytes(b"")
    session = Session(tmp_path / "recent.json")
    assert not session.set_frame(3)
    assert session.open_dir(made[1])
    before = listing(made[1])
    pushed = []
    session.on_change = lambda: pushed.append(session.state(CONFIG)["project"]["frame"])
    assert session.state(CONFIG)["project"]["frame"] == 0
    assert session.set_frame(5000) and session.set_frame(-3) and session.set_frame(4)
    assert pushed == [9, 0, 4]
    assert session.state(CONFIG)["project"]["frame"] == 4
    assert listing(made[1]) == before
    session.close()
    assert session.frame == 0


def test_set_frame_only_moves_the_cursor_in_every_state(made, tmp_path, monkeypatch):
    """The scope drag calls it for each dragged frame: no save, lock, task or play change."""
    footage = made[0]
    for n in range(10):
        (footage / f"F{n}.ARW").write_bytes(b"")
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    before = listing(made[1])

    def refused(*args, **kwargs):
        raise AssertionError("set_frame must not write, lock or launch")

    monkeypatch.setattr(ui_session, "save", refused)
    monkeypatch.setattr(lock, "acquire", refused)
    monkeypatch.setattr(session, "_launch", refused)
    project = session.project
    for state in ("project", "browse_only", "playing", "running"):
        session.browse_only = state == "browse_only"
        session.playing = state == "playing"
        session.running = 5 if state == "running" else None
        assert session.set_frame(7) and session.frame == 7
        assert session.set_frame(500) and session.frame == 9
        assert session.set_frame(-4) and session.frame == 0
        assert session.playing == (state == "playing")
        assert session.running == (5 if state == "running" else None)
        assert session.project is project
    session.browse_only = session.playing = False
    session.running = None
    assert listing(made[1]) == before
    session.close()


# The per-frame table (UI-R3, UI-R14).
TABLE_KEYS = [
    "index",
    "file",
    "time",
    "shutter",
    "aperture",
    "iso",
    "key",
    "raw",
    "correction",
    "rendered",
    "score",
    "flags",
]


def write_cache(project_dir, count=30, gap_after=None, blank=None):
    """A `cache/frames.csv` with a frame every 2 s; `gap_after` inserts a 60 s gap after that
    frame, `blank` is an index whose ISO and brightness are missing."""
    lines = ["index,file,capture_time,shutter_s,aperture,iso,program,model,lum_ev"]
    seconds = 0
    for i in range(count):
        if gap_after is not None and i == gap_after + 1:
            seconds += 60
        stamp = f"2026-01-01T10:{seconds // 60:02d}:{seconds % 60:02d}.000"
        iso, lum = ("", "") if i == blank else ("100", f"{-0.5 + i / 100}")
        lines.append(f"{i},F{i}.ARW,{stamp},0.01,8.0,{iso},,,{lum}")
        seconds += 2
    (project_dir / "cache").mkdir(exist_ok=True)
    (project_dir / "cache" / "frames.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def table_of(session):
    return session.state(CONFIG)["project"]["table"]


def test_table_is_empty_with_no_project_or_before_step_one(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    state = session.state(CONFIG)
    assert state["project"] is None
    assert session.open_dir(made[1])
    table = table_of(session)
    assert table["rows"] == 0 and table["frames"] == [] and table["marks"] == []
    assert [c["key"] for c in table["columns"]] == TABLE_KEYS


def test_table_cells_none_for_missing_values_and_keys_and_all_frames(made, tmp_path):
    write_cache(made[1], blank=4)
    (made[1] / "frames.csv").write_text(
        "position,file,lum,corr,is_keyframe\n2,F2.ARW,-0.4,0.12,true\n", encoding="utf-8"
    )
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    session.project.keyframes["F2.ARW"] = {}
    session.project.clip_range = (5, 20)
    session._reload_table()
    table = table_of(session)
    assert table["rows"] == 30 and table["frames"] == list(range(30))
    cells = table["cells"]
    assert set(cells) == set(TABLE_KEYS) - {"flags"}
    assert cells["index"][:2] == ["0000", "0001"]
    assert cells["file"][3] == "F3.ARW" and cells["time"][0] == "10:00:00"
    assert cells["shutter"][0] == "1/100" and cells["aperture"][0] == "f/8"
    assert cells["iso"][4] is None and cells["raw"][4] is None
    assert cells["correction"][2] == "+0.12" and cells["correction"][3] is None
    assert cells["raw"][2] == "-0.40"  # frames.csv wins over the cache
    assert cells["raw"][3] == "-0.47"
    assert cells["rendered"][0] is None and cells["score"][0] is None
    assert [i for i, k in enumerate(cells["key"]) if k == "◆"] == [2]
    assert table["inside"] == [5 <= i <= 20 for i in range(30)]


def test_flags_appear_only_after_step_one_on_the_right_rows(made, tmp_path):
    write_cache(made[1], count=40, gap_after=24, blank=8)
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    assert all(marks == [] for marks in table_of(session)["marks"])
    session.project.workflow.complete(1)
    session._reload_table()
    marks = table_of(session)["marks"]
    flagged = {i: m for i, m in enumerate(marks) if m}
    assert flagged[25] == ["乱帧?", "断档"]
    assert flagged[8] == ["补值"]
    # the 15 frames after the gap are a short run: suspected shuffled frames
    assert [i for i, m in flagged.items() if "乱帧?" in m] == list(range(25, 40))
    assert 24 not in flagged


def test_shot_brightness_is_the_frame_value_until_effective_lum_exists(made, tmp_path):
    write_cache(made[1], count=3)
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    assert table_of(session)["cells"]["raw"] == ["-0.50", "-0.49", "-0.48"]
    (made[1] / "frames.csv").write_text(
        "position,file,lum,corr,is_keyframe\n1,F1.ARW,1.5,0,false\n", encoding="utf-8"
    )
    session._reload_table()
    assert table_of(session)["cells"]["raw"] == ["-0.50", "+1.50", "-0.48"]


def test_over_threshold_rows_and_rendered_brightness(made, tmp_path):
    write_cache(made[1], count=4)
    write_frames(made[1], [f"F{i}.ARW" for i in range(4)])
    session = Session(
        tmp_path / "recent.json",
        score_fn=lambda *args: [0.01, 0.05, 0.02, 0.06],
        rendered_fn=lambda d, files: [1.0, 1.1, float("nan"), 1.3],
    )
    assert session.open_dir(made[1])
    done_project(session, (5,))
    session.close()
    assert session.open_dir(made[1])
    table = table_of(session)
    assert table["over"] == [1, 3]
    assert table["cells"]["score"] == ["0.0100", "0.0500", "0.0200", "0.0600"]
    assert table["cells"]["rendered"] == ["1.00", "1.10", None, "1.30"]


def test_table_is_built_once_per_change_and_set_frame_keeps_it(made, tmp_path, monkeypatch):
    import lapse.ui_session as module

    write_cache(made[1], count=10)
    for n in range(10):
        (made[0] / f"F{n}.ARW").write_bytes(b"")
    reads = []
    real = module.read_table
    monkeypatch.setattr(module, "read_table", lambda *a: reads.append(1) or real(*a))
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    assert len(reads) == 1
    first = table_of(session)
    assert table_of(session) is first
    assert session.set_frame(6)
    state = session.state(CONFIG)
    assert state["project"]["frame"] == 6 and state["project"]["table"] is first
    assert len(reads) == 1
    session._reload_table()
    assert len(reads) == 2 and table_of(session) is not first


def test_table_is_read_again_after_a_task_ends(rig, monkeypatch):
    import lapse.ui_session as module

    assert table_of(rig.session)["rows"] == 0
    reads = []
    real = module.read_table
    monkeypatch.setattr(module, "read_table", lambda *a: reads.append(1) or real(*a))
    assert rig.session.run_step(1)
    rig.started.wait(5)
    write_cache(rig.session.project_dir, count=6)
    assert table_of(rig.session)["rows"] == 0 and reads == []
    rig.release.set()
    rig.settle()
    assert len(reads) == 1
    assert table_of(rig.session)["rows"] == 6


# The curve screen value (UI-R4, UI-AC8, UI-AC15).
def scope_of(session):
    return session.state(CONFIG)["project"]["scope"]


def write_browse(project_dir, name, color, size=(8, 6)):
    from PIL import Image

    folder = project_dir / "cache" / "browse"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(folder / f"{name}.jpg", quality=100)


def scope_session(made, tmp_path, steps=(), **kwargs):
    """A session over a 4-frame cache whose step 4 `frames.csv` has lum and corr."""
    write_cache(made[1], count=4)
    (made[1] / "frames.csv").write_text(
        "position,file,lum,corr,is_keyframe\n"
        + "".join(f"{i},F{i}.ARW,{i * 0.5},{0.25},false\n" for i in range(4)),
        encoding="utf-8",
    )
    session = Session(
        tmp_path / "recent.json",
        score_fn=lambda *args: [0.01, 0.05, 0.02, 0.06],
        rendered_fn=lambda d, files: [1.0, 1.1, float("nan"), 1.3],
        **kwargs,
    )
    assert session.open_dir(made[1])
    if steps:
        done_project(session, steps)
        session.close()
        assert session.open_dir(made[1])
    return session


def test_scope_is_empty_before_step_one_and_without_a_project(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert session.state(CONFIG)["project"] is None
    assert session.open_dir(made[1])
    scope = scope_of(session)
    assert scope["raw"] == [] and scope["color"] == [] and scope["over"] == []


def test_scope_has_one_entry_per_row_with_target_colour_and_time(made, tmp_path):
    write_browse(made[1], "F1", (200, 100, 50))
    session = scope_session(made, tmp_path)
    scope = scope_of(session)
    assert len(scope["raw"]) == len(scope["time"]) == len(scope["color"]) == 4
    assert scope["raw"] == [0.0, 0.5, 1.0, 1.5]
    assert scope["target"] == [0.25, 0.75, 1.25, 1.75]
    assert scope["rendered"] == [None] * 4 and scope["deflick"] == [None] * 4
    assert scope["color"][0] is None and scope["color"][2] is None
    assert all(abs(a - b) <= 2 for a, b in zip(scope["color"][1], (200, 100, 50), strict=True))
    assert scope["time"][0] == "2026-01-01T10:00:00"
    assert scope["target_dashed"] is False and scope["rendered_dashed"] is False


def test_scope_rendered_deflick_over_and_dashes_follow_the_steps(made, tmp_path):
    session = scope_session(
        made, tmp_path, (4, 5), deflick_fn=lambda d, files, positions: ([2.0] * 4, None)
    )
    scope = scope_of(session)
    assert scope["rendered"] == [1.0, 1.1, None, 1.3]
    assert scope["deflick"] == [None] * 4  # step 6 has not run
    assert scope["over"] == [1, 3]
    assert session.set_level_enabled(False)
    assert scope_of(session)["target_dashed"] is True
    session.project.workflow.set_input(Change.KEYFRAMES, ["a"])
    session._table = None
    assert scope_of(session)["rendered_dashed"] is True
    session.close()
    done = scope_session(
        made,
        tmp_path,
        (4, 5, 6),
        deflick_fn=lambda d, files, positions: ([2.0, 2.1, math_nan(), 2.3], None),
    )
    scope = scope_of(done)
    assert scope["deflick"] == [2.0, 2.1, None, 2.3]
    assert scope["over"] == []
    done.project.workflow.set_input(Change.DEFLICKER_PARAMS, (0.08, 3, 50.0))
    done._table = None
    assert scope_of(done)["deflick"] == [None] * 4  # step 6 is stale


def math_nan():
    return float("nan")


def test_scope_suspect_rows_are_the_flagged_ones(made, tmp_path):
    write_cache(made[1], count=40, gap_after=24)
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    session.project.workflow.complete(1)
    session._reload_table()
    table = table_of(session)
    expected = [i for i, m in enumerate(table["marks"]) if "乱帧?" in m or "断档" in m]
    assert expected and scope_of(session)["suspect"] == expected


def test_scope_row_matches_the_table_row_of_the_cursor(made, tmp_path):
    session = scope_session(made, tmp_path)
    for n in range(4):
        (made[0] / f"F{n}.ARW").write_bytes(b"")
    assert session.set_frame(2)
    state = session.state(CONFIG)["project"]
    row = state["table"]["frames"].index(state["frame"])
    assert state["frame"] == 2 and row == 2
    assert state["scope"]["raw"][row] == 1.0


def test_keyframe_frames_come_from_the_table(made, tmp_path):
    session = scope_session(made, tmp_path)
    session.project.keyframes["F2.ARW"] = {}
    session._reload_table()
    assert session.state(CONFIG)["project"]["keyframe_frames"] == [2]


def test_colours_and_deflicked_values_are_measured_once_in_the_task(made, tmp_path, monkeypatch):
    import lapse.ui_session as module

    calls = []
    dispatcher = QueueDispatcher()
    scheduler = TaskScheduler(dispatcher)
    write_cache(made[1], count=2)
    write_frames(made[1], ["F0.ARW", "F1.ARW"])
    session = Session(
        tmp_path / "recent.json",
        scheduler,
        score_fn=lambda *a: [0.01, 0.01],
        rendered_fn=lambda d, files: [1.0, 1.0],
        colors_fn=lambda d, files: calls.append("colors") or [(1, 2, 3), None],
        deflick_fn=lambda d, files, positions: calls.append("deflick") or ([2.0, 2.0], None),
    )
    try:
        assert session.open_dir(made[1])
        done_project(session, (4, 5, 6))
        session.close()
        dispatcher.drain()
        calls.clear()
        assert session.open_dir(made[1])
        assert scope_of(session)["color"] == [None, None]  # the task has not finished
        deadline = time.monotonic() + 5
        while session.colors is None and time.monotonic() < deadline:
            dispatcher.drain()
            time.sleep(0.01)
        scope = scope_of(session)
        assert scope["color"] == [[1, 2, 3], None] and scope["deflick"] == [2.0, 2.0]
        assert calls == ["colors", "deflick"]
        monkeypatch.setattr(module, "read_table", lambda *a: pytest.fail("read again"))
        first = scope_of(session)
        assert scope_of(session) is first and session.set_frame(1)
        assert scope_of(session) is first and calls == ["colors", "deflick"]
    finally:
        session.close()
        scheduler.shutdown()


def test_building_a_state_twice_reads_no_file(made, tmp_path):
    import lapse.ui_session as module

    session = scope_session(made, tmp_path)
    session.state(CONFIG)

    def fail(*args):
        raise AssertionError("a file was read")

    session.colors_fn = session.deflick_fn = session.rendered_fn = fail
    session.score_fn = fail
    first = session.state(CONFIG)
    second = session.state(CONFIG)
    assert first == second and module.colors_job is not fail


def test_colors_job_and_deflick_job_read_the_cached_images(tmp_path):
    import numpy as np
    from PIL import Image

    from lapse.deflicker import save_lut

    write_browse(tmp_path, "A", (10, 20, 30))
    assert colors_job(tmp_path, ["A.ARW", "B.ARW"])[1] is None
    assert colors_job(tmp_path, ["A.ARW"])[0] == pytest.approx((10, 20, 30), abs=2)
    preview = tmp_path / "preview"
    preview.mkdir()
    Image.new("RGB", (8, 6), (100, 100, 100)).save(preview / "A.jpg", quality=100)
    guard.init([tmp_path / "footage"])
    identity = np.tile(np.arange(256, dtype=np.float32), (3, 1))
    save_lut(tmp_path / "deflicker", 0, identity)
    save_lut(tmp_path / "deflicker", 1, np.clip(identity + 40, 0, 255))
    (plain, lifted, missing), scores = deflick_job(tmp_path, ["A.ARW", "A.ARW", "C.ARW"], [0, 1, 2])
    assert lifted > plain
    assert math.isnan(missing) and scores is None  # not every corrected preview is known
    assert len(deflick_job(tmp_path, ["A.ARW", "A.ARW"], [0, 1])[1]) == 2


# The monitor, the sources and playback (UI-R5, UI-R22).
def monitor_session(made, tmp_path, count=6, **kwargs):
    """A session over `count` cached frames with their ARW files and 3:2 browse images."""
    footage, project_dir = made
    for n in range(count):
        (footage / f"F{n}.ARW").write_bytes(b"")
        write_browse(project_dir, f"F{n}", (10 * n, 20, 30), size=(30, 20))
    write_cache(project_dir, count=count)
    session = Session(tmp_path / "recent.json", **kwargs)
    assert session.open_dir(project_dir)
    return session


def write_preview(project_dir, name, size=(20, 30), color=(100, 100, 100)):
    from PIL import Image

    folder = project_dir / "preview"
    folder.mkdir(exist_ok=True)
    Image.new("RGB", size, color).save(folder / f"{name}.jpg", quality=100)


def monitor_of(session):
    return session.state(CONFIG)["project"]["monitor"]


def sources_of(session):
    return {s["id"]: s for s in session.state(CONFIG)["project"]["sources"]}


def test_a_source_without_its_image_for_the_frame_is_unmade_and_never_falls_back(made, tmp_path):
    session = monitor_session(made, tmp_path)
    assert {k: v["state"] for k, v in sources_of(session).items()} == {
        "browse": "正常",
        "visual": "未生成",
        "deflick": "未生成",
    }
    shown = monitor_of(session)
    assert shown["image"].startswith("file:///") and shown["size"] == [30, 20]
    assert shown["output"] == "16:9 输出" and shown["missing"] is None
    for source, word in (("visual", "视觉预览"), ("deflick", "视觉去闪")):
        assert session.set_source(source)
        shown = monitor_of(session)
        assert shown["image"] is None and shown["missing"] == "未生成"
        assert shown["reason"].startswith(word) and shown["output"] is None
        assert sources_of(session)[source]["current"] is True
    # previews only: the browse source is the unmade one, and shows no preview
    session.close()
    (made[1] / "cache" / "browse" / "F0.jpg").unlink()
    write_preview(made[1], "F0")
    assert session.open_dir(made[1])
    done_project(session, (4, 5))
    assert sources_of(session)["browse"]["state"] == "未生成"
    assert sources_of(session)["visual"]["state"] == "正常"
    shown = monitor_of(session)
    assert shown["image"] is None and shown["reason"].startswith("浏览图")
    assert session.set_source("visual") and monitor_of(session)["size"] == [20, 30]
    assert monitor_of(session)["output"] == "9:16 输出"
    session.close()


def test_a_stale_step_makes_its_source_stale_and_the_monitor_says_so(made, tmp_path):
    session = monitor_session(made, tmp_path)
    write_preview(made[1], "F0")
    done_project(session, (4, 5, 6))
    session.project.workflow.set_input(Change.DEFLICKER_PARAMS, (0.08, 3, 50.0))
    assert sources_of(session)["visual"]["state"] == "正常"
    assert sources_of(session)["deflick"]["state"] == "未生成"  # no LUT for the frame
    assert session.set_source("visual") and monitor_of(session)["stale"] is False
    session.project.workflow.set_input(Change.KEYFRAMES, ["a"])
    assert sources_of(session)["visual"]["state"] == "过期"
    assert monitor_of(session)["stale"] is True
    session.close()


def test_the_deflicked_image_is_made_in_memory_from_the_preview_and_its_lut(made, tmp_path):
    import base64
    import io

    import numpy as np
    from PIL import Image

    from lapse.deflicker import save_lut

    session = monitor_session(made, tmp_path)
    write_preview(made[1], "F0", size=(40, 30), color=(100, 100, 100))
    done_project(session, (4, 5, 6))
    identity = np.tile(np.arange(256, dtype=np.float32), (3, 1))
    save_lut(made[1] / "deflicker", 0, np.clip(identity + 50, 0, 255))
    before = listing(made[1])
    assert session.set_source("deflick")
    shown = monitor_of(session)
    assert sources_of(session)["deflick"]["state"] == "正常" and shown["size"] == [40, 30]
    assert shown["image"].startswith("data:image/jpeg;base64,")
    data = base64.b64decode(shown["image"].split(",", 1)[1])
    with Image.open(io.BytesIO(data)) as image:
        assert abs(image.convert("RGB").getpixel((5, 5))[0] - 150) <= 3
    assert listing(made[1]) == before  # nothing is written
    assert session.set_frame(1) and monitor_of(session)["image"] is None
    assert monitor_of(session)["reason"].startswith("这一帧")
    session.close()


def test_a_state_push_for_the_same_frame_reads_no_image_file(made, tmp_path, monkeypatch):
    import lapse.ui_session as module

    session = monitor_session(made, tmp_path)
    first = monitor_of(session)

    def fail(*args):
        raise AssertionError("an image file was read")

    monkeypatch.setattr(module, "_file_image", fail)
    monkeypatch.setattr(module, "_deflicked", fail)
    assert monitor_of(session) == first and monitor_of(session)["image"] == first["image"]
    session.close()


def test_the_source_setter_rejects_unknown_ids_and_non_strings(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert not session.set_source("visual")  # no folder
    session = monitor_session(made, tmp_path)
    pushed = []
    session.on_change = lambda: pushed.append(session.source)
    for bad in ("nope", "", None, 3, ["visual"], True, "Browse"):
        assert not session.set_source(bad) and session.source == "browse"
    assert pushed == []
    assert session.set_source("deflick") and pushed == ["deflick"]
    for bad in (26, "25", None, 25.0, True):
        assert not session.set_fps(bad) and session.export_fps == 30
    assert session.set_fps(24) and session.export_fps == 24
    session.close()


def test_choices_and_play_state_reset_when_the_folder_closes_or_another_opens(made, tmp_path):
    session = monitor_session(made, tmp_path)
    assert session.set_source("visual") and session.set_fps(24) and session.play()
    state = session.state(CONFIG)["project"]
    assert state["play"] == {
        "playing": True,
        "fps": 24,
        "fps_choices": [24, 25, 30],
        "can_set": True,
    }
    footage = made[0].parent / "other"
    footage.mkdir()
    guard.init([footage])
    create(footage / ".lapse", footage)
    assert session.open_dir(footage / ".lapse")
    assert (session.source, session.export_fps, session.playing, session.frame) == (
        "browse",
        30,
        False,
        0,
    )
    assert session.state(CONFIG)["project"]["play"]["playing"] is False
    session.close()


def test_play_steps_to_the_last_clip_frame_stops_and_restarts_from_the_first(made, tmp_path):
    session = monitor_session(made, tmp_path)
    session.project.clip_range = (1, 4)
    seen = []
    session.on_change = lambda: seen.append((session.frame, session.playing))
    assert not session.tick()  # nothing is playing
    assert session.set_frame(2)
    seen.clear()
    assert session.play() and session.playing
    while session.tick():
        pass
    assert seen == [(2, True), (3, True), (4, False)]
    assert session.frame == 4 and not session.playing
    assert session.play() and session.frame == 1 and session.playing  # restart at the first
    assert session.tick() and session.frame == 2
    session.close()


def test_stepping_clamps_at_the_cached_frames_and_a_step_or_jump_keeps_playing(made, tmp_path):
    session = monitor_session(made, tmp_path)
    assert session.set_frame(5)
    assert session.step(1) and session.frame == 5
    assert session.set_frame(0) and session.step(-1) and session.frame == 0
    assert session.step(1) and session.frame == 1
    assert not session.step(2) and not session.step("1") and not session.step(True)
    assert session.frame == 1
    assert session.play() and session.step(1) and session.playing and session.frame == 2
    assert session.set_frame(4) and session.playing
    assert not session.tick() and session.frame == 5  # the last frame of the cache stops play
    assert not session.playing
    assert session.toggle_play() and session.playing
    assert session.toggle_play() and not session.playing
    session.close()
    assert not session.play() and not session.toggle_play()


def test_play_needs_cached_frames(made, tmp_path):
    session = Session(tmp_path / "recent.json")
    assert not session.play() and not session.step(1)
    assert session.open_dir(made[1])  # before step 1 there is no table
    assert not session.play() and not session.playing
    session.close()


def write_grid(project_dir, count):
    """A metering grid whose top half of frame i has lum 2 + i and bottom half -1."""
    import numpy as np

    grid = np.ones((count, 2, 32, 48), np.float32)
    for i in range(count):
        grid[i, 0, :16, :] = 2.0 + i
        grid[i, 0, 16:, :] = -1.0
    np.save(project_dir / "cache" / "meter_grid.npy", grid)


def test_table_and_curve_screen_use_effective_lum_with_the_region(made, tmp_path):
    session = scope_session(made, tmp_path)
    whole = [0.0, 0.5, 1.0, 1.5]  # frames.csv lum, as before
    assert table_of(session)["cells"]["raw"] == ["0.00", "+0.50", "+1.00", "+1.50"]
    assert scope_of(session)["raw"] == whole
    write_grid(made[1], 4)
    session.project.region = (0.0, 0.0, 1.0, 0.5)
    session._reload_table()
    session._table = None
    expected = [2.0, 3.0, 4.0, 5.0]
    assert table_of(session)["cells"]["raw"] == [f"{v:+.2f}" for v in expected]
    assert scope_of(session)["raw"] == expected
    assert scope_of(session)["target"] == [v + 0.25 for v in expected]
    session.project.region = None
    session._reload_table()
    assert scope_of(session)["raw"] == whole


def test_a_region_without_a_usable_grid_shows_no_value_not_the_whole_frame_one(made, tmp_path):
    session = scope_session(made, tmp_path)
    session.project.region = (0.0, 0.0, 1.0, 0.5)
    session.project.workflow.complete(1)
    session._reload_table()
    table = table_of(session)
    assert table["cells"]["raw"] == [None] * 4
    assert all("补值" in marks for marks in table["marks"])
    assert scope_of(session)["raw"] == [None] * 4


def test_a_radius_change_measures_nothing_and_putting_it_back_shows_step_6_again(made, tmp_path):
    calls = []
    write_cache(made[1], count=4)
    write_frames(made[1], [f"F{i}.ARW" for i in range(4)])
    session = Session(
        tmp_path / "recent.json",
        score_fn=lambda d, files: calls.append("scores") or [0.05] * 4,
        colors_fn=lambda d, files: calls.append("colors") or [(1, 2, 3)] * 4,
        deflick_fn=lambda d, files, positions: calls.append("deflick") or ([2.0] * 4, [0.01] * 4),
        rendered_fn=lambda d, files: calls.append("rendered") or [1.0] * 4,
    )
    assert session.open_dir(made[1])
    done_project(session, (4, 5, 6))
    session.close()
    calls.clear()
    assert session.open_dir(made[1])
    assert sorted(calls) == ["colors", "deflick", "rendered", "scores"]
    before = scope_of(session)
    assert before["color"] == [[1, 2, 3]] * 4 and before["deflick"] == [2.0] * 4
    assert table_of(session)["cells"]["score"] == ["0.0100"] * 4
    calls.clear()
    assert session.set_deflicker_radius(9)
    after = scope_of(session)
    assert after["color"] == before["color"] and after["rendered"] == [1.0] * 4
    assert after["deflick"] == [None] * 4  # step 6 is stale now, so its result is not shown
    assert table_of(session)["cells"]["score"] == ["0.0500"] * 4
    session.close()
    calls.clear()
    assert session.open_dir(made[1])  # opened while stale
    calls.clear()
    assert session.set_deflicker_radius(7)
    assert scope_of(session)["deflick"] == [2.0] * 4 and calls == []
    assert table_of(session)["cells"]["score"] == ["0.0100"] * 4
    session.close()


@pytest.mark.parametrize("helps", [True, False])
def test_vis_r8_step_6_shows_the_scores_of_the_corrected_previews(made, tmp_path, helps):
    """VIS-R3, VIS-R8: a film with two flickering frames and a deflicker radius of 9. The display,
    the record screen and the curve screen use the previews with step 6's tables applied, in the
    15-frame window; tables that change nothing are said not to help."""
    import numpy as np
    from PIL import Image

    from lapse.core.visual import apply_lut, band_scores
    from lapse.deflicker import load_lut, save_lut
    from lapse.preview import fit_and_recheck

    names = [f"F{i}.ARW" for i in range(24)]
    write_cache(made[1], count=24)
    write_frames(made[1], names)
    (made[1] / "preview").mkdir()
    ramp = np.linspace(60, 180, 480)[None, :, None] + np.zeros((320, 480, 3))
    for i, name in enumerate(names):
        pixels = np.rint(ramp * (1.12 if i in (3, 12) else 1.0)).astype(np.uint8)
        Image.fromarray(pixels).save(made[1] / "preview" / f"{Path(name).stem}.jpg", quality=95)
    guard.init([tmp_path / "elsewhere"])
    frames = [SimpleNamespace(file=name, position=i) for i, name in enumerate(names)]
    luts = made[1] / "deflicker"
    fit_and_recheck(made[1], frames, luts, 9)
    if not helps:
        for i in range(24):
            save_lut(luts, i, np.tile(np.arange(256.0), (3, 1)))
    guard.reset()
    previews = [
        np.asarray(Image.open(made[1] / "preview" / f"{Path(name).stem}.jpg")) for name in names
    ]
    before = band_scores(previews).score
    after = band_scores([apply_lut(p, load_lut(luts, i)) for i, p in enumerate(previews)]).score
    assert before.max() > 0.04 and bool(after.max() < 0.02) is helps

    session = Session(tmp_path / "recent.json")
    assert session.open_dir(made[1])
    session.project.deflicker.radius = 9
    done_project(session, (1, 4, 5))
    session.close()
    assert session.open_dir(made[1])
    advised = session.state(CONFIG)["steps"][5]
    assert advised["advice"]["frames"] == [3, 12]
    assert advised["display"]["text"].endswith(f"最高分 {before.max():.4f}")
    session.project.workflow.set_input(Change.DEFLICKER_PARAMS, (9, 100.0))
    session.project.workflow.complete(6)
    session._refresh_scores()
    word = "最高分" if helps else "没有改善"
    shown = session.state(CONFIG)["steps"][5]["display"]["text"]
    assert shown == f"已完成 · {word} {before.max():.3f} → {after.max():.3f}"
    table = table_of(session)
    assert table["cells"]["score"] == [f"{v:.4f}" for v in after]
    assert table["over"] == ([] if helps else [3, 12])
    session.close()


def test_every_kind_of_notice_has_a_title_and_a_sentence_without_banned_words(made, tmp_path):
    banned = ("源亮度", "视觉层", "圣杯", "未实现")
    other = sleeper()
    seen = []
    try:
        session = Session(tmp_path / "recent.json")
        assert not session.open_dir(tmp_path / "missing")  # no project data
        seen.append(session.notice)
        assert not session.create(tmp_path / "nowhere" / "x", tmp_path / "proj" / "x")  # not made
        seen.append(session.notice)
        (made[1] / lock.LOCK_FILE).write_text(
            json.dumps({"pid": other.pid, "opener": "cli"}), encoding="utf-8"
        )
        assert session.open_dir(made[1])  # PRJ-R7: loading takes no lock
        assert not session.set_level_strength(50)  # in use at the first write
        seen.append(session.notice)
        session.close()
        (made[1] / lock.LOCK_FILE).unlink()
        assert session.open_dir(made[1])
        assert not session.set_level_strength(500)  # rejected setting
        seen.append(session.notice)
        session.close()
        assert not session.set_level_strength(50)  # no project
        seen.append(session.notice)
        session.running = 5
        session.project = None
        assert not session.open_dir(made[1])  # a step runs
        seen.append(session.notice)
        session.running = None
    finally:
        other.kill()
        other.wait()
    assert len(seen) == 6
    for notice in seen:
        assert set(notice) == {"title", "text"}
        assert notice["title"] and notice["text"]
        assert not any(word in notice["title"] + notice["text"] for word in banned)
        assert build_state(None, CONFIG, notice=notice)["notice"] == notice


# Adding and removing key frames on the cursor frame (KF-R2, UI-R6).
def key_session(made, tmp_path, count=6, **kwargs):
    write_cache(made[1], count=count)
    for n in range(count):  # the cursor is clamped to the photos of the folder
        (made[0] / f"F{n}.ARW").write_bytes(b"")
    session = Session(tmp_path / "recent.json", **kwargs)
    assert session.open_dir(made[1])
    return session


def test_add_key_lists_the_file_and_saves_it(made, tmp_path):
    session = key_session(made, tmp_path)
    assert session.set_frame(2)
    assert session.add_key() is True
    assert session.project.keyframes == {"F2.ARW": {}}
    assert open_project(session.project_dir).project.keyframes == {"F2.ARW": {}}
    state = session.state(CONFIG)["project"]
    assert state["keyframe_frames"] == [2]
    assert state["table"]["cells"]["key"][2] is not None
    assert state["keys"] == {"add": False, "remove": True, "reason": "这一帧已经是关键帧"}


def test_repeat_add_and_remove_of_a_non_key_change_nothing(made, tmp_path):
    session = key_session(made, tmp_path)
    assert session.remove_key() is False  # not a key: nothing, no notice
    assert session.notice is None
    assert session.add_key()
    before = listing(session.project_dir)
    workflow = copy.deepcopy(session.project.workflow)
    assert session.add_key() is False
    assert session.project.keyframes == {"F0.ARW": {}}
    assert listing(session.project_dir) == before
    assert session.project.workflow == workflow and session.notice is None
    assert session.set_frame(3) and session.remove_key() is False
    assert listing(session.project_dir) == before and session.project.keyframes == {"F0.ARW": {}}


def test_remove_deletes_the_key(made, tmp_path):
    session = key_session(made, tmp_path)
    assert session.add_key() and session.set_frame(4) and session.add_key()
    assert session.remove_key()
    assert session.project.keyframes == {"F0.ARW": {}}
    assert open_project(session.project_dir).project.keyframes == {"F0.ARW": {}}
    assert session.state(CONFIG)["project"]["keyframe_frames"] == [0]


def test_a_key_outside_the_clip_range_is_kept(made, tmp_path):
    session = key_session(made, tmp_path)
    session.project.clip_range = (2, 4)
    assert session.set_frame(0) and session.add_key()
    assert session.set_frame(3) and session.add_key()
    assert session.state(CONFIG)["project"]["keyframe_frames"] == [0, 3]
    assert set(open_project(session.project_dir).project.keyframes) == {"F0.ARW", "F3.ARW"}


def test_a_real_key_change_makes_four_five_six_stale_and_a_no_op_does_not(made, tmp_path):
    session = key_session(made, tmp_path)
    done_project(session, (1, 2, 3, 4, 5, 6))
    assert session.remove_key() is False
    assert step_states(session)[:6] == ["已完成"] * 6
    assert session.add_key()
    state = session.state(CONFIG)
    assert step_states(session)[:3] == ["已完成"] * 3
    assert step_states(session)[3:6] == ["过期"] * 3
    assert all(state["steps"][n]["detail"] == "关键帧有改动" for n in (3, 4, 5))
    assert session.add_key() is False
    assert step_states(session)[3:6] == ["过期"] * 3
    assert session.remove_key()
    assert step_states(session)[3:6] == ["已完成"] * 3


def test_a_key_change_sends_a_new_revision(made, tmp_path):
    session = key_session(made, tmp_path)
    before = session.state(CONFIG)["project"]["rev"]
    assert session.set_frame(1) and session.state(CONFIG)["project"]["rev"] == before
    assert session.add_key()
    assert session.state(CONFIG)["project"]["rev"] != before


def test_keys_are_refused_without_a_folder_or_frames_or_while_running(made, tmp_path, rig):
    empty = Session(tmp_path / "recent2.json")
    assert empty.add_key() is False and empty.remove_key() is False
    assert empty.state(CONFIG)["project"] is None
    session = rig.session  # no cache/frames.csv: the frame order is not known
    before = listing(session.project_dir)
    assert session.add_key() is False and session.project.keyframes == {}
    assert session.state(CONFIG)["project"]["keys"]["add"] is False
    assert listing(session.project_dir) == before
    write_cache(made[1], count=4)
    session._reload_table()
    assert session.state(CONFIG)["project"]["keys"]["add"] is True
    session.running = 2
    assert session.add_key() is False and session.project.keyframes == {}
    keys = session.state(CONFIG)["project"]["keys"]
    assert keys["add"] is keys["remove"] is False and "正在运行" in keys["reason"]
    session.running = None


def test_a_cursor_frame_outside_the_table_changes_nothing(made, tmp_path):
    session = key_session(made, tmp_path)
    session.frame = 99  # the cursor can only be set within the clamped range; force it
    before = listing(session.project_dir)
    assert session.add_key() is False and session.remove_key() is False
    assert listing(session.project_dir) == before
    assert session.state(CONFIG)["project"]["keys"]["add"] is False


def test_a_locked_folder_refuses_the_key_with_the_notice(made, tmp_path):
    _, project_dir = made
    other = sleeper()
    try:
        (project_dir / lock.LOCK_FILE).write_text(
            json.dumps({"pid": other.pid, "opener": "cli"}), encoding="utf-8"
        )
        session = key_session(made, tmp_path)
        before = listing(project_dir)
        assert session.add_key() is False
        assert session.notice["title"] == "没有写入"
        assert session.project.keyframes == {}
        assert listing(project_dir) == before
        session.close()
    finally:
        other.kill()
        other.wait()


def test_a_failed_save_keeps_the_keys_and_shows_a_notice(made, tmp_path, monkeypatch):
    session = key_session(made, tmp_path)

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr("lapse.ui_session.save", fail)
    assert session.add_key() is False
    assert session.project.keyframes == {} and "disk full" in session.notice["text"]


def _photo_folder(root, name, count=2):
    folder = root / name
    folder.mkdir()
    for n in range(count):
        (folder / f"F{n}.ARW").write_bytes(b"fake")
    return folder


def test_state_has_the_folder_rows_and_current_flags(tmp_path, _photos_root):
    footage = _photo_folder(_photos_root, "shoot")
    _photo_folder(_photos_root, "other", 1)
    session = Session(tmp_path / "recent.json")
    guard.init([footage])
    create(footage / ".lapse", footage)
    guard.reset()
    assert session.open_dir(footage / ".lapse")
    session.note_loaded(footage, 2)
    state = session.state(CONFIG)
    assert state["folders"]["root"] == str(_photos_root)
    rows = {row["name"]: row for row in state["folders"]["rows"][str(_photos_root)]}
    assert rows["shoot"]["count"] == 2 and rows["shoot"]["current"] is True
    assert rows["other"]["current"] is False
    assert [(e["name"], e["current"]) for e in state["recent"]] == [("shoot", True)]


def test_recent_keeps_eight_newest_first_and_flags_missing_folders(tmp_path, _photos_root):
    """PRJ-AC12: eight entries, newest first, a deleted folder stays and is marked."""
    session = Session(tmp_path / "recent.json")
    folders = [_photo_folder(_photos_root, f"f{n}") for n in range(9)]
    for folder in folders:
        session.note_loaded(folder, 2)
    state = session.state(CONFIG)
    assert [e["path"] for e in state["recent"]] == [str(f) for f in reversed(folders[1:])]
    assert all(e["count"] == 2 and e["loaded"] and e["found"] for e in state["recent"])
    shutil.rmtree(folders[4])
    state = session.state(CONFIG)
    assert len(state["recent"]) == 8
    assert {e["name"]: e["found"] for e in state["recent"]} == {
        f.name: f != folders[4] for f in reversed(folders[1:])
    }
    assert len(recent.load(tmp_path / "recent.json")) == 8


def test_click_recent_on_a_missing_folder_changes_nothing(tmp_path, _photos_root, monkeypatch):
    """PRJ-AC12: a click on a missing folder."""
    file = tmp_path / "recent.json"
    session = Session(file)
    gone, kept = _photo_folder(_photos_root, "gone"), _photo_folder(_photos_root, "kept")
    session.note_loaded(gone, 2)
    session.note_loaded(kept, 2)
    shutil.rmtree(gone)
    loaded = []
    monkeypatch.setattr(session, "load_folder", lambda folder: loaded.append(folder) or True)
    before = (
        session.project,
        session.project_dir,
        session.notice,
        copy.deepcopy(session.recent),
        session.state(CONFIG),
        file.read_text(encoding="utf-8"),
    )
    assert session.click_recent(str(gone)) is False
    after = (
        session.project,
        session.project_dir,
        session.notice,
        session.recent,
        session.state(CONFIG),
        file.read_text(encoding="utf-8"),
    )
    assert after == before
    assert loaded == []


def test_click_recent_loads_a_found_folder_and_ignores_the_open_one(
    tmp_path, _photos_root, monkeypatch
):
    session = Session(tmp_path / "recent.json")
    kept = _photo_folder(_photos_root, "kept")
    loaded = []
    monkeypatch.setattr(session, "load_folder", lambda folder: loaded.append(folder) or True)
    assert session.click_recent(str(kept)) is True
    assert loaded == [kept]
    session.project = Project(footage=kept)
    assert session.click_recent(str(kept)) is False
    assert loaded == [kept]


def test_old_form_recent_file_gives_an_empty_recent_state(tmp_path):
    file = tmp_path / "recent.json"
    file.write_text(json.dumps(["some/folder", "other/folder"]), encoding="utf-8")
    assert Session(file).state(CONFIG)["recent"] == []


class BlockingDispatcher:
    """`post` queues; `run_next` waits for the next posted callable and runs it on the caller."""

    def __init__(self):
        self._queue = queue.Queue()

    def post(self, fn):
        self._queue.put(fn)

    def run_next(self):
        self._queue.get(timeout=10)()

    def pending(self):
        return self._queue.qsize()


def _held_lister(monkeypatch):
    """Replace the session's lister with one that signals `entered` and waits for `release`."""
    entered, release = threading.Event(), threading.Event()
    calls = []

    def hold(path):
        rows = list_folders(path)
        calls.append(path)
        entered.set()
        assert release.wait(10)
        return rows

    monkeypatch.setattr("lapse.ui_session.list_folders", hold)
    return entered, release, calls


def test_folder_rows_arrive_while_a_heavy_task_is_blocked(tmp_path, _photos_root):
    _photo_folder(_photos_root, "shoot")
    dispatcher = BlockingDispatcher()
    scheduler = TaskScheduler(dispatcher)
    session = Session(tmp_path / "recent.json", scheduler)
    started, release = threading.Event(), threading.Event()

    def hold(snapshot, context):
        started.set()
        release.wait(10)

    try:
        scheduler.submit_heavy(hold, None)
        assert started.wait(10)
        session.state(CONFIG)
        dispatcher.run_next()  # the listing commit; the heavy task is still held
        assert not release.is_set()
        assert [r["name"] for r in session.folders[str(_photos_root)]] == ["shoot"]
    finally:
        release.set()
        session.close()
        scheduler.shutdown()


def test_folder_rows_arrive_through_the_listing_thread_only(tmp_path, _photos_root, monkeypatch):
    _photo_folder(_photos_root, "shoot")
    calls = []

    def spy(path):
        calls.append(threading.current_thread())
        return list_folders(path)

    monkeypatch.setattr("lapse.ui_session.list_folders", spy)
    dispatcher = BlockingDispatcher()
    scheduler = TaskScheduler(dispatcher)
    session = Session(tmp_path / "recent.json", scheduler)
    changes = []
    session.on_change = lambda: changes.append(1)
    try:
        assert session.state(CONFIG)["folders"]["rows"] == {}
        assert session.state(CONFIG)["folders"]["rows"] == {}
        dispatcher.run_next()
        assert len(calls) == 1 and calls[0] is not threading.current_thread()
        rows = session.state(CONFIG)["folders"]["rows"]
        assert [r["name"] for r in rows[str(_photos_root)]] == ["shoot"]
        assert changes
        session.state(CONFIG)
        assert len(calls) == 1  # state reads the cache only
    finally:
        session.close()
        scheduler.shutdown()


def test_only_the_latest_listing_of_a_path_is_kept(tmp_path, _photos_root, monkeypatch):
    entered, release, calls = _held_lister(monkeypatch)
    dispatcher = BlockingDispatcher()
    scheduler = TaskScheduler(dispatcher)
    session = Session(tmp_path / "recent.json", scheduler)
    try:
        session.list_folders(_photos_root)
        assert entered.wait(10)
        _photo_folder(_photos_root, "late")
        session.list_folders(_photos_root)  # queued behind the held first read
        release.set()
        dispatcher.run_next()  # the first read: stale, dropped
        assert session.folders == {}
        dispatcher.run_next()
        assert [r["name"] for r in session.folders[str(_photos_root)]] == ["late"]
        assert len(calls) == 2
    finally:
        release.set()
        session.close()
        scheduler.shutdown()


def test_close_stops_and_joins_the_listing_thread(tmp_path, _photos_root):
    dispatcher = BlockingDispatcher()
    scheduler = TaskScheduler(dispatcher)
    session = Session(tmp_path / "recent.json", scheduler)
    try:
        session.state(CONFIG)
        thread = session._lister[0]
        dispatcher.run_next()
        assert thread.is_alive()
        session.close()
        assert not thread.is_alive()
        assert session._lister is None
        session.list_folders(_photos_root)  # a new listing starts the thread again
        assert session._lister is not None
        dispatcher.run_next()
    finally:
        session.close()
        scheduler.shutdown()


def test_a_listing_that_ends_after_close_writes_nothing(tmp_path, _photos_root, monkeypatch):
    entered, release, calls = _held_lister(monkeypatch)
    monkeypatch.setattr(ui_session, "LISTING_JOIN_TIMEOUT", 0.05)
    dispatcher = BlockingDispatcher()
    scheduler = TaskScheduler(dispatcher)
    session = Session(tmp_path / "recent.json", scheduler)
    try:
        session.state(CONFIG)
        assert entered.wait(10)
        thread = session._lister[0]
        session.close()  # the join times out: the thread is still held in the read
        assert thread.is_alive()
        release.set()
        thread.join(10)
        assert not thread.is_alive()
        dispatcher.run_next()  # the late commit is dropped
        assert session.folders == {}
    finally:
        release.set()
        session.close()
        scheduler.shutdown()


def test_folder_rows_are_present_at_once_without_a_scheduler(tmp_path, _photos_root):
    _photo_folder(_photos_root, "shoot")
    rows = Session(tmp_path / "recent.json").state(CONFIG)["folders"]["rows"]
    assert [r["name"] for r in rows[str(_photos_root)]] == ["shoot"]


def test_list_folders_again_reads_again(tmp_path, _photos_root):
    session = Session(tmp_path / "recent.json")
    session.state(CONFIG)
    _photo_folder(_photos_root, "late")
    session.list_folders(_photos_root)
    assert [r["name"] for r in session.state(CONFIG)["folders"]["rows"][str(_photos_root)]] == [
        "late"
    ]


def test_a_permission_refused_key_save_goes_browse_only(made, tmp_path, monkeypatch):
    session = key_session(made, tmp_path)

    def fail(*args):
        raise PermissionError(errno.EROFS, "read-only")

    monkeypatch.setattr("lapse.ui_session.save", fail)
    assert session.add_key() is False
    assert session.project.keyframes == {} and session.browse_only
    assert session.notice["title"] == "只能浏览"


def preview_rig(made, tmp_path):
    """A session on a real scheduler whose score task blocks on `gate`, with step 5 done."""
    write_frames(made[1], ["F0.ARW"])
    gate, started = threading.Event(), threading.Event()

    def score_fn(project_dir, files):
        started.set()
        assert gate.wait(5)
        return [0.5]

    dispatcher = QueueDispatcher()
    scheduler = TaskScheduler(dispatcher)
    session = Session(tmp_path / "recent.json", scheduler, score_fn=score_fn)
    changes = []
    session.on_change = lambda: changes.append(1)
    return session, scheduler, dispatcher, gate, started, changes


def test_a_preview_result_after_close_changes_nothing_and_the_session_is_reusable(made, tmp_path):
    session, scheduler, dispatcher, gate, started, changes = preview_rig(made, tmp_path)
    try:
        assert session.open_dir(made[1])
        session.project.workflow.complete(5)
        session._refresh_scores()
        assert started.wait(5)
        changes.clear()
        session.close()
        assert session._score_task is None
        gate.set()
        time.sleep(0.2)
        dispatcher.drain()  # the scheduler still runs: `Session.close` alone drops the result
        assert changes == []
        assert session.scores is None and session.colors is None
        assert session.rendered is None and session.deflick is None
    finally:
        gate.set()
        scheduler.shutdown()
    again = Session(tmp_path / "recent2.json", TaskScheduler(QueueDispatcher()))
    assert again.open_dir(made[1])
    again.close()
    assert again.open_dir(made[1])
    again.close()
    again.scheduler.shutdown()


def test_a_late_step_partial_after_close_calls_nothing(rig):
    session = rig.session
    assert session.run_step(5)
    assert rig.started.wait(5)
    session.close()
    rig.changes = 0
    session._partial(session._run_id - 1, 55)
    rig.dispatcher.drain()
    assert rig.changes == 0 and session.percent is None and session.running is None


def test_opening_another_folder_discards_a_running_preview_result(made, tmp_path):
    session, scheduler, dispatcher, gate, started, changes = preview_rig(made, tmp_path)
    try:
        assert session.open_dir(made[1])
        session.project.workflow.complete(5)
        session._refresh_scores()
        assert started.wait(5)
        other = tmp_path / "other"
        (other / ".lapse").mkdir(parents=True)
        create(other / ".lapse", other)
        assert session.open_dir(other / ".lapse")
        changes.clear()
        gate.set()
        time.sleep(0.2)
        dispatcher.drain()
        assert session.scores is None and changes == []
    finally:
        gate.set()
        session.close()
        scheduler.shutdown()


def test_shutdown_under_a_running_step_ends_the_waiting_one_and_close_follows_today_rules(rig):
    session = rig.session
    project_dir = session.project_dir
    for step in (1, 2, 3, 4, 5):
        session.project.workflow.complete(step)
    save(project_dir, session.project)
    ran = []
    assert session.run_step(5)
    assert rig.started.wait(5)
    second = session.scheduler.submit_heavy(lambda data, ctx: ran.append(1), {})
    closer = threading.Timer(0.2, session.close)  # cancels the running step
    closer.start()
    rig.scheduler.shutdown()
    closer.join(5)
    assert second.state is TaskState.INCOMPLETE and ran == []
    assert session.running is None and session.project is None
    assert open_project(project_dir).project.workflow.status(4) is Status.DONE
    assert open_project(project_dir).project.workflow.status(5) is Status.NOT_DONE


# --- a damaged project.json (PRJ-R11, #238): shown read-only, one-click repair ---


def damaged_rig(tmp_path, count=4):
    """A rig and a photo folder whose done `project.json` holds two invalid values."""
    from tests.test_load_folder import Rig, done_folder

    rig = Rig(tmp_path)
    folder = done_folder(rig, tmp_path, range(count))
    path = folder / ".lapse" / "project.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["export"]["fps"] = 0
    data["export"]["crf"] = 99
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return rig, folder


def folder_listing(folder):
    found = {}
    for path in sorted(folder.rglob("*")):
        info = path.stat()
        found[str(path.relative_to(folder))] = (
            info.st_size,
            info.st_mtime_ns,
            path.read_bytes() if path.is_file() else None,
        )
    return found


@pytest.fixture
def damaged(tmp_path):
    rig, folder = damaged_rig(tmp_path)
    yield rig, folder
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


def test_a_damaged_folder_loads_read_only_with_the_repair_notice(damaged):
    rig, folder = damaged
    session = rig.session
    assert session.load_folder(folder)
    assert session.running is None and session.damaged is not None and len(session.damaged) == 2
    state = session.state(CONFIG)
    assert state["notice"]["title"] == "项目文件损坏"
    prefix = "项目文件损坏："
    assert all(
        item.message.removeprefix(prefix) in state["notice"]["text"] for item in session.damaged
    )
    assert prefix not in state["notice"]["text"]
    assert state["notice"]["text"].count("\n") == 1
    assert state["notice"]["action"] == {"label": "一键修复", "key": "repair"}
    info = state["project"]
    assert info["damaged"] == {"items": [item.message for item in session.damaged]}
    assert info["table"]["rows"] == 4  # the frames table of cache/
    assert [(s["state"], s["detail"]) for s in state["steps"]] == [
        ("还不能做", "项目文件损坏，先修复")
    ] * 7
    assert not any(s["execute"]["enabled"] for s in state["steps"])
    assert info["keys"] == {"add": False, "remove": False, "reason": "项目文件损坏，先修复"}
    assert state["status_line"] == "项目文件损坏 · 先修复"
    shown = json.dumps(info["caption"]) + json.dumps(info["export"]) + json.dumps(info["readout"])
    assert "fps" not in json.dumps(info["export"])
    assert "25" not in shown and info["clip_range"] is None
    assert [e["path"] for e in session.recent][0] == str(folder.resolve())


def test_a_damaged_folder_refuses_every_entry_and_writes_nothing(damaged):
    rig, folder = damaged
    session = rig.session
    assert session.load_folder(folder)
    before = folder_listing(folder)
    results = [
        session.add_key(),
        session.remove_key(),
        session.adopt_suggested_range(),
        session.keep_all_frames(),
        session.adopt_suggested_keyframes(),
        session.set_level_enabled(False),
        session.set_level_strength(50),
        session.set_deflicker_threshold(0.05),
        session.set_deflicker_radius(5),
        session.set_deflicker_strength(50),
        session.set_export_size("4K"),
        session.set_export_fps(24),
        session.set_export_crf(20),
        session.set_export_engine("fallback"),
        session.set_export_deflicker(False),
        session.set_export_output("/tmp/never/out.mp4"),
        session.open_export(),
        session.start_export(),
        session.clean_export_frames(),
    ]
    results += [session.run_step(step) for step in range(1, 8)]
    assert results == [False] * len(results)
    notice = session.notice
    session.set_frame(2)
    session.step(1)
    session.set_source("browse")
    assert session.running is None and session.notice == notice and not session._locked
    assert session.damaged is not None
    assert folder_listing(folder) == before
    assert not (folder / ".lapse" / lock.LOCK_FILE).exists()


def test_a_damaged_folder_without_a_stand_in_project_still_loads(damaged, monkeypatch):
    from lapse.core.project_check import ProjectDamaged

    rig, folder = damaged
    items = ui_session.read_project  # the real reader names the items
    try:
        items(folder / ".lapse")
    except ProjectDamaged as error:
        found = error.items

    def refuse(project_dir):
        raise ProjectDamaged(found, project_dir, None)

    monkeypatch.setattr(ui_session, "read_project", refuse)
    assert rig.session.load_folder(folder)
    assert rig.session.damaged is not None
    assert rig.session.state(CONFIG)["project"]["table"]["rows"] == 4


def test_repair_makes_the_folder_normal_again(damaged, monkeypatch):
    rig, folder = damaged
    session = rig.session
    original = (folder / ".lapse" / "project.json").read_bytes()
    assert session.load_folder(folder)
    calls = []
    real = ui_session.repair_project

    def spy(project_dir, opener="cli"):
        calls.append((opener, session._locked))
        return real(project_dir, opener=opener)

    monkeypatch.setattr(ui_session, "repair_project", spy)
    assert session.repair()
    rig.settle()
    assert calls == [("ui", False)]
    assert (folder / ".lapse" / "project.damaged.json").read_bytes() == original
    assert session.damaged is None
    state = session.state(CONFIG)
    assert state["notice"]["title"] == "已修复"
    assert "action" not in state["notice"]
    assert "project.damaged.json" in state["notice"]["text"]
    assert "导出帧率" in state["notice"]["text"]
    assert state["project"]["damaged"] is None
    assert state["steps"][0]["state"] == "已完成"
    assert state["status_line"] != "项目文件损坏 · 先修复"
    assert session.repair() is False  # nothing to repair now


def test_a_file_that_a_power_cut_emptied_is_repaired_to_the_defaults(tmp_path):
    from tests.test_load_folder import Rig, done_folder

    rig = Rig(tmp_path)
    folder = done_folder(rig, tmp_path, range(4))
    decoded = rig.decoder.calls
    path = folder / ".lapse" / "project.json"
    path.write_bytes(bytes(path.stat().st_size))
    original = path.read_bytes()
    session = rig.session
    try:
        assert session.load_folder(folder)
        state = session.state(CONFIG)
        assert state["notice"]["title"] == "项目文件损坏"
        assert state["notice"]["text"].startswith("project.json 读不出来")
        assert state["notice"]["action"] == {"label": "一键修复", "key": "repair"}
        assert state["project"]["table"]["rows"] == 4
        assert path.read_bytes() == original
        assert session.repair()
        rig.settle()
        assert (folder / ".lapse" / "project.damaged.json").read_bytes() == original
        assert session.damaged is None and session.notice["title"] == "已修复"
        assert session.state(CONFIG)["steps"][0]["state"] == "已完成"
        assert rig.decoder.calls == decoded  # the metering is kept
    finally:
        session.close()
        rig.scheduler.shutdown()


def test_repair_that_changes_nothing_says_the_file_is_fine(tmp_path, monkeypatch):
    from lapse.project import RepairResult
    from tests.test_load_folder import Rig, done_folder

    rig = Rig(tmp_path)
    try:
        folder = done_folder(rig, tmp_path, range(3))
        assert rig.session.load_folder(folder)
        rig.session.damaged = [object()]  # as if the file was damaged when it was read
        monkeypatch.setattr(ui_session, "repair_project", lambda d, opener: RepairResult([], None))
        assert rig.session.repair()
        assert rig.session.notice == {"title": "已修复", "text": "项目文件没有问题"}
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


def test_repair_while_another_process_holds_the_lock_keeps_the_folder_damaged(damaged, tmp_path):
    from tests.test_held_folder import holder

    rig, folder = damaged
    session = rig.session
    assert session.load_folder(folder)
    before = (folder / ".lapse" / "project.json").read_bytes()
    with holder(folder, tmp_path, "cli") as pid:
        assert session.repair() is False
        assert session.notice == {
            "title": "没有修复",
            "text": f"这个文件夹正被 命令行 使用（进程 {pid}），请先关掉它再修复",
            "action": {"label": "一键修复", "key": "repair"},
        }
    assert session.damaged is not None and session.key_state()["add"] is False
    assert not session.run_step(1)
    assert (folder / ".lapse" / "project.json").read_bytes() == before
    assert not (folder / ".lapse" / "project.damaged.json").exists()


@pytest.mark.parametrize("error", [PermissionError(errno.EACCES, "no"), ValueError("bad")])
def test_a_repair_that_fails_gives_a_chinese_reason_and_stays_damaged(damaged, monkeypatch, error):
    rig, folder = damaged
    session = rig.session
    assert session.load_folder(folder)

    def fail(project_dir, opener):
        raise error

    monkeypatch.setattr(ui_session, "repair_project", fail)
    assert session.repair() is False
    notice = session.notice
    assert notice["title"] == "没有修复" and notice["action"]["key"] == "repair"
    assert str(error) not in notice["text"] and "没有修" in notice["text"]
    assert session.damaged is not None and session.key_state()["reason"] == "项目文件损坏，先修复"


def test_reread_after_a_task_that_meets_a_damaged_file_enters_the_damaged_state(
    tmp_path, monkeypatch
):
    from lapse.core.project_check import ProjectDamaged
    from lapse.project import repair_project
    from tests.test_load_folder import Rig, done_folder

    rig = Rig(tmp_path)
    try:
        folder = done_folder(rig, tmp_path, range(3))
        session = rig.session
        assert session.load_folder(folder)
        assert session._ensure_lock() and session._locked  # a task's first write took it
        data = folder / ".lapse"
        path = data / "project.json"
        broken = json.loads(path.read_text(encoding="utf-8"))
        broken["export"]["fps"] = 0
        path.write_text(json.dumps(broken), encoding="utf-8")
        session._reread()  # no exception
        assert session.damaged is not None and not session._locked
        assert session.notice["title"] == "项目文件损坏" and "action" in session.notice
        assert lock.check(data) is None
        guard.init([folder.resolve()])
        assert repair_project(data, opener="ui").changed  # the lock is free for the repair
        monkeypatch.setattr(
            ui_session, "open_project", lambda d: (_ for _ in ()).throw(ProjectDamaged([], d, None))
        )
        session._reread()
        assert session.damaged == []
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


def test_dismiss_keeps_the_damage_and_close_or_a_healthy_folder_clears_it(damaged, tmp_path):
    from tests.test_load_folder import make_folder

    rig, folder = damaged
    session = rig.session
    assert session.load_folder(folder)
    session.dismiss()
    state = session.state(CONFIG)
    assert state["notice"] is None and state["project"]["damaged"] is not None
    assert session.add_key() is False and state["steps"][0]["state"] == "还不能做"
    assert session.load_folder(folder)  # the open folder is read again
    assert session.notice["title"] == "项目文件损坏"
    session.close()
    assert session.damaged is None and session.notice is None
    assert session.load_folder(folder) and session.damaged is not None
    other = make_folder(tmp_path, "other", 2)
    assert session.load_folder(other)
    assert session.damaged is None and session.notice is None
    rig.settle()


# --- a run refused with stale_step: the window checks the folder again (#240) ---

CONFIGURED = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
STALE_REFUSAL = "文件夹里的照片和上次不一样了，请从步骤 1 重新运行"


def stale_refusal():
    from lapse.headless import BadArgs

    return BadArgs(1, STALE_REFUSAL, code="stale_step")


def keys_and_steps(project):
    project.keyframes = {"F001.ARW": {"a": 1}, "F003.ARW": {"b": 2}}
    project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
    for step in (2, 3, 4, 5, 6):
        project.workflow.complete(step)


class StaleRig:
    """An open folder with every step done and two key frames, a fake work that refuses."""

    def __init__(self, tmp_path, monkeypatch, work=None, count=5, edit=keys_and_steps):
        from tests.test_load_folder import Rig, done_folder

        self.rig = Rig(tmp_path, work=work or self.refuse)
        self.folder = done_folder(self.rig, tmp_path, range(count), edit)
        self.session = self.rig.session
        self.session.lightcraft = lambda: CONFIGURED
        monkeypatch.setattr(ui_session, "_ffmpeg_found", lambda: True)
        self.session.last_export_dir = tmp_path / "out"
        self.session.last_export_dir.mkdir()
        self.titles: list[str] = []
        self.changes = 0
        previous = self.session.on_change

        def changed():
            self.changes += 1
            if self.session.notice is not None:
                self.titles.append(self.session.notice["title"])
            if previous is not None:
                previous()

        self.session.on_change = changed
        assert self.session.load_folder(self.folder)
        self.rig.settle()
        self.calls = 0

    def refuse(self, job, context):
        self.calls += 1
        raise stale_refusal()

    def change_photos(self, remove=(1,), add=(10,)):
        from tests.test_load_folder import put

        for i in remove:
            (self.folder / f"F{i:03d}.ARW").unlink()
        put(self.folder, *add)

    def finish(self):
        self.rig.settle()

    def close(self):
        self.rig.release.set()
        self.session.close()
        self.rig.scheduler.shutdown()


@pytest.fixture
def stale(tmp_path, monkeypatch):
    made = []

    def build(**kwargs):
        made.append(StaleRig(tmp_path, monkeypatch, **kwargs))
        return made[-1]

    yield build
    for item in made:
        item.close()


@pytest.mark.parametrize("step", [3, 4, 5, 6])
def test_stale_refusal_checks_the_folder_and_runs_step_1_again(stale, step):
    from lapse.sequence_cache import load_cache

    rig = stale()
    rig.change_photos()
    assert rig.session.run_step(step)
    rig.finish()
    session = rig.session
    assert rig.calls == 1 and session.running is None
    assert session.notice["title"] == "照片变了"
    text = session.notice["text"]
    assert "多了 1 张" in text and "少了 1 张" in text
    assert text.endswith("窗口已重新测光，完成后再运行刚才的操作。")
    for word in ("可以再运行一次", "stale_step", "步骤 1", "lapse", "run"):
        assert word not in text
    assert set(rig.titles) == {"照片变了"}  # no 照片有变化 at any time
    assert session.project.workflow.status(1) is Status.DONE
    names = list(load_cache(rig.folder / ".lapse"))
    assert "F010.ARW" in names and "F001.ARW" not in names and len(names) == 5
    assert session.state(CONFIG)["project"]["table"]["rows"] == 5
    assert list(session.project.keyframes) == ["F003.ARW"]


def test_stale_refusal_of_a_direct_export_shows_no_export_failure(stale, monkeypatch):
    rig = stale()
    rig.session.work = ui_session.export_job
    for name in ("check_options", "check_ready"):
        monkeypatch.setattr(ui_session, name, lambda options: None)

    def refuse(options, **kwargs):
        raise stale_refusal()

    monkeypatch.setattr(ui_session, "run_headless", refuse)
    rig.change_photos()
    assert rig.session.open_export()
    assert rig.session.start_export()
    assert rig.session.running == 7
    rig.finish()
    session = rig.session
    assert session.export_result is None and session.export_open is False
    assert session.notice["title"] == "照片变了"
    assert "导出失败" not in session.notice["text"]
    assert session.project.workflow.status(1) is Status.DONE


def test_other_export_failures_keep_their_text(stale, monkeypatch):
    from lapse.headless import BadArgs

    rig = stale()
    rig.session.work = ui_session.export_job
    for name in ("check_options", "check_ready"):
        monkeypatch.setattr(ui_session, name, lambda options: None)

    def refuse(options, **kwargs):
        raise BadArgs(7, "bad", code="bad_args")

    monkeypatch.setattr(ui_session, "run_headless", refuse)
    assert rig.session.open_export() and rig.session.start_export()
    rig.finish()
    assert rig.session.export_result == {"kind": "failed", "text": "导出失败，没有生成视频"}


def test_stale_refusal_in_the_export_chain_drops_the_chain(stale, monkeypatch):
    def edit(project):
        project.keyframes = {"F001.ARW": {"a": 1}, "F003.ARW": {"b": 2}}
        project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
        project.workflow.complete(2)
        project.workflow.complete(3)

    submitted = []
    holder = {}

    def work(job, context):
        submitted.append(job.step)
        if job.step == 4:
            holder["rig"].change_photos()
        raise stale_refusal()

    rig = stale(work=work, edit=edit)
    holder["rig"] = rig
    assert rig.session.open_export()
    assert rig.session.start_export()
    assert rig.session.running == 4
    rig.finish()
    session = rig.session
    assert submitted == [4] and 7 not in submitted
    assert session._chain is None and session.running != 7
    assert session.export_result is None
    assert session.notice["title"] == "照片变了"
    assert session.project.workflow.status(1) is Status.DONE


def test_stale_text_names_a_replaced_range_and_a_dropped_key_frame(stale):
    rig = stale()
    rig.change_photos(remove=(1, 4), add=())
    assert rig.session.run_step(4)
    rig.finish()
    text = rig.session.notice["text"]
    assert rig.session.notice["title"] == "照片变了"
    assert "已改为建议范围" in text and "关键帧 F001.ARW 的照片不在了，已移除" in text
    assert text.endswith("窗口已重新测光，完成后再运行刚才的操作。")


def test_stale_notice_survives_a_failed_save_of_the_project(stale, monkeypatch):
    rig = stale()
    rig.change_photos()
    real = ui_session.save
    calls = []

    def flaky(project_dir, project):
        calls.append(1)
        if len(calls) == 1:
            raise OSError(errno.ENOSPC, "full")
        return real(project_dir, project)

    monkeypatch.setattr(ui_session, "save", flaky)
    assert rig.session.run_step(4)
    rig.finish()
    assert rig.session.notice["title"] == "照片变了"
    assert "多了 1 张" in rig.session.notice["text"]


def test_stale_refusal_with_the_photos_back_to_the_cache_starts_no_task(stale, monkeypatch):
    from lapse.sequence_cache import CacheDiff

    rig = stale()
    monkeypatch.setattr(ui_session, "compare_cache", lambda *a, **k: CacheDiff())
    assert rig.session.run_step(4)
    rig.finish()
    assert rig.session.running is None
    assert rig.session.notice == {
        "title": "照片变了",
        "text": "文件夹里的照片刚才有变化，现在和上次测光时一致。请重新运行刚才的操作。",
    }


def test_stale_recheck_meets_a_damaged_project_file(stale):
    rig = stale()
    assert rig.session.run_step(4)
    path = rig.folder / ".lapse" / "project.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["export"]["fps"] = 0
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    rig.finish()
    session = rig.session
    assert session.damaged is not None
    assert session.notice["title"] == "项目文件损坏" and "action" in session.notice
    assert "照片变了" not in rig.titles


def test_stale_recheck_meets_a_live_holder(stale):
    from tests.test_load_folder import live_holder

    rig = stale()
    rig.change_photos()
    assert rig.session.run_step(4)
    with live_holder(rig.folder) as pid:
        rig.finish()
        assert rig.session.held is not None and rig.session.held[0] == pid
        assert rig.session.notice["title"] == "文件夹被占用"
    assert "照片变了" not in rig.titles


def test_the_stale_refusal_and_the_decision_to_check_write_nothing(stale, monkeypatch):
    rig = stale()
    rig.change_photos()
    data = rig.folder / ".lapse"
    photos = {p.name: p.read_bytes() for p in rig.folder.glob("*.ARW")}
    before = folder_listing(data)
    seen = {}
    real = ui_session.Session.load_folder

    def spy(self, footage, *, recheck=False):
        seen["before"] = folder_listing(data)
        seen["photos"] = sorted(p.name for p in rig.folder.glob("*"))
        seen["recheck"] = recheck
        return real(self, footage, recheck=recheck)

    monkeypatch.setattr(ui_session.Session, "load_folder", spy)
    assert rig.session.run_step(4)
    rig.finish()
    assert seen["recheck"] is True
    # the refusal wrote nothing (the lock is the run's own, taken before it started)
    assert {k: v for k, v in seen["before"].items() if k != lock.LOCK_FILE} == before
    assert seen["photos"] == sorted([*photos, ".lapse"])
    assert sorted(p.name for p in rig.folder.glob("*")) == sorted([*photos, ".lapse"])


def failure_kinds():
    from lapse.headless import BadArgs, NotReady, StepFailed

    return [
        RuntimeError("boom"),
        StepFailed(4, "x", RuntimeError("boom")),
        NotReady(4, "not_run", "no"),
        BadArgs(4, "wrong", code="bad_args"),
    ]


@pytest.mark.parametrize("index", range(4))
def test_other_failures_keep_their_notice_and_start_no_recheck(stale, monkeypatch, index):
    failure = failure_kinds()[index]

    def work(job, context):
        raise failure

    rig = stale(work=work)
    calls = []
    real = ui_session.Session.load_folder
    monkeypatch.setattr(
        ui_session.Session,
        "load_folder",
        lambda self, *a, **k: calls.append(k) or real(self, *a, **k),
    )
    assert rig.session.run_step(4)
    rig.finish()
    assert calls == []
    expected = ui_session.failure_notice(failure, 4, None)
    assert rig.session.notice == expected and expected["title"] != "照片变了"


def test_a_cancelled_task_gives_no_recheck(stale, monkeypatch):
    gate = threading.Event()

    def work(job, context):
        gate.wait(5)
        raise stale_refusal()

    rig = stale(work=work)
    calls = []
    real = ui_session.Session.load_folder
    monkeypatch.setattr(
        ui_session.Session,
        "load_folder",
        lambda self, *a, **k: calls.append(k) or real(self, *a, **k),
    )
    assert rig.session.run_step(4)
    assert rig.session.cancel_step(4)
    gate.set()
    rig.finish()
    assert calls == []
    assert rig.session.notice is None or rig.session.notice["title"] != "照片变了"


def test_stale_refused_tells_the_four_kinds_apart():
    from lapse.headless import BadArgs, NotReady, StepFailed

    assert ui_session.stale_refused(stale_refusal()) is True
    assert ui_session.stale_refused(BadArgs(1, "x", code="bad_args")) is False
    assert ui_session.stale_refused(NotReady(3, "not_run", "x")) is False
    assert ui_session.stale_refused(StepFailed(4, "x", stale_refusal())) is False
    assert ui_session.stale_refused(RuntimeError("x")) is False


def test_clicking_the_open_folder_still_does_nothing(stale):
    import ast

    rig = stale()
    assert rig.session.load_folder(rig.folder) is True
    assert rig.session.running is None and rig.session.notice is None
    # lapse.app needs Qt: read the slots' signatures from its source
    tree = ast.parse(Path(ui_session.__file__).with_name("app.py").read_text(encoding="utf-8"))
    slots = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name in ("load_folder", "click_recent")
    ]
    assert len(slots) >= 3
    for node in slots:
        assert [a.arg for a in node.args.args + node.args.kwonlyargs] == ["self", "path"]


def test_damaged_notice_lines_drop_the_prefix():
    from types import SimpleNamespace

    def item(message):
        return SimpleNamespace(message=message)

    notice = ui_session.damaged_notice(
        [
            item("项目文件损坏：导出帧率是 0，要大于 0"),
            item("项目文件损坏：导出 CRF是 99，要在 0 到 51"),
            item("别的消息"),
        ]
    )
    assert notice["title"] == "项目文件损坏"
    assert notice["text"] == "导出帧率是 0，要大于 0\n导出 CRF是 99，要在 0 到 51\n别的消息"
    assert notice["action"] == {"label": "一键修复", "key": "repair"}


# One frame rate per project (UI-R22, #248): the play row's keys are `export.fps`.
def rates(session):
    project = session.state(CONFIG)["project"]
    return project["play"]["fps"], project["export"]["fps"]["value"]


def test_play_fps_is_the_export_fps_in_both_directions_and_is_saved(made, tmp_path):
    session = monitor_session(made, tmp_path)
    assert rates(session) == (30, 30)

    def saved():
        return json.loads((made[1] / "project.json").read_text(encoding="utf-8"))["export"]["fps"]

    assert session.set_export_fps(24) and rates(session) == (24, 24) and saved() == 24
    assert session.set_fps(25) and rates(session) == (25, 25) and saved() == 25
    session.close()
    again = monitor_session(made, tmp_path)
    assert rates(again) == (25, 25)
    again.close()


def test_a_play_key_leaves_step_seven_exactly_as_the_dialog_does(made, tmp_path):
    # the core marks step 7 stale for an engine change only (`STALE_TABLE`), so a rate change
    # (dialog or key) leaves it done; both paths must give the same workflow state
    from lapse.ui_session import _export_inputs

    session = monitor_session(made, tmp_path)
    flow = session.project.workflow
    flow.set_input(Change.EXPORT_SETTINGS, _export_inputs(session.project))
    done_project(session, (1, 2, 3, 4, 5, 6, 7))
    assert session.set_fps(30) and not flow.is_stale(7)
    assert session.set_fps(24)
    by_key = (flow.is_stale(7), flow.inputs[Change.EXPORT_SETTINGS])
    assert session.set_export_fps(25) and session.set_export_fps(24)
    assert (flow.is_stale(7), flow.inputs[Change.EXPORT_SETTINGS]) == by_key
    for bad in (0, 27, True, "30"):
        before = (made[1] / "project.json").read_bytes()
        assert not session.set_fps(bad) and (made[1] / "project.json").read_bytes() == before
    assert rates(session) == (24, 24)
    session.close()


def test_the_keys_cannot_be_pressed_while_a_step_runs_and_say_why(made, tmp_path):
    session = monitor_session(made, tmp_path)
    for step in (4, 7):
        session.running = step
        before = (made[1] / "project.json").read_bytes()
        project = session.state(CONFIG)["project"]
        assert project["play"]["can_set"] is False
        assert not session.set_fps(24)
        assert (made[1] / "project.json").read_bytes() == before and rates(session) == (30, 30)
        tip = session.state(CONFIG)["tips"]["transport"]["speed"]
        assert tip["alert"] and tip["text"].endswith(f"正在运行步骤 {step}")
    session.running = None
    session.close()


def test_a_held_folder_cannot_change_the_rate_and_playback_still_runs(tmp_path):
    from tests.test_held_folder import Rig, holder, listing, make_folder, put

    rig = Rig(tmp_path)
    try:
        folder = make_folder(tmp_path, "a", 4)
        put(folder, 0, 1, 2, 3)
        with holder(folder, tmp_path):
            assert rig.session.load_folder(folder)
            rig.settle()
            assert rig.session.held is not None
            before = listing(folder)
            state = rig.session.state(CONFIG)
            assert state["project"]["play"]["can_set"] is False
            assert not rig.session.set_fps(24)
            assert listing(folder) == before
            tip = state["tips"]["transport"]["speed"]
            assert tip["alert"] and tip["text"].endswith("被 命令行 使用")
            assert state["project"]["play"]["fps"] == 30
            assert rig.session.play() and rig.session.tick() is not None
    finally:
        rig.release.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_a_damaged_folder_cannot_change_the_rate(damaged):
    rig, folder = damaged
    session = rig.session
    assert session.load_folder(folder)
    before = (folder / ".lapse" / "project.json").read_bytes()
    state = session.state(CONFIG)
    assert state["project"]["play"]["can_set"] is False and state["project"]["play"]["fps"] == 30
    assert not session.set_fps(24) and (folder / ".lapse" / "project.json").read_bytes() == before
    tip = state["tips"]["transport"]["speed"]
    assert tip["alert"] and tip["text"].endswith("项目文件损坏，先修复")
