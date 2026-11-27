"""UI-R11, UI-R13, PRJ-R7: the recent list and the open flow, with no Qt."""

import copy
import json
import math
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from lapse import guard, lock, recent
from lapse.core.workflow import Change, Status
from lapse.headless import RunCancelledError
from lapse.lightcraft import LightCraftConfig
from lapse.project import create, open_project, save
from lapse.tasks import QueueDispatcher, TaskScheduler
from lapse.ui_session import OPENER_NAMES, Session
from lapse.ui_state import build_state, state_json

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


def test_cancelled_rerun_marks_finished_downstream_steps_and_survives_reopening(rig):
    session = rig.session
    for step in (1, 2, 3, 4, 5, 6, 7):
        session.project.workflow.complete(step)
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
        assert steps[4]["state"] == "可用"
        for step in (steps[5], steps[6]):
            assert (step["state"], step["detail"]) == ("过期", "视觉预览没有跑完")


def test_cancelled_step_3_changes_nothing_downstream(rig):
    session = rig.session
    for step in (1, 2, 3, 4, 5, 6, 7):
        session.project.workflow.complete(step)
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
    controls = {
        c["key"]: c["value"]
        for n in (4, 6)
        for c in session.state(CONFIG)["steps"][n - 1]["card"]["controls"]
    }
    assert controls == {
        "level_enabled": True,
        "level_strength": 100.0,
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
    assert state["steps"][3]["card"]["button"]["label"] == "重跑"
    assert all(state["steps"][n]["card"]["button"] is None for n in (4, 5))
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
    assert session.project.level.strength == 100.0 and "disk full" in session.notice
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
    assert listing(session.project_dir) == before
    assert "步骤 5" in session.notice
    state = session.state(CONFIG)
    assert all(c["disabled"] for n in (3, 5) for c in state["steps"][n]["card"]["controls"])
    assert state["steps"][3]["card"]["lock_tip"]
    rig.release.set()
    rig.settle()
    assert session.notice is None
    assert session.state(CONFIG)["steps"][3]["card"]["lock_tip"] is None
    assert session.set_level_strength(50)
    assert open_project(session.project_dir).project.level.strength == 50.0
    assert session.project.level.strength == 50.0


def test_scores_are_computed_when_step_five_is_done_and_drive_the_advice(made, tmp_path):
    write_frames(made[1], [f"F{i}.ARW" for i in range(4)])
    seen = []

    def score_fn(project_dir, files, radius):
        seen.append((files, radius))
        return [0.01, 0.05, 0.02, 0.06]

    session = Session(tmp_path / "recent.json", score_fn=score_fn)
    assert session.open_dir(made[1])
    assert seen == [] and session.state(CONFIG)["steps"][5]["advice"] is None
    done_project(session, (5,))
    session.close()
    assert session.open_dir(made[1])
    assert seen == [(["F0.ARW", "F1.ARW", "F2.ARW", "F3.ARW"], 7)]
    step = session.state(CONFIG)["steps"][5]
    assert step["state"] == "可用" and step["advice"]["frames"] == [1, 3]
    assert session.set_deflicker_radius(9)
    assert seen[-1][1] == 9
    assert session.set_deflicker_threshold(0.06)
    assert session.state(CONFIG)["steps"][5]["state"] == "不需要"


def test_scores_are_computed_on_the_preview_lane_and_a_stale_result_is_dropped(made, tmp_path):
    write_frames(made[1], ["F0.ARW"])
    gate = threading.Event()

    def score_fn(project_dir, files, radius):
        gate.wait(5)
        return [0.5] if radius == 7 else [0.01]

    dispatcher = QueueDispatcher()
    scheduler = TaskScheduler(dispatcher)
    session = Session(tmp_path / "recent.json", scheduler, score_fn=score_fn)
    try:
        assert session.open_dir(made[1])
        session.project.workflow.complete(5)
        session._refresh_scores()
        session.project.deflicker.radius = 9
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


def test_score_job_returns_none_when_a_preview_is_missing(tmp_path):
    from lapse.ui_session import score_job

    assert score_job(tmp_path, ["A.ARW"], 7) is None


def test_scores_follow_the_project_order_not_the_name_order(made, tmp_path):
    """A counter rolling over 9999 -> 0001: the files are scored as shot, not as sorted."""
    shot = ["DSC09998.ARW", "DSC09999.ARW", "DSC00001.ARW", "DSC00002.ARW"]
    for name in sorted(shot):
        (made[0] / name).write_bytes(b"x")
    write_frames(made[1], shot, first=10)
    seen = []

    def score_fn(project_dir, files, radius):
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
        assert "0.005 到 0.2 之间的数" in session.notice
    assert (session.project_dir / "project.json").read_bytes() == before
    slider = session.state(CONFIG)["steps"][5]["card"]["controls"][0]
    assert slider["key"] == "threshold" and slider["max"] == 0.2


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
    assert state["stale_pill"] is None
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
    assert saved.workflow.inputs[Change.DEFLICKER_PARAMS] == (7, 100.0)
    assert saved.workflow.steps[6].basis[Change.DEFLICKER_PARAMS] == (7, 100.0)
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


def write_cache(project_dir, n=60, lum_nan=(), no_shutter=()):
    """A step 1 `cache/frames.csv`: 2 s cadence with one gap after frame 4, so 0-4 are stray."""
    rows = ["index,file,capture_time,shutter_s,aperture,iso,program,model,lum_ev"]
    seconds = 0
    for i in range(n):
        seconds += 600 if i == 5 else 2
        stamp = (datetime(2025, 1, 1, 10) + timedelta(seconds=seconds)).isoformat(
            timespec="milliseconds"
        )
        shutter = "" if i in no_shutter else "0.01"
        lum = "nan" if i in lum_nan else repr(0.5 + i / 100)
        rows.append(f"{i},F{i:04d}.ARW,{stamp},{shutter},8.0,100,M,cam,{lum}")
    (project_dir / "cache").mkdir(exist_ok=True)
    (project_dir / "cache" / "frames.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")


def write_graded(project_dir, first, last, keys=()):
    rows = ["position,file,lum,corr,exposure,temperature,tint,is_keyframe"]
    for i in range(first, last + 1):
        flag = "true" if i in keys else "false"
        rows.append(f"{i},F{i:04d}.ARW,{0.5 + i / 100!r},0.05,0.0,5000,0,{flag}")
    (project_dir / "frames.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")


def table_session(made, tmp_path, clip=(17, 59), **kwargs):
    session = Session(tmp_path / "recent.json", **kwargs)
    assert session.open_dir(made[1])
    session.project.clip_range = clip
    save(session.project_dir, session.project)
    session._reload_table()
    return session


def table_of(session):
    return session.state(CONFIG)["project"]["table"]


def test_table_after_step_one_has_only_the_cached_values(made, tmp_path):
    write_cache(made[1])
    table = table_of(table_session(made, tmp_path))
    assert table["rows"] == 43 and table["frames"][0] == 17 and table["cells"]["index"][0] == "0017"
    first = {k: v[0] for k, v in table["cells"].items()}
    assert (
        first["file"] == "F0017.ARW" and first["shutter"] == "1/100" and first["aperture"] == "f/8"
    )
    assert first["time"] == "10:10:34" and first["iso"] == "100" and first["raw"] == "+0.67"
    assert first["correction"] is first["key"] is first["rendered"] is first["score"] is None


def test_table_after_step_four_adds_correction_and_key_frames(made, tmp_path):
    write_cache(made[1])
    write_graded(made[1], 17, 59, keys={17, 40})
    table = table_of(table_session(made, tmp_path))
    assert table["cells"]["correction"][0] == "+0.05"
    assert table["cells"]["key"][0] == "◆" and table["cells"]["key"][1] == ""
    assert table["frames"].index(40) == 23 and table["cells"]["key"][23] == "◆"


def test_table_has_no_rows_before_step_one_or_without_a_clip_range(made, tmp_path):
    session = table_session(made, tmp_path)
    assert table_of(session)["rows"] == 0
    write_cache(made[1])
    session.project.clip_range = None
    session._reload_table()
    assert table_of(session)["rows"] == 0


def test_table_marks(made, tmp_path):
    write_cache(made[1], lum_nan={30})
    table = table_of(table_session(made, tmp_path, clip=(0, 59)))
    marks = table["marks"]
    assert all("疑似乱帧" in marks[i] for i in range(5)) and not any(marks[i] for i in range(7, 30))
    assert marks[5] == ["断档"] and marks[30] == ["补值"] and marks[31] == []
    assert table["cells"]["raw"][30] is None


def test_table_without_timing_has_no_stray_or_gap_marks_but_marks_missing_exposure(made, tmp_path):
    write_cache(made[1], no_shutter={40})
    table = table_of(table_session(made, tmp_path, clip=(0, 59)))
    assert table["marks"][40] == ["补值"] and table["cells"]["shutter"][40] is None
    assert not any(m for i, m in enumerate(table["marks"]) if i != 40)


def test_table_scores_rendered_and_over_rows(made, tmp_path):
    write_cache(made[1])
    write_graded(made[1], 17, 59)
    names = [f"F{i:04d}.ARW" for i in range(17, 60)]
    scores = [0.01] * 43
    scores[3] = scores[10] = 0.5
    session = table_session(
        made,
        tmp_path,
        score_fn=lambda *_: scores,
        rendered_fn=lambda d, files: [1.5 if f == names[0] else math.nan for f in files],
    )
    done_project(session, (4, 5))
    session._refresh_scores()
    table = table_of(session)
    assert table["over"] == [3, 10]
    assert table["cells"]["score"][3] == "0.5000" and table["cells"]["rendered"][0] == "1.50"
    assert table["cells"]["rendered"][1] is None
    advice = session.state(CONFIG)["steps"][5]["advice"]
    assert [table["frames"][i] for i in table["over"]] == advice["frames"]


def test_set_frame_reuses_the_table_and_reads_no_file(made, tmp_path, monkeypatch):
    write_cache(made[1])
    session = table_session(made, tmp_path)
    (made[0] / "A.ARW").write_bytes(b"")
    first = table_of(session)
    calls = []
    monkeypatch.setattr("lapse.ui_session.read_table", lambda *a: calls.append(a))
    monkeypatch.setattr("lapse.ui_session.frames_rows", lambda *a: calls.append(a))
    for n in (0, 0, 0):
        assert session.set_frame(n)
        state = session.state(CONFIG)
        assert state["project"]["frame"] == n and state["project"]["table"] is first
    assert calls == []


def test_the_table_is_rebuilt_when_a_step_ends(made, tmp_path):
    write_cache(made[1])
    session = table_session(made, tmp_path)
    before = table_of(session)
    assert before["cells"]["correction"][0] is None
    write_graded(made[1], 17, 59)
    session._end()
    after = table_of(session)
    assert after is not before and after["cells"]["correction"][0] == "+0.05"


def test_2000_frames_stay_under_300_kb(made, tmp_path):
    write_cache(made[1], n=2000)
    write_graded(made[1], 0, 1999)
    session = table_session(made, tmp_path, clip=(0, 1999))
    done_project(session, (4, 5))
    session.scores = [0.0123] * 2000
    session.frame_numbers = list(range(2000))
    session.rendered = {i: 1.23 for i in range(2000)}
    session._table = None
    assert table_of(session)["rows"] == 2000
    assert len(state_json(session.state(CONFIG))) < 300_000
