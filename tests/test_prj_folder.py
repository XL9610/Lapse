"""PRJ-R1, PRJ-R6, PRJ-R7, PRJ-R10 and LC-R3: the project data in the photo folder's `.lapse`,
`--project` made optional, the lock at the first UI write and the recent photo-folder list."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from test_mcp import Bench as McpBench
from test_mcp import (  # noqa: F401  (the fixtures and helpers of the MCP tests)
    Client,
    _reset_guard,
    call,
    drive,
    finished,
    refusal,
    wait_until,
)
from test_run import listing, outside_lapse
from test_run import rig as _rig  # noqa: F401

import lapse.__main__ as entry
from lapse import guard, lock, recent
from lapse.core.frames import load_folder
from lapse.core.project import Project
from lapse.headless import BadArgs, find_project, resolve_project
from lapse.lightcraft import LightCraftConfig
from lapse.project import create, default_dir, open_project, save
from lapse.quick_preview import read_quick_preview
from lapse.sequence_cache import load_cache, meter_frames
from lapse.ui_session import OPENER_NAMES, Session

CONFIG = LightCraftConfig(cli=None, app=None, missing=())
START = datetime(2026, 1, 1, 5, 0, 0)


def reader(path):
    index = int(Path(path).stem[3:])
    return {
        "EXIF DateTimeOriginal": (START + timedelta(seconds=2 * index)).strftime(
            "%Y:%m:%d %H:%M:%S"
        ),
        "EXIF ExposureTime": "1/100",
        "EXIF FNumber": "8",
        "EXIF ISOSpeedRatings": "100",
        "EXIF ExposureProgram": "Manual",
        "Image Model": "ILCE",
    }


def decoder(path):
    return np.full((12, 16, 3), 0.1, np.float32), [2.0, 1.0, 1.5, 1.0]


def no_decode(path):
    raise AssertionError(f"decoded {path}")


@pytest.fixture
def footage(tmp_path):
    folder = tmp_path / "footage"
    folder.mkdir()
    for i in range(3):
        (folder / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
    return folder


@pytest.fixture
def rig(_rig):  # noqa: F811
    return _rig


def files(folder):
    return {
        p.relative_to(folder).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(folder.rglob("*"))
    }


class Calls:
    """A stand-in for `guard.run` that records the calls and exits with ``code``."""

    def __init__(self, code=0, error=None):
        self.calls = []
        self.code, self.error = code, error

    def __call__(self, args, *, outputs, cwd, cancelled=None):
        self.calls.append((list(args), [Path(o) for o in outputs], Path(cwd)))
        if self.error is not None:
            raise self.error
        return subprocess.CompletedProcess(args, self.code, b"", b"")


# --- AC1: reading writes nothing -------------------------------------------------------------


def test_shooting_info_and_quick_preview_write_nothing(footage, monkeypatch):
    """PRJ-AC11: reading makes no `.lapse`."""
    before = files(footage)
    writes = []

    def record(*args, **kwargs):
        writes.append(args)

    for name in ("write_text", "write_bytes", "delete", "make_dir", "replace", "move", "run"):
        monkeypatch.setattr(guard, name, record)
    loaded = load_folder(footage, reader)
    assert len(loaded.frames) == 3
    picture = read_quick_preview(loaded.frames[0].path, thumb_reader=lambda p: None)
    assert picture is None or picture.ndim == 3
    assert writes == []
    assert files(footage) == before
    assert not (footage / ".lapse").exists()


# --- AC2, AC3, AC4: the project.json form, lazy creation, rename -----------------------------


def test_first_cache_write_creates_lapse_and_a_save_has_no_footage_path(footage, tmp_path):
    """PRJ-AC11: `.lapse` comes with the first write; no absolute path in `project.json`."""
    guard.init([footage])
    data = default_dir(footage)
    assert not data.exists()
    frames = load_folder(footage, reader).frames
    meter_frames(data, frames, decoder=decoder)
    assert (data / "cache" / "frames.csv").is_file()
    assert set(load_cache(data)) == {f.path.name for f in frames}

    other = tmp_path / "other"
    other.mkdir()
    (other / "DSC0000.ARW").write_bytes(b"x")
    fresh = create(default_dir(other), other)
    fresh.keyframes = {"DSC0000.ARW": {}}
    save(default_dir(other), fresh)
    text = (default_dir(other) / "project.json").read_text(encoding="utf-8")
    parsed = json.loads(text)
    assert "footage" not in parsed and parsed["keyframes"] == {"DSC0000.ARW": {}}
    assert str(other) not in text and str(other.parent) not in text
    assert sorted(p.name for p in default_dir(other).iterdir()) == ["project.json"]


def test_rename_the_photo_folder_keeps_the_data_and_decodes_nothing(footage, tmp_path):
    """PRJ-AC11: a renamed photo folder."""
    guard.init([footage])
    data = default_dir(footage)
    project = create(data, footage)
    project.clip_range = (0, 2)
    project.keyframes = {"DSC0000.ARW": {}, "DSC0002.ARW": {}}
    save(data, project)
    meter_frames(data, load_folder(footage, reader).frames, decoder=decoder)
    moved = tmp_path / "moved"
    os.rename(footage, moved)
    opened = open_project(default_dir(moved)).project
    assert opened.footage == moved.resolve()
    assert opened.clip_range == (0, 2) and opened.keyframes == project.keyframes
    result = meter_frames(default_dir(moved), load_folder(moved, reader).frames, decoder=no_decode)
    assert sorted(result.lum) == [0, 1, 2]


def test_external_project_records_the_footage_and_old_forms_still_open(footage, tmp_path):
    guard.init([footage])
    external = tmp_path / "external"
    create(external, footage)
    parsed = json.loads((external / "project.json").read_text(encoding="utf-8"))
    assert parsed["footage"] == str(footage.resolve())
    assert open_project(external).project.footage == footage.resolve()
    assert not (footage / ".lapse").exists()
    # a project.json with no footage whose folder is not `.lapse` is a plain error
    del parsed["footage"]
    (external / "project.json").write_text(json.dumps(parsed), encoding="utf-8")
    with pytest.raises(ValueError, match="没有素材文件夹"):
        open_project(external)
    # an old project.json that stores the footage inside a `.lapse` still opens as stored
    data = default_dir(footage)
    data.mkdir()
    parsed["footage"] = str(footage.resolve())
    (data / "project.json").write_text(json.dumps(parsed), encoding="utf-8")
    assert open_project(data).project.footage == footage.resolve()


# --- AC8: the hidden attribute ---------------------------------------------------------------


def make_lock(data):
    lock.acquire(data, "cli")


def make_save(data):
    create(data, data.parent)


def make_cache(data):
    meter_frames(data, load_folder(data.parent, reader).frames, decoder=decoder)


@pytest.mark.parametrize("make", [make_lock, make_save, make_cache])
def test_new_lapse_gets_one_attrib_call_and_an_existing_one_none(footage, monkeypatch, make):
    guard.init([footage])
    stand_in = Calls()
    monkeypatch.setattr(guard, "WINDOWS", True)
    monkeypatch.setattr(guard, "run", stand_in)
    data = default_dir(footage)
    make(data)
    assert data.is_dir()
    resolved = data.resolve()
    assert stand_in.calls == [(["attrib", "+h", resolved], [resolved], resolved)]
    lock.release(data)
    make_lock(data)
    save(data, Project(footage=footage))
    assert len(stand_in.calls) == 1


@pytest.mark.parametrize(
    "stand_in",
    [Calls(code=5), Calls(error=OSError("no attrib")), Calls(error=guard.FootageWriteError("no"))],
)
def test_a_failing_attrib_is_swallowed(footage, monkeypatch, stand_in):
    guard.init([footage])
    monkeypatch.setattr(guard, "WINDOWS", True)
    monkeypatch.setattr(guard, "run", stand_in)
    data = default_dir(footage)
    lock.acquire(data, "cli")
    assert (data / lock.LOCK_FILE).is_file() and len(stand_in.calls) == 1
    lock.release(data)
    save(data, Project(footage=footage))
    assert (data / "project.json").is_file()


def test_no_program_starts_off_windows_and_an_external_folder_gets_no_call(
    footage, tmp_path, monkeypatch
):
    guard.init([footage])
    stand_in = Calls()
    monkeypatch.setattr(guard, "WINDOWS", False)
    monkeypatch.setattr(guard, "run", stand_in)
    lock.acquire(default_dir(footage), "cli")  # the switch is off on this platform
    assert stand_in.calls == []
    monkeypatch.setattr(guard, "WINDOWS", True)
    lock.acquire(tmp_path / "external", "cli")
    assert stand_in.calls == []


# --- AC5, AC6, AC7: `--project` optional -----------------------------------------------------


def run_args(rig, tmp_path, *extra):
    return ["run", str(rig.footage), "-o", str(tmp_path / "out.mp4"), *extra]


def test_run_without_project_writes_the_data_in_dot_lapse(rig, tmp_path):
    """PRJ-AC11: `lapse run` without `--project`."""
    rig.project_in_lapse = True
    before = set(os.listdir(rig.footage))
    assert entry.main(run_args(rig, tmp_path)) == 0
    data = rig.footage / ".lapse"
    assert set(os.listdir(rig.footage)) == before | {".lapse"}
    assert (data / "project.json").is_file() and not (data / lock.LOCK_FILE).exists()
    assert "footage" not in json.loads((data / "project.json").read_text(encoding="utf-8"))
    libraries = {str(c[0][c[0].index("--library") + 1]) for c in rig.calls if "--library" in c[0]}
    # the key frame library and the two render libraries in the project's cache (LC-AC11, LC-AC35)
    assert libraries == {
        str(data / "lightcraft-library"),
        str(data / "cache" / "render-library-0"),
        str(data / "cache" / "render-library-1"),
    }
    assert (tmp_path / "out.mp4").is_file()
    assert entry.main(run_args(rig, tmp_path, "--project", str(data), "--to", "3")) == 0


def test_run_with_an_external_project_leaves_the_footage_alone(rig, tmp_path):
    """PRJ-AC11: `--project` outside the footage (the rig compares the footage)."""
    project = tmp_path / "outside"
    assert entry.main(run_args(rig, tmp_path, "--project", str(project), "--to", "1")) == 0
    parsed = json.loads((project / "project.json").read_text(encoding="utf-8"))
    assert parsed["footage"] == str(rig.footage.resolve())


def link_dir(src, link):
    """Point `link` at `src`; a Windows junction when a symlink needs a privilege."""
    try:
        os.symlink(src, link, target_is_directory=True)
        return
    except OSError:
        pass
    if sys.platform == "win32":
        done = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(src)], capture_output=True
        )
        if done.returncode == 0:
            return
    pytest.skip("cannot create symlinks or junctions here")


def refused_projects(footage, tmp_path):
    (footage / "sub").mkdir()
    link = tmp_path / "link"
    link_dir(footage / "sub", link)
    return [
        footage / "sub",
        footage / ".lapse2",
        footage / ".lapse" / "x",
        footage / "sub" / ".lapse",
        footage,
        link,
    ]


def test_run_refuses_a_project_inside_the_footage(rig, tmp_path, capsys):
    """PRJ-AC11: `--project` elsewhere inside the footage."""
    for project in refused_projects(rig.footage, tmp_path):
        before = listing(rig.footage)
        assert entry.main(run_args(rig, tmp_path, "--project", str(project))) == 2
        err = capsys.readouterr().err
        assert "素材文件夹" in err and str(project.resolve()) in err
        assert entry.main(run_args(rig, tmp_path, "--project", str(project), "--json")) == 2
        error = json.loads(capsys.readouterr().out.splitlines()[-1])
        assert error["event"] == "error" and error["code"] == "bad_args"
        assert listing(rig.footage) == before
        assert not (rig.footage / ".lapse").exists()
    assert rig.calls == []


def test_resolve_project_default_and_refusals(footage, tmp_path):
    assert resolve_project(footage, None) == default_dir(footage.resolve())
    assert resolve_project(footage, footage / ".lapse") == default_dir(footage.resolve())
    assert resolve_project(footage, tmp_path / "outside") == (tmp_path / "outside").resolve()
    for project in refused_projects(footage, tmp_path):
        with pytest.raises(BadArgs):
            resolve_project(footage, project)


def test_status_of_the_photo_folder_equals_its_dot_lapse(rig, tmp_path, capsys):
    rig.project_in_lapse = True
    assert entry.main(run_args(rig, tmp_path, "--to", "3")) == 0
    data = rig.footage / ".lapse"
    before = listing(data)
    outputs = []
    for path in (rig.footage, data):
        capsys.readouterr()
        assert entry.main(["status", str(path)]) == 0
        text = capsys.readouterr().out
        assert entry.main(["status", str(path), "--json"]) == 0
        outputs.append((text, capsys.readouterr().out))
    assert outputs[0] == outputs[1] and "步骤 3/7 LightCraft 编辑: 已完成" in outputs[0][0]
    assert listing(data) == before and find_project(rig.footage) == data.resolve()


def test_status_of_a_folder_without_data_exits_2_and_creates_nothing(rig, capsys):
    assert entry.main(["status", str(rig.footage)]) == 2
    assert "project.json" in capsys.readouterr().err
    assert not (rig.footage / ".lapse").exists()


@pytest.fixture
def mcp_bench(tmp_path):
    bench = McpBench(tmp_path)
    before = outside_lapse(listing(bench.footage))
    yield bench
    assert outside_lapse(listing(bench.footage)) == before


async def settled(client, project):
    """True once the background run has ended with the outcome done."""
    status = (await call(client, "status", project=str(project))).structured_content
    return not status["running"] and (status["outcome"] or {}).get("state") == "done"


def test_mcp_run_defaults_to_dot_lapse_and_status_reads_it(mcp_bench):
    bench = mcp_bench
    arguments = {"footage": str(bench.footage), "output": str(bench.output), "range": [4, 9]}

    async def scenario():
        async with Client(bench.params()) as client:
            result = (await call(client, "run", **arguments, to_step=3)).structured_content
            data = bench.footage.resolve() / ".lapse"
            assert result["project"] == str(data)
            await wait_until(lambda: settled(client, bench.footage))
            by_folder = await finished(client, bench.footage)
            by_data = await finished(client, data)
            assert by_folder == by_data and by_folder["outcome"]["state"] == "done"
            return by_folder

    status = drive(scenario())
    assert status["outcome"]["project"] == str(bench.footage.resolve() / ".lapse")
    assert (bench.footage / ".lapse" / "project.json").is_file()
    assert not (bench.footage / ".lapse" / lock.LOCK_FILE).exists()


def test_mcp_run_refuses_a_project_inside_the_footage(mcp_bench, tmp_path):
    bench = mcp_bench
    refused = refused_projects(bench.footage, tmp_path)

    async def scenario():
        async with Client(bench.params()) as client:
            for project in refused:
                text = await refusal(client, "run", **bench.args(project=str(project)))
                assert text.startswith("bad_args") or "bad_args" in text
            assert not (bench.footage / ".lapse").exists()

    drive(scenario())


# --- AC9: the UI locks at its first write ----------------------------------------------------


@pytest.fixture
def opened(footage, tmp_path):
    guard.init([footage])
    data = default_dir(footage)
    create(data, footage)
    guard.reset()
    yield footage, data, tmp_path / "recent.json"
    guard.reset()


def test_ui_opens_without_a_lock_and_takes_it_at_the_first_write(opened, monkeypatch):
    footage, data, file = opened
    other = Session(file)
    session = Session(file)
    assert session.open_dir(data) and other.open_dir(data)
    assert not (data / lock.LOCK_FILE).exists() and lock.check(data) is None
    taken = []
    real = lock.acquire
    monkeypatch.setattr(lock, "acquire", lambda *a: (taken.append(a), real(*a))[1])
    assert session.set_level_strength(50)
    assert json.loads((data / lock.LOCK_FILE).read_text(encoding="utf-8")) == {
        "pid": os.getpid(),
        "opener": "ui",
    }
    assert session.set_level_strength(60) and len(taken) == 1
    session.close()
    assert not (data / lock.LOCK_FILE).exists()
    other.close()


def test_ui_write_is_refused_while_another_process_holds_the_project(opened):
    footage, data, file = opened
    for opener in lock.OPENERS:
        holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            held = json.dumps({"pid": holder.pid, "opener": opener})
            (data / lock.LOCK_FILE).write_text(held, encoding="utf-8")
            session = Session(file)
            assert session.open_dir(data)  # loading still works
            before = (data / "project.json").read_bytes()
            assert not session.set_level_strength(50)
            opener_name = OPENER_NAMES[opener]
            assert f"正被 {opener_name} 使用（进程 {holder.pid}）" in session.notice["text"]
            assert (data / "project.json").read_bytes() == before
            assert (data / lock.LOCK_FILE).read_text(encoding="utf-8") == held
            session.close()
        finally:
            holder.kill()
            holder.wait()
            (data / lock.LOCK_FILE).unlink()


def test_ui_refuses_an_external_project_folder_and_keeps_the_open_one(opened, tmp_path):
    footage, data, file = opened
    guard.init([footage])
    external = tmp_path / "external"
    create(external, footage)
    guard.reset()
    session = Session(file)
    assert session.open_dir(data)
    assert not session.open_dir(external)
    assert "--project" not in session.notice["text"] and session.project_dir == data
    session.close()


def test_ui_open_dir_of_a_missing_folder_changes_nothing(opened, tmp_path):
    footage, data, file = opened
    session = Session(file)
    assert session.open_dir(data)
    before = list(session.recent)
    assert not session.open_dir(tmp_path / "gone" / ".lapse")
    assert session.project_dir == data and session.recent == before
    assert not (tmp_path / "gone").exists()
    session.close()


# --- AC10: the recent list -------------------------------------------------------------------

WHEN = "2026-01-01T00:00:00+00:00"


def test_recent_keeps_eight_newest_first_without_duplicates():
    entries = []
    for n in range(9):
        entries = recent.push(entries, f"/photos/p{n}", n, WHEN)
    assert [e["path"] for e in entries] == [f"/photos/p{n}" for n in range(8, 0, -1)]
    assert all(set(e) == {"path", "count", "loaded"} for e in entries)
    entries = recent.push(entries, "/photos/p3", 33, WHEN)
    assert entries[0] == {"path": "/photos/p3", "count": 33, "loaded": WHEN}
    assert [e["path"] for e in entries].count("/photos/p3") == 1 and len(entries) == 8


def test_recent_old_and_malformed_files_load_empty_and_are_not_rewritten(tmp_path):
    file = tmp_path / "recent.json"
    for text in ('["/a", "/b"]', "not json", '{"a": 1}', '[{"path": "/a"}]'):
        file.write_text(text, encoding="utf-8")
        assert recent.load(file) == []
        assert file.read_text(encoding="utf-8") == text
    assert recent.load(tmp_path / "missing.json") == []


def test_recent_listing_marks_missing_folders_and_never_removes(tmp_path):
    kept, gone = tmp_path / "kept", tmp_path / "gone"
    kept.mkdir()
    gone.mkdir()
    file = tmp_path / "home" / "recent.json"
    guard.init([tmp_path / "footage"])
    entries = recent.push(recent.push([], gone, 1, WHEN), kept, 2, WHEN)
    recent.save(file, entries)
    before = file.read_bytes()
    gone.rmdir()
    found = recent.listing(recent.load(file))
    assert [(Path(e["path"]).name, e["found"]) for e in found] == [("kept", True), ("gone", False)]
    assert file.read_bytes() == before
    guard.init([], allow_empty=True)
    guard.reset()
    with pytest.raises(guard.GuardNotInitialisedError):
        recent.save(file, entries)


def test_recent_save_is_refused_inside_a_footage_folder(footage):
    guard.init([footage])
    with pytest.raises(guard.FootageWriteError):
        recent.save(footage / "recent.json", [])


def test_session_records_the_photo_folder_and_a_previewed_folder_makes_no_lapse(opened):
    footage, data, file = opened
    session = Session(file)
    assert session.open_dir(data)
    entry_ = recent.load(file)[0]
    assert entry_["path"] == str(footage.resolve()) and entry_["count"] == 3
    assert datetime.fromisoformat(entry_["loaded"]).utcoffset() == timedelta(0)
    previewed = file.parent / "previewed"
    previewed.mkdir()
    (previewed / "DSC0000.ARW").write_bytes(b"x")
    session.note_loaded(previewed, 1)
    assert [e["path"] for e in recent.load(file)] == [str(previewed), str(footage.resolve())]
    assert not (previewed / ".lapse").exists()
    session.close()
