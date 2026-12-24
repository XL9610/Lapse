"""The single guarded writer (PRJ-R5): every filesystem change goes through here.

`init` must be called with the project's footage folders before any write; until then every
operation is refused (default deny), except in the per-user folder `~/.lapse` (settings and logs,
needed before a folder is loaded). `check_write` refuses any target that is a footage folder
or lies inside one, except the footage folder's first-level `.lapse` sub-folder and everything
under it (the project data, PRJ-R5 item 4), and on Windows any path with a colon other than the
drive colon (NTFS data streams). The operations `write_bytes`, `write_text`, `append_text`,
`delete`, `remove_dir`, `remove_tree`, `make_dir`, `move`, `replace`, `save_image` and `save_npy`
call it first and act only on the paths it approved. `remove_link` removes a symlink or junction
itself without following it, after checking both the link's target and the link's own location.
`remove_tree` removes a folder and all it holds, only strictly inside a folder the caller names,
entering no link and refusing footage, project data, drive roots and home folders. `run` is the
only way to start an external program: it checks every declared output path and the working
directory first, takes the arguments as a list and never uses a shell.
`make_project_dir` makes a project folder and, on Windows, hides a newly made first-level `.lapse`;
a failure to hide it is ignored. `replace` puts the new file's data on the disk before the rename.
Given a `cancelled` check, `run` polls it while the program runs and on cancel terminates the
program, kills it if it outlives a bounded wait, reaps it and raises `RunCancelled`. `run` logs
every program with its arguments, exit code and duration (DIAG-R2).
A program started by `run` reads end of file from standard input and opens no console window
(INS-R5): the window program of the installed copy has neither a console nor a standard input. The
installed copy's own folders are taken out of the environment the program gets.
`save_chosen` writes the one file that needs no `init`: the diagnostics package, at the place the
user chose.
"""

import contextlib
import ctypes
import errno
import io
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

import numpy as np
from PIL import Image

_log = logging.getLogger(__name__)

WINDOWS = sys.platform == "win32"

type PathArg = str | os.PathLike[str]

_DRIVE = re.compile(r"[A-Za-z]:")

_footage_dirs: tuple[Path, ...] | None = None

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # the flag exists only on Windows
_POLL_SECONDS = 0.05
_TERMINATE_SECONDS = 5
_RETRY_INTERVAL = 0.05
_RETRY_LIMIT = 1.0


class FootageWriteError(PermissionError):
    """A write was refused because the target is inside a footage folder (PRJ-R5)."""


class TreeRemovalRefused(PermissionError):
    """`remove_tree` refused a target that is not a plain folder strictly inside its container."""


class GuardNotInitialisedError(PermissionError):
    """A write was refused because `init` has not been called (PRJ-R5 default deny)."""


class RunCancelled(Exception):
    """`run` stopped the program, or never started it, because its cancel check turned true.
    `stderr` is what a streaming run had read from the program until then (b"" otherwise)."""

    stderr: bytes = b""


def init(footage_dirs: Iterable[PathArg], *, allow_empty: bool = False) -> None:
    """Set the footage folders every write is checked against. Only tests may pass none."""
    global _footage_dirs
    folders = tuple(Path(folder) for folder in footage_dirs)
    if not folders and not allow_empty:
        raise ValueError("guard.init needs at least one footage folder")
    _footage_dirs = folders


def reset() -> None:
    """Return to uninitialised, so every write is refused again."""
    global _footage_dirs
    _footage_dirs = None


def _footage_folders() -> list[Path]:
    if _footage_dirs is None:
        raise GuardNotInitialisedError("refusing to write: guard.init has not been called")
    return [folder.resolve() for folder in _footage_dirs]


def _check_stream(path: str) -> None:
    """Refuse a path with a colon other than one leading drive colon (NTFS data stream)."""
    rest = path[2:] if _DRIVE.match(path) else path
    if ":" in rest:
        raise FootageWriteError(f"refusing to write {path}: it names an NTFS data stream")


def _parts(path: Path) -> tuple[str, ...]:
    if WINDOWS:
        return tuple(part.casefold() for part in path.parts)
    return path.parts


def _within(path: Path, folder: Path) -> bool:
    path_parts, folder_parts = _parts(path), _parts(folder)
    return path_parts[: len(folder_parts)] == folder_parts


def _refused(path: Path, folder: Path) -> bool:
    """Whether `path` is the footage `folder` or inside it, other than in its `.lapse`."""
    if not _within(path, folder):
        return False
    depth = len(_parts(folder))
    first = _parts(path)[depth : depth + 1]
    return first != (".lapse",)


def _in_user_folder(resolved: Path) -> bool:
    """Whether `resolved` is `~/.lapse` or inside it. When `.lapse` there is a link, nothing is:
    the resolved path is then elsewhere."""
    return _within(resolved, Path.home().resolve() / ".lapse")


def check_write(target: PathArg) -> Path:
    """Resolve `target` and return it, or raise if it is a footage folder or inside one. Before
    `init`, only the per-user folder `~/.lapse` passes."""
    if WINDOWS:
        _check_stream(os.fspath(target))
    resolved = Path(target).resolve()
    if WINDOWS:
        _check_stream(str(resolved))
    if _footage_dirs is None and _in_user_folder(resolved):
        return resolved
    for folder in _footage_folders():
        if _refused(resolved, folder):
            raise FootageWriteError(
                f"refusing to write {resolved}: it is inside the footage folder {folder}"
            )
    return resolved


def _check_source(source: PathArg) -> Path:
    """`check_write` for a path that moves away, which must not contain a footage folder."""
    resolved = check_write(source)
    if _footage_dirs is None:  # only the per-user folder passed
        return resolved
    for folder in _footage_folders():
        if _within(folder, resolved):
            raise FootageWriteError(
                f"refusing to move {resolved}: it contains the footage folder {folder}"
            )
    return resolved


_NO_HARD_LINKS = (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV)


def write_bytes(target: PathArg, data: bytes) -> Path:
    """Write `data` to `target` after `check_write` approves it. Parents must exist."""
    resolved = check_write(target)
    resolved.write_bytes(data)
    return resolved


def write_text(target: PathArg, text: str, encoding: str = "utf-8") -> Path:
    """Write `text` to `target` after `check_write` approves it. Parents must exist."""
    resolved = check_write(target)
    resolved.write_text(text, encoding=encoding)
    return resolved


def append_text(target: PathArg, text: str, encoding: str = "utf-8") -> Path:
    """Add `text` at the end of `target` (made when missing) after `check_write` approves it."""
    resolved = check_write(target)
    with open(resolved, "ab") as file:
        file.write(text.encode(encoding, "backslashreplace"))
    return resolved


def save_chosen(target: PathArg, data: bytes, footage: Iterable[PathArg]) -> Path:
    """Write `data` to `target`, a file whose place the user chose; works before `init` too and
    leaves its state alone (DIAG-R4). Only for the diagnostics package.

    ``footage`` lists the folders above ``target`` that hold photos; ``target`` is refused inside
    any of them and inside the loaded footage folders, by the rule of `check_write`. The data goes
    to a temp file beside ``target`` first: a failed write leaves an existing file as it was.
    """
    if WINDOWS:
        _check_stream(os.fspath(target))
    resolved = Path(target).resolve()
    if WINDOWS:
        _check_stream(str(resolved))
    loaded = () if _footage_dirs is None else _footage_dirs
    for folder in (*loaded, *footage):
        if _refused(resolved, Path(folder).resolve()):
            raise FootageWriteError(
                f"refusing to write {resolved}: it is inside the footage folder {folder}"
            )
    temp = resolved.with_name(f".{resolved.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_bytes(data)
        _retry_busy(lambda: os.replace(temp, resolved))
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
    return resolved


def create_text(target: PathArg, text: str, encoding: str = "utf-8") -> Path:
    """Create the new file `target` with `text` after `check_write` approves it; raises
    `FileExistsError` and changes nothing when it exists. Parents must exist.

    `text` is written to a uniquely named temp file beside `target`, which is then published
    with an atomic step that fails when `target` exists: `os.rename` on Windows (works on NTFS,
    exFAT and FAT) or `os.link` elsewhere. On those paths `target` appears already complete, so
    a reader sees no file or the full text, and of several simultaneous callers exactly one wins.
    Where a POSIX filesystem has no hard links (exFAT, FAT), it falls back to an exclusive
    create followed by the write, and there a reader can briefly see an empty file. A crash in
    between may leave the temp file behind; a temp file that cannot be removed after publishing
    is left alone.
    """
    resolved = check_write(target)
    temp = check_write(resolved.with_name(f".{resolved.name}.{uuid.uuid4().hex}.tmp"))
    try:
        with open(temp, "x", encoding=encoding) as file:
            file.write(text)
        if WINDOWS:
            os.rename(temp, resolved)
        else:
            try:
                os.link(temp, resolved)
            except FileExistsError:
                raise
            except OSError as error:
                if error.errno not in _NO_HARD_LINKS:
                    raise
                with open(resolved, "x", encoding=encoding) as file:
                    file.write(text)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
    return resolved


def delete(target: PathArg) -> None:
    """Remove the file `target` after `check_write` approves it. A file another reader holds open
    (the window showing a preview about to be made again) is retried like `move` (PRJ-R8)."""
    resolved = check_write(target)
    _retry_busy(resolved.unlink)


def remove_dir(target: PathArg) -> None:
    """Remove the empty directory `target` after `check_write` approves it."""
    check_write(target).rmdir()


def remove_link(target: PathArg) -> None:
    """Remove the symlink or junction `target` itself, never what it points to.

    Both the resolved link target and the link's own location must pass `check_write`. Raises
    `ValueError` if `target` is neither a symlink nor a junction.
    """
    check_write(target)
    path = Path(target)
    location = check_write(path.parent) / path.name
    for folder in _footage_folders():
        if _refused(location, folder):
            raise FootageWriteError(
                f"refusing to write {location}: it is inside the footage folder {folder}"
            )
    if not (location.is_symlink() or location.is_junction()):
        raise ValueError(f"{location} is neither a symlink nor a junction")
    # Windows removes directory symlinks and junctions with rmdir, not unlink.
    if WINDOWS and location.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
        location.rmdir()
    else:
        location.unlink()


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _tree_entries(folder: Path) -> list[tuple[Path, str]]:
    """Every entry under `folder`, children before their folder, as (path, kind); a link is
    listed as a link and never entered."""
    entries: list[tuple[Path, str]] = []
    with os.scandir(folder) as scan:
        found = list(scan)
    for entry in found:
        path = Path(entry.path)
        if _is_link(path):
            entries.append((path, "link"))
        elif entry.is_dir(follow_symlinks=False):
            entries.extend(_tree_entries(path))
            entries.append((path, "dir"))
        else:
            entries.append((path, "file"))
    return entries


def remove_tree(target: PathArg, inside: PathArg) -> None:
    """Remove the directory `target` and everything in it, a direct child of the folder `inside`.

    The caller passes a fixed folder name (a constant, never a name from outside): only that one
    folder goes, and its siblings in `inside` are out of reach. Refused, with nothing removed,
    when either path has a `..` segment as given, `target` is itself a symlink or junction, is
    not a direct child of `inside` once both are resolved, is or contains a footage folder, is a
    project data folder (a `.lapse` or a folder holding project.json), or is a drive root or a
    home directory (or contains the home directory). Every entry is checked by `check_write`
    before the first removal; a link inside is removed as a link (`remove_link`) and never
    entered. Removal is bottom-up through `delete`, `remove_dir` and `remove_link`.
    """
    path = Path(target)
    if ".." in path.parts or ".." in Path(inside).parts:
        raise TreeRemovalRefused(f"refusing to remove {path}: a '..' segment in {path} or {inside}")
    if _is_link(path):
        raise TreeRemovalRefused(f"refusing to remove {path}: it is a link")
    resolved = check_write(path)
    container = check_write(inside)
    if resolved.parent != container:
        raise TreeRemovalRefused(
            f"refusing to remove {resolved}: it is not a direct child of {container}"
        )
    if not resolved.is_dir():
        raise NotADirectoryError(f"{resolved} is not a directory")
    if resolved.parent == resolved or resolved.name.casefold() == ".lapse":
        raise TreeRemovalRefused(f"refusing to remove {resolved}: it is a root or a data folder")
    if is_data_dir(resolved) or (resolved / "project.json").exists():
        raise TreeRemovalRefused(f"refusing to remove {resolved}: it is a project folder")
    if _within(Path.home().resolve(), resolved):
        raise TreeRemovalRefused(f"refusing to remove {resolved}: it is or holds a home directory")
    for folder in _footage_folders():
        if _within(folder, resolved):
            raise TreeRemovalRefused(
                f"refusing to remove {resolved}: it is or contains the footage folder {folder}"
            )
    entries = _tree_entries(resolved)
    for entry, _ in entries:
        check_write(entry)
    for entry, kind in entries:
        if kind == "link":
            remove_link(entry)
        elif kind == "dir":
            remove_dir(entry)
        else:
            delete(entry)
    remove_dir(resolved)


def make_dir(target: PathArg, *, parents: bool = False, exist_ok: bool = False) -> Path:
    """Create the directory `target`, and with `parents` each missing parent, all checked."""
    resolved = check_write(target)
    missing = []
    parent = resolved.parent
    while parents and parent != parent.parent and not parent.exists():
        missing.append(parent)
        parent = parent.parent
    approved = [check_write(folder) for folder in reversed(missing)]
    for folder in approved:
        folder.mkdir(exist_ok=True)
    resolved.mkdir(exist_ok=exist_ok)
    return resolved


def is_data_dir(folder: PathArg) -> bool:
    """Whether `folder` is the first-level `.lapse` of a footage folder (default project data)."""
    resolved = Path(folder).resolve()
    return any(_parts(resolved) == (*_parts(f), ".lapse") for f in _footage_folders())


def make_project_dir(folder: PathArg) -> Path:
    """Create the project folder `folder` with its parents; hide it when it is new (PRJ-R6).

    Only a newly created first-level `.lapse` of a footage folder on Windows gets the hidden
    attribute. A failure to set it is not an error. A folder that already exists is left alone.
    """
    resolved = check_write(folder)
    existed = resolved.is_dir()
    make_dir(resolved, parents=True, exist_ok=True)
    if not existed and WINDOWS and is_data_dir(resolved):
        with contextlib.suppress(Exception):
            _hide(resolved)
    return resolved


def _hide(folder: Path) -> None:
    hidden = folder.stat().st_file_attributes | stat.FILE_ATTRIBUTE_HIDDEN
    ctypes.WinDLL("kernel32").SetFileAttributesW(str(folder), hidden)


def _retry_busy[T](operation: Callable[[], T]) -> T:
    """PRJ-R8: call `operation`, retrying a PermissionError every 50 ms for up to 1 s."""
    deadline = time.monotonic() + _RETRY_LIMIT
    while True:
        try:
            return operation()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(_RETRY_INTERVAL)


def move(src: PathArg, dst: PathArg) -> Path:
    """Move `src` to `dst`, which must not exist yet, after both are checked."""
    src_resolved = _check_source(src)
    dst_resolved = check_write(dst)
    if dst_resolved.exists():
        raise FileExistsError(f"refusing to move onto {dst_resolved}: it already exists")
    _retry_busy(lambda: shutil.move(src_resolved, dst_resolved))
    return dst_resolved


def _flush(path: Path) -> None:
    """Put the data of `path` on the disk (PRJ-R3)."""
    with open(path, "r+b") as file:
        os.fsync(file.fileno())


def replace(src: PathArg, dst: PathArg) -> Path:
    """Rename `src` to `dst`, overwriting it atomically, after both are checked.

    The data goes to the disk first: after a power cut a file renamed before that holds zeros.
    """
    src_resolved = _check_source(src)
    dst_resolved = check_write(dst)
    with contextlib.suppress(OSError):  # a drive that cannot do it is still written to
        _retry_busy(lambda: _flush(src_resolved))
    _retry_busy(lambda: os.replace(src_resolved, dst_resolved))
    return dst_resolved


def save_image(image: Image.Image, target: PathArg, **params) -> Path:
    """Save the PIL `image` to `target` after `check_write` approves it."""
    resolved = check_write(target)
    image.save(resolved, **params)
    return resolved


def encode_jpeg(image: Image.Image, quality: int = 90) -> bytes:
    """The JPEG bytes of `image`, encoded in memory: no file is touched, so no check is needed."""
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def save_npy(target: PathArg, array: np.ndarray) -> Path:
    """Save `array` in .npy format to exactly `target` after `check_write` approves it."""
    resolved = check_write(target)
    with open(resolved, "wb") as f:
        np.save(f, array, allow_pickle=False)
    return resolved


def _outside_env() -> dict[str, str] | None:
    """The environment for a started program: without the folders inside the installed copy, which
    PyInstaller's start-up and PySide6 put in PATH and the Qt variables (INS-R5)."""
    packed = getattr(sys, "_MEIPASS", None)
    if packed is None:
        return None
    own = {Path(packed), Path(packed).resolve()}
    env = {}
    for name, value in os.environ.items():
        parts = value.split(os.pathsep)
        kept = [part for part in parts if not any(_within(Path(part), folder) for folder in own)]
        if kept:
            env[name] = os.pathsep.join(kept)
    return env


def _run_streaming(
    argv: list[str],
    cwd: Path,
    environment: dict[str, str] | None,
    cancelled: Callable[[], bool] | None,
    on_line: Callable[[str], None],
) -> subprocess.CompletedProcess[bytes]:
    """`run` with ``on_line`` for each stdout line while the program runs."""
    if cancelled is not None and cancelled():
        raise RunCancelled(f"cancelled before starting {argv[0]}")
    process = subprocess.Popen(
        argv,
        shell=False,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
        creationflags=_NO_WINDOW,
    )
    chunks: dict[str, list[bytes]] = {"out": [], "err": []}
    failures: list[BaseException] = []

    def pump(stream, key: str) -> None:
        for raw in iter(stream.readline, b""):
            chunks[key].append(raw)
            if key == "out" and not failures:
                try:
                    on_line(raw.decode("utf-8", errors="replace").rstrip("\r\n"))
                except BaseException as error:  # shown to the caller after the program ends
                    failures.append(error)

    readers = [
        threading.Thread(target=pump, args=(process.stdout, "out"), daemon=True),
        threading.Thread(target=pump, args=(process.stderr, "err"), daemon=True),
    ]
    for reader in readers:
        reader.start()
    try:
        while process.poll() is None:
            if cancelled is not None and cancelled():
                process.terminate()
                try:
                    process.wait(timeout=_TERMINATE_SECONDS)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                for reader in readers:  # a child that keeps a pipe open must not hang the cancel
                    reader.join(timeout=_TERMINATE_SECONDS)
                cancel = RunCancelled(f"cancelled while running {argv[0]}")
                cancel.stderr = b"".join(chunks["err"])
                raise cancel
            time.sleep(_POLL_SECONDS)
        for reader in readers:
            reader.join()
    finally:
        if process.returncode is None:
            process.kill()
            process.wait()
    if failures:
        raise failures[0]
    return subprocess.CompletedProcess(
        argv, process.returncode, b"".join(chunks["out"]), b"".join(chunks["err"])
    )


def run(
    args: Sequence[PathArg],
    *,
    outputs: Iterable[PathArg],
    cwd: PathArg,
    shell: bool = False,
    cancelled: Callable[[], bool] | None = None,
    env: Mapping[str, str] | None = None,
    on_line: Callable[[str], None] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Start the program `args` in `cwd` after every path in `outputs` and `cwd` are checked.

    Never uses a shell. Returns the finished process with its exit code and raw output. With
    `cancelled`, the check is polled while the program runs; once it is true the program is
    terminated (killed after a bounded wait), reaped, and `RunCancelled` is raised. `env` adds
    variables to the environment of the program (on top of `_outside_env()`). `on_line(text)` gets
    each line of stdout as the program writes it (from a reader thread), so the caller sees
    progress before the program ends; the returned `CompletedProcess` still holds all of stdout
    and stderr. Every call that gets past the checks is logged once, when the program ended or
    could not start; a failed one with the end of its output.
    """
    if shell:
        raise ValueError("guard.run never starts a shell")
    if isinstance(args, (str, bytes, os.PathLike)):
        raise TypeError("guard.run takes the arguments as a list, not a command string")
    if not args:
        raise ValueError("guard.run needs a program to start")
    for output in outputs:
        check_write(output)
    resolved_cwd = check_write(cwd)
    argv = [os.fspath(arg) for arg in args]
    base = _outside_env()
    environment = base if not env else {**(os.environ if base is None else base), **env}
    began = time.monotonic()
    try:
        result = _finish(argv, resolved_cwd, cancelled, environment, on_line)
    except Exception as error:
        how = "cancelled" if isinstance(error, RunCancelled) else f"{type(error).__name__}: {error}"
        level = logging.INFO if isinstance(error, RunCancelled) else logging.ERROR
        _log.log(level, "program %s after %.1f s: %s", how, time.monotonic() - began, argv)
        raise
    took = time.monotonic() - began
    if result.returncode == 0:
        _log.info("program exit 0 after %.1f s: %s", took, argv)
    else:
        text = _last_lines(result.stderr, 20) + _last_lines(result.stdout, 1)
        _log.error("program exit %d after %.1f s: %s\n%s", result.returncode, took, argv, text)
    return result


def _last_lines(output: bytes | None, count: int) -> str:
    """The last ``count`` lines of a program's output, each with a line end."""
    lines = (output or b"").decode("utf-8", "replace").splitlines()
    return "".join(f"    {line}\n" for line in lines[-count:])


def _finish(
    argv: list[str],
    cwd: Path,
    cancelled: Callable[[], bool] | None,
    environment: dict[str, str] | None,
    on_line: Callable[[str], None] | None,
) -> subprocess.CompletedProcess[bytes]:
    """Start the checked program and wait for it (`run`)."""
    if on_line is not None:
        return _run_streaming(argv, cwd, environment, cancelled, on_line)
    if cancelled is None:
        return subprocess.run(
            argv,
            shell=False,
            cwd=cwd,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            creationflags=_NO_WINDOW,
        )
    if cancelled():
        raise RunCancelled(f"cancelled before starting {argv[0]}")
    process = subprocess.Popen(
        argv,
        shell=False,
        cwd=cwd,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=_NO_WINDOW,
    )
    try:
        while True:
            if cancelled():
                process.terminate()
                try:
                    process.communicate(timeout=_TERMINATE_SECONDS)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()
                raise RunCancelled(f"cancelled while running {argv[0]}")
            try:
                stdout, stderr = process.communicate(timeout=_POLL_SECONDS)
            except subprocess.TimeoutExpired:
                continue
            return subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)
    finally:
        if process.returncode is None:
            process.kill()
            process.communicate()
