"""Edit in LightCraft: LC-AC11 (stand-in runner) and LC-AC4 (real LightCraft), spec 12 LC-R4."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from lapse import guard
from lapse.lightcraft import (
    Grading,
    ImportResult,
    LightCraftFormatError,
    RenderRequest,
    WhiteBalance,
    edit_in_lightcraft,
    import_frames,
    make_render,
    read_back,
    set_autowrite_off,
)

CLI = "/opt/lightcraft/lightcraft-cli"
APP = "/opt/lightcraft/lightcraft"
APP_PATH = Path(APP)
LIB = "/proj/library"

NAMES = [
    "a b.ARW",
    "it's .ARW",
    "照片 1.ARW",
    'it\'s "q".ARW',
]


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", CLI)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", APP)


class Runner:
    def __init__(self, returncode=0, autowrite=False):
        self.calls = []
        self.returncode = returncode
        self.autowrite = autowrite

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if args[0] == APP_PATH:
            return subprocess.CompletedProcess(args, self.returncode, b"", b"")
        command = args[4]
        result = {}
        if command == "library.import":
            result = {
                "imported": [1],
                "duplicates": [],
                "failed": [],
                "scanned": 1,
                "sidecars": 0,
            }
        elif command == "library.xmpPreferences":
            result = {"autoWrite": self.autowrite}
        stdout = (json.dumps({"ok": True, "result": result}) + "\n").encode()
        return subprocess.CompletedProcess(args, 0, stdout, b"")

    def labels(self):
        return ["app" if c[0][0] == APP_PATH else c[0][4] for c in self.calls]


def test_order_autowrite_import_reset_launch(cli, tmp_path):
    runner = Runner()
    got = edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert got.state == "ok" and got.returncode == 0 and got.imported.imported == (1,)
    assert runner.labels() == [
        "library.xmpPreferences",
        "library.xmpPreferences",
        "library.import",
        "develop.reset",
        "photo.rate",
        "catalog.query",
        "app",
    ]
    assert json.loads(runner.calls[2][0][5]) == {"paths": [str(tmp_path / "a.ARW")], "mode": "add"}


@pytest.mark.parametrize("name", NAMES)
def test_launch_arguments_unchanged(cli, tmp_path, name):
    files = [tmp_path / name, tmp_path / "b.ARW"]
    runner = Runner()
    edit_in_lightcraft(LIB, files, tmp_path, runner=runner)
    args, kwargs = runner.calls[-1]
    assert args == [APP_PATH, "--library", LIB, *files]
    assert kwargs == {"outputs": [LIB], "cwd": tmp_path}


def test_only_in_range_files(cli, tmp_path):
    clip = [tmp_path / f"{i}.ARW" for i in range(5)]
    runner = Runner()
    edit_in_lightcraft(LIB, clip[1:3], tmp_path, runner=runner)
    imported = next(c for c in runner.calls if c[0][4:5] == ["library.import"])
    assert json.loads(imported[0][5])["paths"] == [str(f) for f in clip[1:3]]
    assert runner.calls[-1][0][3:] == clip[1:3]


def test_cli_calls_carry_library_and_render_does_not(cli, tmp_path):
    runner = Runner()
    edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    for args, _ in runner.calls[:-1]:
        assert args[1:4] == ["run", "--library", LIB]
    grading = Grading(1, "a.ARW", 0, 0, WhiteBalance("asShot", 6500, 0), {})
    render_runner = Runner()
    guard.init([tmp_path / "footage"])
    try:
        render = make_render(grading, tmp_path / "work", runner=render_runner)
        with pytest.raises(FileNotFoundError):  # no image is written by the stand-in
            render(RenderRequest(tmp_path / "a.ARW"))
    finally:
        guard.reset()
    assert "--library" not in render_runner.calls[0][0]


@pytest.mark.parametrize("unset", [["LAPSE_LIGHTCRAFT_APP"], ["LAPSE_LIGHTCRAFT_CLI"], ["both"]])
def test_not_configured(cli, monkeypatch, tmp_path, unset):
    names = ["LAPSE_LIGHTCRAFT_APP", "LAPSE_LIGHTCRAFT_CLI"] if unset == ["both"] else unset
    for name in names:
        monkeypatch.delenv(name)
    runner = Runner()
    got = edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert got.state == "not_configured"
    assert all(name in got.message for name in names)
    assert runner.calls == []


def test_format_error_stops_before_launch(cli, tmp_path):
    runner = Runner()
    bad = runner.__call__

    def failing(args, **kwargs):
        if args[0] != APP_PATH and args[4] == "library.import":
            return subprocess.CompletedProcess(args, 0, b'{"ok": true, "result": []}\n', b"")
        return bad(args, **kwargs)

    with pytest.raises(LightCraftFormatError):
        edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=failing)
    assert APP_PATH not in [c[0][0] for c in runner.calls]


def test_autowrite_not_confirmed_imports_and_launches_nothing(cli, tmp_path):
    runner = Runner(autowrite=True)
    with pytest.raises(LightCraftFormatError, match="autoWrite"):
        edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert set(runner.labels()) == {"library.xmpPreferences"}


def test_import_not_ok_does_not_launch(cli, monkeypatch, tmp_path):
    not_ok = ImportResult("not_configured", "未配置", (), (), (), 0)
    monkeypatch.setattr("lapse.lightcraft.import_frames", lambda *a, **k: not_ok)
    runner = Runner()
    got = edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert got.state == "not_configured" and got.returncode is None
    assert APP_PATH not in [c[0][0] for c in runner.calls]


def test_nonzero_exit_is_reported(cli, tmp_path):
    got = edit_in_lightcraft(LIB, [tmp_path / "a.ARW"], tmp_path, runner=Runner(returncode=3))
    assert got.state == "ok" and got.returncode == 3


def test_library_inside_footage_refused_before_any_call(cli, tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    guard.init([footage])
    try:
        with pytest.raises(guard.FootageWriteError):
            edit_in_lightcraft(footage / "library", [footage / "a.ARW"], tmp_path)
    finally:
        guard.reset()


@pytest.mark.lightcraft
@pytest.mark.footage
def test_real_library_roundtrip(tmp_path):
    """LC-AC4: temp library, import, read back, 512 px render; footage names and mtimes kept."""
    footage = Path(os.environ["LAPSE_FOOTAGE_SKYTREE_SUNRISE"])
    frame = footage / "DSC02764.ARW"

    def snapshot():
        return sorted((p.name, p.stat().st_mtime_ns) for p in footage.iterdir())

    before = snapshot()
    library = tmp_path / "library"
    assert set_autowrite_off(library, tmp_path).state == "ok"
    assert len(import_frames(library, [frame], tmp_path).imported) == 1
    grading = read_back(library, [frame.name], tmp_path).gradings[frame.name]
    out = tmp_path / "render.jpg"
    result = guard.run(
        [
            os.environ["LAPSE_LIGHTCRAFT_CLI"],
            "render",
            frame,
            "-o",
            out,
            "--size",
            "512",
            "--settings",
            _settings(tmp_path, grading),
        ],
        outputs=[out],
        cwd=tmp_path,
    )
    print(f"render: {out} ({out.stat().st_size if out.exists() else 0} bytes)")
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert out.exists() and out.stat().st_size > 0
    with Image.open(out) as image:
        assert image.format == "JPEG"
        assert max(image.size) == 512
    assert snapshot() == before


def _settings(tmp_path, grading):
    path = tmp_path / "settings.json"
    guard.write_text(path, json.dumps(grading.result))
    return path
