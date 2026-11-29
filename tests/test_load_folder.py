"""SEQ-R12, SEQ-AC24 (up to a running step 5 refusing the change): the folder load flow, no Qt."""

import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from lapse import guard, lock
from lapse.core.project import Project
from lapse.core.workflow import Status
from lapse.lightcraft import LightCraftConfig
from lapse.project import PROJECT_FILE, read_project, save
from lapse.sequence_cache import load_cache
from lapse.tasks import QueueDispatcher, TaskScheduler, TaskState
from lapse.ui_session import Session
from tests.test_sequence_cache import Stub

CONFIG = LightCraftConfig(cli=None, app=None, missing=())


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


def reader(path):
    i = int(Path(path).stem[1:])
    when = datetime(2026, 1, 1) + timedelta(seconds=5 * i)
    return {
        "EXIF DateTimeOriginal": when.strftime("%Y:%m:%d %H:%M:%S"),
        "EXIF ExposureTime": "1/2",
        "EXIF FNumber": "8",
        "EXIF ISOSpeedRatings": "100",
        "EXIF ExposureProgram": "Manual",
        "Image Model": "ILCE",
    }


def make_folder(tmp_path, name, n):
    folder = tmp_path / name
    folder.mkdir()
    for i in range(n):
        (folder / f"F{i:03d}.ARW").write_bytes(b"")
    return folder


class Rig:
    def __init__(self, tmp_path, decoder=None, work=None, quick=None):
        self.dispatcher = QueueDispatcher()
        self.scheduler = TaskScheduler(self.dispatcher)
        self.decoder = decoder or Stub()
        self.session = Session(
            tmp_path / "recent.json",
            self.scheduler,
            work or self.work,
            lambda: CONFIG,
            reader=reader,
            decoder=self.decoder,
            quick_preview=quick or (lambda path: None),
        )
        self.release = threading.Event()
        self.jobs = []

    def work(self, job, context):
        self.jobs.append(job)
        while not self.release.is_set():
            time.sleep(0.01)

    def settle(self):
        deadline = time.monotonic() + 10
        while self.session.running is not None and time.monotonic() < deadline:
            self.dispatcher.drain()
            time.sleep(0.01)
        self.dispatcher.drain()
        assert self.session.running is None

    def drain_until(self, condition):
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            self.dispatcher.drain()
            time.sleep(0.01)
        self.dispatcher.drain()
        assert condition()


@pytest.fixture
def rig(tmp_path):
    rig = Rig(tmp_path)
    yield rig
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


def tree(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


def test_load_starts_metering_by_itself(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 5)
    session = rig.session
    assert session.load_folder(folder)
    assert session.running == 1
    rig.settle()
    assert rig.decoder.calls == 5
    assert rig.jobs == []
    project = read_project(folder / ".lapse")
    assert project.workflow.status(1) is Status.DONE
    assert project.clip_range is not None
    assert session.project.workflow.status(1) is Status.DONE
    assert [(e["path"], e["count"]) for e in session.recent] == [(str(folder.resolve()), 5)]
    session.close()
    assert not (folder / ".lapse" / lock.LOCK_FILE).exists()


def test_refuses_a_folder_without_arw_files(rig, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert not rig.session.load_folder(empty)
    assert rig.session.notice["title"] == "没有载入"
    assert not rig.session.load_folder(tmp_path / "missing")
    assert rig.session.project is None and tree(empty) == []


def test_loading_the_open_folder_again_is_a_no_op(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 3)
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.session.load_folder(folder)
    assert rig.session.running is None and rig.decoder.calls == 3


def test_nothing_is_written_before_the_first_write(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 4)
    seen = []
    real = lock.acquire

    def spy(project_dir, opener):
        seen.append(tree(folder))
        real(project_dir, opener)

    monkeypatch.setattr(lock, "acquire", spy)
    before = tree(folder)
    assert rig.session.load_folder(folder)
    assert tree(folder) == before  # the call itself writes nothing
    rig.settle()
    assert seen == [before]
    assert rig.session.loaded is not None and len(rig.session.loaded.frames) == 4
    assert (folder / ".lapse" / PROJECT_FILE).is_file()


def test_state_works_before_anything_is_on_disk(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 3)
    hold, reached = threading.Event(), threading.Event()
    real = lock.acquire

    def gated(project_dir, opener):
        reached.set()
        assert hold.wait(10)
        real(project_dir, opener)

    monkeypatch.setattr(lock, "acquire", gated)
    try:
        assert rig.session.load_folder(folder)
        assert reached.wait(10)  # the task waits before its first write
        state = rig.session.state(CONFIG)
        assert state["project"] is not None
        assert not (folder / ".lapse").exists()
    finally:
        hold.set()
    rig.settle()


def test_project_saved_meanwhile_is_kept(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 4)
    data = folder / ".lapse"
    hold, reached = threading.Event(), threading.Event()
    real = lock.acquire

    def gated(project_dir, opener):
        reached.set()
        assert hold.wait(10)
        real(project_dir, opener)

    monkeypatch.setattr(lock, "acquire", gated)
    assert rig.session.load_folder(folder)
    assert reached.wait(10)
    guard.init([folder])
    other = Project(footage=folder.resolve())
    other.clip_range = (1, 2)
    save(data, other)  # what `lapse run` saved while the UI sat idle
    hold.set()
    rig.settle()
    assert read_project(data).clip_range == (1, 2)
    assert read_project(data).workflow.status(1) is Status.DONE


def test_live_lock_holder_stops_the_load(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 3)

    def held(project_dir, opener):
        raise lock.ProjectLocked(4242, "cli")

    monkeypatch.setattr(lock, "acquire", held)
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.decoder.calls == 0
    assert rig.session.running is None
    assert len(rig.session.loaded.frames) == 3
    assert "命令行" in rig.session.notice["text"] and "4242" in rig.session.notice["text"]
    assert not (folder / ".lapse").exists()


def test_resume_decodes_only_the_missing_frames(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 5)
    first = Rig(tmp_path, decoder=Stub())

    def stop(n):
        if n == 3:
            first.session.cancel_step(1)

    first.decoder.on_call = stop
    first.decoder.sleep = 0.0
    try:
        assert first.session.load_folder(folder)
        first.settle()
    finally:
        first.session.close()
        first.scheduler.shutdown()
    done = len(load_cache(folder / ".lapse"))
    assert 0 < done < 5
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.decoder.calls == 5 - done
    assert read_project(folder / ".lapse").workflow.status(1) is Status.DONE


def test_a_done_folder_starts_no_task(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 3)
    assert rig.session.load_folder(folder)
    rig.settle()
    rig.session.close()
    calls = rig.decoder.calls
    assert rig.session.load_folder(folder)
    assert rig.session.running is None
    assert rig.decoder.calls == calls


def test_stop_then_change_folder_and_continue(tmp_path):
    reached, hold = threading.Event(), threading.Event()
    stub = Stub()

    def block(n):
        if n == 2:
            reached.set()
            assert hold.wait(10)

    stub.on_call = block
    rig = Rig(tmp_path, decoder=stub)
    a = make_folder(tmp_path, "a", 6)
    b = make_folder(tmp_path, "b", 3)
    try:
        assert rig.session.load_folder(a)
        assert reached.wait(10)
        task = rig.session._task
        assert rig.session.cancel_step(1)
        hold.set()
        rig.settle()
        assert 1 in rig.session.cancelled
        assert rig.session.load_folder(b)
        assert task.state is not TaskState.RUNNING
        measured = load_cache(a / ".lapse")
        assert 0 < len(measured) < 6
        assert not (a / ".lapse" / lock.LOCK_FILE).exists()
        assert rig.session.project.footage == b.resolve()
        assert rig.session.running == 1
        rig.settle()
        assert read_project(b / ".lapse").workflow.status(1) is Status.DONE
        before = stub.calls
        assert rig.session.load_folder(a)
        rig.settle()
        assert stub.calls - before == 6 - len(measured)
        assert read_project(a / ".lapse").workflow.status(1) is Status.DONE
    finally:
        hold.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_change_while_step_1_runs_stops_it(tmp_path):
    reached, hold = threading.Event(), threading.Event()
    stub = Stub(on_call=lambda n: (reached.set(), hold.wait(10)) if n == 1 else None)
    rig = Rig(tmp_path, decoder=stub)
    a = make_folder(tmp_path, "a", 4)
    b = make_folder(tmp_path, "b", 2)
    try:
        assert rig.session.load_folder(a)
        assert reached.wait(10)
        task = rig.session._task
        threading.Timer(0.1, hold.set).start()
        assert rig.session.load_folder(b)
        task.wait()
        assert rig.session.project.footage == b.resolve()
        assert not (a / ".lapse" / lock.LOCK_FILE).exists()
        assert rig.session.running == 1
        rig.settle()
        assert read_project(b / ".lapse").workflow.status(1) is Status.DONE
    finally:
        hold.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_another_step_refuses_the_change(rig, tmp_path):
    a = make_folder(tmp_path, "a", 2)
    b = make_folder(tmp_path, "b", 2)
    assert rig.session.load_folder(a)
    rig.settle()
    assert rig.session.run_step(5)
    task = rig.session._task
    assert not rig.session.load_folder(b)
    assert "步骤 5" in rig.session.notice["text"]
    assert rig.session.notice["title"]
    assert rig.session.running == 5 and rig.session._task is task
    assert rig.session.project.footage == a.resolve()
    rig.release.set()
    rig.settle()
    assert rig.session.load_folder(b)
    assert rig.session.project.footage == b.resolve()


def test_quick_preview_until_the_browse_image_exists(tmp_path):
    shown = np.full((8, 8, 3), 90, np.uint8)
    reached, hold = threading.Event(), threading.Event()
    stub = Stub(on_call=lambda n: (reached.set(), hold.wait(10)) if n == 1 else None)
    rig = Rig(tmp_path, decoder=stub, quick=lambda path: shown)
    folder = make_folder(tmp_path, "a", 3)
    try:
        assert rig.session.load_folder(folder)
        assert reached.wait(10)
        rig.drain_until(lambda: rig.session.loaded is not None)
        monitor = rig.session.monitor_input()
        assert monitor.available["browse"] and monitor.image.startswith("data:image/jpeg")
        hold.set()
        rig.settle()
        before = tree(folder)
        monitor = rig.session.monitor_input()
        assert monitor.image.startswith("file:") and "browse" in monitor.image
        assert tree(folder) == before
    finally:
        hold.set()
        rig.session.close()
        rig.scheduler.shutdown()
