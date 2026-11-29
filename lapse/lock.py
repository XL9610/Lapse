"""The project lock (PRJ-R7): `lapse.lock` in the project folder.

The UI, `lapse run` and the MCP `run` take the lock while they use a project. The file is JSON
with the process id (`pid`) and the opener (`ui`, `cli` or `mcp`). A project held by another live
process is refused with `ProjectLocked` (UI-R11 text: `refusal_message`); a lock whose process no
longer exists, or one that cannot be read, is stale and is cleared by `acquire`. The lock is
released on success, failure and cancel. `lapse status` only reads and never takes the lock.
The file is written and deleted through `lapse.guard` (PRJ-R5), so call `guard.init` first.
`acquire` creates the project folder when it is missing (hidden on Windows when it is a photo
folder's `.lapse`, `guard.make_project_dir`), so a project folder only appears at the first lock
or write. The UI takes the lock at its first write, not when it loads a folder.
"""

import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from lapse.guard import delete, make_project_dir, write_text

LOCK_FILE = "lapse.lock"
OPENERS = ("ui", "cli", "mcp")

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
    return f"该项目正被 {opener} 使用（进程 {pid}）"


def _alive_windows(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        # Access denied means the process exists; any other failure means it does not.
        return ctypes.get_last_error() == 5
    try:
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == _STILL_ACTIVE
    finally:
        kernel.CloseHandle(handle)


def process_alive(pid: int) -> bool:
    """Whether a process with this id exists; this process counts as alive."""
    if pid == os.getpid():
        return True
    if pid <= 0:
        return False
    if sys.platform == "win32":
        return _alive_windows(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _read(project_dir: Path) -> tuple[int, str] | None:
    """The recorded (pid, opener), or None when there is no lock file or it is malformed."""
    try:
        data = json.loads((Path(project_dir) / LOCK_FILE).read_text(encoding="utf-8"))
        pid, opener = data["pid"], data["opener"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if type(pid) is not int or not isinstance(opener, str):
        return None
    return pid, opener


def check(project_dir: Path) -> tuple[int, str] | None:
    """Read-only: the live holder as (pid, opener), or None when free or the lock is stale."""
    held = _read(project_dir)
    if held is not None and process_alive(held[0]):
        return held
    return None


def acquire(project_dir: Path, opener: str) -> None:
    """Take the lock for this process; raises `ProjectLocked` when a live process holds it."""
    if opener not in OPENERS:
        raise ValueError(f"opener must be one of {OPENERS}, not {opener!r}")
    project_dir = Path(project_dir)
    holder = check(project_dir)
    if holder is not None:
        raise ProjectLocked(*holder)
    make_project_dir(project_dir)
    write_text(project_dir / LOCK_FILE, json.dumps({"pid": os.getpid(), "opener": opener}))


def release(project_dir: Path) -> None:
    """Remove the lock if this process holds it; a lock of another process is left alone."""
    held = _read(project_dir)
    if held is not None and held[0] == os.getpid():
        delete(Path(project_dir) / LOCK_FILE)


@contextmanager
def lock(project_dir: Path, opener: str) -> Iterator[None]:
    """Hold the lock for the block; released on success, failure and cancel."""
    acquire(project_dir, opener)
    try:
        yield
    finally:
        release(project_dir)
