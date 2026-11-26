"""UI-R11, UI-R13, PRJ-R7: the recent list and the open flow, with no Qt."""

import json
import os
import subprocess
import sys

import pytest

from lapse import guard, lock, recent
from lapse.lightcraft import LightCraftConfig
from lapse.project import create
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
