"""PRJ-R5 guarded writer: PRJ-AC1 refusals and allowed writes, PRJ-AC4 no unchecked writes,
PRJ-AC6 default deny, PRJ-AC7 NTFS data streams, PRJ-AC8 every filesystem operation."""

import ast
import builtins
import errno
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import PIL.Image
import pytest
from PIL import Image

from lapse import guard
from lapse.guard import (
    FootageWriteError,
    GuardNotInitialisedError,
    RunCancelled,
    append_text,
    check_write,
    delete,
    make_dir,
    move,
    remove_dir,
    remove_link,
    remove_tree,
    replace,
    run,
    save_image,
    save_npy,
    write_bytes,
    write_text,
)

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def dirs(tmp_path):
    """A footage folder inside `shoot/`, and a project folder next to `shoot/`."""
    footage = tmp_path / "shoot" / "footage"
    project = tmp_path / "project"
    footage.mkdir(parents=True)
    project.mkdir()
    (footage / "DSC0001.ARW").write_bytes(b"raw")
    (footage / "empty").mkdir()
    (project / "a.bin").write_bytes(b"a")
    return footage, project


@pytest.fixture
def ready(dirs):
    guard.init([dirs[0]])
    return dirs


def _snapshot(folder):
    """Names and bytes of every file under `folder`; directories map to None."""
    return {
        p.relative_to(folder).as_posix(): (p.read_bytes() if p.is_file() else None)
        for p in folder.rglob("*")
    }


def _assert_refused(target, footage):
    before = _snapshot(footage)
    with pytest.raises(FootageWriteError):
        check_write(target)
    with pytest.raises(FootageWriteError):
        write_bytes(target, b"overwrite")
    with pytest.raises(FootageWriteError):
        write_text(target, "overwrite")
    assert _snapshot(footage) == before


# PRJ-AC14


def test_create_text_refuses_footage_and_never_overwrites(ready):
    footage, project = ready
    target = footage / "a.lock"
    with pytest.raises(FootageWriteError):
        guard.create_text(target, "x")
    assert not target.exists()
    existing = project / "lapse.lock"
    existing.write_text("first", encoding="utf-8")
    with pytest.raises(FileExistsError):
        guard.create_text(existing, "second")
    assert existing.read_text(encoding="utf-8") == "first"
    assert sorted(p.name for p in project.iterdir()) == ["a.bin", "lapse.lock"]  # no temp file
    fresh = project / "new.lock"
    assert guard.create_text(fresh, "ok") == fresh.resolve()
    assert fresh.read_text(encoding="utf-8") == "ok"
    assert sorted(p.name for p in project.iterdir()) == ["a.bin", "lapse.lock", "new.lock"]


# PRJ-AC1


def test_refuses_absolute_file_in_footage(ready):
    footage, _ = ready
    _assert_refused(footage / "DSC0001.ARW", footage)


def test_refuses_relative_path(ready, monkeypatch):
    footage, project = ready
    monkeypatch.chdir(project)
    _assert_refused(Path("..") / "shoot" / "footage" / "DSC0001.ARW", footage)
    monkeypatch.chdir(footage)
    _assert_refused("DSC0001.ARW", footage)


def test_refuses_dotdot_back_into_footage(ready):
    footage, project = ready
    _assert_refused(project / ".." / "shoot" / "footage" / "DSC0001.ARW", footage)


def test_refuses_footage_folder_itself(ready):
    footage, project = ready
    with pytest.raises(FootageWriteError):
        check_write(footage)
    with pytest.raises(FootageWriteError):
        check_write(project / ".." / "shoot" / "footage")


def test_refuses_case_only_difference_when_windows(ready, monkeypatch):
    footage, _ = ready
    monkeypatch.setattr(guard, "WINDOWS", True)
    _assert_refused(footage.parent / "FOOTAGE" / "dsc0001.arw", footage)


def test_allows_case_only_difference_when_not_windows(tmp_path, monkeypatch):
    # Folders that don't exist, so resolve() on Windows cannot normalise the case.
    guard.init([tmp_path / "missing_footage"])
    monkeypatch.setattr(guard, "WINDOWS", False)
    target = tmp_path / "MISSING_FOOTAGE" / "dsc0001.arw"
    assert check_write(target) == target.resolve()
    monkeypatch.setattr(guard, "WINDOWS", True)
    with pytest.raises(FootageWriteError):
        check_write(target)


def _link_dir(src, link):
    """Point `link` at directory `src`. Falls back to a Windows junction (no elevation
    needed, unlike symlinks) so this runs on Windows CI instead of silently skipping."""
    try:
        os.symlink(src, link, target_is_directory=True)
        return
    except OSError:
        pass
    if sys.platform == "win32":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(src)], capture_output=True)
        if r.returncode == 0:
            return
    pytest.skip("cannot create symlinks or junctions here")


def test_refuses_symlink_into_footage(ready):
    footage, project = ready
    link = project / "link"
    _link_dir(footage, link)
    _assert_refused(link / "DSC0001.ARW", footage)
    _assert_refused(link / "new.bin", footage)


def test_refuses_second_of_several_footage_folders(dirs, tmp_path):
    footage, _ = dirs
    other = tmp_path / "other_footage"
    other.mkdir()
    guard.init([other, footage])
    _assert_refused(footage / "DSC0001.ARW", footage)


def test_refused_new_file_leaves_no_trace(ready):
    footage, _ = ready
    with pytest.raises(FootageWriteError) as exc:
        write_bytes(footage / "new.bin", b"x")
    assert not (footage / "new.bin").exists()
    assert str((footage / "new.bin").resolve()) in str(exc.value)
    assert str(footage.resolve()) in str(exc.value)


def test_allows_writes_in_project_folder(ready):
    _, project = ready
    out = write_text(project / "a.txt", "hi")
    assert out == (project / "a.txt").resolve()
    assert out.read_text(encoding="utf-8") == "hi"
    out = write_bytes(project / "b.bin", b"\x00\x01")
    assert out == (project / "b.bin").resolve()
    assert out.read_bytes() == b"\x00\x01"


def test_allows_sibling_with_footage_name_prefix(ready):
    footage, _ = ready
    sibling = footage.parent / "footage2"
    sibling.mkdir()
    out = write_bytes(sibling / "a.bin", b"ok")
    assert out.read_bytes() == b"ok"


# PRJ-AC6


def _every_operation(project):
    """Each guard operation and check_write, aimed at the project folder."""
    return [
        lambda: check_write(project / "x.bin"),
        lambda: write_bytes(project / "x.bin", b"x"),
        lambda: write_text(project / "x.txt", "x"),
        lambda: append_text(project / "x.txt", "x"),
        lambda: delete(project / "a.bin"),
        lambda: remove_dir(project / "sub"),
        lambda: remove_link(project / "a.bin"),
        lambda: remove_tree(project / "sub", project),
        lambda: make_dir(project / "new" / "deeper", parents=True),
        lambda: move(project / "a.bin", project / "moved.bin"),
        lambda: replace(project / "a.bin", project / "replaced.bin"),
        lambda: save_image(Image.new("RGB", (2, 2)), project / "x.png"),
        lambda: save_npy(project / "x.npy", np.zeros(3)),
    ]


def test_uninitialised_refuses_every_operation(dirs, tmp_path):
    _, project = dirs
    (project / "sub").mkdir()
    before = _snapshot(tmp_path)
    for operation in _every_operation(project):
        with pytest.raises(GuardNotInitialisedError):
            operation()
    assert _snapshot(tmp_path) == before


def test_uninitialised_allows_the_user_folder_only(tmp_path):
    """PRJ-R5: settings and logs in `~/.lapse` can be written before a folder is loaded."""
    folder = Path.home() / ".lapse"
    make_dir(folder / "logs", parents=True)
    write_text(folder / "settings.json.tmp", "{}")
    replace(folder / "settings.json.tmp", folder / "settings.json")
    move(folder / "settings.json", folder / "logs" / "old.json")
    assert run([sys.executable, "-c", "print(1)"], outputs=[], cwd=folder).stdout.strip() == b"1"
    delete(folder / "logs" / "old.json")
    before = _snapshot(tmp_path), _snapshot(Path.home())
    for target in (
        Path.home() / "a.txt",
        Path.home() / ".lapse2" / "a.txt",
        folder / ".." / "a.txt",
        tmp_path / ".lapse" / "a.txt",
    ):
        with pytest.raises(GuardNotInitialisedError):
            write_text(target, "x")
        with pytest.raises(GuardNotInitialisedError):
            move(folder / "logs", target)
    assert (_snapshot(tmp_path), _snapshot(Path.home())) == before


def test_uninitialised_refuses_a_linked_user_folder(tmp_path):
    (tmp_path / "photos").mkdir()
    link = Path.home() / ".lapse"
    try:
        link.symlink_to(tmp_path / "photos", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks need a privilege on Windows")
    with pytest.raises(GuardNotInitialisedError):
        write_text(link / "settings.json", "{}")
    assert not any((tmp_path / "photos").iterdir())


def test_user_folder_inside_loaded_footage_is_checked_as_footage(tmp_path):
    """Once a folder is loaded the ordinary rule decides, for `~/.lapse` as well."""
    guard.init([Path.home() / ".lapse" / "logs"])
    with pytest.raises(FootageWriteError):
        write_text(Path.home() / ".lapse" / "logs" / "a.txt", "x")


def test_init_with_empty_list_raises(dirs):
    footage, project = dirs
    with pytest.raises(ValueError):
        guard.init([])
    with pytest.raises(GuardNotInitialisedError):
        write_bytes(project / "x.bin", b"x")
    guard.init([footage])
    with pytest.raises(ValueError):
        guard.init([])
    with pytest.raises(FootageWriteError):
        write_bytes(footage / "x.bin", b"x")


def test_allows_write_with_explicit_empty_list(dirs):
    _, project = dirs
    guard.init([], allow_empty=True)
    assert write_bytes(project / "x.bin", b"x").read_bytes() == b"x"


def test_allows_project_write_after_init_and_refuses_after_reset(dirs):
    footage, project = dirs
    guard.init([footage])
    assert write_bytes(project / "x.bin", b"x").read_bytes() == b"x"
    guard.reset()
    with pytest.raises(GuardNotInitialisedError):
        write_bytes(project / "y.bin", b"y")
    assert not (project / "y.bin").exists()


# PRJ-AC7


def test_refuses_data_streams_when_windows(ready, tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "WINDOWS", True)
    for target in ["D:\\项目\\a.json:stream", "C:\\x:y\\a.json", tmp_path / "a.json:stream"]:
        with pytest.raises(FootageWriteError, match="data stream"):
            check_write(target)
    assert check_write(tmp_path / "a.json") == (tmp_path / "a.json").resolve()
    # The drive colon alone passes the data-stream rule.
    guard._check_stream("C:\\x\\a.json")
    guard._check_stream("C:")
    with pytest.raises(FootageWriteError):
        guard._check_stream("C:\\x\\a.json:stream")


def test_allows_colon_when_not_windows(ready, tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "WINDOWS", False)
    target = tmp_path / "a.json:stream"
    assert check_write(target) == target.resolve()


# PRJ-AC8


def _refused_operations(footage, project):
    shoot = footage.parent
    return {
        "write_bytes": lambda: write_bytes(footage / "DSC0001.ARW", b"x"),
        "write_bytes_new": lambda: write_bytes(footage / "new.bin", b"x"),
        "write_text": lambda: write_text(footage / "DSC0001.ARW", "x"),
        "write_text_new": lambda: write_text(footage / "new.txt", "x"),
        "append_text": lambda: append_text(footage / "DSC0001.ARW", "x"),
        "delete": lambda: delete(footage / "DSC0001.ARW"),
        "remove_dir": lambda: remove_dir(footage / "empty"),
        "remove_dir_footage": lambda: remove_dir(footage),
        "make_dir": lambda: make_dir(footage / "new"),
        "make_dir_parents": lambda: make_dir(footage / "a" / "b", parents=True),
        "move_src": lambda: move(footage / "DSC0001.ARW", project / "moved.ARW"),
        "move_dst": lambda: move(project / "a.bin", footage / "a.bin"),
        "move_contains": lambda: move(shoot, project / "shoot"),
        "replace_src": lambda: replace(footage / "DSC0001.ARW", project / "a.bin"),
        "replace_dst": lambda: replace(project / "a.bin", footage / "DSC0001.ARW"),
        "replace_contains": lambda: replace(shoot, project / "shoot"),
        "save_image": lambda: save_image(Image.new("RGB", (2, 2)), footage / "x.png"),
        "save_image_over": lambda: save_image(
            Image.new("RGB", (2, 2)), footage / "DSC0001.ARW", format="PNG"
        ),
        "save_npy": lambda: save_npy(footage / "x.npy", np.zeros(3)),
    }


REFUSED_IDS = list(_refused_operations(Path("f"), Path("p")))


@pytest.mark.parametrize("name", REFUSED_IDS)
def test_refuses_operation_in_footage(ready, tmp_path, name):
    footage, project = ready
    before = _snapshot(tmp_path)
    with pytest.raises(FootageWriteError):
        _refused_operations(footage, project)[name]()
    assert _snapshot(tmp_path) == before


def test_allows_delete_in_project(ready):
    _, project = ready
    delete(project / "a.bin")
    assert not (project / "a.bin").exists()


def test_allows_remove_dir_in_project(ready):
    _, project = ready
    (project / "empty").mkdir()
    remove_dir(project / "empty")
    assert not (project / "empty").exists()


def _link_file(src, link):
    try:
        os.symlink(src, link)
    except OSError:
        pytest.skip("cannot create symlinks here")


def test_remove_link_removes_link_not_target(ready):
    _, project = ready
    link = project / "link.bin"
    _link_file(project / "a.bin", link)
    remove_link(link)
    assert not link.is_symlink() and not link.exists()
    assert (project / "a.bin").read_bytes() == b"a"


def test_remove_link_removes_directory_link(ready):
    _, project = ready
    (project / "sub").mkdir()
    (project / "sub" / "b.bin").write_bytes(b"b")
    link = project / "dirlink"
    _link_dir(project / "sub", link)
    remove_link(link)
    assert not link.is_symlink() and not link.is_junction() and not link.exists()
    assert (project / "sub" / "b.bin").read_bytes() == b"b"


def test_remove_link_refuses_regular_file(ready):
    _, project = ready
    with pytest.raises(ValueError):
        remove_link(project / "a.bin")
    assert (project / "a.bin").read_bytes() == b"a"


def test_remove_link_refuses_link_into_footage(ready, tmp_path):
    footage, project = ready
    link = project / "raw.ARW"
    _link_file(footage / "DSC0001.ARW", link)
    before = _snapshot(footage)
    with pytest.raises(FootageWriteError):
        remove_link(link)
    assert link.is_symlink()
    assert _snapshot(footage) == before


def test_remove_link_refuses_link_located_in_footage(ready, tmp_path):
    footage, project = ready
    link = footage / "link.bin"
    _link_file(project / "a.bin", link)
    with pytest.raises(FootageWriteError):
        remove_link(link)
    assert link.is_symlink()
    assert (project / "a.bin").read_bytes() == b"a"


def test_allows_make_dir_in_project(ready):
    _, project = ready
    assert make_dir(project / "new") == (project / "new").resolve()
    assert (project / "new").is_dir()
    with pytest.raises(FileExistsError):
        make_dir(project / "new")
    make_dir(project / "new", exist_ok=True)
    with pytest.raises(FileNotFoundError):
        make_dir(project / "x" / "y")
    make_dir(project / "a" / "b" / "c", parents=True)
    assert (project / "a" / "b" / "c").is_dir()


def test_allows_move_in_project(ready):
    _, project = ready
    assert move(project / "a.bin", project / "b.bin") == (project / "b.bin").resolve()
    assert not (project / "a.bin").exists()
    assert (project / "b.bin").read_bytes() == b"a"
    (project / "dir").mkdir()
    (project / "dir" / "f.txt").write_text("f")
    move(project / "dir", project / "dir2")
    assert not (project / "dir").exists()
    assert (project / "dir2" / "f.txt").read_text() == "f"


def test_move_refuses_existing_destination(ready):
    _, project = ready
    (project / "b.bin").write_bytes(b"b")
    (project / "dir").mkdir()
    before = _snapshot(project)
    with pytest.raises(FileExistsError):
        move(project / "a.bin", project / "b.bin")
    with pytest.raises(FileExistsError):
        move(project / "a.bin", project / "dir")
    assert _snapshot(project) == before


def test_allows_replace_in_project(ready):
    _, project = ready
    (project / "b.bin").write_bytes(b"b")
    assert replace(project / "a.bin", project / "b.bin") == (project / "b.bin").resolve()
    assert not (project / "a.bin").exists()
    assert (project / "b.bin").read_bytes() == b"a"


def test_allows_save_image_in_project(ready):
    _, project = ready
    image = Image.new("RGB", (3, 2), (10, 20, 30))
    out = save_image(image, project / "x.png")
    with Image.open(out) as saved:
        assert saved.format == "PNG"
        assert saved.size == (3, 2)
        assert saved.getpixel((1, 1)) == (10, 20, 30)


def test_allows_save_npy_in_project(ready):
    _, project = ready
    array = np.arange(6, dtype=np.float32).reshape(2, 3)
    out = save_npy(project / "arr.data", array)
    assert out == (project / "arr.data").resolve()
    assert not (project / "arr.data.npy").exists()
    np.testing.assert_array_equal(np.load(out), array)


# PRJ-AC9

EXIT_CODE = 7
STDOUT_LINE = "stand-in ran"
STAND_IN = f"""import sys
from pathlib import Path

Path(sys.argv[1]).write_text("started")
Path(sys.argv[2]).write_text("output")
print("{STDOUT_LINE}")
sys.exit({EXIT_CODE})
"""


@pytest.fixture
def stand_in(dirs, tmp_path):
    """A stand-in program in the project folder, and the marker it creates when it starts."""
    _, project = dirs
    script = project / "stand_in.py"
    script.write_text(STAND_IN, encoding="utf-8")
    return script, tmp_path / "marker.txt"


@pytest.fixture
def no_launch(monkeypatch):
    """Fail the test if the guard reaches subprocess at all."""

    def fail(*args, **kwargs):
        pytest.fail("guard.run started a program after a refusal")

    monkeypatch.setattr(guard.subprocess, "run", fail)
    monkeypatch.setattr(guard.subprocess, "Popen", fail)


def _stand_in_args(stand_in, output):
    script, marker = stand_in
    return [sys.executable, script, marker, output]


def test_run_refuses_output_in_footage(ready, stand_in, no_launch):
    footage, project = ready
    before = _snapshot(footage)
    output = footage / "out.txt"
    with pytest.raises(FootageWriteError):
        run(_stand_in_args(stand_in, output), outputs=[output], cwd=project)
    assert not stand_in[1].exists()
    assert _snapshot(footage) == before


def test_run_refuses_cwd_in_footage(ready, stand_in, no_launch):
    footage, project = ready
    before = _snapshot(footage)
    output = project / "out.txt"
    with pytest.raises(FootageWriteError):
        run(_stand_in_args(stand_in, output), outputs=[output], cwd=footage)
    assert not stand_in[1].exists()
    assert _snapshot(footage) == before


def test_run_refuses_dotdot_output_and_refused_second_output(ready, stand_in, no_launch):
    footage, project = ready
    before = _snapshot(footage)
    sneaky = project / ".." / "shoot" / "footage" / "out.txt"
    allowed = project / "out.txt"
    for outputs in ([sneaky], [allowed, footage / "out.txt"]):
        with pytest.raises(FootageWriteError):
            run(_stand_in_args(stand_in, outputs[-1]), outputs=outputs, cwd=project)
    assert not stand_in[1].exists()
    assert not allowed.exists()
    assert _snapshot(footage) == before


def test_run_refuses_when_uninitialised(dirs, stand_in, no_launch):
    _, project = dirs
    output = project / "out.txt"
    for outputs in ([output], []):
        with pytest.raises(GuardNotInitialisedError):
            run(_stand_in_args(stand_in, output), outputs=outputs, cwd=project)
    assert not stand_in[1].exists()
    assert not output.exists()


def test_run_refuses_string_args_and_shell(ready, stand_in, no_launch):
    _, project = ready
    output = project / "out.txt"
    command = " ".join(os.fspath(arg) for arg in _stand_in_args(stand_in, output))
    with pytest.raises(TypeError):
        run(command, outputs=[output], cwd=project)
    with pytest.raises(ValueError):
        run(_stand_in_args(stand_in, output), outputs=[output], cwd=project, shell=True)
    with pytest.raises(ValueError):
        run([], outputs=[output], cwd=project)
    assert not stand_in[1].exists()
    assert not output.exists()


def test_run_starts_program_in_project(ready, stand_in):
    _, project = ready
    output = project / "out.txt"
    result = run(_stand_in_args(stand_in, output), outputs=[output], cwd=project)
    assert stand_in[1].read_text() == "started"
    assert output.read_text() == "output"
    assert result.returncode == EXIT_CODE
    assert STDOUT_LINE.encode() in result.stdout


def test_run_starts_read_only_program(ready, stand_in):
    _, project = ready
    script, marker = stand_in
    result = run([sys.executable, script, marker, project / "out.txt"], outputs=[], cwd=project)
    assert marker.exists()
    assert result.returncode == EXIT_CODE


@pytest.mark.parametrize("cancelled", [None, lambda: False], ids=["plain", "cancellable"])
def test_run_gives_no_console_window_and_an_empty_standard_input(ready, monkeypatch, cancelled):
    """INS-AC1: the window program of the installed copy has no console and no standard input."""
    _, project = ready
    flags = []
    real_popen = guard.subprocess.Popen

    class Popen(real_popen):
        def __init__(self, *args, **kwargs):
            flags.append(kwargs.get("creationflags", 0))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(guard.subprocess, "Popen", Popen)
    code = "import sys; print(len(sys.stdin.read()))"
    result = run([sys.executable, "-c", code], outputs=[], cwd=project, cancelled=cancelled)
    assert result.stdout.split() == [b"0"]
    assert flags == [getattr(guard.subprocess, "CREATE_NO_WINDOW", 0)]


@pytest.mark.parametrize("cancelled", [None, lambda: False], ids=["plain", "cancellable"])
def test_run_keeps_the_installed_copys_folders_from_the_program(
    ready, tmp_path, monkeypatch, cancelled
):
    """INS-AC1: what the start-up of the installed copy and PySide6 add to the environment."""
    _, project = ready
    own, other = tmp_path / "Lapse" / "_internal", tmp_path / "Lapse" / "ffmpeg"
    monkeypatch.setattr(sys, "_MEIPASS", str(own), raising=False)
    path = os.pathsep.join([str(own / "PySide6"), str(own), str(other), os.environ["PATH"]])
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("QT_PLUGIN_PATH", str(own / "PySide6" / "plugins"))
    monkeypatch.setenv("LAPSE_TEST", "a;;b")
    # only names and these values: a failing assert must never print the machine's own secrets
    code = """import json, os, sys
names = ("PATH", "QT_PLUGIN_PATH", "LAPSE_TEST")
own = [name for name, value in os.environ.items() if sys.argv[1] in value]
print(json.dumps([own, *map(os.environ.get, names)]))"""
    program = [sys.executable, "-c", code, str(own)]
    result = run(program, outputs=[], cwd=project, cancelled=cancelled)
    own_names, path_seen, plugins, kept = json.loads(result.stdout)
    assert own_names == [] and plugins is None and kept == "a;;b"
    assert str(other) in path_seen.split(os.pathsep)
    assert os.environ["PATH"] == path  # Lapse itself still needs them


def test_a_streaming_run_has_no_console_window_and_the_same_empty_standard_input(
    ready, monkeypatch
):
    """INS-AC1 on the route with `on_line` (the render libraries' scripts)."""
    _, project = ready
    flags = []
    real_popen = guard.subprocess.Popen

    class Popen(real_popen):
        def __init__(self, *args, **kwargs):
            flags.append(kwargs.get("creationflags", 0))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(guard.subprocess, "Popen", Popen)
    code = "import sys; print(len(sys.stdin.read()))"
    lines = []
    result = run([sys.executable, "-c", code], outputs=[], cwd=project, on_line=lines.append)
    assert lines == ["0"] and result.stdout.split() == [b"0"]
    assert flags == [getattr(guard.subprocess, "CREATE_NO_WINDOW", 0)]


def test_a_streaming_run_keeps_the_installed_copys_folders_and_adds_env_on_top(
    ready, tmp_path, monkeypatch
):
    """INS-AC1 on the streaming route: `env` is applied on top of the cleaned environment."""
    _, project = ready
    own, other = tmp_path / "Lapse" / "_internal", tmp_path / "Lapse" / "ffmpeg"
    monkeypatch.setattr(sys, "_MEIPASS", str(own), raising=False)
    path = os.pathsep.join([str(own / "PySide6"), str(own), str(other), os.environ["PATH"]])
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("QT_PLUGIN_PATH", str(own / "PySide6" / "plugins"))
    code = """import json, os, sys
own = [name for name, value in os.environ.items() if sys.argv[1] in value]
print(json.dumps([own, os.environ.get("PATH"), os.environ.get("QT_PLUGIN_PATH"),
                  os.environ.get("LAPSE_ADDED")]))"""
    result = run(
        [sys.executable, "-c", code, str(own)],
        outputs=[],
        cwd=project,
        env={"LAPSE_ADDED": "1"},
        on_line=lambda text: None,
    )
    own_names, path_seen, plugins, added = json.loads(result.stdout)
    assert own_names == [] and plugins is None and added == "1"
    assert str(other) in path_seen.split(os.pathsep)


def test_a_streaming_run_is_logged_once_with_its_duration(ready, caplog):
    """DIAG-R2 on the streaming route: one line when the program ended, the end of the output when
    it failed."""
    _, project = ready
    caplog.set_level("INFO", "lapse")
    run([sys.executable, "-c", "print(1)"], outputs=[], cwd=project, on_line=lambda text: None)
    code = "import sys; print('lost', file=sys.stderr); sys.exit(3)"
    run([sys.executable, "-c", code], outputs=[], cwd=project, on_line=lambda text: None)
    ends = [m for m in caplog.messages if m.startswith("program ")]
    assert len(ends) == 2
    assert ends[0].startswith("program exit 0 after ") and " s: " in ends[0]
    assert ends[1].startswith("program exit 3 after ") and "lost" in ends[1]
    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(RunCancelled):
        run(
            [sys.executable, "-c", "pass"],
            outputs=[],
            cwd=project,
            on_line=lambda text: None,
            cancelled=cancelled.is_set,
        )
    assert any(m.startswith("program cancelled after ") for m in caplog.messages)


# PRJ-AC9: cancellable run

SLEEPER = """import sys
import time
from pathlib import Path

Path(sys.argv[1]).write_text("started")
time.sleep(30)
"""


@pytest.fixture
def sleeper(dirs, tmp_path):
    """A program that writes a marker when it starts and then sleeps for 30 s."""
    _, project = dirs
    script = project / "sleeper.py"
    script.write_text(SLEEPER, encoding="utf-8")
    return [sys.executable, script, tmp_path / "sleeper_marker.txt"]


@pytest.fixture
def started(monkeypatch):
    """Every process `subprocess.Popen` starts, recorded in order."""
    processes = []
    real_popen = guard.subprocess.Popen

    def recording_popen(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(guard.subprocess, "Popen", recording_popen)
    return processes


def test_run_cancelled_before_start_starts_nothing(ready, sleeper, no_launch):
    _, project = ready
    with pytest.raises(RunCancelled):
        run(sleeper, outputs=[], cwd=project, cancelled=lambda: True)
    assert not sleeper[2].exists()


def test_run_cancel_terminates_and_reaps(ready, sleeper, started):
    _, project = ready
    marker = sleeper[2]
    begin = time.monotonic()
    with pytest.raises(RunCancelled):
        run(sleeper, outputs=[], cwd=project, cancelled=marker.exists)
    assert time.monotonic() - begin < 10
    assert marker.exists()
    assert len(started) == 1
    assert started[0].returncode is not None


def test_run_reaps_when_cancel_check_raises(ready, sleeper, started):
    _, project = ready
    marker = sleeper[2]

    def broken():
        if marker.exists():
            raise KeyError("broken check")
        return False

    with pytest.raises(KeyError):
        run(sleeper, outputs=[], cwd=project, cancelled=broken)
    assert len(started) == 1
    assert started[0].returncode is not None


def test_run_with_cancel_check_returns_result(ready, stand_in):
    _, project = ready
    output = project / "out.txt"
    result = run(
        _stand_in_args(stand_in, output), outputs=[output], cwd=project, cancelled=lambda: False
    )
    assert stand_in[1].read_text() == "started"
    assert output.read_text() == "output"
    assert result.returncode == EXIT_CODE
    assert STDOUT_LINE.encode() in result.stdout
    assert isinstance(result.stderr, bytes)


def test_run_with_cancel_check_still_refuses(dirs, stand_in, no_launch):
    footage, project = dirs
    before = _snapshot(footage)
    output = project / "out.txt"
    with pytest.raises(GuardNotInitialisedError):
        run(
            _stand_in_args(stand_in, output),
            outputs=[output],
            cwd=project,
            cancelled=lambda: False,
        )
    guard.init([footage])
    refused = footage / "out.txt"
    with pytest.raises(FootageWriteError):
        run(
            _stand_in_args(stand_in, refused),
            outputs=[refused],
            cwd=project,
            cancelled=lambda: False,
        )
    assert not stand_in[1].exists()
    assert not output.exists()
    assert _snapshot(footage) == before


# PRJ-AC4 part 1


def _recorded_path(arg):
    if isinstance(arg, int):
        return None
    if not isinstance(arg, (str, os.PathLike)):
        arg = arg.name
    return Path(os.fspath(arg))


def test_no_write_bypasses_check(ready, tmp_path, monkeypatch):
    """PRJ-AC4: every primitive the guard reaches targets a path check_write approved."""
    footage, project = ready
    approved, recorded = [], []

    real_check = guard.check_write

    def recording_check(target):
        resolved = real_check(target)
        approved.append(resolved)
        return resolved

    monkeypatch.setattr(guard, "check_write", recording_check)

    def record(real, *path_args):
        """Wrap `real` so the arguments at positions `path_args` are recorded on each call."""

        def fake(*args, **kwargs):
            for index in path_args:
                if index < len(args) and (path := _recorded_path(args[index])) is not None:
                    recorded.append(path)
            return real(*args, **kwargs)

        return fake

    patches = [
        (builtins, "open", 0),
        (io, "open", 0),
        (os, "open", 0),
        (os, "replace", 0, 1),
        (os, "rename", 0, 1),
        (shutil, "move", 0, 1),
        (np, "save", 0),
        (pathlib.Path, "open", 0),
        (pathlib.Path, "write_bytes", 0),
        (pathlib.Path, "write_text", 0),
        (pathlib.Path, "unlink", 0),
        (pathlib.Path, "rmdir", 0),
        (pathlib.Path, "mkdir", 0),
        (PIL.Image.Image, "save", 1),
    ]
    for owner, name, *path_args in patches:
        monkeypatch.setattr(owner, name, record(getattr(owner, name), *path_args))

    (project / "sub").mkdir()
    (project / "dir").mkdir()
    (project / "old.bin").write_bytes(b"o")
    image = Image.new("RGB", (2, 2))
    write_bytes(project / "a.bin", b"a")
    write_text(project / "sub" / ".." / "b.txt", "b")
    delete(project / "b.txt")
    remove_dir(project / "sub")
    make_dir(project / "new" / "deeper", parents=True)
    move(project / "a.bin", project / "moved.bin")
    move(project / "dir", project / "dir2")
    replace(project / "moved.bin", project / "old.bin")
    save_image(image, project / "x.png")
    save_npy(project / "x.npy", np.zeros(3))

    refused = [
        footage / "DSC0001.ARW",
        footage / "new.bin",
        footage / "empty",
        footage / "a" / "b",
        footage.parent,
        project / ".." / "shoot" / "footage" / "x",
    ]
    refused_calls = [
        lambda: write_bytes(footage / "DSC0001.ARW", b"x"),
        lambda: write_bytes(footage / "new.bin", b"x"),
        lambda: write_text(project / ".." / "shoot" / "footage" / "x", "x"),
        lambda: delete(footage / "DSC0001.ARW"),
        lambda: remove_dir(footage / "empty"),
        lambda: make_dir(footage / "a" / "b", parents=True),
        lambda: move(footage / "DSC0001.ARW", project / "m.ARW"),
        lambda: move(project / "old.bin", footage / "new.bin"),
        lambda: move(footage.parent, project / "shoot"),
        lambda: replace(footage / "DSC0001.ARW", project / "old.bin"),
        lambda: replace(project / "old.bin", footage / "DSC0001.ARW"),
        lambda: replace(footage.parent, project / "shoot"),
        lambda: save_image(image, footage / "new.bin", format="PNG"),
        lambda: save_npy(footage / "new.bin", np.zeros(3)),
    ]
    for call in refused_calls:
        with pytest.raises(FootageWriteError):
            call()

    monkeypatch.undo()

    assert recorded, "the guard reached no patched primitive"
    recorded_resolved = {p.resolve() for p in recorded}
    assert recorded_resolved <= set(approved)
    assert not {t.resolve() for t in refused} & recorded_resolved
    assert _snapshot(footage) == {"DSC0001.ARW": b"raw", "empty": None}


# PRJ-AC4 part 2

OS_CALLS = {
    "open",
    "remove",
    "unlink",
    "rmdir",
    "removedirs",
    "rename",
    "renames",
    "replace",
    "mkdir",
    "makedirs",
    "link",
    "symlink",
    "truncate",
    "system",
    "popen",
}
SHUTIL_CALLS = {
    "copy",
    "copy2",
    "copyfile",
    "copytree",
    "copymode",
    "copystat",
    "move",
    "rmtree",
    "make_archive",
    "unpack_archive",
    "chown",
}
CHANGING_METHODS = {
    "write_text",
    "write_bytes",
    "unlink",
    "rmdir",
    "mkdir",
    "touch",
    "symlink_to",
    "hardlink_to",
    "save",
    "tofile",
}
BANNED_IMPORTS = {"tifffile", "subprocess"}
ASYNCIO_CALLS = {
    "create_subprocess_exec",
    "create_subprocess_shell",
    "subprocess_exec",
    "subprocess_shell",
}
ASYNCIO_IMPORTS = {"subprocess", "create_subprocess_exec", "create_subprocess_shell"}


def _module_call_flagged(module, name):
    if module == "os":
        return name in OS_CALLS or name.startswith(("spawn", "exec"))
    if module == "shutil":
        return name in SHUTIL_CALLS
    if module == "numpy":
        return name.startswith("save") or name == "tofile"
    return False


def _mode_arg(call, index):
    """The open mode argument at positional `index` or `mode=`; a `*`/`**` counts as one."""
    for i, arg in enumerate(call.args):
        if isinstance(arg, ast.Starred) or i == index:
            return arg
    for keyword in call.keywords:
        if keyword.arg in ("mode", None):
            return keyword.value
    return None


def _writes(mode):
    if mode is None:
        return False
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return any(c in mode.value for c in "wax+")
    return True


def _call_flagged(call, modules):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id == "open" and _writes(_mode_arg(call, 1))
    if not isinstance(func, ast.Attribute):
        return False
    if func.attr in ASYNCIO_CALLS:
        return True
    module = modules.get(func.value.id) if isinstance(func.value, ast.Name) else None
    if module == "io" and func.attr == "open":
        return _writes(_mode_arg(call, 1))
    if _module_call_flagged(module, func.attr):
        return True
    if func.attr == "open":
        return _writes(_mode_arg(call, 0))
    if func.attr in CHANGING_METHODS:
        return True
    return func.attr in ("rename", "replace") and len(call.args) == 1


def _node_flagged(node, modules):
    if isinstance(node, ast.Import):
        return any(
            alias.name.split(".")[0] in BANNED_IMPORTS or alias.name == "asyncio.subprocess"
            for alias in node.names
        )
    if isinstance(node, ast.ImportFrom):
        module = (node.module or "").split(".")[0]
        if module in BANNED_IMPORTS or node.module == "asyncio.subprocess":
            return True
        if node.module == "asyncio" and any(alias.name in ASYNCIO_IMPORTS for alias in node.names):
            return True
        return node.module in ("os", "shutil", "numpy") and any(
            _module_call_flagged(node.module, alias.name) for alias in node.names
        )
    if isinstance(node, ast.Name):
        return node.id == "allow_empty"
    if isinstance(node, ast.Attribute) and node.attr == "allow_empty":
        return True
    if isinstance(node, (ast.keyword, ast.arg)):
        return node.arg == "allow_empty"
    if isinstance(node, ast.Call):
        return _call_flagged(node, modules)
    return False


def scan_source(source, filename="<snippet>"):
    """`file:line` of every direct filesystem change PRJ-AC4 forbids outside the guard."""
    tree = ast.parse(source, filename)
    modules = {"os": "os", "shutil": "shutil", "io": "io", "numpy": "numpy", "np": "numpy"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    modules[alias.asname] = alias.name
                else:
                    top = alias.name.split(".")[0]
                    modules[top] = top
    return sorted(
        {f"{filename}:{node.lineno}" for node in ast.walk(tree) if _node_flagged(node, modules)}
    )


def test_no_writes_outside_guard():
    """PRJ-AC4: no module in lapse/ other than lapse/guard.py changes the filesystem directly."""
    hits = []
    for path in sorted((ROOT / "lapse").rglob("*.py")):
        if path != ROOT / "lapse" / "guard.py":
            source = path.read_text(encoding="utf-8")
            hits += scan_source(source, path.relative_to(ROOT).as_posix())
    assert hits == []


# Made-up photo folders and pictures in a temp folder, and screenshots: no footage near them.
REVIEW_WRITES = {
    "image.save(str(path), quality=92)",
    "folder.mkdir(parents=True, exist_ok=True)",
    '(folder / f"DSC{i:05d}.ARW").write_bytes(b"")',
    '(folder / ".lapse").mkdir()',
    'window.grab().save(str(out / f"{label}.png"))',
    'window.grab().save(str(out / f"{label}-frame-{session.frame:04d}.png"))',
}


def test_the_owner_recipes_write_through_the_guard():
    """PRJ-R5: `tools/review.py` runs on the owner's photos, so a new direct write is refused."""
    source = (ROOT / "tools" / "review.py").read_text(encoding="utf-8")
    lines = [source.splitlines()[int(hit.split(":")[1]) - 1] for hit in scan_source(source)]
    lines = {line.strip() for line in lines}
    checked = ("guard.", "project.save(", "project_store.save(", "with Image.open(")
    assert {line for line in lines if not line.startswith(checked)} == REVIEW_WRITES


FLAGGED_SNIPPETS = [
    'open(p, "w")',
    "open(p, mode)",
    'Path(p).open("a")',
    'p.write_text("x")',
    "p.unlink()",
    "p.rename(q)",
    "os.remove(p)",
    "shutil.rmtree(p)",
    "img.save(p)",
    "np.save(p, a)",
    "import tifffile",
    "import subprocess",
    "guard.init([], allow_empty=True)",
    'io.open(p, "wb")',
    'open(p, mode="x")',
    "os.open(p, os.O_RDONLY)",
    "p.replace(q)",
    "os.replace(p, q)",
    "os.makedirs(p)",
    "os.execv(p, a)",
    "shutil.copy2(p, q)",
    "np.savez(p, a)",
    "a.tofile(p)",
    "from subprocess import run",
    "from os import remove",
    "from shutil import move",
    "import os as o\no.unlink(p)",
    "import shutil as sh\nsh.move(p, q)",
    "import numpy as n\nn.save(p, a)",
    "asyncio.create_subprocess_exec(p)",
    "asyncio.create_subprocess_shell(c)",
    "loop.subprocess_exec(f, p)",
    "loop.subprocess_shell(f, c)",
    "import asyncio.subprocess",
    "from asyncio import subprocess",
    "from asyncio import create_subprocess_exec",
    "from asyncio import create_subprocess_shell",
    "from asyncio.subprocess import PIPE",
    "os.system(c)",
    "os.popen(c)",
    "os.spawnv(m, p, a)",
    "import subprocess as sp",
]
CLEAN_SNIPPETS = [
    'open(p, "rb")',
    "open(p)",
    's.replace("a", "b")',
    "arr.copy()",
    'Path(p).open("r")',
    "os.path.join(p, q)",
    "from os import path",
    "import asyncio",
    "asyncio.run(main())",
]


@pytest.mark.parametrize("snippet", FLAGGED_SNIPPETS)
def test_scanner_flags_filesystem_change(snippet):
    assert scan_source(snippet) != []


@pytest.mark.parametrize("snippet", CLEAN_SNIPPETS)
def test_scanner_passes_reads_and_non_filesystem_calls(snippet):
    assert scan_source(snippet) == []


def test_scanner_reports_file_and_line():
    assert scan_source('x = 1\nPath("x").unlink()\n', "lapse/core/a.py") == ["lapse/core/a.py:2"]


class _Flaky:
    """Stub for os.replace / shutil.move: raises `errors` in turn, then succeeds."""

    def __init__(self, errors):
        self.errors = list(errors)
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)


class _FakeClock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    fake = _FakeClock()
    monkeypatch.setattr(guard.time, "monotonic", fake.monotonic)
    monkeypatch.setattr(guard.time, "sleep", fake.sleep)
    return fake


def _retry_cases(monkeypatch, stub, name):
    """The guard operation named `name` with its underlying call replaced by `stub`."""
    if name == "replace":
        monkeypatch.setattr(os, "replace", stub)
        return replace
    if name == "delete":
        monkeypatch.setattr(Path, "unlink", lambda self, *a, **k: stub())
        return lambda src, dst: (delete(dst), Path(dst).resolve())[1]
    monkeypatch.setattr(shutil, "move", stub)
    return move


@pytest.mark.parametrize("name", ["replace", "move", "delete"])
def test_retry_succeeds_after_two_permission_errors(ready, monkeypatch, clock, name):
    """PRJ-AC10: two PermissionErrors then success returns the destination."""
    _, project = ready
    stub = _Flaky([PermissionError("busy"), PermissionError("busy")])
    operation = _retry_cases(monkeypatch, stub, name)
    (project / "src.bin").write_bytes(b"s")
    result = operation(project / "src.bin", project / "dst.bin")
    assert result == (project / "dst.bin").resolve()
    assert stub.calls == 3


@pytest.mark.parametrize("name", ["replace", "move", "delete"])
def test_retry_gives_up_after_one_second(ready, monkeypatch, clock, name):
    """PRJ-AC10: a persistent PermissionError is re-raised after about 1 s."""
    _, project = ready
    error = PermissionError("busy")
    stub = _Flaky([error] * 1000)
    operation = _retry_cases(monkeypatch, stub, name)
    (project / "src.bin").write_bytes(b"s")
    with pytest.raises(PermissionError) as raised:
        operation(project / "src.bin", project / "dst.bin")
    assert raised.value is error
    assert stub.calls > 5
    assert clock.now == pytest.approx(1.0, abs=0.06)


@pytest.mark.parametrize("name", ["replace", "move", "delete"])
def test_retry_not_called_for_footage_destination(ready, monkeypatch, clock, name):
    """PRJ-AC10: a refused destination never reaches the underlying call."""
    footage, project = ready
    stub = _Flaky([])
    operation = _retry_cases(monkeypatch, stub, name)
    (project / "src.bin").write_bytes(b"s")
    with pytest.raises(FootageWriteError):
        operation(project / "src.bin", footage / "new.bin")
    assert stub.calls == 0


@pytest.mark.parametrize("name", ["replace", "move", "delete"])
def test_retry_ignores_other_errors(ready, monkeypatch, clock, name):
    """PRJ-AC10: an error other than PermissionError is not retried."""
    _, project = ready
    stub = _Flaky([FileNotFoundError("gone")])
    operation = _retry_cases(monkeypatch, stub, name)
    (project / "src.bin").write_bytes(b"s")
    with pytest.raises(FileNotFoundError):
        operation(project / "src.bin", project / "dst.bin")
    assert stub.calls == 1
    assert clock.now == 0.0


@pytest.mark.parametrize("error", [None, OSError("this drive cannot flush")])
def test_replace_puts_the_data_on_the_disk_before_the_rename(ready, monkeypatch, error):
    """PRJ-AC3: a file renamed before its data is written holds zeros after a power cut."""
    _, project = ready
    source, target = project / "new.tmp", project / "project.json"
    source.write_bytes(b"new")
    steps = []
    rename = os.replace

    def flush(number):
        steps.append("data" if os.path.samestat(os.fstat(number), source.stat()) else "other")
        if error is not None:
            raise error

    monkeypatch.setattr(os, "fsync", flush)
    monkeypatch.setattr(os, "replace", lambda *a: (steps.append("rename"), rename(*a)))
    replace(source, target)
    assert steps == ["data", "rename"] and target.read_bytes() == b"new"


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows-only: only Windows refuses to delete a file another handle holds open",
)
def test_delete_waits_for_open_handle(ready):
    """PRJ-AC10: delete of a file held open for 0.2 s succeeds once it is closed."""
    _, project = ready
    target = project / "target.bin"
    target.write_bytes(b"old")
    opened = threading.Event()

    def hold():
        with open(target, "rb"):
            opened.set()
            time.sleep(0.2)

    thread = threading.Thread(target=hold)
    thread.start()
    opened.wait()
    try:
        delete(project / "target.bin")
    finally:
        thread.join()
    assert not target.exists()


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows-only: only Windows refuses to replace a file another handle holds open",
)
def test_replace_waits_for_open_handle(ready):
    """PRJ-AC10: replace onto a file held open for 0.2 s succeeds once it is closed."""
    _, project = ready
    target = project / "target.bin"
    target.write_bytes(b"old")
    (project / "new.bin").write_bytes(b"new")
    opened = threading.Event()

    def hold():
        with open(target, "rb"):
            opened.set()
            time.sleep(0.2)

    thread = threading.Thread(target=hold)
    thread.start()
    opened.wait()
    try:
        replace(project / "new.bin", target)
    finally:
        thread.join()
    assert target.read_bytes() == b"new"


# PRJ-R5 item 4, PRJ-AC13: the footage folder's first-level `.lapse` is writable


@pytest.fixture
def lapse(ready):
    footage, project = ready
    (footage / ".lapse").mkdir()
    return footage / ".lapse"


def test_allows_lapse_folder_and_below(ready):
    footage, _ = ready
    make_dir(footage / ".lapse")
    write_text(footage / ".lapse" / "project.json", "{}")
    make_dir(footage / ".lapse" / "cache" / "browse", parents=True)
    write_bytes(footage / ".lapse" / "cache" / "browse" / "a.jpg", b"jpg")
    assert (footage / ".lapse" / "cache" / "browse" / "a.jpg").read_bytes() == b"jpg"


@pytest.mark.parametrize(
    "relative",
    [
        "DSC0001.ARW",
        "DSC0001.xmp",
        ".lapse2/a",
        ".Lapse backup/a",
        "sub/.lapse/a",
        ".lapse/../DSC0001.ARW",
        "empty/.lapse",
    ],
)
def test_lapse_refuses_other_paths(lapse, relative):
    footage = lapse.parent
    _assert_refused(footage / relative, footage)


def test_lapse_refuses_data_stream_when_windows(lapse, monkeypatch):
    monkeypatch.setattr(guard, "WINDOWS", True)
    _assert_refused(str(lapse) + ":stream", lapse.parent)


def test_lapse_name_is_case_insensitive_when_windows(ready, monkeypatch):
    footage, _ = ready
    monkeypatch.setattr(guard, "WINDOWS", True)
    check_write(footage / ".LAPSE" / "a")


def test_lapse_name_is_exact_when_not_windows(ready, monkeypatch):
    footage, _ = ready
    monkeypatch.setattr(guard, "WINDOWS", False)
    with pytest.raises(FootageWriteError):
        check_write(footage / ".LAPSE" / "a")
    check_write(footage / ".lapse" / "a")


def test_lapse_symlink_to_other_footage_folder_is_refused(ready):
    footage, _ = ready
    _link_dir(footage / "empty", footage / ".lapse")
    _assert_refused(footage / ".lapse" / "a", footage)
    assert list((footage / "empty").iterdir()) == []


def test_lapse_through_outside_link_to_footage(ready, tmp_path):
    footage, _ = ready
    (footage / ".lapse").mkdir()
    link = tmp_path / "link"
    _link_dir(footage, link)
    _assert_refused(link / "DSC0001.ARW", footage)
    write_text(link / ".lapse" / "a", "x")
    assert (footage / ".lapse" / "a").read_text() == "x"


def test_lapse_second_footage_folder_has_its_own(tmp_path):
    first, second = tmp_path / "one", tmp_path / "two"
    first.mkdir()
    second.mkdir()
    guard.init([first, second])
    check_write(second / ".lapse" / "a")
    with pytest.raises(FootageWriteError):
        check_write(first / "two" / ".lapse")
    check_write(first / ".lapse")


def _lapse_operations(footage, project):
    lap = footage / ".lapse"
    return {
        "delete": (lambda p: delete(p / "f.bin"), "f.bin"),
        "remove_dir": (lambda p: remove_dir(p / "d"), "d"),
        "make_dir": (lambda p: make_dir(p / "new" / "deep", parents=True), "new"),
        "move_src": (lambda p: move(p / "f.bin", project / "moved.bin"), "f.bin"),
        "move_dst": (lambda p: move(project / "a.bin", p / "moved.bin"), "moved.bin"),
        "replace_src": (lambda p: replace(p / "f.bin", project / "moved.bin"), "f.bin"),
        "replace_dst": (lambda p: replace(project / "a.bin", p / "f.bin"), "f.bin"),
        "save_image": (lambda p: save_image(Image.new("RGB", (2, 2)), p / "x.png"), "x.png"),
        "save_npy": (lambda p: save_npy(p / "x.npy", np.zeros(3)), "x.npy"),
    }, lap


@pytest.mark.parametrize(
    "name",
    ["delete", "remove_dir", "make_dir", "move_src", "move_dst", "replace_src", "replace_dst"]
    + ["save_image", "save_npy"],
)
def test_lapse_allows_operation(lapse, dirs, name):
    footage, project = dirs
    (lapse / "f.bin").write_bytes(b"f")
    (lapse / "d").mkdir()
    (project / "a.bin").write_bytes(b"a")
    ops, _ = _lapse_operations(footage, project)
    ops[name][0](lapse)
    gone = name in {"delete", "remove_dir", "move_src", "replace_src"}
    assert (lapse / ops[name][1]).exists() is not gone


@pytest.mark.parametrize(
    "name",
    ["delete", "remove_dir", "make_dir", "move_src", "move_dst", "replace_src", "replace_dst"]
    + ["save_image", "save_npy"],
)
def test_lapse_refuses_same_operation_on_footage(lapse, dirs, tmp_path, name):
    footage, project = dirs
    ops, _ = _lapse_operations(footage, project)
    (footage / "empty" / "f.bin").write_bytes(b"f")
    (footage / "empty" / "d").mkdir()
    before = _snapshot(tmp_path)
    with pytest.raises(FootageWriteError):
        ops[name][0](footage / "empty")
    assert _snapshot(tmp_path) == before


def test_lapse_remove_link_inside_lapse(lapse, tmp_path):
    target = tmp_path / "project" / "t.bin"
    target.write_bytes(b"t")
    _link_file(target, lapse / "ln")
    remove_link(lapse / "ln")
    assert not (lapse / "ln").is_symlink()
    assert target.read_bytes() == b"t"


def test_lapse_remove_link_refused_next_to_footage_files(lapse, tmp_path):
    footage = lapse.parent
    target = tmp_path / "project" / "t.bin"
    target.write_bytes(b"t")
    _link_file(target, footage / "empty" / "ln")
    with pytest.raises(FootageWriteError):
        remove_link(footage / "empty" / "ln")
    assert (footage / "empty" / "ln").is_symlink()


def test_lapse_move_itself_to_project(lapse, dirs):
    footage, project = dirs
    (lapse / "f.bin").write_bytes(b"f")
    move(lapse, project / "moved")
    assert (project / "moved" / "f.bin").read_bytes() == b"f"
    assert not lapse.exists()


def test_lapse_move_containing_footage_still_refused(lapse):
    footage = lapse.parent
    with pytest.raises(FootageWriteError):
        move(footage.parent, footage.parent.parent / "elsewhere")


def test_lapse_run_in_lapse_starts_program(lapse, stand_in):
    output = lapse / "out.txt"
    result = run(_stand_in_args(stand_in, output), outputs=[output], cwd=lapse)
    assert stand_in[1].read_text() == "started"
    assert result.returncode == EXIT_CODE


def test_lapse_run_refuses_output_and_cwd_outside_it(lapse, stand_in, no_launch):
    footage = lapse.parent
    output = footage / "out.bin"
    with pytest.raises(FootageWriteError):
        run(_stand_in_args(stand_in, output), outputs=[output], cwd=lapse)
    with pytest.raises(FootageWriteError):
        run(_stand_in_args(stand_in, lapse / "o"), outputs=[lapse / "o"], cwd=footage)
    assert not stand_in[1].exists()
    assert not output.exists()


# remove_tree


def _tree(project):
    tree = project / "tmp"
    (tree / "a" / "b").mkdir(parents=True)
    (tree / "f.bin").write_bytes(b"f")
    (tree / "a" / "b" / "g.bin").write_bytes(b"g")
    return tree


def test_remove_tree_removes_nested_tree(ready):
    footage, project = ready
    tree = _tree(project)
    remove_tree(tree, project)
    assert not tree.exists()
    assert (project / "a.bin").read_bytes() == b"a"
    assert (footage / "DSC0001.ARW").read_bytes() == b"raw"


def test_remove_tree_removes_a_link_inside_without_entering_it(ready, tmp_path):
    _, project = ready
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.bin").write_bytes(b"k")
    tree = _tree(project)
    _link_dir(outside, tree / "a" / "link")
    remove_tree(tree, project)
    assert not tree.exists()
    assert _snapshot(outside) == {"keep.bin": b"k"}


def test_remove_tree_refuses_a_link_as_target(ready, tmp_path):
    _, project = ready
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.bin").write_bytes(b"k")
    _link_dir(outside, project / "link")
    before = _snapshot(tmp_path)
    with pytest.raises(PermissionError):
        remove_tree(project / "link", project)
    assert _snapshot(tmp_path) == before


def test_remove_tree_refuses_a_link_inside_pointing_into_footage_and_removes_nothing(ready):
    footage, project = ready
    tree = _tree(project)
    _link_dir(footage, tree / "a" / "link")
    before = _snapshot(project.parent)
    with pytest.raises(FootageWriteError):
        remove_tree(tree, project)
    assert _snapshot(project.parent) == before


def test_remove_tree_refuses_footage_and_what_holds_it(ready):
    footage, project = ready
    holder = footage.parent
    before = _snapshot(holder.parent)
    for target, inside in (
        (footage, holder),
        (footage / "empty", footage),
        (holder, holder.parent),
    ):
        with pytest.raises(PermissionError):
            remove_tree(target, inside)
    assert _snapshot(holder.parent) == before


def test_remove_tree_refuses_a_target_not_strictly_inside(ready, tmp_path):
    _, project = ready
    tree = _tree(project)
    other = tmp_path / "other"
    other.mkdir()
    before = _snapshot(tmp_path)
    for target, inside in ((project, project), (tree, other), (other, project), (tree, tree)):
        with pytest.raises(PermissionError):
            remove_tree(target, inside)
    with pytest.raises(PermissionError):
        remove_tree(tree / ".." / "..", project)
    assert _snapshot(tmp_path) == before


def test_remove_tree_refuses_project_data_roots_and_home(ready, tmp_path, monkeypatch):
    footage, project = ready
    data = footage / ".lapse"
    data.mkdir()
    (data / "x.bin").write_bytes(b"x")
    (project / "sub").mkdir()
    (project / "sub" / "project.json").write_text("{}")
    home = project / "home"
    (home / "inner").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    before = _snapshot(tmp_path)
    for target, inside in (
        (data, footage),
        (project / "sub", project),
        (home, project),
        (Path(tmp_path.anchor), Path(tmp_path.anchor)),
    ):
        with pytest.raises(PermissionError):
            remove_tree(target, inside)
    assert _snapshot(tmp_path) == before


def test_remove_tree_allows_a_tree_in_data_folder(ready):
    footage, _ = ready
    data = footage / ".lapse"
    tree = data / "lightcraft-base-tmp"
    (tree / "d").mkdir(parents=True)
    (tree / "d" / "x.bin").write_bytes(b"x")
    remove_tree(tree, data)
    assert data.is_dir() and not tree.exists()


def test_remove_tree_refused_before_init(dirs):
    _, project = dirs
    tree = _tree(project)
    with pytest.raises(GuardNotInitialisedError):
        remove_tree(tree, project)
    assert tree.is_dir()


def test_remove_tree_is_not_shutil_rmtree():
    assert (
        "rmtree"
        not in (ROOT / "lapse" / "guard.py")
        .read_text(encoding="utf-8")
        .split("def remove_tree")[1]
        .split("def make_dir")[0]
    )


def test_remove_tree_removes_only_a_direct_child_of_inside(ready):
    _, project = ready
    tree = _tree(project)
    deeper = tree / "a"
    sibling = project / "lightcraft-library"
    sibling.mkdir()
    (sibling / "library.sqlite").write_bytes(b"db")
    before = _snapshot(project)
    with pytest.raises(PermissionError):
        remove_tree(deeper, project)  # inside the project, but not a direct child
    assert _snapshot(project) == before
    remove_tree(tree, project)
    assert not tree.exists() and (sibling / "library.sqlite").read_bytes() == b"db"


def test_remove_tree_refuses_a_dotdot_path_to_a_sibling(ready):
    _, project = ready
    tree = _tree(project)
    sibling = project / "lightcraft-library"
    sibling.mkdir()
    (sibling / "library.sqlite").write_bytes(b"db")
    before = _snapshot(project)
    for target, inside in (
        (tree / ".." / "lightcraft-library", project),
        (str(tree) + "/../lightcraft-library", project),
        (sibling, tree / ".."),
        (project / "x" / ".." / "tmp", project),
    ):
        with pytest.raises(PermissionError):
            remove_tree(target, inside)
    assert _snapshot(project) == before


def test_create_text_falls_back_when_hard_links_are_missing(ready, monkeypatch):
    _, project = ready
    monkeypatch.setattr(guard, "WINDOWS", False)

    def no_link(source, target):
        raise PermissionError(errno.EPERM, "no hard links")

    monkeypatch.setattr(guard.os, "link", no_link)
    target = project / "new.lock"
    assert guard.create_text(target, "ok") == target.resolve()
    assert target.read_text(encoding="utf-8") == "ok"
    assert sorted(p.name for p in project.iterdir()) == ["a.bin", "new.lock"]
    with pytest.raises(FileExistsError):
        guard.create_text(target, "second")
    assert target.read_text(encoding="utf-8") == "ok"
    assert sorted(p.name for p in project.iterdir()) == ["a.bin", "new.lock"]


def test_create_text_other_link_errors_propagate(ready, monkeypatch):
    _, project = ready
    monkeypatch.setattr(guard, "WINDOWS", False)

    def broken(source, target):
        raise OSError(errno.EIO, "io error")

    monkeypatch.setattr(guard.os, "link", broken)
    with pytest.raises(OSError):
        guard.create_text(project / "new.lock", "ok")
    assert sorted(p.name for p in project.iterdir()) == ["a.bin"]


def test_create_text_on_windows_renames_and_never_overwrites(ready, monkeypatch):
    _, project = ready
    monkeypatch.setattr(guard, "WINDOWS", True)

    def no_link(source, target):
        raise AssertionError("os.link must not be used on Windows")

    monkeypatch.setattr(guard.os, "link", no_link)
    real_rename = os.rename

    def rename(source, target):
        if Path(target).exists():  # what Windows does: refuse to replace
            raise FileExistsError(target)
        real_rename(source, target)

    monkeypatch.setattr(guard.os, "rename", rename)
    target = project / "new.lock"
    guard.create_text(target, "ok")
    with pytest.raises(FileExistsError):
        guard.create_text(target, "second")
    assert target.read_text(encoding="utf-8") == "ok"
    assert sorted(p.name for p in project.iterdir()) == ["a.bin", "new.lock"]


def test_create_text_ignores_a_temp_file_that_cannot_be_removed(ready, monkeypatch):
    _, project = ready
    real_unlink = Path.unlink

    def unlink(self, missing_ok=False):
        if self.name.endswith(".tmp"):
            raise PermissionError(errno.EACCES, "held open")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    target = project / "new.lock"
    assert guard.create_text(target, "ok") == target.resolve()
    assert target.read_text(encoding="utf-8") == "ok"


# --- `run` with `on_line`: the streaming path, on a real small program -----------------------


def _python(code, *args):
    return [sys.executable, "-c", code, *[str(a) for a in args]]


def test_streaming_run_gives_each_line_while_the_program_runs_and_all_of_it_after(ready):
    footage, project = ready
    code = (
        "import sys, time\n"
        "print('{\"n\": 1}', flush=True)\n"
        "time.sleep(0.3)\n"
        "print('{\"n\": 2}', flush=True)\n"
    )
    seen = []
    start = time.monotonic()

    def on_line(text):
        seen.append((text, time.monotonic() - start))

    result = run(_python(code), outputs=[], cwd=project, on_line=on_line)
    assert [text for text, _ in seen] == ['{"n": 1}', '{"n": 2}']
    assert seen[0][1] < seen[1][1] - 0.15  # the first line came before the program ended
    assert result.returncode == 0 and result.stdout.decode().splitlines() == [t for t, _ in seen]


def test_streaming_run_does_not_deadlock_on_a_flood_of_stderr(ready):
    _, project = ready
    code = "import sys\nsys.stderr.write('e' * 5_000_000)\nsys.stderr.flush()\nprint('done')\n"
    lines = []
    result = run(_python(code), outputs=[], cwd=project, on_line=lines.append)
    assert lines == ["done"] and len(result.stderr) == 5_000_000


def test_streaming_run_passes_env_to_the_program(ready, monkeypatch):
    _, project = ready
    monkeypatch.delenv("LAPSE_TEST_STREAM", raising=False)
    code = (
        "import os\n"
        "print(os.environ.get('LAPSE_TEST_STREAM'), os.environ.get('PATH') is not None)\n"
    )
    lines = []
    run(
        _python(code),
        outputs=[],
        cwd=project,
        on_line=lines.append,
        env={"LAPSE_TEST_STREAM": "yes"},
    )
    assert lines == ["yes True"]  # added to the environment, not instead of it
    plain = []
    run(_python(code), outputs=[], cwd=project, on_line=plain.append)
    assert plain == ["None True"]


def test_streaming_run_raises_the_error_of_on_line_after_the_program_ended(ready):
    _, project = ready
    marker = project / "ended.txt"
    code = (
        "import sys, time\nprint('first', flush=True)\ntime.sleep(0.2)\n"
        "open(sys.argv[1], 'w').write('x')\nprint('last', flush=True)\n"
    )

    def on_line(text):
        raise OSError(errno.ENOSPC, "disk full")

    with pytest.raises(OSError, match="disk full"):
        run(_python(code, marker), outputs=[], cwd=project, on_line=on_line)
    assert marker.exists()  # the program was left to end


def test_streaming_run_cancel_returns_in_bounded_time_and_reaps(ready):
    _, project = ready
    code = "import time\nprint('started', flush=True)\ntime.sleep(60)\n"
    started = threading.Event()

    def on_line(text):
        started.set()

    begin = time.monotonic()
    with pytest.raises(RunCancelled):
        run(_python(code), outputs=[], cwd=project, on_line=on_line, cancelled=started.is_set)
    assert time.monotonic() - begin < 15


def test_streaming_run_refuses_an_output_in_the_photo_folder_before_it_starts(ready):
    footage, project = ready
    marker = project / "started.txt"
    code = "import sys\nopen(sys.argv[1], 'w').write('x')\n"
    with pytest.raises(FootageWriteError):
        run(_python(code, marker), outputs=[footage / "x.jpg"], cwd=project, on_line=print)
    assert not marker.exists()


def test_streaming_run_cancel_does_not_wait_for_a_grandchild_that_holds_the_pipes(
    ready, monkeypatch
):
    """A helper process that inherits stdout and stderr keeps the pipes open after the program
    is gone: the cancel must return after the bounded wait, not when that helper ends."""
    import signal

    _, project = ready
    monkeypatch.setattr(guard, "_TERMINATE_SECONDS", 1)
    pid_file = project / "grandchild.pid"
    code = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])\n"
        "open(sys.argv[1], 'w').write(str(child.pid))\n"
        "print('started', flush=True)\n"
        "time.sleep(60)\n"
    )
    started = threading.Event()
    begin = time.monotonic()
    try:
        with pytest.raises(RunCancelled):
            run(
                _python(code, pid_file),
                outputs=[],
                cwd=project,
                on_line=lambda text: started.set(),
                cancelled=started.is_set,
            )
        assert time.monotonic() - begin < 10  # the helper sleeps 20 s
    finally:
        if pid_file.exists():
            try:
                os.kill(int(pid_file.read_text()), signal.SIGTERM)
            except OSError:
                pass


def test_a_streaming_cancel_carries_the_stderr_read_until_then(ready):
    _, project = ready
    code = (
        "import sys, time\n"
        "print('out', flush=True)\n"
        "print('[profile] camera look: x', file=sys.stderr, flush=True)\n"
        "time.sleep(60)\n"
    )
    seen = threading.Event()
    with pytest.raises(RunCancelled) as stopped:
        run(
            _python(code),
            outputs=[],
            cwd=project,
            on_line=lambda text: seen.set(),
            cancelled=lambda: seen.is_set() and time.sleep(0.5) is None,
        )
    assert b"camera look: x" in stopped.value.stderr
