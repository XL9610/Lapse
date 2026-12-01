"""SEQ-R12 item 5: the photo reconcile rule lives in `lapse.reconcile`; `lapse run` from step 3
and the UI's load give the same verdict for the same photo changes."""

import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

import lapse.__main__ as entry
from lapse import guard, headless, reconcile, ui_session
from lapse.core.frames import load_folder
from lapse.core.project import Project
from lapse.core.workflow import Status
from lapse.project import open_project
from lapse.sequence_cache import compare_cache

COUNT = 12
START = datetime(2026, 1, 1, 5, 0, 0)
STALE_TEXT = "文件夹里的照片和上次不一样了"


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


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def footage(tmp_path, monkeypatch):
    folder = tmp_path / "footage"
    folder.mkdir()
    for i in range(COUNT):
        (folder / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "lightcraft-cli"))

    def run_with_stand_ins(options, **kwargs):
        return headless.run_headless(options, reader=reader, decoder=decoder, **kwargs)

    monkeypatch.setattr(entry, "run_headless", run_with_stand_ins)
    return folder


def run(tmp_path, footage, *extra):
    output = tmp_path / "out" / "x.mp4"
    output.parent.mkdir(exist_ok=True)
    return entry.main(
        ["run", str(footage), "--project", str(tmp_path / "proj"), "-o", str(output), *extra]
    )


def add(folder):
    (folder / f"DSC{COUNT:04d}.ARW").write_bytes(b"raw new")


def remove(folder):
    (folder / "DSC0005.ARW").unlink()


def replace(folder):
    (folder / "DSC0005.ARW").write_bytes(b"a different size")


def touch_within_window(folder):
    path = folder / "DSC0005.ARW"
    stamp = path.stat().st_mtime_ns + 1_000_000_000
    os.utime(path, ns=(stamp, stamp))


def touch_beyond_window(folder):
    path = folder / "DSC0005.ARW"
    stamp = path.stat().st_mtime_ns + 3_000_000_000
    os.utime(path, ns=(stamp, stamp))


def recase(folder):
    (folder / "DSC0005.ARW").rename(folder / "dsc0005.ARW")


CASES = [
    ("added", add, False, True),
    ("removed", remove, False, True),
    ("replaced", replace, False, True),
    ("mtime within 2 s", touch_within_window, False, False),
    ("mtime beyond 2 s", touch_beyond_window, False, True),
    ("name case, case-sensitive names", recase, False, True),
    ("name case, case-insensitive names", recase, True, False),
]


def test_the_rule_has_one_home_and_ui_session_re_exports_it():
    assert ui_session.reconcile_project is reconcile.reconcile_project
    assert ui_session.changed_notice is reconcile.changed_notice
    code = (
        "import sys, lapse.reconcile;"
        "assert not {'lapse.ui_session', 'lapse.headless', 'PySide6'} & set(sys.modules)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize(("label", "change", "windows", "changed"), CASES)
def test_run_from_step_3_and_the_ui_load_agree(
    label, change, windows, changed, tmp_path, footage, monkeypatch, capsys
):
    assert run(tmp_path, footage, "--to", "2") == 0
    capsys.readouterr()
    monkeypatch.setattr(guard, "WINDOWS", windows)
    change(footage)

    frames = load_folder(footage, reader).frames
    diff = compare_cache(tmp_path / "proj", [f.path for f in frames])
    assert (diff.baseline and diff.changed) is changed

    run(tmp_path, footage, "--from", "3")
    assert (STALE_TEXT in capsys.readouterr().err) is changed

    project = open_project(tmp_path / "proj").project
    assert project.workflow.status(1) is Status.DONE
    if diff.baseline and diff.changed:  # the UI's load: reconcile, then the notice
        notice = ui_session.reconcile_project(project, frames, diff)
        assert notice["title"] == "照片有变化"
        assert project.workflow.status(1) is not Status.DONE
    else:
        assert isinstance(project, Project) and project.workflow.status(1) is Status.DONE
