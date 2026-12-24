"""LightCraft import, reset, XMP notice, autowrite off: LC-AC7, LC-AC8 (spec 12 LC-R10-12)."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from lapse import guard
from lapse.lightcraft import (
    LightCraftFormatError,
    PhotoNotImported,
    import_frames,
    read_back,
    set_autowrite_off,
)

CLI = "/opt/lightcraft/lightcraft-cli"
LIB = "/proj/library"


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", CLI)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", "/opt/lightcraft/lightcraft")


def _dup(existing, name):
    return {"existing": existing, "path": f"X:\\footage\\{name}", "reason": "path"}


def _import(imported, duplicates, **extra):
    result = {"imported": imported, "duplicates": duplicates, "failed": [], "scanned": 3}
    result |= {"sidecars": 0} | extra
    return {"ok": True, "result": result}


class Runner:
    def __init__(self, replies):
        self.replies = replies  # command -> envelope or list of envelopes
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        reply = self.replies.get(args[4], {"ok": True, "result": {}})
        if isinstance(reply, list):
            reply = reply[len(self.calls_of(args[4])) - 1]
        stdout = (json.dumps(reply) + "\n").encode()
        return subprocess.CompletedProcess(args, 0, stdout, b"")

    def calls_of(self, command):
        return [c for c in self.calls if c[0][4] == command]

    def commands(self):
        return [c[0][4] for c in self.calls]


def _assert_call_shapes(runner):
    for args, kwargs in runner.calls:
        assert isinstance(args, list)
        assert args[1:4] == ["run", "--library", LIB]
        assert args[4] != "photo.saveMetadataToFile"
        writing = args[4] in ("library.import", "develop.reset") or len(args) > 5
        assert kwargs["outputs"] == ([LIB] if writing else [])


def test_reset_only_imported(cli, tmp_path):
    runner = Runner({"library.import": _import([1, 2], [_dup(3, "A0003.ARW")])})
    got = import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert got.imported == (1, 2) and got.duplicates == (3,)
    resets = runner.calls_of("develop.reset")
    assert len(resets) == 1
    assert json.loads(resets[0][0][5]) == {"ids": [1, 2]}
    assert json.loads(runner.calls_of("library.import")[0][0][5]) == {
        "paths": [str(tmp_path / "a.ARW")],
        "mode": "add",
    }
    _assert_call_shapes(runner)


def test_no_reset_when_nothing_imported(cli, tmp_path):
    runner = Runner({"library.import": _import([], [_dup(3, "A0003.ARW")])})
    got = import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert got.imported == ()
    assert runner.commands() == ["library.import"]


def test_all_duplicates_reply_resets_nothing(cli, tmp_path):
    reply = {
        "ok": True,
        "result": {
            "duplicates": [_dup(1, "A0001.ARW"), _dup(2, "A0002.ARW")],
            "failed": [],
            "imported": [],
            "scanned": 2,
            "sidecars": 0,
        },
    }
    runner = Runner({"library.import": reply})
    got = import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert got.state == "ok" and got.imported == () and got.duplicates == (1, 2)
    assert runner.calls_of("develop.reset") == []
    assert got.xmp_notice is None


def test_mixed_reply_resets_only_the_imported(cli, tmp_path):
    warnings = [{"code": "cameraProfile"}, {"code": "unmappedXmp"}]
    env = _import([2], [_dup(1, "A0001.ARW")], warnings=warnings)
    runner = Runner({"library.import": env})
    got = import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert got.imported == (2,) and got.duplicates == (1,)
    assert [w["code"] for w in got.warnings] == ["cameraProfile", "unmappedXmp"]
    resets = runner.calls_of("develop.reset")
    assert len(resets) == 1 and json.loads(resets[0][0][5]) == {"ids": [2]}
    assert got.xmp_notice is not None


@pytest.mark.parametrize(
    "item",
    [
        3,
        "x",
        {},
        {"existing": "1", "path": "p", "reason": "path"},
        {"existing": 1, "reason": "path"},
        {"existing": 1, "path": "p"},
    ],
)
def test_bad_duplicate_items_are_rejected(cli, tmp_path, item):
    runner = Runner({"library.import": _import([], [item])})
    with pytest.raises(LightCraftFormatError, match=r"library\.import.*duplicates"):
        import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert "develop.reset" not in runner.commands()


def test_lc_ac7_a_photo_lightcraft_cannot_open_is_named(cli, tmp_path):
    """The answer of LightCraft 0.21.1 to an empty file; the others are reset before the refusal."""
    failed = [["X:\\footage\\Dawn 1.ARW", "unrecognized file format"]]
    runner = Runner({"library.import": _import([2], [], failed=failed)})
    with pytest.raises(PhotoNotImported, match=r"打不开 Dawn 1\.ARW"):
        import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert json.loads(runner.calls_of("develop.reset")[0][0][5]) == {"ids": [2]}


@pytest.mark.parametrize("item", [3, "x", [], [1, "reason"]])
def test_bad_failed_items_are_rejected(cli, tmp_path, item):
    runner = Runner({"library.import": _import([], [], failed=[item])})
    with pytest.raises(LightCraftFormatError, match=r"library\.import.*failed"):
        import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)


def test_recorded_fixture_parses(cli, fixtures_dir, tmp_path):
    env = json.loads((fixtures_dir / "lightcraft" / "library_import.json").read_text("utf-8"))
    runner = Runner({"library.import": env})
    assert import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner).imported == (1, 2)


def test_unmapped_xmp_warning_in_summary(cli, tmp_path):
    warnings = [{"code": "unmappedXmp", "message": "x"}, {"code": "cameraProfile"}]
    runner = Runner({"library.import": _import([1], [], warnings=warnings)})
    got = import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert "素材文件夹里有" in got.xmp_notice and "个 XMP，已忽略" in got.xmp_notice


def test_xmp_files_counted_and_footage_untouched(cli, tmp_path):
    (tmp_path / "a.ARW").write_bytes(b"raw")
    (tmp_path / "a.xmp").write_text("x")
    (tmp_path / "B.XMP").write_text("x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.xmp").write_text("x")

    def snapshot():
        return sorted((p.name, p.stat().st_mtime_ns) for p in tmp_path.rglob("*"))

    before = snapshot()
    runner = Runner({"library.import": _import([1], [])})
    got = import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert got.xmp_count == 2
    assert got.xmp_notice.startswith("素材文件夹里有 2 个 XMP，已忽略。")
    assert "请在 LightCraft 里调色" in got.xmp_notice
    assert snapshot() == before


def test_no_xmp_no_notice(cli, tmp_path):
    (tmp_path / "a.ARW").write_bytes(b"raw")
    runner = Runner({"library.import": _import([1], [])})
    assert import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner).xmp_notice is None


@pytest.mark.parametrize(
    ("mutate", "field"),
    [
        (lambda r: r.update(extra=1), "extra"),
        (lambda r: r.update(scanned="3"), "scanned"),
        (lambda r: r.pop("imported"), "imported"),
        (lambda r: r.update(imported=["1"]), "imported"),
        (lambda r: r.update(warnings=[{"message": "m"}]), "code"),
    ],
)
def test_import_structure_errors(cli, tmp_path, mutate, field):
    env = _import([1], [])
    mutate(env["result"])
    runner = Runner({"library.import": env})
    with pytest.raises(LightCraftFormatError, match=rf"library\.import.*{field}"):
        import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert "develop.reset" not in runner.commands()


def _prefs(value):
    return [{"ok": True, "result": {}}, {"ok": True, "result": {"autoWrite": value}}]


def test_autowrite_off_confirmed(cli, tmp_path):
    runner = Runner({"library.xmpPreferences": _prefs(False)})
    assert set_autowrite_off(LIB, tmp_path, runner=runner).state == "ok"
    first = runner.calls[0][0]
    assert first[4:] == ["library.xmpPreferences", json.dumps({"autoWrite": False})]
    assert len(runner.calls[1][0]) == 5
    _assert_call_shapes(runner)


@pytest.mark.parametrize("bad", [True, 0, "false", None])
def test_autowrite_refused(cli, tmp_path, bad):
    runner = Runner({"library.xmpPreferences": _prefs(bad)})
    with pytest.raises(LightCraftFormatError, match="autoWrite"):
        set_autowrite_off(LIB, tmp_path, runner=runner)


def test_autowrite_missing_refused(cli, tmp_path):
    replies = [{"ok": True, "result": {}}, {"ok": True, "result": {}}]
    with pytest.raises(LightCraftFormatError, match="autoWrite"):
        set_autowrite_off(LIB, tmp_path, runner=Runner({"library.xmpPreferences": replies}))


def test_not_configured(monkeypatch, tmp_path):
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI", raising=False)
    runner = Runner({})
    assert set_autowrite_off(LIB, tmp_path, runner=runner).state == "not_configured"
    got = import_frames(LIB, [tmp_path / "a.ARW"], tmp_path, runner=runner)
    assert got.state == "not_configured" and got.imported == ()
    assert runner.calls == []


@pytest.mark.lightcraft
@pytest.mark.footage
def test_real_import_reset(tmp_path):
    """LC-AC8: DSC02764 into a temp library: reset, autowrite false, footage untouched."""
    footage = Path(os.environ["LAPSE_FOOTAGE_SKYTREE_SUNRISE"])
    frame = footage / "DSC02764.ARW"

    def snapshot():
        return sorted((p.name, p.stat().st_mtime_ns) for p in footage.iterdir())

    before = snapshot()
    library = tmp_path / "library"
    assert set_autowrite_off(library, tmp_path).state == "ok"
    got = import_frames(library, [frame], tmp_path)
    assert len(got.imported) == 1
    grading = read_back(library, ["DSC02764.ARW"], tmp_path).gradings["DSC02764.ARW"]
    assert grading.result["light"]["exposure"] == 0
    assert grading.result["masks"] == []
    assert snapshot() == before


def test_library_inside_footage_refused_before_any_call(cli, tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    guard.init([footage])
    try:
        with pytest.raises(guard.FootageWriteError):
            set_autowrite_off(footage / "library", tmp_path)
        with pytest.raises(guard.FootageWriteError):
            import_frames(footage / "library", [footage / "a.ARW"], tmp_path)
    finally:
        guard.reset()
