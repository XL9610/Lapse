"""PRJ-R7 / UI-R11: the project lock, with no Qt."""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from lapse import guard, lock


@pytest.fixture(autouse=True)
def _guard(tmp_path):
    guard.init([tmp_path / "footage"])
    yield
    guard.reset()


class Clock:
    """A fake clock: `sleep` advances it and counts, so no test waits on real time."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now = round(self.now + seconds, 6)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(lock, "_now", fake.time)
    monkeypatch.setattr(lock, "_sleep", fake.sleep)
    return fake


def scripted_reads(monkeypatch, *outcomes):
    """The reader seam: each call returns the next outcome (an exception is raised); the last one
    repeats."""
    real = lock._read_text
    calls = []

    def read(path):
        outcome = outcomes[min(len(calls), len(outcomes) - 1)]
        calls.append(path)
        if outcome is None:
            return real(path)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(lock, "_read_text", read)
    return calls


def dead_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def write(folder, text):
    (folder / lock.LOCK_FILE).write_text(text, encoding="utf-8")


def test_acquire_and_release(tmp_path):
    folder = tmp_path / "proj"
    assert lock.check(folder) is None
    lock.acquire(folder, "cli")
    data = json.loads((folder / lock.LOCK_FILE).read_text(encoding="utf-8"))
    assert data == {"pid": os.getpid(), "opener": "cli"}
    assert lock.check(folder) == (os.getpid(), "cli")
    lock.release(folder)
    assert not (folder / lock.LOCK_FILE).exists()
    assert lock.check(folder) is None


def test_live_holder_refuses_with_the_ui_text(tmp_path):
    write(tmp_path, json.dumps({"pid": os.getpid(), "opener": "mcp"}))
    with pytest.raises(lock.ProjectLocked) as refused:
        lock.acquire(tmp_path, "ui")
    assert (refused.value.pid, refused.value.opener) == (os.getpid(), "mcp")
    assert str(refused.value) == f"该项目正被 mcp 使用（进程 {os.getpid()}）"
    assert lock.refusal_message(7, "cli") == "该项目正被 cli 使用（进程 7）"


def test_stale_and_malformed_locks_are_cleared(tmp_path):
    for text in (
        json.dumps({"pid": dead_pid(), "opener": "ui"}),
        "not json",
        "[]",
        json.dumps({"pid": "x", "opener": "ui"}),
        json.dumps({"pid": 5}),
        "",
    ):
        write(tmp_path, text)
        assert lock.check(tmp_path) is None
        lock.acquire(tmp_path, "mcp")
        assert lock.check(tmp_path) == (os.getpid(), "mcp")
        lock.release(tmp_path)
        assert not (tmp_path / lock.LOCK_FILE).exists()


def test_a_lock_whose_number_went_to_a_later_program_is_stale(tmp_path, monkeypatch):
    """PRJ-AC14: after a crash and a restart another program can have the number of the lock."""
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert abs(lock._started(other.pid) - time.time()) < 10
        write(tmp_path, json.dumps({"pid": other.pid, "opener": "ui"}))
        assert lock.check(tmp_path) == (other.pid, "ui")
        then = time.time() - 3600
        os.utime(tmp_path / lock.LOCK_FILE, (then, then))
        with monkeypatch.context() as patched:
            patched.setattr(lock, "_started", lambda pid: 0.0)  # it cannot be read
            assert lock.check(tmp_path) == (other.pid, "ui")
        assert lock.check(tmp_path) is None
        lock.acquire(tmp_path, "cli")
        assert lock.check(tmp_path) == (os.getpid(), "cli")
    finally:
        other.kill()
        other.wait()


def test_release_leaves_the_lock_of_another_process(tmp_path):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        write(tmp_path, json.dumps({"pid": other.pid, "opener": "ui"}))
        assert lock.check(tmp_path) == (other.pid, "ui")
        lock.release(tmp_path)
        assert (tmp_path / lock.LOCK_FILE).exists()
    finally:
        other.kill()
        other.wait()


def test_context_manager_releases_on_failure(tmp_path):
    with pytest.raises(RuntimeError), lock.lock(tmp_path, "cli"):
        assert lock.check(tmp_path) is not None
        raise RuntimeError("boom")
    assert not (tmp_path / lock.LOCK_FILE).exists()


def test_check_is_read_only(tmp_path):
    write(tmp_path, "garbage")
    lock.check(tmp_path)
    assert (tmp_path / lock.LOCK_FILE).read_text(encoding="utf-8") == "garbage"


def test_unknown_opener_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        lock.acquire(tmp_path, "web")


def test_module_imports():
    text = Path(lock.__file__).read_text(encoding="utf-8")
    assert "subprocess" not in text and "PySide6" not in text


def live(pid=None, opener="cli"):
    return json.dumps({"pid": pid or os.getpid(), "opener": opener})


def test_unreadable_lock_is_held_and_left_alone(tmp_path, monkeypatch, clock):
    write(tmp_path, live(dead_pid()))
    before = (tmp_path / lock.LOCK_FILE).read_bytes()
    scripted_reads(monkeypatch, PermissionError("busy"))
    assert lock.check(tmp_path) == (0, "unknown")
    assert clock.now <= lock.RETRY_TOTAL and clock.sleeps
    with pytest.raises(lock.ProjectLocked) as refused:
        lock.acquire(tmp_path, "cli")
    assert (refused.value.pid, refused.value.opener) == (0, "unknown")
    assert str(refused.value) == "该项目的锁文件读不出来，可能正被另一个程序使用"
    assert (tmp_path / lock.LOCK_FILE).read_bytes() == before
    assert clock.now <= 2 * lock.RETRY_TOTAL


def test_unreadable_then_live_holder_is_held(tmp_path, monkeypatch):
    write(tmp_path, live())
    scripted_reads(monkeypatch, PermissionError("busy"), None)
    assert lock.check(tmp_path) == (os.getpid(), "cli")
    scripted_reads(monkeypatch, PermissionError("busy"), None)
    with pytest.raises(lock.ProjectLocked) as refused:
        lock.acquire(tmp_path, "ui")
    assert refused.value.pid == os.getpid()


def test_unreadable_then_dead_holder_is_cleared(tmp_path, monkeypatch):
    write(tmp_path, live(dead_pid()))
    scripted_reads(monkeypatch, PermissionError("busy"), None)
    lock.acquire(tmp_path, "mcp")
    assert lock.check(tmp_path) == (os.getpid(), "mcp")


def test_invalid_then_valid_live_holder_is_held(tmp_path, monkeypatch):
    write(tmp_path, live())
    scripted_reads(monkeypatch, '{"pid": 1', None)
    assert lock.check(tmp_path) == (os.getpid(), "cli")


def test_invalid_for_a_second_is_no_lock(tmp_path, clock):
    write(tmp_path, '{"pid": 1')
    assert lock.check(tmp_path) is None
    assert clock.now >= lock.RETRY_TOTAL
    lock.acquire(tmp_path, "cli")
    assert lock.check(tmp_path) == (os.getpid(), "cli")


def test_absent_lock_is_read_once(tmp_path, monkeypatch, clock):
    calls = scripted_reads(monkeypatch, FileNotFoundError())
    assert lock.check(tmp_path) is None
    assert len(calls) == 1 and clock.sleeps == []


def test_a_holder_appearing_before_the_removal_is_not_deleted(tmp_path, monkeypatch):
    write(tmp_path, live(dead_pid()))
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        winner = live(other.pid, "mcp")
        real = lock._read_text
        reads = []

        def read(path):
            reads.append(path)
            if len(reads) == 2:  # the re-read right before the removal: another process won
                write(tmp_path, winner)
            return real(path)

        monkeypatch.setattr(lock, "_read_text", read)
        with pytest.raises(lock.ProjectLocked) as refused:
            lock.acquire(tmp_path, "ui")
        assert (refused.value.pid, refused.value.opener) == (other.pid, "mcp")
        assert (tmp_path / lock.LOCK_FILE).read_text(encoding="utf-8") == winner
    finally:
        other.kill()
        other.wait()


def test_non_utf8_lock_is_invalid_and_cleared(tmp_path):
    (tmp_path / lock.LOCK_FILE).write_bytes(b'{"pid": \xff\xfe')
    assert lock.check(tmp_path) is None
    lock.acquire(tmp_path, "cli")
    assert lock.check(tmp_path) == (os.getpid(), "cli")


@pytest.mark.parametrize("failing", ["reread", "delete"])
def test_a_stale_lock_that_cannot_be_removed_is_held_by_unknown(tmp_path, monkeypatch, failing):
    text = live(dead_pid())
    write(tmp_path, text)
    if failing == "reread":
        real = lock._read_text
        reads = []

        def read(path):
            reads.append(path)
            if len(reads) == 2:  # the re-read right before the removal
                raise PermissionError("locked")
            return real(path)

        monkeypatch.setattr(lock, "_read_text", read)
    else:

        def refuse(path):
            raise PermissionError("locked")

        monkeypatch.setattr(lock, "delete", refuse)
    with pytest.raises(lock.ProjectLocked) as refused:
        lock.acquire(tmp_path, "ui")
    assert (refused.value.pid, refused.value.opener) == (lock.UNKNOWN_PID, lock.UNKNOWN_OPENER)
    assert (tmp_path / lock.LOCK_FILE).read_text(encoding="utf-8") == text


def test_release_leaves_an_unreadable_or_invalid_lock(tmp_path, monkeypatch):
    write(tmp_path, live())
    scripted_reads(monkeypatch, PermissionError("busy"))
    lock.release(tmp_path)
    assert (tmp_path / lock.LOCK_FILE).exists()
    write(tmp_path, "garbage")
    scripted_reads(monkeypatch, None)
    lock.release(tmp_path)
    assert (tmp_path / lock.LOCK_FILE).exists()


def race(folder):
    """Two threads acquire ``folder`` at once; the (kind, opener) of each outcome."""
    barrier = threading.Barrier(2)
    outcomes = []

    def attempt(name):
        barrier.wait()
        try:
            lock.acquire(folder, name)
            outcomes.append(("won", name))
        except lock.ProjectLocked:
            outcomes.append(("refused", name))

    threads = [threading.Thread(target=attempt, args=(n,)) for n in ("ui", "cli")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return outcomes


def test_two_threads_acquire_exactly_one_wins(tmp_path):
    for round_ in range(25):
        folder = tmp_path / f"proj{round_}"
        outcomes = race(folder)
        assert sorted(kind for kind, _ in outcomes) == ["refused", "won"]
        won = next(name for kind, name in outcomes if kind == "won")
        data = json.loads((folder / lock.LOCK_FILE).read_text(encoding="utf-8"))
        assert data == {"pid": os.getpid(), "opener": won}


def pause_first_write(monkeypatch, hook):
    """Run `hook` once, when the first exclusive create is about to write its content."""
    real_open = open
    fired = []

    class Paused:
        def __init__(self, file):
            self.file = file

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.file.close()

        def write(self, text):
            if not fired:
                fired.append(True)
                hook()
            return self.file.write(text)

    def fake_open(path, mode="r", *args, **kwargs):
        file = real_open(path, mode, *args, **kwargs)
        return Paused(file) if mode == "x" else file

    monkeypatch.setattr(guard, "open", fake_open, raising=False)


def test_second_caller_never_replaces_a_lock_being_created(tmp_path, monkeypatch, clock):
    folder = tmp_path / "proj"
    seen = []
    second = []

    def hook():
        seen.append((folder / lock.LOCK_FILE).exists())
        try:
            lock.acquire(folder, "cli")
            second.append("won")
        except lock.ProjectLocked:
            second.append("refused")

    pause_first_write(monkeypatch, hook)
    try:
        lock.acquire(folder, "ui")
        first = "won"
    except lock.ProjectLocked:
        first = "refused"
    # The lock file is not visible while its content is being written (never an empty file).
    assert seen == [False]
    assert clock.sleeps == []  # nobody saw an invalid file, so nobody waited on the fake clock
    assert sorted([first, second[0]]) == ["refused", "won"]
    data = json.loads((folder / lock.LOCK_FILE).read_text(encoding="utf-8"))
    assert data == {"pid": os.getpid(), "opener": "cli" if second[0] == "won" else "ui"}
    assert [p.name for p in folder.iterdir()] == [lock.LOCK_FILE]


def test_acquire_leaves_no_temp_file(tmp_path):
    folder = tmp_path / "proj"
    lock.acquire(folder, "ui")
    assert [p.name for p in folder.iterdir()] == [lock.LOCK_FILE]
    (folder / lock.LOCK_FILE).write_text(
        json.dumps({"pid": os.getpid(), "opener": "ui"}), encoding="utf-8"
    )
    with pytest.raises(lock.ProjectLocked):
        lock.acquire(folder, "cli")
    assert [p.name for p in folder.iterdir()] == [lock.LOCK_FILE]


def test_lock_module_writes_through_the_guard_only():
    source = Path(lock.__file__).read_text(encoding="utf-8")
    for word in ("open(", "write_text", "os.open", "os.write"):
        assert word not in source
