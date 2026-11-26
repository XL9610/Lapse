"""UI-R11, UI-R13, PRJ-R7: the recent list and the open flow, with no Qt."""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from lapse import guard, lock, recent
from lapse.core.workflow import Status
from lapse.headless import RunCancelledError
from lapse.lightcraft import LightCraftConfig
from lapse.project import create, open_project, save
from lapse.tasks import QueueDispatcher, TaskScheduler
from lapse.ui_session import OPENER_NAMES, Session

CONFIG = LightCraftConfig(cli=None, app=None, missing=())


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def made(tmp_path):
    """A footage folder and a saved project; the guard is left initialised for it."""
    footage = tmp_path / "footage"
    footage.mkdir()
    project_dir = tmp_path / "proj"
    guard.init([footage])
    create(project_dir, footage)
    guard.reset()
    return footage, project_dir


def listing(folder):
    return {p.name: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def sleeper():
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])


def test_push_moves_to_front_and_truncates():
    assert recent.push(["a", "b", "c"], "b") == ["b", "a", "c"]
    full = [f"p{n}" for n in range(8)]
    assert recent.push(full, "new") == ["new", *full[:7]]


def test_load_and_save(tmp_path):
    file = tmp_path / "sub" / "recent.json"
    assert recent.load(file) == []
    file.parent.mkdir()
    file.write_text("not json", encoding="utf-8")
    assert recent.load(file) == []
    file.write_text('{"a": 1}', encoding="utf-8")
    assert recent.load(file) == []
    guard.init([tmp_path / "footage"])
    recent.save(file, ["x", "y"])
    assert recent.load(file) == ["x", "y"]


def test_opener_names_are_the_ui_wording():
    assert OPENER_NAMES == {"ui": "界面", "cli": "命令行", "mcp": "MCP 服务"}
    assert set(OPENER_NAMES) == set(lock.OPENERS)


def test_refused_open_gives_the_notice_and_writes_nothing(made, tmp_path):
    _, project_dir = made
    for opener in lock.OPENERS:
        other = sleeper()
        try:
            (project_dir / lock.LOCK_FILE).write_text(
                json.dumps({"pid": other.pid, "opener": opener}), encoding="utf-8"
            )
            before = listing(project_dir)
            session = Session(tmp_path / "recent.json")
            assert not session.open_dir(project_dir)
            state = session.state(CONFIG)
            assert state["project"] is None
            assert state["notice"] == f"该项目正被 {OPENER_NAMES[opener]} 使用（进程 {other.pid}）"
            assert listing(project_dir) == before
            assert not (tmp_path / "recent.json").exists()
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
    data = json.loads((project_dir / lock.LOCK_FILE).read_text(encoding="utf-8"))
    assert data == {"pid": os.getpid(), "opener": "ui"}
    state = session.state(CONFIG)
    assert state["project"]["name"] == "proj"
    assert state["notice"] is None
    session.close()
    assert not (project_dir / lock.LOCK_FILE).exists()


def test_recent_file_is_outside_footage_and_starts_with_the_project(made, tmp_path):
    footage, project_dir = made
    file = tmp_path / "home" / "recent.json"
    session = Session(file)
    assert session.open_dir(project_dir)
    assert recent.load(file) == [str(project_dir)]
    assert footage.resolve() not in file.resolve().parents
    session.close()


def test_recent_file_inside_footage_is_refused(made):
    footage, project_dir = made
    session = Session(footage / "recent.json")
    with pytest.raises(guard.FootageWriteError):
        session.open_dir(project_dir)
    assert not (footage / "recent.json").exists()
    session.close()


def test_switching_releases_the_previous_lock_and_a_refusal_keeps_it(made, tmp_path):
    footage, first = made
    second = tmp_path / "proj2"
    guard.init([footage])
    create(second, footage)
    guard.reset()
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(first)
    assert session.create(footage, tmp_path / "proj3")
    assert not (first / lock.LOCK_FILE).exists()
    assert session.open_dir(second)
    other = sleeper()
    try:
        (first / lock.LOCK_FILE).write_text(
            json.dumps({"pid": other.pid, "opener": "mcp"}), encoding="utf-8"
        )
        assert not session.open_dir(first)
        assert session.state(CONFIG)["project"]["name"] == "proj2"
        assert (second / lock.LOCK_FILE).exists()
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
    assert step["card"]["button"]["action"] == "cancel"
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
        "可用",
        "可用",
        "可用",
        "可用",
        "可用",
    ]
    assert state["steps"][3]["card"]["button"]["label"] == "运行"
    assert listing(session.project_dir) == before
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
    assert rig.session.notice == "步骤 1 失败：boom"
    assert rig.session.state(CONFIG)["steps"][0]["state"] == "可用"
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
    assert "步骤 5" in session.notice and "正在运行" in session.notice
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


def test_step_one_runs_headless_steps_one_and_two(made, tmp_path, monkeypatch):
    from lapse import ui_session
    from lapse.headless import RunOptions, check_ready

    session = Session(tmp_path / "recent.json", None)
    assert session.create(made[0], tmp_path / "ui-proj")
    calls = []

    def fake_run(options, **kwargs):
        calls.append((options.from_step, options.to_step))
        project = session.project
        project.workflow.complete(1)
        project.keyframes = {"a.ARW": {}}
        project.workflow.complete(2)
        save(session.project_dir, project)

    monkeypatch.setattr(ui_session, "run_headless", fake_run)
    job = ui_session.StepJob(1, made[0], session.project_dir, None, ())
    context = type(
        "Context", (), {"cancelled": lambda self: False, "publish": lambda self, p: None}
    )
    ui_session.run_job(job, context())
    assert calls == [(1, 2)]
    options = RunOptions(
        footage=made[0],
        project=session.project_dir,
        output=tmp_path / "e.mp4",
        from_step=3,
        to_step=4,
    )
    check_ready(options)  # steps 1 and 2 are done: no NotReady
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
    assert [s["state"] for s in state["steps"][:6]] == ["已完成"] * 4 + ["可用", "可用"]
    assert state["steps"][4]["card"]["button"]["label"] == "运行"
    assert {"text": "已有 6 张预览", "muted": False} in state["steps"][4]["card"]["facts"]
    assert open_project(session.project_dir).project.workflow.status(5) is Status.NOT_DONE


def test_closing_during_a_rerun_resets_the_step_and_reopening_shows_it(rig):
    session = rig.session
    project_dir = session.project_dir
    previews = project_dir / "preview"
    previews.mkdir(exist_ok=True)
    for n in range(10):
        guard.write_bytes(previews / f"{n:04d}.jpg", b"x")
    for step in (1, 2, 3, 4, 5):
        session.project.workflow.complete(step)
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
    assert state["steps"][4]["state"] == "可用"
    assert {"text": "已有 6 张预览", "muted": False} in state["steps"][4]["card"]["facts"]
    assert open_project(project_dir).project.workflow.status(5) is Status.NOT_DONE


def test_step_three_opens_the_same_project_twice(made, tmp_path, monkeypatch):
    from lapse import ui_session

    footage, _ = made
    cli, app = Path("/opt/lc/cli"), Path("/opt/lc/app")
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(cli))
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(app))
    frames = [type("M", (), {"path": footage / n}) for n in ("a.ARW", "b.ARW")]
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
        calls.append(args[0] if args[0] == app else args[4])
        if args[0] == app:
            return subprocess.CompletedProcess(args, 0, b"", b"")
        result = {"autoWrite": False} if args[4] == "library.xmpPreferences" else {}
        if args[4] == "library.import":
            result = imports.pop(0)
        out = json.dumps({"ok": True, "result": result}) + "\n"
        return subprocess.CompletedProcess(args, 0, out.encode(), b"")

    monkeypatch.setattr(ui_session.guard, "run", fake_run)
    context = type(
        "Context", (), {"cancelled": lambda self: False, "publish": lambda self, p: None}
    )()
    job = ui_session.StepJob(3, footage, tmp_path / "proj", None, ("a.ARW", "b.ARW"))
    ui_session.run_job(job, context)
    first = list(calls)
    calls.clear()
    ui_session.run_job(job, context)
    assert first.count("develop.reset") == 1 and first[-1] == app
    assert calls.count("library.import") == 1 and "develop.reset" not in calls
    assert calls[-1] == app


def test_cancelled_or_closed_step_three_stays_completed(rig):
    session = rig.session
    project_dir = session.project_dir
    for step in (1, 2, 3):
        session.project.workflow.complete(step)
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
    assert "正在运行" in session.notice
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
    assert session.notice == "步骤 1 失败：boom"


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
    assert rig.session.notice == "步骤 1 失败：boom"
    rig.session.close()
    rig.scheduler.shutdown()
