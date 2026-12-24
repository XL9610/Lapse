"""SEQ-R12, SEQ-AC24 (up to a running step 5 refusing the change): the folder load flow, no Qt."""

import copy
import errno
import json
import math
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from lapse import guard, lock, sequence_cache, ui_session
from lapse import project as lapse_project
from lapse.browse import make_browse_grid
from lapse.core.frames import load_folder
from lapse.core.meter import align_region, region_lum
from lapse.core.project import Project
from lapse.core.workflow import Status
from lapse.lightcraft import LightCraftConfig
from lapse.project import PROJECT_FILE, read_project, save
from lapse.sequence_cache import CacheDiff, NeedsRemeter, compare_cache, effective_lum, load_cache
from lapse.step1 import detect_step1, run_step1
from lapse.tasks import QueueDispatcher, TaskScheduler, TaskState
from lapse.ui_session import Session, changed_notice, unwritable
from tests.test_frames import tiny_arw
from tests.test_sequence_cache import Stub, make_frames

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


def test_a_downloaded_lapse_cannot_send_the_window_to_another_folder(rig, tmp_path):
    """PRJ-AC11: the `footage` key in a photo folder's own `.lapse` is ignored: the window works on
    the folder the user opened, and its photos stay write-protected."""
    downloaded, victim = (make_folder(tmp_path, name, 3) for name in ("downloaded", "victim"))
    guard.init([downloaded])
    save(downloaded / ".lapse", Project(footage=downloaded))
    path = downloaded / ".lapse" / PROJECT_FILE
    data = json.loads(path.read_text(encoding="utf-8")) | {"footage": str(victim)}
    path.write_text(json.dumps(data), encoding="utf-8")
    opened = []
    real = rig.session.decoder
    rig.session.decoder = lambda p: (opened.append(Path(p).parent.name), real(p))[1]
    assert rig.session.load_folder(downloaded)
    rig.settle()
    assert rig.session.project.footage == downloaded.resolve()
    assert read_project(downloaded / ".lapse").footage == downloaded.resolve()
    assert set(opened) == {"downloaded"} and tree(victim) == ["F000.ARW", "F001.ARW", "F002.ARW"]
    with pytest.raises(guard.FootageWriteError):
        guard.check_write(downloaded / "F000.ARW")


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
    reached, hold = threading.Event(), threading.Event()
    real = lock.acquire

    def spy(project_dir, opener):
        seen.append(tree(folder))
        reached.set()
        assert hold.wait(10)
        real(project_dir, opener)

    monkeypatch.setattr(lock, "acquire", spy)
    before = tree(folder)
    try:
        assert rig.session.load_folder(folder)
        assert reached.wait(10)  # the task waits before its first write
        assert tree(folder) == before  # the call and the task so far wrote nothing
    finally:
        hold.set()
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


@contextmanager
def live_holder(folder, opener="cli"):
    """A real lock file in ``folder``'s `.lapse` held by a live child process; yields its pid."""
    data = folder / ".lapse"
    data.mkdir(exist_ok=True)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        (data / lock.LOCK_FILE).write_text(
            json.dumps({"pid": child.pid, "opener": opener}), encoding="utf-8"
        )
        yield child.pid
    finally:
        child.kill()
        child.wait()


def test_live_lock_holder_stops_the_load(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 3)
    with live_holder(folder) as pid:
        before = project_files(folder)
        listing = tree(folder)
        assert rig.session.load_folder(folder)
        rig.settle()
        assert rig.decoder.calls == 0
        assert rig.session.running is None
        assert len(rig.session.loaded.frames) == 3
        assert rig.session.notice == {
            "title": "文件夹被占用",
            "text": f"这个文件夹正被 命令行 使用（进程 {pid}），现在只能浏览",
        }
        assert rig.session.held == (pid, "命令行")
        assert len(rig.session.state(CONFIG)["project"]["table"]["frames"]) == 3
        assert tree(folder) == listing
        assert project_files(folder) == before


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


@pytest.mark.xfail(
    strict=True, raises=FileNotFoundError, reason="project.json is written only when step 1 ends"
)
def test_a_stopped_first_metering_leaves_a_project_file(tmp_path):
    """PRJ-AC11: `.lapse` has `project.json` once the first metered frame is saved."""
    stub, reached, hold = held_after(1)
    rig = Rig(tmp_path, decoder=stub)
    folder = make_folder(tmp_path, "a", 30)
    try:
        assert rig.session.load_folder(folder)
        assert reached.wait(10)
        assert rig.session.cancel_step(1)
        hold.set()
        rig.settle()
        assert load_cache(folder / ".lapse")
        text = (folder / ".lapse" / PROJECT_FILE).read_text(encoding="utf-8")
        assert "footage" not in json.loads(text)
    finally:
        hold.set()
        rig.session.close()
        rig.scheduler.shutdown()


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
        cancel_asked, still_running = threading.Event(), []
        real_cancel = task.cancel

        def cancel():
            real_cancel()
            cancel_asked.set()

        task.cancel = cancel

        def release():  # only once load_folder(b) has asked the old task to stop
            assert cancel_asked.wait(10)
            still_running.append(task.state is TaskState.RUNNING)
            hold.set()

        helper = threading.Thread(target=release)
        helper.start()
        assert rig.session.load_folder(b)
        helper.join(10)
        assert still_running == [True]  # it was held until the helper released it
        assert hold.is_set() and task.state is not TaskState.RUNNING
        assert not (a / ".lapse" / lock.LOCK_FILE).exists()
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


STAMP_NS = 10**18


def put(folder, *ids, size=0):
    """Photos F<id>.ARW with a fixed modification time (never the clock's)."""
    for i in ids:
        path = folder / f"F{i:03d}.ARW"
        path.write_bytes(b"x" * size)
        os.utime(path, ns=(STAMP_NS + i * 10**9, STAMP_NS + i * 10**9))


def done_folder(rig, tmp_path, ids, edit=None):
    """Load a folder of photos ``ids`` to the end, close it, apply ``edit(project)`` to it."""
    folder = tmp_path / "a"
    folder.mkdir()
    put(folder, *ids)
    assert rig.session.load_folder(folder)
    rig.settle()
    rig.session.close()
    if edit is not None:
        project = read_project(folder / ".lapse")
        edit(project)
        save(folder / ".lapse", project)
    return folder


def mark_done(project):
    for step in (4, 5, 6):
        project.workflow.complete(step)


def project_files(folder):
    return {
        str(p.relative_to(folder)): (p.stat().st_size, p.stat().st_mtime_ns, p.read_bytes())
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name != "recent.json"
    }


def test_added_and_removed_photos_decode_only_the_new_ones(rig, tmp_path):
    folder = done_folder(rig, tmp_path, range(6))
    data = folder / ".lapse"
    old_grid = np.load(data / "cache" / "meter_grid.npy")
    calls = rig.decoder.calls
    (folder / "F002.ARW").unlink()
    put(folder, 6, 7)
    assert rig.session.load_folder(folder)
    assert rig.session.running == 1
    rig.settle()
    assert rig.decoder.calls == calls + 2
    assert rig.session.notice["title"] == "照片有变化"
    assert rig.session.notice["text"].startswith(
        "这个文件夹里的照片和上次不一样了：多了 2 张，少了 1 张"
    )
    assert "F002.ARW" not in load_cache(data)
    names = list(load_cache(data))
    grid = np.load(data / "cache" / "meter_grid.npy")
    assert len(names) == 7 and grid.shape[0] == 7
    old = {f"F{i:03d}.ARW": old_grid[i] for i in range(6)}
    for i, name in enumerate(names):
        if name in old:
            assert np.array_equal(grid[i], old[name])
    assert read_project(data).workflow.status(1) is Status.DONE
    assert (data / "cache" / "browse" / "F002.jpg").is_file()


def test_the_load_writes_the_camera_white_balance_record(rig, tmp_path):
    """SEQ-R14: the window's load stores each frame's camera white balance with the metering."""
    folder = done_folder(rig, tmp_path, range(6))
    wb = np.load(folder / ".lapse" / "cache" / "camera_wb.npy")
    assert wb.shape == (6, 3)
    assert (wb == [2.0, 1.0, 1.5]).all()
    assert rig.decoder.calls == 6


def test_key_frame_of_a_removed_photo_is_dropped_and_named(rig, tmp_path):
    def edit(project):
        project.keyframes = {"F002.ARW": {"a": 1}, "F004.ARW": {"b": [2, 3]}}

    folder = done_folder(rig, tmp_path, range(6), edit)
    (folder / "F002.ARW").unlink()
    assert rig.session.load_folder(folder)
    rig.settle()
    assert read_project(folder / ".lapse").keyframes == {"F004.ARW": {"b": [2, 3]}}
    assert "关键帧 F002.ARW 的照片不在了，已移除。" in rig.session.notice["text"]


def test_steps_4_to_6_are_stale_and_stay_so_after_a_stop_and_resume(tmp_path):
    folder_rig = Rig(tmp_path)
    folder = done_folder(folder_rig, tmp_path, range(6), mark_done)
    folder_rig.scheduler.shutdown()
    reached, hold = threading.Event(), threading.Event()
    stub = Stub()

    def block(n):
        if n == 2:
            reached.set()
            assert hold.wait(10)

    stub.on_call = block
    rig = Rig(tmp_path, decoder=stub)
    try:
        put(folder, 6, 7, 8)
        assert rig.session.load_folder(folder)
        assert reached.wait(10)
        saved = read_project(folder / ".lapse")
        assert saved.workflow.status(1) is not Status.DONE
        assert all(saved.workflow.is_stale(s) for s in (4, 5, 6))
        rig.session.cancel_step(1)
        hold.set()
        rig.settle()
        rig.session.close()
        assert rig.session.load_folder(folder)
        rig.settle()
        project = read_project(folder / ".lapse")
        assert project.workflow.status(1) is Status.DONE
        assert all(project.workflow.is_stale(s) for s in (4, 5, 6))
    finally:
        hold.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_a_change_with_no_later_step_done_marks_nothing(rig, tmp_path):
    folder = done_folder(rig, tmp_path, range(4))
    put(folder, 4)
    assert rig.session.load_folder(folder)
    rig.settle()
    project = read_project(folder / ".lapse")
    assert not any(project.workflow.is_stale(s) for s in (4, 5, 6))
    assert project.workflow.status(1) is Status.DONE


def test_the_range_follows_its_photos_by_name(rig, tmp_path):
    folder = tmp_path / "a"
    folder.mkdir()
    put(folder, *range(1, 7))
    assert rig.session.load_folder(folder)
    rig.settle()
    rig.session.close()
    project = read_project(folder / ".lapse")
    project.clip_range = (2, 4)  # F003 and F005 of F001..F006
    save(folder / ".lapse", project)
    put(folder, 0)  # one photo before the in point: the indices shift by one
    assert rig.session.load_folder(folder)
    rig.settle()
    assert read_project(folder / ".lapse").clip_range == (3, 5)
    assert "剪辑范围" not in rig.session.notice["text"]


def test_a_removed_in_point_gives_the_suggested_range(rig, tmp_path):
    folder = done_folder(rig, tmp_path, range(8))
    project = read_project(folder / ".lapse")
    project.clip_range = (2, 5)
    save(folder / ".lapse", project)
    (folder / "F002.ARW").unlink()
    assert rig.session.load_folder(folder)
    rig.settle()
    stored = read_project(folder / ".lapse").clip_range
    suggested = detect_step1(load_folder(folder, reader).frames)[2]
    assert stored == suggested
    assert (
        f"原来的剪辑范围有一端的照片不在了，已改为建议范围 {stored[0]}–{stored[1]}。"
        in rig.session.notice["text"]
    )


def test_a_replaced_photo_is_decoded_once_and_counted_apart(rig, tmp_path):
    folder = done_folder(rig, tmp_path, range(5), mark_done)
    calls = rig.decoder.calls
    put(folder, 3, size=7)
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.decoder.calls == calls + 1
    assert rig.session.notice["text"].startswith(
        "这个文件夹里的照片和上次不一样了：多了 0 张，少了 0 张，换了 1 张"
    )
    project = read_project(folder / ".lapse")
    assert all(project.workflow.is_stale(s) for s in (4, 5, 6))
    assert len(load_cache(folder / ".lapse")) == 5


def test_an_unchanged_folder_writes_and_decodes_nothing(rig, tmp_path):
    folder = done_folder(rig, tmp_path, range(4))
    before = project_files(folder / ".lapse")
    calls = rig.decoder.calls
    assert rig.session.load_folder(folder)
    assert rig.session.running is None
    assert rig.decoder.calls == calls
    assert rig.session.notice is None
    assert project_files(folder / ".lapse") == before


def test_a_live_lock_holder_stops_a_changed_load_before_any_write(rig, tmp_path, monkeypatch):
    folder = done_folder(rig, tmp_path, range(4), mark_done)
    put(folder, 4)
    seen = []
    for name in ("compare_cache", "reconcile_project"):
        monkeypatch.setattr(ui_session, name, lambda *a, _n=name, **k: seen.append(_n))
    with live_holder(folder) as pid:
        before = project_files(folder / ".lapse")
        assert rig.session.load_folder(folder)
        rig.settle()
        assert rig.session.notice["title"] == "文件夹被占用"
        assert str(pid) in rig.session.notice["text"]
        assert project_files(folder / ".lapse") == before
    assert seen == [] and rig.decoder.calls == 4


@pytest.mark.parametrize(
    ("dropped", "text"),
    [
        ([], ""),
        (["F001.ARW"], "关键帧 F001.ARW 的照片不在了，已移除。"),
        (["a", "b", "c", "d", "e"], "关键帧 a、b、c、d、e 的照片不在了，已移除。"),
        (list("abcdefg"), "关键帧 a、b、c、d、e 等共 7 个的照片不在了，已移除。"),
    ],
)
@pytest.mark.parametrize("new_range", [None, (3, 9)])
@pytest.mark.parametrize("replaced", [0, 2])
def test_changed_notice_wording(dropped, text, new_range, replaced):
    diff = CacheDiff(added=["x"] * 2, removed=["y"], replaced=["z"] * replaced)
    notice = changed_notice(diff, new_range, dropped)
    counts = "多了 2 张，少了 1 张" + ("，换了 2 张" if replaced else "")
    expected = f"这个文件夹里的照片和上次不一样了：{counts}。"
    if new_range:
        expected += "原来的剪辑范围有一端的照片不在了，已改为建议范围 3–9。"
    assert notice == {"title": "照片有变化", "text": expected + text}


# --- browse-only: a folder that cannot be written (PRJ-R9) ---

BROWSE_NOTICE = {
    "title": "只能浏览",
    "text": "这个文件夹不能写入，只能浏览。把照片拷到硬盘上再处理",
}
REASON = "这个文件夹不能写入，只能浏览"
WRITE_NAMES = (
    "make_dir",
    "make_project_dir",
    "write_text",
    "write_bytes",
    "save_image",
    "save_npy",
    "replace",
    "delete",
    "move",
)


def refuse(monkeypatch, calls, modules, names=WRITE_NAMES):
    """Make the guard-level write primitives of ``modules`` raise `PermissionError` and record
    their names in ``calls``; nothing is changed on disk, so it behaves the same on every OS."""

    def make(name):
        def refused(*args, **kwargs):
            calls.append(name)
            raise PermissionError(13, "read-only")

        return refused

    for module in modules:
        for name in names:
            if hasattr(module, name):
                monkeypatch.setattr(module, name, make(name))


def all_modules():
    return (guard, lock, sequence_cache, lapse_project)


def expected_lum(i):
    return make_browse_grid(Path(f"F{i:03d}.ARW"), None, None, Stub(), write_image=False)[0]


def stat_listing(folder):
    return {
        str(p.relative_to(folder)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in folder.rglob("*")
    }


def test_read_only_folder_is_metered_in_memory(rig, tmp_path, monkeypatch):
    """PRJ-AC11: a folder that cannot be written is metered, with nothing new on disk."""
    folder = make_folder(tmp_path, "a", 4)
    calls = []
    refuse(monkeypatch, calls, all_modules())
    before = tree(folder)
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert tree(folder) == before  # no .lapse, no lapse.lock, no temp file
    assert calls == ["make_project_dir"]  # the one failing attempt, nothing after it
    state = session.state(CONFIG)
    assert state["project"]["browse_only"] is True
    assert state["notice"] == BROWSE_NOTICE
    assert state["steps"][0]["state"] == "已完成"
    assert state["project"]["table"]["rows"] == 4
    assert session._base.lum == pytest.approx([expected_lum(i) for i in range(4)])
    assert session.project.clip_range is not None
    assert state["status_line"] == "只能浏览 · 结果不会保存"
    assert rig.decoder.calls == 4


def test_existing_data_folder_whose_lock_write_fails(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 3)
    data = folder / ".lapse"
    data.mkdir()
    stale = data / "stale.txt"
    stale.write_text("old")
    os.utime(stale, (STAMP_NS // 10**9, STAMP_NS // 10**9))
    before = stat_listing(data)
    calls = []
    refuse(monkeypatch, calls, (lock,), ("create_text",))
    assert rig.session.load_folder(folder)
    rig.settle()
    assert calls == ["create_text"]
    assert stat_listing(data) == before
    assert rig.session.browse_only and rig.session.notice == BROWSE_NOTICE
    assert rig.session.state(CONFIG)["steps"][0]["state"] == "已完成"
    assert rig.decoder.calls == 3


def test_failed_acquire_leaves_no_folder_it_made(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 2)
    refuse(monkeypatch, [], (lock,), ("create_text",))  # the folder is made, the lock is not
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.session.browse_only
    assert not (folder / ".lapse").exists()


def test_failed_acquire_keeps_a_folder_that_was_there(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 2)
    (folder / ".lapse").mkdir()
    refuse(monkeypatch, [], (lock,), ("create_text",))
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.session.browse_only
    assert (folder / ".lapse").is_dir() and list((folder / ".lapse").iterdir()) == []


@pytest.mark.parametrize("failing", ["make_project_dir", "write_text"])
def test_a_write_that_fails_later_keeps_the_metering(rig, tmp_path, monkeypatch, failing):
    folder = make_folder(tmp_path, "a", 5)
    refuse(monkeypatch, [], (sequence_cache,), (failing,))
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert session.browse_only and session.notice == BROWSE_NOTICE
    assert not (folder / ".lapse" / lock.LOCK_FILE).exists()
    assert lock.check(folder / ".lapse") is None
    assert not (folder / ".lapse" / PROJECT_FILE).exists()
    assert rig.decoder.calls == 5  # no second decode
    assert session._base.lum == pytest.approx([expected_lum(i) for i in range(5)])
    assert session.state(CONFIG)["steps"][0]["state"] == "已完成"


def test_a_writable_folder_makes_no_probe_write(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 2)
    calls = []

    def spy(module, name):
        real = getattr(module, name)

        def wrapped(*args, **kwargs):
            calls.append(name)
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, wrapped)

    spy(lock, "make_project_dir")
    spy(lock, "create_text")
    assert rig.session.load_folder(folder)
    assert calls == []  # loading itself writes nothing
    rig.settle()
    assert calls[:2] == ["make_project_dir", "create_text"]
    assert not rig.session.browse_only
    assert rig.session.state(CONFIG)["project"]["browse_only"] is False


def test_browse_only_refuses_every_change(rig, tmp_path, monkeypatch):
    """PRJ-AC11: key frames, settings and every step are refused."""
    folder = make_folder(tmp_path, "a", 4)
    calls = []
    refuse(monkeypatch, calls, all_modules())
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    calls.clear()
    monkeypatch.setattr("lapse.ui_session.export_blocker", lambda *a, **k: None)  # reach the lock
    before = copy.deepcopy(session.project)
    started = len(rig.jobs)
    changes = [
        session.start_export,
        session.add_key,
        session.remove_key,
        lambda: session.set_level_enabled(False),
        lambda: session.set_level_strength(50),
        lambda: session.set_deflicker_threshold(0.05),
        lambda: session.set_deflicker_radius(3),
        lambda: session.set_deflicker_strength(50),
        lambda: session.set_export_size("4K"),
        lambda: session.set_export_fps(30),
        lambda: session.set_export_output(str(tmp_path / "out.mp4")),
        *[lambda n=n: session.run_step(n) for n in range(1, 8)],
    ]
    for change in changes:
        assert change() is False
    assert session.project == before
    assert calls == [] and len(rig.jobs) == started and session.running is None
    assert lock.check(folder / ".lapse") is None
    assert session.notice == BROWSE_NOTICE


def test_browse_only_state(rig, tmp_path, monkeypatch):
    """PRJ-AC11: steps 2 to 7 and the keys say why they are dead."""
    folder = make_folder(tmp_path, "a", 4)
    refuse(monkeypatch, [], all_modules())
    assert rig.session.load_folder(folder)
    rig.settle()
    state = rig.session.state(CONFIG)
    for step in state["steps"][1:]:
        assert step["state"] == "还不能做" and step["dim"] and step["blocked"] == 1
        assert REASON in step["tip"] and step["tip_alert"] is True
        assert step["display"]["text"] == REASON
        assert step["execute"]["enabled"] is False and REASON in step["execute"]["tip"]
    keys = state["project"]["keys"]
    assert keys == {"add": False, "remove": False, "reason": REASON}
    browse = state["project"]["sources"][0]
    assert (browse["name"], browse["state"]) == ("快速预览", "正常")
    assert state["project"]["sources"][1]["state"] == "未生成"
    assert state["status_line"] == "只能浏览 · 结果不会保存"


def test_a_writable_folder_state_has_no_browse_only_marks(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 3)
    assert rig.session.load_folder(folder)
    rig.settle()
    state = rig.session.state(CONFIG)
    assert state["project"]["browse_only"] is False
    assert state["notice"] is None and state["status_line"] != "只能浏览 · 结果不会保存"
    assert state["project"]["sources"][0]["name"] != "快速预览"
    assert all(REASON not in step["tip"] for step in state["steps"])


def test_browse_only_monitor_is_the_quick_preview(tmp_path, monkeypatch):
    shown = np.full((8, 8, 3), 90, np.uint8)
    rig = Rig(tmp_path, quick=lambda path: shown)
    folder = make_folder(tmp_path, "a", 3)
    refuse(monkeypatch, [], all_modules())
    try:
        assert rig.session.load_folder(folder)
        rig.settle()
        monitor = rig.session.monitor_input()
        assert monitor.image.startswith("data:image/jpeg")
        assert not (folder / ".lapse").exists()
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


def test_a_lock_held_by_another_process_is_not_browse_only(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 3)
    with live_holder(folder) as pid:
        assert rig.session.load_folder(folder)
        rig.settle()
        session = rig.session
        assert not session.browse_only and rig.decoder.calls == 0
        assert session.state(CONFIG)["project"]["browse_only"] is False
        assert str(pid) in session.notice["text"] and session.held == (pid, "命令行")


def test_switching_or_closing_drops_the_in_memory_results(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 3)
    other = make_folder(tmp_path, "b", 2)
    with monkeypatch.context() as patched:
        refuse(patched, [], (lock,), ("make_project_dir",))
        assert rig.session.load_folder(folder)
        rig.settle()
        assert rig.session.browse_only and rig.decoder.calls == 3
        assert rig.session.load_folder(other)  # also refused while the patch holds
        rig.settle()
    session = rig.session
    assert session.browse_only is True  # `other` was refused too while the patch held
    session.close()
    assert not session.browse_only and session.notice is None
    assert session._base is None and session._memory is None and session.scores is None
    assert session.load_folder(folder)  # nothing was stored, so it meters again
    rig.settle()
    assert rig.decoder.calls == 3 + 2 + 3 and not session.browse_only
    assert (folder / ".lapse" / PROJECT_FILE).is_file()


def test_a_guard_refusal_is_a_bug_not_a_read_only_folder(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 2)

    def bug(project_dir, opener):
        raise guard.FootageWriteError("inside the footage folder")

    monkeypatch.setattr(lock, "acquire", bug)
    assert rig.session.load_folder(folder)
    rig.settle()
    assert not rig.session.browse_only
    assert rig.session.notice["title"] == "步骤没有完成"


def refuse_with(monkeypatch, module, name, error):
    """Make ``module.name`` raise ``error`` (the same instance each call); nothing else changes."""

    def refused(*args, **kwargs):
        raise error

    monkeypatch.setattr(module, name, refused)


def windows_error(code):
    """A `PermissionError` as Windows makes it: errno EACCES for several winerror codes."""
    error = PermissionError(errno.EACCES, "refused")
    error.winerror = code
    return error


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (PermissionError(errno.EACCES, "x"), True),
        (PermissionError(errno.EPERM, "x"), True),
        (OSError(errno.EROFS, "x"), True),
        (OSError(errno.ENOSPC, "x"), False),
        (OSError(errno.EIO, "x"), False),
        (OSError("no errno"), False),
        (windows_error(5), True),
        (windows_error(19), True),
        (windows_error(32), False),
        (windows_error(33), False),
        (windows_error(112), False),
    ],
)
def test_only_a_permission_or_read_only_refusal_is_unwritable(error, expected):
    assert unwritable(error) is expected


def test_a_browse_jpeg_that_fails_keeps_every_decoded_frame(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 5)
    refuse(monkeypatch, [], (guard,), ("save_image",))
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert session.browse_only and session.notice == BROWSE_NOTICE
    assert rig.decoder.calls == 5  # not decoded a second time
    assert session._base.lum == pytest.approx([expected_lum(i) for i in range(5)])
    assert session.state(CONFIG)["steps"][0]["state"] == "已完成"
    assert lock.check(folder / ".lapse") is None
    assert not (folder / ".lapse").exists()  # no empty browse/ or cache/ left


def test_a_failed_browse_jpeg_keeps_an_existing_folder_and_removes_only_new_ones(
    rig, tmp_path, monkeypatch
):
    folder = make_folder(tmp_path, "a", 3)
    (folder / ".lapse" / "cache").mkdir(parents=True)
    refuse(monkeypatch, [], (guard,), ("save_image",))
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.decoder.calls == 3
    assert (folder / ".lapse" / "cache").is_dir()
    assert not (folder / ".lapse" / "cache" / "browse").exists()
    assert list((folder / ".lapse").rglob("*")) == [folder / ".lapse" / "cache"]


@pytest.mark.parametrize(
    "error",
    [OSError(errno.ENOSPC, "disk full"), windows_error(32), OSError(errno.EIO, "io")],
)
@pytest.mark.parametrize("failing", ["save_image", "write_text"])
def test_another_write_failure_keeps_the_frames_and_the_session_editable(
    rig, tmp_path, monkeypatch, error, failing
):
    folder = make_folder(tmp_path, "a", 4)
    module = guard if failing == "save_image" else sequence_cache
    refuse_with(monkeypatch, module, failing, error)
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert not session.browse_only
    assert rig.decoder.calls == 4
    notice = session.notice
    assert notice["title"] == "结果没有保存" and notice["text"]
    assert all(ord(c) > 127 or c in "，。 " for c in notice["title"] + notice["text"])
    assert session._base is not None and len(session._base.lum) == 4
    assert session.state(CONFIG)["project"]["browse_only"] is False
    monkeypatch.undo()
    assert session.set_level_strength(50) is True  # editable: the lock is taken and it is saved
    assert read_project(folder / ".lapse").level.strength == 50


def test_a_failing_save_of_another_kind_is_not_browse_only(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 3)
    refuse_with(monkeypatch, lapse_project, "write_text", OSError(errno.ENOSPC, "disk full"))
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert not session.browse_only and rig.decoder.calls == 3
    assert session.notice["title"] == "结果没有保存"
    assert "磁盘空间不足" in session.notice["text"]


def test_a_failed_lock_write_of_another_kind_is_not_browse_only(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 3)
    refuse_with(monkeypatch, lock, "create_text", OSError(errno.ENOSPC, "disk full"))
    assert rig.session.load_folder(folder)
    rig.settle()
    assert not rig.session.browse_only
    assert rig.session.notice["title"] == "没有写入"


def test_reading_a_photo_that_fails_is_not_browse_only(rig, tmp_path):
    folder = make_folder(tmp_path, "a", 3)

    def broken(path):
        raise PermissionError(errno.EACCES, "cannot read")

    rig.session.reader = broken
    assert rig.session.load_folder(folder)
    rig.settle()
    assert not rig.session.browse_only
    assert rig.session.notice != BROWSE_NOTICE


def test_loading_the_same_folder_again_retries(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "a", 3)
    with monkeypatch.context() as patched:
        refuse(patched, [], (lock,), ("make_project_dir",))
        assert rig.session.load_folder(folder)
        rig.settle()
        assert rig.session.browse_only
    assert rig.session.load_folder(folder)  # the permission is fixed
    rig.settle()
    session = rig.session
    assert not session.browse_only and session.notice is None
    assert (folder / ".lapse" / PROJECT_FILE).is_file()
    assert session.state(CONFIG)["steps"][0]["state"] == "已完成"


def test_the_reconcile_save_refused_goes_browse_only(rig, tmp_path, monkeypatch):
    folder = done_folder(rig, tmp_path, range(4))
    put(folder, 4)
    refuse(monkeypatch, [], (lapse_project,), ("write_text",))
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert session.browse_only and session.notice == BROWSE_NOTICE
    assert len(session._base.lum) == 5
    assert lock.check(folder / ".lapse") is None


def test_the_memory_table_applies_the_region_like_the_disk_table(rig, tmp_path, monkeypatch):
    folder = done_folder(rig, tmp_path, range(3))
    project = read_project(folder / ".lapse")
    project.region = (0.0, 0.0, 0.5, 0.5)
    save(folder / ".lapse", project)
    disk = rig.session
    assert disk.load_folder(folder)  # unchanged and done: restored from disk
    on_disk = list(disk._base.lum)
    disk.close()
    put(folder, 3)  # a changed folder meters again
    refuse(monkeypatch, [], all_modules())
    assert disk.load_folder(folder)
    rig.settle()
    assert disk.browse_only and len(disk._base.lum) == 4
    assert disk._base.lum[:3] == pytest.approx(on_disk)


def test_memory_table_takes_the_region_from_the_grids():
    from lapse.core.frames import FrameMeta
    from lapse.core.meter import GRID_LONG, GRID_SHORT, align_region, region_lum
    from lapse.ui_session import memory_table

    frames = [
        FrameMeta(Path(f"F{i}.ARW"), None, None, None, None, None, None, False, math.nan)
        for i in range(2)
    ]
    grid = np.zeros((2, GRID_SHORT, GRID_LONG), np.float32)
    grid[0, :, : GRID_LONG // 2] = 1.0
    grid[1, :, : GRID_LONG // 2] = 1.0
    project = Project(footage=Path("x"))
    whole = memory_table(project, frames, {0: 1.0, 1: 2.0}, {0: grid})
    assert whole.lum == [1.0, 2.0]
    project.region = (0.0, 0.0, 0.5, 1.0)
    shown = memory_table(project, frames, {0: 1.0, 1: 2.0}, {0: grid}).lum
    expected = region_lum(grid, align_region(project.region, GRID_SHORT, GRID_LONG))
    assert shown[0] == pytest.approx(expected) and math.isnan(shown[1])


def test_cancel_during_the_info_phase_writes_nothing_and_stops_reading(tmp_path):
    reached, hold = threading.Event(), threading.Event()
    reads = []

    def slow(path):
        reads.append(Path(path))
        if Path(path).parent.name == "a" and len([p for p in reads if p.parent.name == "a"]) == 2:
            reached.set()
            assert hold.wait(10)
        return reader(path)

    rig = Rig(tmp_path)
    rig.session.reader = slow
    a = make_folder(tmp_path, "a", 5)
    b = make_folder(tmp_path, "b", 3)
    before = tree(a)
    try:
        assert rig.session.load_folder(a)
        assert reached.wait(10)
        task = rig.session._task
        asked = threading.Event()
        real_cancel = task.cancel

        def cancel():
            real_cancel()
            asked.set()

        task.cancel = cancel

        def release():  # only after the folder change asked the task to stop
            assert asked.wait(10)
            hold.set()

        helper = threading.Thread(target=release)
        helper.start()
        assert rig.session.load_folder(b)
        helper.join(10)
        assert task.state is not TaskState.RUNNING
        assert len([p for p in reads if p.parent.name == "a"]) == 2  # no photo after the blocked
        assert tree(a) == before  # no .lapse, no lock, no cache
        rig.settle()
        assert rig.decoder.calls == 3  # only b was metered
        assert read_project(b / ".lapse").workflow.status(1) is Status.DONE
    finally:
        hold.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_cancel_right_after_the_info_takes_no_lock_and_writes_nothing(tmp_path, monkeypatch):
    reached, go = threading.Event(), threading.Event()
    acquired = []

    def last_photo(path):
        if Path(path).stem == "F003":
            reached.set()
            assert go.wait(10)
        return reader(path)

    monkeypatch.setattr(lock, "acquire", lambda *args: acquired.append(args))
    rig = Rig(tmp_path)
    rig.session.reader = last_photo
    a = make_folder(tmp_path, "a", 4)
    before = tree(a)
    try:
        assert rig.session.load_folder(a)
        assert reached.wait(10)
        assert rig.session.cancel_step(1)
        go.set()
        rig.settle()
        assert tree(a) == before
        assert acquired == [] and rig.decoder.calls == 0
        assert rig.session.running is None
    finally:
        go.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_step1_cancelled_from_the_start_reads_nothing(tmp_path):
    folder = make_folder(tmp_path, "a", 3)
    reads, infos = [], []
    result = run_step1(
        folder,
        folder / ".lapse",
        reader=lambda path: reads.append(path) or reader(path),
        decoder=Stub(),
        cancelled=lambda: True,
        on_info=infos.append,
    )
    assert result.cancelled and reads == [] and infos == []
    assert tree(folder) == ["F000.ARW", "F001.ARW", "F002.ARW"]


def test_an_old_cache_without_stamps_matches_by_name(rig, tmp_path):
    folder = done_folder(rig, tmp_path, range(4))
    data = folder / ".lapse"
    table = data / "cache" / "frames.csv"
    rows = [r[:-2] for r in (line.split(",") for line in table.read_text().splitlines())]
    table.write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    before, calls = project_files(data), rig.decoder.calls
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.decoder.calls == calls and rig.session.notice is None
    assert project_files(data) == before


def shift(folder, seconds):
    """Move every photo's modification time by whole ``seconds``."""
    for path in folder.glob("*.ARW"):
        t = os.stat(path).st_mtime_ns // 10**9
        os.utime(path, (t + seconds, t + seconds))


def test_a_one_second_shift_is_the_same_photo(rig, tmp_path):
    folder = done_folder(rig, tmp_path, range(4))
    before, calls = project_files(folder / ".lapse"), rig.decoder.calls
    shift(folder, 1)
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.decoder.calls == calls and rig.session.notice is None
    assert project_files(folder / ".lapse") == before


def test_a_three_second_shift_is_a_replaced_photo(rig, tmp_path):
    folder = done_folder(rig, tmp_path, range(4))
    calls = rig.decoder.calls
    shift(folder, 3)
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.decoder.calls == calls + 4
    assert rig.session.notice["text"].startswith(
        "这个文件夹里的照片和上次不一样了：多了 0 张，少了 0 张，换了 4 张"
    )


def rename(folder, old, new):
    """Rename through a temporary name, so a case-only rename works on any file system."""
    (folder / old).rename(folder / f"{old}.tmp")
    (folder / f"{old}.tmp").rename(folder / new)


def case_folder(rig, tmp_path, region=None):
    def edit(project):
        project.keyframes = {"F001.ARW": {"a": 1}}
        project.clip_range = (0, 2)  # ends at F002.ARW
        project.region = region

    return done_folder(rig, tmp_path, range(4), edit)


@pytest.mark.parametrize("region", [None, (0.0, 0.0, 0.5, 0.5)])
def test_a_case_only_rename_on_windows_is_the_same_photo(rig, tmp_path, monkeypatch, region):
    folder = case_folder(rig, tmp_path, region)
    data = folder / ".lapse"
    before, calls = project_files(data), rig.decoder.calls
    monkeypatch.setattr(guard, "WINDOWS", True)
    rename(folder, "F001.ARW", "F001.arw")
    rename(folder, "F002.ARW", "F002.arw")
    assert rig.session.load_folder(folder)
    rig.settle()
    session = rig.session
    assert rig.decoder.calls == calls and session.notice is None
    assert project_files(data) == before  # the cache keeps the old spelling, all consistently
    project = read_project(data)
    assert "F001.ARW" in project.keyframes and project.clip_range == (0, 2)
    assert session._base.key[1] and session._base.inside[1] and not session._base.inside[3]
    assert math.isfinite(session._base.lum[1])
    if region is not None:
        grid = np.load(data / "cache" / "meter_grid.npy")
        shape = grid.shape[2:]
        expected = region_lum(grid[1], align_region(region, *shape))
        assert session._base.lum[1] == pytest.approx(expected)
        frames = load_folder(folder, reader).frames  # spelled as on disk now
        assert [f.path.name for f in frames][1] == "F001.arw"
        assert effective_lum(data, frames, session._base.lum, region)[1] == pytest.approx(expected)


def test_a_later_rewrite_writes_the_new_spelling_everywhere(rig, tmp_path, monkeypatch):
    folder = case_folder(rig, tmp_path)
    data = folder / ".lapse"
    calls = rig.decoder.calls
    monkeypatch.setattr(guard, "WINDOWS", True)
    rename(folder, "F001.ARW", "F001.arw")
    put(folder, 4)
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.decoder.calls == calls + 1  # only the added photo
    assert "F001.arw" in load_cache(data) and "F001.ARW" not in load_cache(data)
    project = read_project(data)
    assert list(project.keyframes) == ["F001.arw"] and project.clip_range == (0, 2)
    assert np.load(data / "cache" / "meter_grid.npy").shape[0] == 5
    assert rig.session._base.key[1]
    assert "关键帧" not in rig.session.notice["text"]


def folds_case(folder):
    probe = folder / "CaseProbe.tmp"
    probe.write_bytes(b"")
    try:
        return (folder / "caseprobe.tmp").exists()
    finally:
        probe.unlink()


def test_a_case_only_rename_off_windows_is_a_removal_and_an_addition(rig, tmp_path, monkeypatch):
    folder = case_folder(rig, tmp_path)
    if folds_case(folder):
        pytest.skip("this file system folds case")
    monkeypatch.setattr(guard, "WINDOWS", False)
    rename(folder, "F001.ARW", "F001.arw")
    paths = [folder / n for n in sorted(os.listdir(folder)) if n[0] == "F"]
    diff = compare_cache(folder / ".lapse", paths)
    assert diff.removed == ["F001.ARW"] and diff.added == ["F001.arw"] and diff.replaced == []
    assert rig.session.load_folder(folder)
    rig.settle()
    assert read_project(folder / ".lapse").keyframes == {}
    assert "F001.ARW" in rig.session.notice["text"]


def test_effective_lum_and_memory_table_share_the_region_rule(tmp_path):
    from lapse.core.meter import GRID_LONG, GRID_SHORT
    from lapse.sequence_cache import meter_frames
    from lapse.ui_session import memory_table

    footage = tmp_path / "f"
    footage.mkdir()
    guard.init([footage])
    data = footage / ".lapse"
    frames = make_frames(3)
    result = meter_frames(data, frames, None, Stub())
    shape = (GRID_SHORT, GRID_LONG)
    assert result.grids[0].shape[1:] == shape
    more = [*frames, replace_name(frames[0], "F009.ARW")]  # a frame with no cached row
    project = Project(footage=footage)
    for region in [
        (0.0, 0.0, 0.5, 0.5),  # aligned
        (0.0, 0.0, 0.51, 0.5),  # not on the grid's cells
        (0.0, 0.0, 0.001, 0.001),  # too small
    ]:
        project.region = region
        lum = [result.lum.get(i, math.nan) for i in range(len(more))]
        memory = memory_table(project, more, result.lum, result.grids).lum
        try:
            disk = effective_lum(data, more, lum, region)
        except NeedsRemeter:
            assert all(math.isnan(v) for v in memory)
        else:
            np.testing.assert_array_equal(np.asarray(disk), np.asarray(memory))
            assert math.isnan(disk[3]) and not math.isnan(disk[0])


def replace_name(meta, name):
    from dataclasses import replace

    return replace(meta, path=Path(name))


def test_the_memory_table_wins_over_an_incomplete_frames_csv(rig, tmp_path, monkeypatch):
    folder = done_folder(rig, tmp_path, range(2))  # frames.csv holds the first 2 of 5 rows
    put(folder, 2, 3, 4)

    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "disk full")

    with monkeypatch.context() as patched:
        patched.setattr(sequence_cache, "write_text", full)
        assert rig.session.load_folder(folder)
        rig.settle()
        session = rig.session
        assert not session.browse_only and "测光结果没有存到文件夹里" in session.notice["text"]
        assert len(load_cache(folder / ".lapse")) == 2
        assert session.state(CONFIG)["project"]["table"]["rows"] == 5
        assert session._base.lum == pytest.approx([expected_lum(i) for i in range(5)])
        session.close()
        assert session._memory is None  # a closed session keeps no stale memory
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.session._memory is None and len(load_cache(folder / ".lapse")) == 5
    assert rig.session._base.lum == pytest.approx([expected_lum(i) for i in range(5)])


def reconcile_save_fails(rig, tmp_path, monkeypatch, times):
    """A folder with one added photo whose first ``times`` saves fail with ENOSPC."""
    folder = done_folder(rig, tmp_path, range(4))
    put(folder, 4)
    calls = rig.decoder.calls
    real, failed = ui_session.save, []

    def save_full(project_dir, project):
        if len(failed) < times:
            failed.append(1)
            raise OSError(errno.ENOSPC, "disk full")
        real(project_dir, project)

    monkeypatch.setattr(ui_session, "save", save_full)
    assert rig.session.load_folder(folder)
    rig.settle()
    assert not rig.session.browse_only
    assert rig.decoder.calls == calls + 1  # the metering went on
    return rig.session.notice["text"]


def test_a_failed_reconcile_save_names_the_project_data(rig, tmp_path, monkeypatch):
    text = reconcile_save_fails(rig, tmp_path, monkeypatch, 99)  # the final save fails too
    assert "磁盘空间不足" in text and "project.json" in text and "剪辑范围和关键帧" in text
    assert "测光结果没有保存" not in text and "测光结果没有存到文件夹里" not in text


def test_the_project_data_notice_goes_when_the_final_save_works(rig, tmp_path, monkeypatch):
    text = reconcile_save_fails(rig, tmp_path, monkeypatch, 1)
    assert "project.json" not in text and "没有保存" not in text
    assert rig.session.notice["title"] != "项目数据没有保存"


def test_click_recent_loads_the_folder_through_load_folder(tmp_path, rig):
    """PRJ-AC12: a click on a missing folder keeps the open one."""
    folder = make_folder(tmp_path, "shoot", 3)
    rig.release.set()
    assert rig.session.click_recent(str(folder)) is True
    rig.settle()
    assert rig.session.project is not None
    assert rig.session.project.footage == folder.resolve()
    assert rig.session.click_recent(str(folder)) is False  # the open folder does nothing
    gone = tmp_path / "gone"
    assert rig.session.click_recent(str(gone)) is False
    assert rig.session.project.footage == folder.resolve()


def held_after(frames):
    """A stub decoder that lets ``frames`` decodes through and holds every later one."""
    reached, hold = threading.Event(), threading.Event()

    def block(n):
        if n > frames:
            reached.set()
            assert hold.wait(10)

    return Stub(on_call=block), reached, hold


def step_1(rig):
    return rig.session.state(CONFIG)["project"], rig.session.state(CONFIG)["steps"][0]


def test_progress_reaches_the_four_places_and_the_path_screen(tmp_path):
    stub, reached, hold = held_after(3)
    rig = Rig(tmp_path, decoder=stub)
    try:
        assert rig.session.load_folder(make_folder(tmp_path, "a", 5))
        assert reached.wait(10)
        rig.drain_until(lambda: rig.session.metering is not None and rig.session.metering[0] == 3)
        state = rig.session.state(CONFIG)
        step = state["steps"][0]
        assert step["state"] == "运行中" and step["small"] == "3 / 5"
        assert step["display"]["text"] == "测光和生成浏览图"
        assert step["display"]["bar"]["percent"] == 60
        assert step["display"]["bar"]["text"].startswith("3 / 5 · 正在估算")
        assert state["status_line"] == "正在测光和生成浏览图 · 3 / 5"
        assert state["project"]["meter_label"] == "已测光 3 / 5"
        assert state["project"]["caption"] == "5 张 · 正在读取"
        tip = step["execute"]["tip"].split("\n")
        assert tip[0] == "执行键：做选中步骤现在能做的那一个动作"
        assert "已测的 3 帧会保留，再次运行从这里继续" in tip[1]
        hold.set()
        rig.settle()
        state = rig.session.state(CONFIG)
        assert state["steps"][0]["state"] == "已完成"
        assert state["project"]["meter_label"] == ""
        assert "正在读取" not in state["project"]["caption"]
        assert state["steps"][0]["display"]["bar"] is None
    finally:
        hold.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_progress_before_the_first_frame_reads_zero_of_the_photos(tmp_path):
    stub, reached, hold = held_after(0)
    rig = Rig(tmp_path, decoder=stub)
    try:
        assert rig.session.load_folder(make_folder(tmp_path, "a", 5))
        assert reached.wait(10)
        state = rig.session.state(CONFIG)
        step = state["steps"][0]
        assert step["small"] == "0 / 5"
        assert step["display"]["bar"] == {"percent": 0, "text": "0 / 5 · 正在估算"}
        assert state["project"]["meter_label"] == "已测光 0 / 5"
    finally:
        hold.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_progress_stop_keeps_the_count_and_resume_meters_only_the_rest(tmp_path, monkeypatch):
    stub, reached, hold = held_after(3)
    rig = Rig(tmp_path, decoder=stub)
    folder = make_folder(tmp_path, "a", 30)
    try:
        assert rig.session.load_folder(folder)
        assert reached.wait(10)
        rig.drain_until(lambda: rig.session.metering is not None and rig.session.metering[0] == 3)
        assert rig.session.cancel_step(1)
        hold.set()
        rig.settle()
        measured = len(load_cache(folder / ".lapse"))
        assert 3 <= measured < 30
        assert rig.session.cancelled[1] == (rig.session.cancelled[1][0], 30)
        state = rig.session.state(CONFIG)
        step = state["steps"][0]
        assert step["state"] == "未完成"
        assert step["small"] == f"未完成 {measured} / 30"
        assert step["display"]["text"] == f"已完成 {measured} / 30 帧，再次运行会从这里继续"
        assert step["display"]["tone"] == "amber"
        assert step["execute"] == {**step["execute"], "label": "运行步骤 1", "style": "orange"}
        assert step["execute"]["action"] == "run"
        assert not any(entry["state"] == "运行中" for entry in state["steps"])
        # resume: the decoder is held again after one more frame
        calls = stub.calls
        again, release = threading.Event(), threading.Event()

        def block(n):
            if n > calls + 1:
                again.set()
                assert release.wait(10)

        stub.on_call = block
        real = ui_session.run_headless
        monkeypatch.setattr(
            ui_session,
            "run_headless",
            lambda options, **kw: real(options, reader=reader, decoder=stub, **kw),
        )
        rig.session.work = ui_session.run_job
        assert rig.session.run_step(1)
        assert 1 not in rig.session.cancelled
        assert again.wait(10)
        rig.drain_until(lambda: rig.session.metering is not None and rig.session.metering[0] > 0)
        shown = rig.session.state(CONFIG)["steps"][0]
        assert shown["state"] == "运行中"
        assert shown["small"].endswith(" / 30")
        assert shown["display"]["bar"]["text"].split(" · ")[1] == "正在估算"
        assert int(shown["small"].split(" / ")[0]) > measured
        release.set()
        rig.settle()
        assert stub.calls - calls == 30 - measured
        assert rig.session.state(CONFIG)["steps"][0]["state"] == "已完成"
        assert 1 not in rig.session.cancelled
    finally:
        hold.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_progress_a_finished_folder_never_shows_a_running_display(tmp_path):
    folder = make_folder(tmp_path, "a", 4)
    first = Rig(tmp_path)
    assert first.session.load_folder(folder)
    first.settle()
    first.session.close()
    first.scheduler.shutdown()
    stub = Stub()
    rig = Rig(tmp_path, decoder=stub)
    states = []
    rig.session.on_change = lambda: states.append(rig.session.state(CONFIG))
    try:
        assert rig.session.load_folder(folder)
        states.append(rig.session.state(CONFIG))
        rig.dispatcher.drain()
        states.append(rig.session.state(CONFIG))
        assert rig.session.running is None and stub.calls == 0
        assert states
        for state in states:
            step = state["steps"][0]
            assert step["state"] == "已完成"
            assert step["display"]["bar"] is None
            assert state["project"]["meter_label"] == ""
            assert "正在读取" not in state["project"]["caption"]
            assert "运行中" not in step["small"]
    finally:
        rig.session.close()
        rig.scheduler.shutdown()


SORTED = {
    "title": "按文件名排序",
    "text": "有 1 张照片没有拍摄时间，因此全部按文件名排序，请检查顺序。",
}


def without_time(*indices):
    """The stand-in reader where the photos ``indices`` have no shooting time."""

    def read(path):
        tags = reader(path)
        if int(Path(path).stem[1:]) in indices:
            del tags["EXIF DateTimeOriginal"]
        return tags

    return read


def test_seq_ac27_a_photo_without_a_time_is_told_after_step_1(rig, tmp_path):
    session = rig.session
    assert session.load_folder(make_folder(tmp_path, "sunset", 4))
    rig.settle()
    assert session.notice is None  # an ordinary folder says nothing new
    session.reader = without_time(2)
    folder = make_folder(tmp_path, "dawn", 4)
    assert session.load_folder(folder)
    rig.settle()
    assert session.state(CONFIG)["notice"] == SORTED
    session.close()
    assert session.load_folder(folder)  # nothing to meter: not said again
    assert session.running is None and session.notice is None


def test_seq_ac27_the_sort_line_goes_under_the_changed_photos_notice(rig, tmp_path):
    folder = done_folder(rig, tmp_path, range(4))
    put(folder, 4)
    rig.session.reader = without_time(4)
    assert rig.session.load_folder(folder)
    rig.settle()
    notice = rig.session.notice
    first, second = notice["text"].splitlines()
    assert notice["title"] == "照片有变化" and "多了 1 张" in first and second == SORTED["text"]


def test_seq_ac27_browse_only_keeps_its_own_notice(rig, tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "moonset", 4)
    refuse(monkeypatch, [], all_modules())
    rig.session.reader = without_time(2)
    assert rig.session.load_folder(folder)
    rig.settle()
    assert rig.session.notice == BROWSE_NOTICE


def test_seq_r1_a_damaged_photo_is_named_before_the_sort_line(rig, tmp_path):
    folder = make_folder(tmp_path, "sunset", 4)
    (folder / "F002.ARW").write_bytes(tiny_arw()[:-1])
    rig.session.reader = without_time(2)
    assert rig.session.load_folder(folder)
    rig.settle()
    notice = rig.session.state(CONFIG)["notice"]
    first, second = notice["text"].splitlines()
    assert notice["title"] == "照片可能损坏"
    assert first.startswith("有 1 张照片不完整，或读不出亮度：第 2 帧 F002.ARW。")
    assert second == SORTED["text"]
    assert rig.session.project.workflow.status(1) is Status.DONE  # a warning: the work goes on
