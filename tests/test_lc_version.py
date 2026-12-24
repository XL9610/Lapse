"""LC-AC25 and LC-AC26 (spec 12 LC-R16) with the stand-in CLI, and the 0.23.0 structures of spec 12
§1.2 (LC-R8) as inline data."""

import json
import subprocess
from pathlib import Path

import pytest
from test_run import BASE, FOLDER_FRAMES, SUGGESTED, Rig, go, listing, load_project, rig  # noqa: F401

from lapse import guard
from lapse.core.workflow import Change, Status
from lapse.lc_migrate import (
    check_migrated,
    migration_script,
    needs_migration,
)
from lapse.lc_version import lightcraft_staleness
from lapse.lightcraft import (
    LightCraftFormatError,
    _parse_develop,
    _parse_import,
    parse_lens_database,
    query_catalog,
)
from lapse.render import stamp_text_of, stamp_version
from tests.lc_libraries import catalog_answer, is_render_library

FRESH_PROCESS = 19  # what the stand-in LightCraft gives a photo it imports
FRAMES = SUGGESTED[1] - SUGGESTED[0] + 1


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


# --- LC-R8: the 0.23.0 structures ------------------------------------------------------------


def test_import_result_with_skipped_is_accepted():
    result = {
        "imported": [3],
        "duplicates": [],
        "failed": [],
        "scanned": 1,
        "sidecars": 0,
        "skipped": {"unreadable": 0, "unsupported": 0},
    }
    assert _parse_import(result) == ([3], [], [], [])


@pytest.mark.parametrize(
    "skipped",
    [
        {"unreadable": 0},
        {"unreadable": 0, "unsupported": "0"},
        [],
        {"x": 1, **{"unreadable": 0, "unsupported": 0}},
    ],
)
def test_import_result_with_a_bad_skipped_names_the_field(skipped):
    result = {
        "imported": [],
        "duplicates": [],
        "failed": [],
        "scanned": 0,
        "sidecars": 0,
        "skipped": skipped,
    }
    with pytest.raises(LightCraftFormatError, match=r"library\.import: result\.skipped"):
        _parse_import(result)


def catalog_listing(result):
    """What `query_catalog` makes of the answer `result`."""

    def runner(args, **kwargs):
        out = json.dumps({"ok": True, "result": result}) + "\n"
        return subprocess.CompletedProcess(args, 0, out.encode(), b"")

    return query_catalog(runner, Path("cli"), Path("lib"), Path("."))


def test_catalog_photos_may_carry_a_path_which_is_not_kept():
    result = {"photos": [{"id": 1, "fileName": "A.ARW", "path": "/x/A.ARW"}], "total": 1}
    assert [(p["id"], p["fileName"]) for p in catalog_listing(result)] == [(1, "A.ARW")]
    with pytest.raises(LightCraftFormatError, match=r"photos\[0\]\.path"):
        catalog_listing({"photos": [{"id": 1, "fileName": "A.ARW", "path": 3}], "total": 1})


def test_develop_get_with_a_kelvin_scale_and_process_19_is_accepted():
    result = json.loads(json.dumps(BASE))
    result["wb"] = {"mode": "asShot", "scale": "kelvin", "temp": 5396.0, "tint": 4.0}
    result["process"] = 19
    grading = _parse_develop(result, 1, "A.ARW")
    assert (grading.wb.scale, grading.wb.temp, grading.result["process"]) == ("kelvin", 5396.0, 19)


@pytest.mark.parametrize("lenses", [0, 1568])
def test_lens_database_status_is_parsed(lenses):
    status = parse_lens_database(
        {"dir": None if lenses == 0 else "<dir>", "download": {"state": "idle"}, "lenses": lenses}
    )
    assert (status.lenses, status.downloading) == (lenses, False)
    busy = parse_lens_database({"dir": "<d>", "download": {"state": "running"}, "lenses": 3})
    assert busy.downloading


@pytest.mark.parametrize(
    ("result", "where"),
    [
        ({"dir": None, "download": {"state": "idle"}}, "lens.databaseStatus: result.lenses"),
        ({"dir": None, "download": {"state": "idle"}, "lenses": "3"}, "result.lenses"),
        ({"dir": 4, "download": {"state": "idle"}, "lenses": 3}, "result.dir"),
        ({"dir": None, "download": {}, "lenses": 3}, "result.download.state"),
        ({"dir": None, "download": {"state": "idle"}, "lenses": 3, "x": 1}, "result.x"),
        ([], "result"),
    ],
)
def test_lens_database_status_with_a_bad_structure_names_the_field(result, where):
    with pytest.raises(LightCraftFormatError, match=where.replace(".", r"\.")):
        parse_lens_database(result)


# --- LC-R16 items 1 to 3 ---------------------------------------------------------------------


def project_json(tmp_path):
    return tmp_path / "proj" / "project.json"


def edit_project(tmp_path, change):
    path = project_json(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_the_read_back_records_the_version_and_the_lens_count(rig, tmp_path):  # noqa: F811
    rig.lenses = 1568
    assert go(rig, tmp_path) == 0
    data = json.loads(project_json(tmp_path).read_text(encoding="utf-8"))
    assert data["lightcraft"] == {
        "version": "0.23.0",
        "lenses": 1568,
        "process": None,
        "verified": None,
        "scale": None,
    }
    assert not rig.result.lightcraft_version_changed and not rig.result.lens_database_changed


def test_a_new_version_makes_step_4_stale_and_everything_renders_again(rig, tmp_path, capsys):  # noqa: F811
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    rig.version = "0.24.0"
    preview, render = len(rig.render_names("preview")), len(rig.render_names("render"))
    assert go(rig, tmp_path) == 0
    out = capsys.readouterr().out
    assert "LightCraft 的版本从 0.23.0 变成了 0.24.0，需要重新读回并重新渲染。" in out
    assert rig.result.lightcraft_version_changed is True
    assert rig.result.lens_database_changed is False
    assert len(rig.render_names("preview")) - preview == FRAMES
    assert len(rig.render_names("render")) - render == FRAMES
    assert load_project(tmp_path).lightcraft.version == "0.24.0"


def test_the_same_version_renders_nothing_again(rig, tmp_path, capsys):  # noqa: F811
    assert go(rig, tmp_path) == 0
    renders = len(rig.calls_of("render"))
    assert go(rig, tmp_path) == 0
    assert rig.result.lightcraft_version_changed is False
    assert len(rig.calls_of("render")) == renders
    assert "变成了" not in capsys.readouterr().out


def test_a_project_without_a_record_counts_as_the_old_version(rig, tmp_path, capsys):  # noqa: F811
    assert go(rig, tmp_path) == 0
    edit_project(tmp_path, lambda data: data.pop("lightcraft"))
    capsys.readouterr()
    assert go(rig, tmp_path) == 0
    assert "LightCraft 的版本从 旧版本 变成了 0.23.0，需要重新读回并重新渲染。" in (
        capsys.readouterr().out
    )
    assert rig.result.lightcraft_version_changed is True


def test_a_changed_lens_count_alone_has_its_own_line_and_flag(rig, tmp_path, capsys):  # noqa: F811
    rig.lenses = 1568
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    rig.lenses = 0
    renders = len(rig.render_names("render"))
    assert go(rig, tmp_path) == 0
    out = capsys.readouterr().out
    assert (
        "LightCraft 的镜头数据库变了（原来 1568 支镜头，现在 0 支），镜头校正会不同，"
        "需要重新读回并重新渲染。"
    ) in out
    assert "版本从" not in out
    assert (rig.result.lens_database_changed, rig.result.lightcraft_version_changed) == (
        True,
        False,
    )
    assert len(rig.render_names("render")) - renders == FRAMES
    assert load_project(tmp_path).lightcraft.lenses == 0


def test_a_lens_database_being_downloaded_is_neither_recorded_nor_compared(rig, tmp_path, capsys):  # noqa: F811
    rig.lenses = 1568
    assert go(rig, tmp_path) == 0
    capsys.readouterr()
    rig.lenses, rig.lens_state = 7, "downloading"
    renders = len(rig.calls_of("render"))
    assert go(rig, tmp_path) == 0
    assert "LightCraft 正在下载镜头数据库，这次没有检查它有没有变化。" in capsys.readouterr().out
    assert rig.result.lens_database_changed is False
    assert len(rig.calls_of("render")) == renders
    assert load_project(tmp_path).lightcraft.lenses == 1568


def test_the_staleness_function_reads_files_and_the_given_numbers_only(rig, tmp_path):  # noqa: F811
    assert go(rig, tmp_path) == 0
    folder = tmp_path / "proj"
    before = listing(folder)
    guard.reset()  # no guard, no program: it only reads
    same = lightcraft_staleness(folder, "0.23.0", 0)
    assert not same.stale
    moved = lightcraft_staleness(folder, "0.24.0", 0)
    assert (moved.version_changed, moved.recorded_version, moved.version) == (
        True,
        "0.23.0",
        "0.24.0",
    )
    lens = lightcraft_staleness(folder, "0.23.0", 9)
    assert (lens.lens_database_changed, lens.recorded_lenses, lens.lenses) == (True, 0, 9)
    assert not lightcraft_staleness(folder, None, None).stale  # LightCraft not configured
    assert not lightcraft_staleness(folder, "0.23.0", None).stale  # lens count unknown
    assert not lightcraft_staleness(tmp_path / "none", "0.23.0", 0).stale
    assert listing(folder) == before


def test_the_staleness_function_ignores_a_project_whose_step_4_is_not_done(rig, tmp_path):  # noqa: F811
    assert go(rig, tmp_path, "--to", "3") == 0
    assert load_project(tmp_path).workflow.status(4) is Status.NOT_DONE
    assert not lightcraft_staleness(tmp_path / "proj", "0.99.0", 5).stale


def test_a_stale_step_4_is_marked_for_the_steps_after_it(rig, tmp_path, capsys):  # noqa: F811
    assert go(rig, tmp_path) == 0
    rig.version = "0.24.0"
    assert go(rig, tmp_path, "--from", "5") == 2  # refused: step 3's read-back must be redone
    workflow = load_project(tmp_path).workflow
    done = [step for step in (4, 5, 6, 7) if workflow.status(step) is Status.DONE]
    assert {4, 5, 7} <= set(done)
    assert all(workflow.is_stale(step) for step in done)  # step 4 and everything after it
    assert not workflow.is_stale(3) and load_project(tmp_path).lightcraft.version == "0.23.0"
    assert "LightCraft 的版本从 0.23.0 变成了 0.24.0" in capsys.readouterr().err


def test_a_direct_step_7_refuses_frames_of_two_versions(rig, tmp_path, capsys):  # noqa: F811
    assert go(rig, tmp_path) == 0
    stamps = sorted((tmp_path / "proj" / "render").glob("*.stamp"))
    text = stamps[0].read_text(encoding="utf-8")
    assert stamp_version(text) == "0.23.0"
    stamps[0].write_text(text.replace("0.23.0", "0.21.1"), encoding="utf-8")
    capsys.readouterr()
    assert go(rig, tmp_path, "--from", "7") == 1
    err = capsys.readouterr().err
    assert "不是 0.23.0 渲染的" in err and stamps[0].name.replace(".stamp", ".ARW") in err


def test_a_stamp_names_the_version_and_a_stamp_without_one_is_none(tmp_path):
    from lapse.core.project import Project
    from lapse.core.transition_frames import FrameResult
    from lapse.render import made_from, settings_text

    (tmp_path / "A.ARW").write_bytes(b"photo")
    project = Project(footage=tmp_path)
    frame = FrameResult(0, "A.ARW", 0.0, 0.0, {"x": 1}, False)
    source = made_from(tmp_path / "A.ARW", settings_text(frame.params))
    with_version = stamp_text_of(project, frame, 960, 90, "0.23.0")
    assert with_version == f"size=960 quality=90 version=0.23.0 {source}"
    assert stamp_text_of(project, frame, 960, 90, None) == f"size=960 quality=90 {source}"
    assert stamp_version("size=960 quality=90") is None
    assert stamp_version(with_version) == "0.23.0"


@pytest.mark.parametrize("version", ["0.21.1", "0.22.9"])
def test_an_older_lightcraft_makes_its_steps_unavailable(rig, tmp_path, capsys, version):  # noqa: F811
    rig.version = version
    assert go(rig, tmp_path) == 1
    err = capsys.readouterr().err
    assert (
        f"检测到 LightCraft {version}。Lapse 需要 0.23.0 或更新的版本，请升级 LightCraft。" in err
    )
    assert rig.calls_of("develop.get") == [] and rig.calls_of("render") == []


# --- LC-R16 item 4: the migration ------------------------------------------------------------

OLD = "DSC0004.ARW"
CUSTOM = "DSC0033.ARW"
NEW = "DSC0010.ARW"
FRESH = {"mode": "asShot", "scale": "kelvin", "temp": 5396.0, "tint": 4.0}


def graded(wb, process):
    result = json.loads(json.dumps(BASE))
    result["wb"], result["process"] = wb, process
    return result


class MigrationRig(Rig):
    """A library that keeps its photos: `photo.reload` and the white balance commands of the
    script change them as LightCraft 0.23.0 does (spec 12 LC-R16 item 4)."""

    def __init__(self, footage):
        super().__init__(footage)
        self.photos = {}
        self.scripts = []
        self.selected = []
        self.reloaded = False
        self.stuck = False  # develop.wb leaves an as-shot photo at 6500 / 0
        self.fail = None  # the command that answers not ok
        self.keep_process = False
        self.no_scale_after = False  # develop.adjust does not give a `scale`
        self.garbage = False  # the script's stdout is not JSON
        self.fresh_process = FRESH_PROCESS
        self.fresh = FRESH  # how this LightCraft reads a photo it imports
        self.during = None  # a callback given the script's file name while it exists

    def __call__(self, args, *, outputs, cwd, cancelled=None, **extra):
        if is_render_library(args):
            return super().__call__(args, outputs=outputs, cwd=cwd, cancelled=cancelled, **extra)
        if len(args) > 4 and args[1] == "run" and Path(args[3]).name == "lightcraft-migrate-tmp":
            return self.temporary(args)
        if len(args) > 4 and args[4] == "--script":
            return self.script(args)
        if len(args) > 4 and args[4] == "develop.get":
            photo = self.photos.get(json.loads(args[5])["id"])
            if photo is not None:
                self.calls.append((list(args), Path(cwd)))
                text = json.dumps({"ok": True, "result": photo}) + "\n"
                return subprocess.CompletedProcess(args, 0, text.encode(), b"")
        return super().__call__(args, outputs=outputs, cwd=cwd, cancelled=cancelled, **extra)

    def temporary(self, args):
        """The fresh library of the check: every photo imported as it is now (kelvin, 19)."""
        self.calls.append((list(args), Path()))
        command = args[4]
        result = {}
        if command == "library.xmpPreferences":
            result = {"autoWrite": False}
        elif command == "library.import":
            result = {"imported": [101, 102, 103], "duplicates": [], "failed": [], "scanned": 2}
            result["sidecars"] = 0
        elif command == "catalog.query":
            names = (OLD, CUSTOM, NEW, "DSC0020.ARW")
            listed = [{"id": 101 + i, "fileName": n} for i, n in enumerate(names)]
            result = catalog_answer(listed, json.loads(args[5]) if len(args) > 5 else {})
        elif command == "develop.get":
            result = graded(self.fresh, self.fresh_process)
        text = json.dumps({"ok": True, "result": result}) + "\n"
        return subprocess.CompletedProcess(args, 0, text.encode(), b"")

    def script(self, args):
        self.calls.append((list(args), Path()))
        file = Path(args[5])
        if self.during:
            self.during(file)
        commands = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]
        self.scripts.append(commands)
        if self.garbage:
            return subprocess.CompletedProcess(args, 0, b"{not json\n", b"")
        lines = []
        for item in commands:
            name, params = item["command"], item["params"]
            ok = name != self.fail
            if ok and name == "photo.reload":
                self.reloaded = True
            elif ok and name == "library.select":
                self.selected = params["ids"]
            elif ok and name == "develop.wb":
                for photo_id in self.selected:
                    if not self.stuck:
                        self.photos[photo_id]["wb"] = dict(self.fresh)
            elif ok and name == "develop.adjust" and self.reloaded and "scale" in self.fresh:
                for photo_id in self.selected:
                    wb = {"mode": "custom", "scale": "kelvin", "temp": 8240.0, "tint": -3.7}
                    if self.no_scale_after:
                        del wb["scale"]
                    self.photos[photo_id]["wb"] = wb
            elif ok and name == "develop.updateProcess" and not self.keep_process:
                for photo_id in params["ids"]:
                    self.photos[photo_id]["process"] = self.fresh_process
            lines.append(json.dumps({"command": name, "ok": ok, "result": {}}))
        return subprocess.CompletedProcess(args, 0, ("\n".join(lines) + "\n").encode(), b"")


@pytest.fixture
def old_library(tmp_path, monkeypatch):
    """A project made by the same version whose library holds two old key frames and one new."""
    footage = tmp_path / "footage"
    footage.mkdir()
    for i in range(FOLDER_FRAMES):
        (footage / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
    stand = MigrationRig(footage)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "lightcraft-cli"))
    monkeypatch.delenv("LAPSE_FFMPEG", raising=False)
    import lapse.__main__ as entry
    from lapse import headless

    def run_with_stand_ins(options, **kwargs):
        stand.result = headless.run_headless(
            options, reader=stand.reader, decoder=stand.decoder, runner=stand, **kwargs
        )
        return stand.result

    monkeypatch.setattr(entry, "run_headless", run_with_stand_ins)
    assert go(stand, tmp_path) == 0
    data = json.loads(project_json(tmp_path).read_text(encoding="utf-8"))
    data["keyframes"][NEW] = graded(FRESH, FRESH_PROCESS)
    project_json(tmp_path).write_text(json.dumps(data), encoding="utf-8")
    stand.catalog = {OLD: 11, CUSTOM: 12, NEW: 13}
    stand.photos = {
        11: graded({"mode": "asShot", "temp": 6500.0, "tint": 0.0}, 8),
        12: graded({"mode": "custom", "temp": 7400.0, "tint": 6.0}, 8),
        13: graded(FRESH, FRESH_PROCESS),
    }
    (tmp_path / "proj" / "lightcraft-library").mkdir(exist_ok=True)
    (tmp_path / "proj" / "lightcraft-library" / "library.sqlite").write_bytes(b"db")
    yield stand
    guard.reset()


def test_the_old_key_frames_are_backed_up_and_migrated_in_one_script(old_library, tmp_path, capsys):
    capsys.readouterr()
    assert go(old_library, tmp_path) == 0
    backup = tmp_path / "proj" / "lightcraft-library.before-0.23.0"
    assert (backup / "library.sqlite").read_bytes() == b"db"
    (commands,) = old_library.scripts
    assert [(c["command"], c["params"]) for c in commands] == [
        ("photo.reload", {"ids": [11, 13, 12], "wait": True}),
        ("library.select", {"ids": [11]}),
        ("develop.wb", {"mode": "asShot"}),
        ("library.select", {"ids": [12]}),
        ("develop.adjust", {"control": "wb.temp", "delta": 0}),
        ("develop.updateProcess", {"ids": [11, 12]}),
    ]
    assert sorted(old_library.result.library_migrated) == [OLD, CUSTOM]
    assert f"备份在 {backup}" in capsys.readouterr().out
    keyframes = load_project(tmp_path).keyframes
    assert keyframes[OLD]["wb"] == FRESH and keyframes[CUSTOM]["wb"]["temp"] == 8240.0
    assert all(keyframes[n]["process"] == FRESH_PROCESS for n in (OLD, CUSTOM, NEW))
    # the script and the temporary library are gone, and everything is inside the project folder
    names = {p.name for p in (tmp_path / "proj").iterdir()}
    assert not names & {"lightcraft-migrate-script.jsonl", "lightcraft-migrate-tmp"}


def test_the_script_file_exists_while_it_runs_inside_the_project_folder(old_library, tmp_path):
    seen = []
    old_library.during = lambda file: seen.append((file.parent, file.exists()))
    assert go(old_library, tmp_path) == 0
    assert seen == [(tmp_path / "proj", True)]


def test_an_existing_backup_is_never_touched_the_next_one_gets_a_number(old_library, tmp_path):
    backup = tmp_path / "proj" / "lightcraft-library.before-0.23.0"
    backup.mkdir()
    (backup / "marker").write_bytes(b"first")
    assert go(old_library, tmp_path) == 0
    assert sorted(p.name for p in backup.iterdir()) == ["marker"]
    second = tmp_path / "proj" / "lightcraft-library.before-0.23.0-2"
    assert (second / "library.sqlite").read_bytes() == b"db"


def test_a_second_migration_under_the_same_version_makes_its_own_backup(
    old_library, tmp_path, capsys
):
    library = tmp_path / "proj" / "lightcraft-library"
    assert go(old_library, tmp_path) == 0
    first = tmp_path / "proj" / "lightcraft-library.before-0.23.0"
    assert (first / "library.sqlite").read_bytes() == b"db"
    # the user edits a key frame in LightCraft and adds an old one from another library
    old_library.photos[11]["light"]["exposure"] = 0.5
    (library / "library.sqlite").write_bytes(b"edited exposure 0.5")
    extra = "DSC0020.ARW"
    data = json.loads(project_json(tmp_path).read_text(encoding="utf-8"))
    data["keyframes"][extra] = graded({"mode": "custom", "temp": 7000.0, "tint": 2.0}, 8)
    project_json(tmp_path).write_text(json.dumps(data), encoding="utf-8")
    old_library.catalog[extra] = 14
    old_library.photos[14] = graded({"mode": "custom", "temp": 7000.0, "tint": 2.0}, 8)
    capsys.readouterr()
    assert go(old_library, tmp_path) == 0
    second = tmp_path / "proj" / "lightcraft-library.before-0.23.0-2"
    assert (first / "library.sqlite").read_bytes() == b"db"  # the first one is as it was
    assert (second / "library.sqlite").read_bytes() == b"edited exposure 0.5"
    assert old_library.result.library_migrated == [extra]
    assert f"备份在 {second}" in capsys.readouterr().out


def test_no_backup_is_made_when_no_photo_needs_the_migration_commands(old_library, tmp_path):
    for photo in old_library.photos.values():
        photo["process"], photo["wb"] = FRESH_PROCESS, dict(FRESH)
    assert go(old_library, tmp_path) == 0
    assert not list((tmp_path / "proj").glob("lightcraft-library.before-*"))


def test_all_new_key_frames_make_no_migration_call(old_library, tmp_path):
    for photo in old_library.photos.values():
        photo["process"], photo["wb"] = FRESH_PROCESS, dict(FRESH)
    assert go(old_library, tmp_path) == 0
    assert old_library.scripts == [] and old_library.result.library_migrated == []
    assert not (tmp_path / "proj" / "lightcraft-library.before-0.23.0").exists()


def failed_migration(old_library, tmp_path, capsys):
    capsys.readouterr()
    settings = tmp_path / "proj" / "settings"
    before = listing(settings)
    assert go(old_library, tmp_path) == 1
    assert listing(settings) == before  # no frame parameters were written
    return capsys.readouterr().err


def test_an_as_shot_key_frame_that_does_not_match_a_fresh_import_fails_the_step(
    old_library, tmp_path, capsys
):
    old_library.stuck = True  # still 6500 / 0 where a new library reads 5396 / 4
    err = failed_migration(old_library, tmp_path, capsys)
    assert OLD in err and "lightcraft-library.before-0.23.0" in err


def test_a_failed_command_fails_the_step(old_library, tmp_path, capsys):
    old_library.fail = "develop.updateProcess"
    err = failed_migration(old_library, tmp_path, capsys)
    assert "develop.updateProcess" in err and "lightcraft-library.before-0.23.0" in err


def test_a_process_that_stays_old_fails_the_step(old_library, tmp_path, capsys):
    old_library.keep_process = True
    err = failed_migration(old_library, tmp_path, capsys)
    assert "process" in err and "19" in err


def test_the_pure_parts_of_the_migration():
    old = graded({"mode": "asShot", "temp": 6500.0, "tint": 0.0}, 8)
    new = graded(FRESH, FRESH_PROCESS)
    half = graded({"mode": "custom", "temp": 7400.0, "tint": 6.0}, FRESH_PROCESS)  # no `scale`
    fresh = _parse_develop(new, 9, "F.ARW")
    relative = _parse_develop(
        graded({"mode": "asShot", "temp": 6500.0, "tint": 0.0}, 19), 9, "F.ARW"
    )
    assert needs_migration(old, fresh) and not needs_migration(new, fresh)
    assert needs_migration(half, fresh)  # the new `process`, no scale where the fresh photo has one
    assert not needs_migration(half, relative)  # a camera that stays relative: nothing to do
    assert needs_migration(new, relative)  # a scale the fresh photo does not have
    script = migration_script([(1, old), (2, new), (3, half)], [1, 3], [1])
    assert [(c["command"], c["params"]) for c in script] == [
        ("photo.reload", {"ids": [1, 2, 3], "wait": True}),
        ("library.select", {"ids": [1]}),
        ("develop.wb", {"mode": "asShot"}),
        ("library.select", {"ids": [3]}),
        ("develop.adjust", {"control": "wb.temp", "delta": 0}),
        ("develop.updateProcess", {"ids": [1]}),
    ]
    only_wb = migration_script([(3, half)], [3], [])
    assert "develop.updateProcess" not in [c["command"] for c in only_wb]
    grading = _parse_develop(new, 2, "B.ARW")
    assert check_migrated(grading, grading, FRESH_PROCESS) is None
    stale = _parse_develop(
        graded({"mode": "asShot", "scale": "kelvin", "temp": 1.0, "tint": 4.0}, 19), 3, "C.ARW"
    )
    assert check_migrated(stale, grading, FRESH_PROCESS) == "wb"
    assert check_migrated(_parse_develop(old, 4, "D.ARW"), grading, FRESH_PROCESS) == "scale"
    assert check_migrated(_parse_develop(half, 5, "E.ARW"), grading, FRESH_PROCESS) == "scale"
    assert check_migrated(_parse_develop(half, 5, "E.ARW"), relative, FRESH_PROCESS) is None
    older = graded(FRESH, 8)
    assert check_migrated(_parse_develop(older, 6, "G.ARW"), grading, FRESH_PROCESS) == "process"


def probes(stand):
    return [
        a for a, _ in stand.calls if len(a) > 3 and Path(str(a[3])).name == "lightcraft-migrate-tmp"
    ]


def test_a_migrated_library_is_not_migrated_when_it_is_opened_again(old_library, tmp_path):
    assert go(old_library, tmp_path) == 0
    assert len(old_library.scripts) == 1 and probes(old_library)
    assert load_project(tmp_path).lightcraft.process == FRESH_PROCESS
    backup = tmp_path / "proj" / "lightcraft-library.before-0.23.0"
    before, seen = listing(backup), len(probes(old_library))
    assert go(old_library, tmp_path) == 0
    assert len(old_library.scripts) == 1  # no migration call
    assert len(probes(old_library)) == seen  # no temporary library
    assert listing(backup) == before and old_library.result.library_migrated == []


def test_a_camera_that_stays_relative_is_not_migrated_again_and_again(old_library, tmp_path):
    old_library.fresh = {"mode": "asShot", "temp": 6500.0, "tint": 0.0}  # no `scale` on 0.23.0
    old_library.photos[13]["wb"] = dict(old_library.fresh)
    # a relative scale cannot use the fixed profile (LC-R17 item 7); this test is the migration
    assert go(old_library, tmp_path, "--no-fixed-look") == 0
    assert len(old_library.scripts) == 1
    keyframes = load_project(tmp_path).keyframes
    assert all("scale" not in keyframes[n]["wb"] for n in (OLD, CUSTOM, NEW))
    assert all(keyframes[n]["process"] == FRESH_PROCESS for n in (OLD, CUSTOM, NEW))
    assert go(old_library, tmp_path, "--no-fixed-look") == 0
    assert len(old_library.scripts) == 1 and old_library.result.library_migrated == []


def test_a_new_version_reads_the_fresh_process_again_and_migrates_on_a_difference(
    old_library, tmp_path
):
    """The number to compare with is read from a fresh import, never fixed in the code."""
    assert go(old_library, tmp_path) == 0
    old_library.version = "0.24.0"
    for photo in old_library.photos.values():
        photo["process"] = 19
    old_library.fresh_process = 21  # 0.24.0 imports photos with another `process`
    assert go(old_library, tmp_path) == 0
    assert sorted(old_library.result.library_migrated) == sorted([OLD, CUSTOM, NEW])
    assert load_project(tmp_path).lightcraft.process == 21


def test_a_failed_rebuild_of_the_camera_defaults_keeps_the_old_ones(rig, tmp_path, monkeypatch):  # noqa: F811
    """`base.json` is made again only together with the stale step 4; when that fails the old file
    comes back and step 4 is still stale, so the next run tries again."""
    assert go(rig, tmp_path) == 0
    base = tmp_path / "proj" / "base.json"
    old = base.read_bytes()
    rig.version = "0.24.0"
    original = Rig.__call__

    def failing(self, args, *, outputs, cwd, cancelled=None):
        if len(args) > 4 and args[4] == "library.import":
            return subprocess.CompletedProcess(args, 1, b"", b"boom")
        return original(self, args, outputs=outputs, cwd=cwd, cancelled=cancelled)

    monkeypatch.setattr(Rig, "__call__", failing)
    assert go(rig, tmp_path) == 1
    assert base.read_bytes() == old and not base.with_name("base.json.before").exists()
    project = load_project(tmp_path)
    assert project.workflow.is_stale(4) and project.lightcraft.version == "0.23.0"
    monkeypatch.setattr(Rig, "__call__", original)
    assert go(rig, tmp_path) == 0
    assert base.exists() and not base.with_name("base.json.before").exists()
    assert load_project(tmp_path).lightcraft.version == "0.24.0"
    assert not load_project(tmp_path).workflow.is_stale(4)


def test_the_camera_defaults_are_not_remade_when_nothing_is_stale(rig, tmp_path):  # noqa: F811
    assert go(rig, tmp_path) == 0
    imports = len(rig.calls_of("library.import"))
    assert go(rig, tmp_path) == 0
    assert len(rig.calls_of("library.import")) == imports


def test_a_failed_check_is_repeated_until_it_passes_and_only_then_recorded(
    old_library, tmp_path, capsys
):
    old_library.stuck = True
    first = failed_migration(old_library, tmp_path, capsys)
    assert load_project(tmp_path).lightcraft.verified is None
    # the script has set every `process`: a second run must not read the rejected numbers as right
    assert all(p["process"] == FRESH_PROCESS for p in old_library.photos.values())
    second = failed_migration(old_library, tmp_path, capsys)
    # the key frame is still half migrated (no `scale`): the commands run again, with a backup of
    # their own, and the check fails for the same key frame and item
    assert second.split("备份在")[0] == first.split("备份在")[0]
    assert len(old_library.scripts) == 2
    assert (tmp_path / "proj" / "lightcraft-library.before-0.23.0-2").is_dir()
    old_library.stuck = False  # the stand-in now passes the check
    assert go(old_library, tmp_path) == 0
    assert load_project(tmp_path).lightcraft.verified == "0.23.0"
    assert len(old_library.scripts) == 3


def test_a_backup_that_was_stopped_half_way_is_made_again(old_library, tmp_path):
    library = tmp_path / "proj" / "lightcraft-library"
    (library / "sub").mkdir()
    (library / "sub" / "deep.bin").write_bytes(b"deep")
    partial = tmp_path / "proj" / "lightcraft-library.before-0.23.0.partial"
    partial.mkdir()
    (partial / "junk").write_bytes(b"half")
    assert go(old_library, tmp_path) == 0
    backup = tmp_path / "proj" / "lightcraft-library.before-0.23.0"
    assert not partial.exists()
    assert {p.relative_to(backup): p.read_bytes() for p in backup.rglob("*") if p.is_file()} == {
        p.relative_to(library): p.read_bytes() for p in library.rglob("*") if p.is_file()
    }


def test_a_link_in_the_library_fails_the_migration(old_library, tmp_path, capsys):
    library = tmp_path / "proj" / "lightcraft-library"
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (library / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this system does not let the tests make a symbolic link")
    capsys.readouterr()
    assert go(old_library, tmp_path) == 1
    assert "符号链接" in capsys.readouterr().err
    assert not (tmp_path / "proj" / "lightcraft-library.before-0.23.0").exists()
    assert old_library.scripts == []


@pytest.mark.parametrize("version", ["0.23.0/../x", "0.23.0:1", "0.23.0 beta"])
def test_a_version_with_other_characters_is_unreadable_and_names_no_folder(
    old_library, tmp_path, version
):
    old_library.version = version
    before = {p.name for p in tmp_path.iterdir()}
    assert go(old_library, tmp_path) == 0
    assert {p.name for p in tmp_path.iterdir()} - before <= {"out"}
    names = {p.name for p in (tmp_path / "proj").iterdir()}
    assert "lightcraft-library.before-unknown" in names
    assert load_project(tmp_path).lightcraft.version == "unknown"


def test_a_script_answer_that_is_not_json_fails_like_the_other_migration_failures(
    old_library, tmp_path, capsys
):
    old_library.garbage = True
    err = failed_migration(old_library, tmp_path, capsys)
    assert "lightcraft-library.before-0.23.0" in err and "迁移脚本" in err


def test_a_base_json_left_aside_by_a_killed_run_is_restored(rig, tmp_path):  # noqa: F811
    assert go(rig, tmp_path) == 0
    base = tmp_path / "proj" / "base.json"
    aside = tmp_path / "proj" / "base.json.before"
    kept = base.read_bytes()
    base.rename(aside)  # killed between the move and the new file
    assert go(rig, tmp_path) == 0
    assert base.read_bytes() == kept and not aside.exists()
    aside.write_bytes(b"old")  # killed after the new file was made
    assert go(rig, tmp_path) == 0
    assert base.read_bytes() == kept and not aside.exists()


def test_when_every_backup_name_is_taken_the_reason_says_so(tmp_path):
    from lapse.lc_migrate import LibraryMigrationError, _backup_names, new_backup_folder

    for path in _backup_names(tmp_path, "0.23.0"):
        path.mkdir()
    with pytest.raises(LibraryMigrationError, match="都已经被占用"):
        new_backup_folder(tmp_path, "0.23.0")


def test_a_failed_check_without_any_migration_names_no_backup(old_library, tmp_path, capsys):
    """Nothing needed the migration commands, so no backup exists: the message names none."""
    for photo in old_library.photos.values():
        photo["process"] = FRESH_PROCESS
    old_library.photos[12]["wb"] = {
        "mode": "custom",
        "scale": "kelvin",
        "temp": 7000.0,
        "tint": 1.0,
    }
    old_library.photos[11]["wb"] = {
        "mode": "asShot",
        "scale": "kelvin",
        "temp": 6500.0,
        "tint": 0.0,
    }
    err = failed_migration(old_library, tmp_path, capsys)
    assert OLD in err and "lightcraft-library.before" not in err
    assert old_library.scripts == [] and not list(
        (tmp_path / "proj").glob("lightcraft-library.before*")
    )


def test_a_key_frame_with_the_new_process_but_no_scale_is_half_migrated(old_library, tmp_path):
    """LC-R16 item 4: the same photo freshly imported has `scale: kelvin`, so a key frame that has
    the new `process` and no `scale` still needs the white balance step."""
    old_library.photos[11] = graded(FRESH, FRESH_PROCESS)
    old_library.photos[12] = graded({"mode": "custom", "temp": 7400.0, "tint": 6.0}, FRESH_PROCESS)
    assert go(old_library, tmp_path) == 0
    (commands,) = old_library.scripts
    names = [(c["command"], c["params"]) for c in commands]
    assert ("library.select", {"ids": [12]}) in names
    assert ("develop.adjust", {"control": "wb.temp", "delta": 0}) in names
    assert [c for c, _ in names].count("library.select") == 1  # the key frames that are right stay
    assert "develop.updateProcess" not in [c for c, _ in names]  # no `process` was old
    assert old_library.result.library_migrated == [CUSTOM]
    assert load_project(tmp_path).keyframes[CUSTOM]["wb"]["scale"] == "kelvin"


def test_a_key_frame_that_still_has_no_scale_after_the_migration_fails_the_check(
    old_library, tmp_path, capsys
):
    old_library.photos[12] = graded({"mode": "custom", "temp": 7400.0, "tint": 6.0}, FRESH_PROCESS)
    old_library.no_scale_after = True  # develop.adjust leaves it without `scale`
    err = failed_migration(old_library, tmp_path, capsys)
    assert CUSTOM in err and "scale" in err


def test_a_half_migrated_key_frame_added_later_is_not_hidden_by_the_quick_path(
    old_library, tmp_path
):
    assert go(old_library, tmp_path) == 0  # verified: the library is as the fresh import
    extra = "DSC0020.ARW"
    half = graded({"mode": "custom", "temp": 7000.0, "tint": 2.0}, FRESH_PROCESS)
    data = json.loads(project_json(tmp_path).read_text(encoding="utf-8"))
    data["keyframes"][extra] = half
    project_json(tmp_path).write_text(json.dumps(data), encoding="utf-8")
    old_library.catalog[extra] = 14
    old_library.photos[14] = half
    scripts = len(old_library.scripts)
    assert go(old_library, tmp_path) == 0
    assert len(old_library.scripts) == scripts + 1  # process equal, scale missing: migrated
    assert old_library.result.library_migrated == [extra]


def test_a_rebuilt_base_does_not_leave_an_ungraded_key_frame_holding_the_old_one(rig, tmp_path):  # noqa: F811
    """KF-R6 with LC-R16: no key frame was graded, so each holds the camera default. After a new
    LightCraft version made the camera defaults again, a key frame that still held the old ones
    would look graded (it differs from the new base) and the film would use the old defaults."""
    import copy

    assert go(rig, tmp_path) == 0
    old = load_project(tmp_path).keyframes
    assert old and all(params == BASE for params in old.values())
    new = copy.deepcopy(BASE)
    new["light"]["exposure"] = 0.35  # what LightCraft 0.24.0 makes of the camera default
    rig.version, rig.default_grading = "0.24.0", new
    assert go(rig, tmp_path) == 0
    assert rig.result.lightcraft_version_changed is True
    project = load_project(tmp_path)
    assert all(params == new for params in project.keyframes.values())
    assert project.workflow.inputs[Change.LC_GRADES] is None  # nothing is graded
    # and with one key frame graded the others still take no part after the next rebuild
    names = sorted(project.keyframes)
    graded = copy.deepcopy(new)
    graded["light"]["exposure"] = 1.5
    rig.catalog, rig.gradings = {names[0]: 11}, {11: graded}
    assert go(rig, tmp_path) == 0
    rig.version = "0.25.0"
    assert go(rig, tmp_path) == 0
    after = load_project(tmp_path).keyframes
    assert after[names[0]] == graded and all(after[n] == {} for n in names[1:])
