"""PRJ-R5 guarded writer: PRJ-AC1 refusals and allowed writes, PRJ-AC4 no unchecked writes."""

import builtins
import io
import os
import pathlib
import re
from pathlib import Path

import pytest

from lapse import guard
from lapse.guard import FootageWriteError, check_write, write_bytes, write_text

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def dirs(tmp_path):
    footage = tmp_path / "footage"
    project = tmp_path / "project"
    footage.mkdir()
    project.mkdir()
    (footage / "DSC0001.ARW").write_bytes(b"raw")
    return footage, project


def _snapshot(folder):
    return {
        p.relative_to(folder).as_posix(): (p.read_bytes() if p.is_file() else None)
        for p in folder.rglob("*")
    }


def _assert_refused(target, footage_dirs, footage):
    before = _snapshot(footage)
    with pytest.raises(FootageWriteError):
        check_write(target, footage_dirs)
    with pytest.raises(FootageWriteError):
        write_bytes(target, b"overwrite", footage_dirs)
    with pytest.raises(FootageWriteError):
        write_text(target, "overwrite", footage_dirs)
    assert _snapshot(footage) == before


def test_refuses_absolute_file_in_footage(dirs):
    footage, _ = dirs
    _assert_refused(footage / "DSC0001.ARW", [footage], footage)


def test_refuses_relative_path(dirs, monkeypatch):
    footage, project = dirs
    monkeypatch.chdir(project)
    _assert_refused(Path("..") / "footage" / "DSC0001.ARW", [footage], footage)
    monkeypatch.chdir(footage)
    _assert_refused("DSC0001.ARW", [footage], footage)


def test_refuses_dotdot_back_into_footage(dirs):
    footage, project = dirs
    _assert_refused(project / ".." / "footage" / "DSC0001.ARW", [footage], footage)


def test_refuses_footage_folder_itself(dirs):
    footage, project = dirs
    with pytest.raises(FootageWriteError):
        check_write(footage, [footage])
    with pytest.raises(FootageWriteError):
        check_write(project / ".." / "footage", [footage])


def test_refuses_case_only_difference_when_case_insensitive(dirs, monkeypatch):
    footage, _ = dirs
    monkeypatch.setattr(guard, "CASE_INSENSITIVE", True)
    _assert_refused(footage.parent / "FOOTAGE" / "dsc0001.arw", [footage], footage)


def test_allows_case_only_difference_when_case_sensitive(tmp_path, monkeypatch):
    # Folders that don't exist, so resolve() on Windows cannot normalise the case.
    footage = tmp_path / "missing_footage"
    monkeypatch.setattr(guard, "CASE_INSENSITIVE", False)
    target = tmp_path / "MISSING_FOOTAGE" / "dsc0001.arw"
    assert check_write(target, [footage]) == target.resolve()
    monkeypatch.setattr(guard, "CASE_INSENSITIVE", True)
    with pytest.raises(FootageWriteError):
        check_write(target, [footage])


def test_refuses_symlink_into_footage(dirs):
    footage, project = dirs
    link = project / "link"
    try:
        os.symlink(footage, link, target_is_directory=True)
    except OSError:
        pytest.skip("cannot create symlinks here")
    _assert_refused(link / "DSC0001.ARW", [footage], footage)
    _assert_refused(link / "new.bin", [footage], footage)


def test_refuses_second_of_several_footage_folders(dirs, tmp_path):
    footage, _ = dirs
    other = tmp_path / "other_footage"
    other.mkdir()
    _assert_refused(footage / "DSC0001.ARW", [other, footage], footage)


def test_refused_new_file_leaves_no_trace(dirs):
    footage, _ = dirs
    with pytest.raises(FootageWriteError) as exc:
        write_bytes(footage / "new.bin", b"x", [footage])
    assert not (footage / "new.bin").exists()
    assert str((footage / "new.bin").resolve()) in str(exc.value)
    assert str(footage.resolve()) in str(exc.value)


def test_allows_writes_in_project_folder(dirs):
    footage, project = dirs
    out = write_text(project / "a.txt", "hi", [footage])
    assert out == (project / "a.txt").resolve()
    assert out.read_text(encoding="utf-8") == "hi"
    out = write_bytes(project / "b.bin", b"\x00\x01", [footage])
    assert out == (project / "b.bin").resolve()
    assert out.read_bytes() == b"\x00\x01"


def test_allows_sibling_with_footage_name_prefix(dirs, tmp_path):
    footage, _ = dirs
    sibling = tmp_path / "footage2"
    sibling.mkdir()
    out = write_bytes(sibling / "a.bin", b"ok", [footage])
    assert out.read_bytes() == b"ok"


def test_empty_footage_dirs_refuses_nothing(dirs):
    _, project = dirs
    assert check_write(project / "a.txt", []) == (project / "a.txt").resolve()


def _is_write_mode(mode):
    return any(c in mode for c in "wax+")


def test_no_write_bypasses_check(dirs, monkeypatch):
    """PRJ-AC4: every write primitive reached by the writer targets a path check_write approved."""
    footage, project = dirs
    approved, written = [], []

    real_check = guard.check_write

    def recording_check(target, footage_dirs):
        resolved = real_check(target, footage_dirs)
        approved.append(resolved)
        return resolved

    monkeypatch.setattr(guard, "check_write", recording_check)

    real_open = builtins.open
    real_os_open = os.open
    real_path_open = pathlib.Path.open
    real_path_write_bytes = pathlib.Path.write_bytes
    real_path_write_text = pathlib.Path.write_text

    def fake_open(file, mode="r", *args, **kwargs):
        if _is_write_mode(mode) and not isinstance(file, int):
            written.append(Path(file))
        return real_open(file, mode, *args, **kwargs)

    def fake_os_open(path, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC):
            written.append(Path(path))
        return real_os_open(path, flags, *args, **kwargs)

    def fake_path_open(self, mode="r", *args, **kwargs):
        if _is_write_mode(mode):
            written.append(Path(self))
        return real_path_open(self, mode, *args, **kwargs)

    def fake_path_write_bytes(self, data):
        written.append(Path(self))
        return real_path_write_bytes(self, data)

    def fake_path_write_text(self, data, *args, **kwargs):
        written.append(Path(self))
        return real_path_write_text(self, data, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", fake_open)
    monkeypatch.setattr(io, "open", fake_open)
    monkeypatch.setattr(os, "open", fake_os_open)
    monkeypatch.setattr(pathlib.Path, "open", fake_path_open)
    monkeypatch.setattr(pathlib.Path, "write_bytes", fake_path_write_bytes)
    monkeypatch.setattr(pathlib.Path, "write_text", fake_path_write_text)

    write_bytes(project / "a.bin", b"a", [footage])
    write_text(project / "sub" / ".." / "b.txt", "b", [footage])
    refused = [footage / "DSC0001.ARW", footage / "new.bin", project / ".." / "footage" / "x"]
    for target in refused:
        with pytest.raises(FootageWriteError):
            write_bytes(target, b"x", [footage])
        with pytest.raises(FootageWriteError):
            write_text(target, "x", [footage])

    monkeypatch.undo()

    assert written, "the writer reached no patched primitive"
    assert {p.resolve() for p in written} <= set(approved)
    assert set(approved) == {(project / "a.bin").resolve(), (project / "b.txt").resolve()}
    refused_resolved = {t.resolve() for t in refused}
    assert not refused_resolved & {p.resolve() for p in written}


WRITE_CALL = re.compile(
    r"""\bopen\([^)]*["'][rbtwax+]*[wax+][rbtwax+]*["']"""
    r"|\.write_text\(|\.write_bytes\(|\bos\.open\(|\bos\.replace\(|\bos\.rename\("
    r"|\bshutil\.copy|\bshutil\.move|\.touch\(|\.mkdir\("
)


def test_no_writes_outside_guard():
    """PRJ-AC4: no module in lapse/ other than lapse/guard.py calls a file-write primitive."""
    offenders = [
        p.relative_to(ROOT).as_posix()
        for p in (ROOT / "lapse").rglob("*.py")
        if p != ROOT / "lapse" / "guard.py" and WRITE_CALL.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []
