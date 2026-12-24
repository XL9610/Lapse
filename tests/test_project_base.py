"""Project base parameters in base.json: TR-AC8 (spec 12 TR-R3, PRJ-R2)."""

import json
import subprocess
from pathlib import Path

import pytest

from lapse import guard
from lapse.core.transition import interpolate
from lapse.lightcraft import LightCraftFormatError, LightCraftNotConfigured
from lapse.project import ensure_base, read_base

FIXTURE = Path(__file__).parent / "fixtures" / "lightcraft" / "camera_defaults_fuji_sunset.json"
RESULT = json.loads(FIXTURE.read_text(encoding="utf-8"))["result"]
IMPORT = {"imported": [7], "duplicates": [], "failed": [], "scanned": 1, "sidecars": 0}


class Runner:
    def __init__(self, develop=None, imported=None):
        self.develop = RESULT if develop is None else develop
        self.imported = IMPORT if imported is None else imported
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        command = args[4]
        result = {}
        if command == "library.xmpPreferences":
            result = {"autoWrite": False, "naming": "stem"}
        elif command == "library.import":
            result = self.imported
        elif command == "develop.get":
            result = self.develop
        stdout = (json.dumps({"ok": True, "result": result}) + "\n").encode()
        return subprocess.CompletedProcess(args, 0, stdout, b"")


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", "/opt/lightcraft/lightcraft-cli")
    footage = tmp_path / "footage"
    footage.mkdir()
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    guard.init([footage])
    yield project_dir, footage / "a.ARW"
    guard.reset()


def test_base_written_and_call_order(setup):
    project_dir, frame = setup
    library = str(project_dir / "lightcraft-library")
    runner = Runner()
    got = ensure_base(project_dir, frame, runner=runner)
    assert got == RESULT
    assert json.loads((project_dir / "base.json").read_text(encoding="utf-8")) == RESULT
    assert [c[0][4] for c in runner.calls] == [
        "library.xmpPreferences",
        "library.xmpPreferences",
        "library.import",
        "develop.reset",
        "photo.rate",  # the rating an `.xmp` brought is cleared again
        "develop.get",
    ]
    for args, kwargs in runner.calls:
        assert [str(a) for a in args[1:4]] == ["run", "--library", library]
        writing = args[4] in ("library.import", "develop.reset", "photo.rate") or (
            args[4] == "library.xmpPreferences" and len(args) > 5
        )
        assert [str(o) for o in kwargs["outputs"]] == ([library] if writing else [])
    assert json.loads(runner.calls[2][0][5])["paths"] == [str(frame)]
    assert json.loads(runner.calls[3][0][5]) == {"ids": [7]}


def test_written_once(setup):
    project_dir, frame = setup
    runner = Runner()
    first = ensure_base(project_dir, frame, runner=runner)
    data = (project_dir / "base.json").read_bytes()
    count = len(runner.calls)
    runner.develop = {**RESULT, "extra": 1}
    assert ensure_base(project_dir, frame, runner=runner) == first
    assert len(runner.calls) == count
    assert (project_dir / "base.json").read_bytes() == data


@pytest.mark.parametrize("damage", [b"", bytes(400), b'{"light": {"exp', b"\xff\xfe"])
def test_an_unreadable_file_is_made_again(setup, damage):
    """A power cut can leave it empty, full of zeros or cut off: it counts as missing."""
    project_dir, frame = setup
    (project_dir / "base.json").write_bytes(damage)
    assert ensure_base(project_dir, frame, runner=Runner()) == RESULT
    assert read_base(project_dir) == RESULT


@pytest.mark.parametrize("n", [0, 5, 119])
def test_no_keyframes_uses_base(setup, n):
    project_dir, frame = setup
    ensure_base(project_dir, frame, runner=Runner())
    assert interpolate([(0, read_base(project_dir))], n) == RESULT


@pytest.mark.parametrize("bad", ["unknown", "missing"])
def test_unknown_structure_writes_nothing(setup, bad):
    project_dir, frame = setup
    develop = {**RESULT, "surprise": 1} if bad == "unknown" else dict(RESULT)
    if bad == "missing":
        del develop["light"]
    with pytest.raises(LightCraftFormatError):
        ensure_base(project_dir, frame, runner=Runner(develop=develop))
    assert not (project_dir / "base.json").exists()


def test_duplicate_first_frame_refused(setup):
    project_dir, frame = setup
    runner = Runner(
        imported={
            **IMPORT,
            "imported": [],
            "duplicates": [{"existing": 7, "path": "X:\\footage\\A0001.ARW", "reason": "path"}],
        }
    )
    with pytest.raises(LightCraftFormatError):
        ensure_base(project_dir, frame, runner=runner)
    assert not (project_dir / "base.json").exists()


def test_not_configured(setup, monkeypatch):
    project_dir, frame = setup
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI")
    runner = Runner()
    with pytest.raises(LightCraftNotConfigured):
        ensure_base(project_dir, frame, runner=runner)
    assert runner.calls == []
    assert not (project_dir / "base.json").exists()
