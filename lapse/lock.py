"""The project lock (PRJ-R7): `lapse.lock` in the project folder.

The UI, `lapse run` and the MCP `run` take the lock while they use a project. The file is JSON
with the process id (`pid`) and the opener (`ui`, `cli` or `mcp`). A project held by another live
process is refused with `ProjectLocked` (UI-R11 text: `refusal_message`); a lock whose process no
longer exists, or started after the lock was written (another program got its number), is stale and
is cleared by `acquire`. A lock file that cannot be read is held, not stale: it is read again every
50 ms for up to 1 s, then counts as held by an unknown holder (`UNKNOWN_PID`, `UNKNOWN_OPENER`) and
`acquire` leaves it alone. Content that stays invalid for 1 s counts as no lock. `acquire`
publishes the file complete and exclusively through
`guard.create_text`: it writes a temp file and publishes it by an atomic exclusive rename
(Windows) or hard link (elsewhere), so a reader never sees it empty and of two simultaneous
callers exactly one wins. On a POSIX filesystem without hard links (exFAT, FAT) it falls back
to an exclusive create then write, where the file can briefly be empty; the 1 s invalid-content
retry above is what protects a reader there. The lock is released on success, failure and cancel.
`lapse status` only reads and never takes the lock.
The file is written and deleted through `lapse.guard` (PRJ-R5), so call `guard.init` first.
`acquire` creates the project folder when it is missing (hidden on Windows when it is a photo
folder's `.lapse`, `guard.make_project_dir`), so a project folder only appears at the first lock
or write. The UI takes the lock at its first write, not when it loads a folder.
"""

import json
import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from lapse.guard import create_text, delete, make_project_dir
from lapse.i18n import t

LOCK_FILE = "lapse.lock"
OPENERS = ("ui", "cli", "mcp")

UNKNOWN_PID = 0
UNKNOWN_OPENER = "unknown"
RETRY_INTERVAL = 0.05  # seconds between two reads of an unreadable or invalid lock
RETRY_TOTAL = 1.0  # seconds after which such a lock stops being waited for
ACQUIRE_ATTEMPTS = 3
# ponytail: seconds the lock file's time may be behind the clock of the processes: FAT keeps it to
# 2 s and a NAS writes its own. One that is further behind makes the lock of a running Lapse stale;
# store the start time in the lock then.
CLOCK_SLACK = 60

_sleep = time.sleep
_now = time.monotonic

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259


class ProjectLocked(Exception):
    """A live process ``pid`` opened by ``opener`` holds the project."""

    def __init__(self, pid: int, opener: str):
        super().__init__(refusal_message(pid, opener))
        self.pid = pid
        self.opener = opener


def refusal_message(pid: int, opener: str) -> str:
    """The UI-R11 text for a project that is in use."""
    if pid == UNKNOWN_PID:
        return t("lock.unreadable")
    return t("lock.held", opener=opener, pid=pid)


def _query_windows(pid: int) -> tuple[bool, float]:
    """Whether the process exists, and `_started`."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    times = [wintypes.FILETIME() for _ in range(4)]  # created, exited, kernel, user
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        # Access denied means the process exists; any other failure means it does not.
        return ctypes.get_last_error() == 5, 0.0
    try:
        started = 0.0
        if kernel.GetProcessTimes(handle, *map(ctypes.byref, times)):
            ticks = times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
            started = ticks / 1e7 - 11_644_473_600  # 100 ns since 1601
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True, started
        return code.value == _STILL_ACTIVE, started
    finally:
        kernel.CloseHandle(handle)


def process_alive(pid: int) -> bool:
    """Whether a process with this id exists; this process counts as alive."""
    if pid == os.getpid():
        return True
    if pid <= 0:
        return False
    if sys.platform == "win32":
        return _query_windows(pid)[0]
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _started(pid: int) -> float:
    """When the process started, in seconds since 1970; 0 when that cannot be read."""
    if sys.platform == "win32":
        return _query_windows(pid)[1]
    try:
        # field 22 of proc(5), counted from the end of the name: clock ticks since the start-up
        fields = Path(f"/proc/{pid}/stat").read_bytes().rpartition(b")")[2].split()
        up = time.clock_gettime(time.CLOCK_BOOTTIME)
        return time.time() - up + int(fields[19]) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return 0.0


def _number_reused(pid: int, lock_file: Path) -> bool:
    """Whether the process started after the lock file was written, so it cannot be its owner."""
    try:
        return _started(pid) > lock_file.stat().st_mtime + CLOCK_SLACK
    except OSError:
        return False


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="surrogateescape")


def _read_once(project_dir: Path) -> tuple[str, tuple[int, str] | None, str]:
    """One read: ("absent" | "valid" | "unreadable" | "invalid", (pid, opener) or None, text)."""
    try:
        text = _read_text(Path(project_dir) / LOCK_FILE)
    except FileNotFoundError:
        return "absent", None, ""
    except OSError:
        return "unreadable", None, ""
    try:
        text.encode("utf-8")  # bytes that are not UTF-8 stay as surrogates: invalid content
        data = json.loads(text)
        pid, opener = data["pid"], data["opener"]
    except (ValueError, KeyError, TypeError):  # UnicodeError is a ValueError
        return "invalid", None, text
    if type(pid) is not int or not isinstance(opener, str):
        return "invalid", None, text
    return "valid", (pid, opener), text


def _read(project_dir: Path) -> tuple[str, tuple[int, str] | None, str]:
    """`_read_once`, repeated every `RETRY_INTERVAL` up to `RETRY_TOTAL` while the lock file is
    unreadable or invalid; a valid read or an absent file ends it at once."""
    deadline = _now() + RETRY_TOTAL
    while True:
        result = _read_once(project_dir)
        if result[0] in ("absent", "valid") or _now() >= deadline:
            return result
        _sleep(RETRY_INTERVAL)


def _judge(project_dir: Path) -> tuple[tuple[int, str] | None, str | None]:
    """(holder, text to clear): the holder is None when the project is free; the text is that of
    a stale or stayed-invalid lock file that `acquire` must remove first, else None."""
    kind, held, text = _read(project_dir)
    if kind == "unreadable":
        return (UNKNOWN_PID, UNKNOWN_OPENER), None
    if kind == "valid":
        assert held is not None
        if process_alive(held[0]) and not _number_reused(held[0], Path(project_dir) / LOCK_FILE):
            return held, None
        return None, text
    if kind == "invalid":
        return None, text
    return None, None


def check(project_dir: Path) -> tuple[int, str] | None:
    """Read-only: the holder as (pid, opener), None when free or the lock is stale. A lock file
    that stays unreadable is held by `(UNKNOWN_PID, UNKNOWN_OPENER)`."""
    return _judge(project_dir)[0]


def _remove_if_unchanged(path: Path, text: str) -> None:
    """Remove the lock file only while it still holds the text judged stale or invalid, so a lock
    another process has just taken is never deleted."""
    try:
        if _read_text(path) != text:
            return
        delete(path)
    except FileNotFoundError:
        pass


def acquire(project_dir: Path, opener: str) -> None:
    """Take the lock for this process; raises `ProjectLocked` when another process holds it."""
    if opener not in OPENERS:
        raise ValueError(f"opener must be one of {OPENERS}, not {opener!r}")
    project_dir = Path(project_dir)
    holder = None
    for _ in range(ACQUIRE_ATTEMPTS):
        holder, stale = _judge(project_dir)
        if holder is not None:
            raise ProjectLocked(*holder)
        make_project_dir(project_dir)
        if stale is not None:
            try:
                _remove_if_unchanged(project_dir / LOCK_FILE, stale)
            except OSError:  # the file cannot be read or removed: its holder is unknown
                raise ProjectLocked(UNKNOWN_PID, UNKNOWN_OPENER) from None
        try:
            create_text(project_dir / LOCK_FILE, json.dumps({"pid": os.getpid(), "opener": opener}))
        except FileExistsError:
            continue
        return
    raise ProjectLocked(*(_judge(project_dir)[0] or (UNKNOWN_PID, UNKNOWN_OPENER)))


def release(project_dir: Path) -> None:
    """Remove the lock if this process holds it; a lock of another process, or one that cannot be
    read or is invalid, is left alone."""
    kind, held, _ = _read_once(project_dir)
    if kind == "valid" and held is not None and held[0] == os.getpid():
        delete(Path(project_dir) / LOCK_FILE)


@contextmanager
def lock(project_dir: Path, opener: str) -> Iterator[None]:
    """Hold the lock for the block; released on success, failure and cancel."""
    acquire(project_dir, opener)
    try:
        yield
    finally:
        release(project_dir)
