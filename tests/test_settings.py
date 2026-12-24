"""UI-R26, UI-AC26: the settings page and first-start guide (#291): where the paths come from, what
is found by itself, the wrong cases and what is stored. The programs are stand-ins; no display is
used."""

import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from lapse import env, export, guard, i18n, lightcraft, settings
from lapse.lightcraft import PROGRAM_NAMES, find_lightcraft, lightcraft_config
from lapse.ui_session import Session, known_reason
from lapse.ui_state import photos_root
from tests.test_load_folder import Rig, make_folder

CJK = re.compile(r"[\u4e00-\u9fff]")


@pytest.fixture(autouse=True)
def machine(tmp_path, monkeypatch):
    """A machine with no variable set, nothing installed and the real place of the settings file
    in the test's temp home, before any photo folder is loaded."""
    for var in env.SETTINGS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.delenv("LAPSE_LANG", raising=False)
    monkeypatch.setattr("lapse.ui_state.load_env_local", lambda *a, **k: None)
    monkeypatch.setattr(i18n, "settings_file", lambda: Path.home() / ".lapse" / "settings.json")
    monkeypatch.setattr(lightcraft, "_registry_folders", lambda: iter(()))
    for var in ("LOCALAPPDATA", "ProgramFiles"):
        monkeypatch.setenv(var, str(tmp_path / var))
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    i18n.set_language("zh")
    guard.reset()
    yield
    guard.reset()


@pytest.fixture
def answers(monkeypatch):
    """What each program prints; `ran` records every program started."""
    says = {
        "--version": f"lightcraft-cli {lightcraft.EXPECTED_VERSION}\n".encode(),
        "lenses": 1568,
        "-version": b"ffmpeg version 7.1",
    }
    ran: list[Path] = []

    def run(args, *, outputs, cwd, cancelled):
        ran.append(Path(args[0]))
        out = says.get(args[1])
        if out is None:
            line = {"ok": True, "result": {"dir": None, "lenses": says["lenses"]}}
            out = json.dumps(line).encode()
        return SimpleNamespace(stdout=out, returncode=0)

    monkeypatch.setattr(settings, "run", run)
    return SimpleNamespace(says=says, ran=ran)


def install(folder: Path) -> tuple[Path, Path]:
    folder.mkdir(parents=True)
    pair = tuple(folder / name for name in PROGRAM_NAMES)
    for program in pair:
        program.write_bytes(b"")
    return pair


def stored() -> dict:
    return json.loads(i18n.settings_file().read_text(encoding="utf-8"))


def page(session: Session) -> dict:
    return session.state(lightcraft_config())["settings"]


def row(shown: dict, kind: str) -> dict:
    return next(r for r in shown["rows"] if r["id"] == kind)


# where a value comes from


def test_the_environment_wins_over_the_settings_file(tmp_path, monkeypatch):
    first, second = install(tmp_path / "a"), install(tmp_path / "b")
    assert lightcraft_config().missing == ("LAPSE_LIGHTCRAFT_CLI", "LAPSE_LIGHTCRAFT_APP")
    settings.use_lightcraft(*first)
    assert (lightcraft_config().cli, lightcraft_config().app) == first
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(second[0]))
    assert (lightcraft_config().cli, lightcraft_config().app) == (second[0], first[1])
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", "")  # empty: not set
    assert lightcraft_config().cli == first[0]


def test_a_stored_path_that_is_gone_counts_as_not_set_and_stays_in_the_file(tmp_path):
    cli, app = install(tmp_path / "a")
    settings.use_lightcraft(cli, app)
    cli.unlink()
    assert lightcraft_config().missing == ("LAPSE_LIGHTCRAFT_CLI",)
    assert stored()["lightcraft_cli"] == str(cli)
    i18n.write_settings(photos_dir=str(tmp_path / "gone"))
    assert photos_root() == Path.home() / "Pictures"


@pytest.fixture
def share(tmp_path, monkeypatch):
    """A network share Windows is not logged in to: any look at it fails with error 1326, which
    `pathlib` raises (unlike 53 and 67, share not found)."""
    folder = tmp_path / "nas"

    def refusing(real):
        def look(path, *args, **kwargs):
            if isinstance(path, str | os.PathLike) and Path(path).is_relative_to(folder):
                raise OSError(None, "", str(path), 1326)
            return real(path, *args, **kwargs)

        return look

    monkeypatch.setattr(os, "stat", refusing(os.stat))
    monkeypatch.setattr(os.path, "realpath", refusing(os.path.realpath))
    with pytest.raises(OSError):
        folder.exists()
    return folder


def test_a_stored_photo_folder_on_a_share_that_refuses_the_login_is_not_set(share):
    i18n.write_settings(photos_dir=str(share / "photo"), lightcraft_cli=str(share / "a.exe"))
    session = Session()
    session.start_setup()
    assert session.root == Path.home() / "Pictures"
    assert session.state(lightcraft_config())["folders"]["root"] == str(session.root)
    assert stored()["photos_dir"] == str(share / "photo")


def test_a_share_on_path_that_refuses_the_login_does_not_stop_the_search(
    tmp_path, share, answers, monkeypatch
):
    monkeypatch.setenv("PATH", os.pathsep.join([str(share / "tools"), str(tmp_path / "path")]))
    assert find_lightcraft() is None
    pair = install(tmp_path / "path")
    assert find_lightcraft() == pair


def test_lightcraft_on_a_share_that_refuses_the_login_is_named_as_missing(share):
    assert "LightCraft" in known_reason(OSError(), share / PROGRAM_NAMES[0], True)


def test_recent_and_export_folders_on_a_share_that_refuses_the_login(tmp_path, share):
    """The older per-user files follow the same rule: the folder is not there now."""
    gone = share / "shoot"
    entry = {"path": str(gone), "count": 3, "loaded": "2026-01-01T00:00:00+00:00"}
    (tmp_path / "recent.json").write_text(json.dumps([entry]), encoding="utf-8")
    export.default_export_file().write_text(json.dumps({"last_dir": str(share)}), encoding="utf-8")
    rig = Rig(tmp_path)
    try:
        state = rig.session.state(lightcraft_config())
        assert state["recent"][0]["found"] is False
        assert not rig.session.click_recent(str(gone)) and rig.session.notice is None
        assert not rig.session.load_folder(gone)
        assert rig.session.notice["title"] == "没有载入"
        assert rig.session.load_folder(make_folder(tmp_path, "shoot", 2))
        rig.settle()
        state = rig.session.state(lightcraft_config())
        assert [r["found"] for r in state["recent"]] == [True, False]
        assert state["steps"][0]["state_code"] == "done"
        assert rig.session.open_export() and str(share) not in rig.session._export_output
    finally:
        rig.release.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_write_settings_keeps_other_keys_and_rewrites_a_broken_file():
    i18n.settings_file().parent.mkdir()
    i18n.settings_file().write_text('{"later": 0, "language": "zh"}', encoding="utf-8")
    i18n.write_settings(ffmpeg="x")
    i18n.write_language(None)
    assert stored() == {"later": 0, "ffmpeg": "x"}
    i18n.settings_file().write_text("[broken", encoding="utf-8")
    i18n.write_settings(ffmpeg="y")
    assert stored() == {"ffmpeg": "y"}


def test_ffmpeg_comes_from_the_settings_then_the_program_folder_then_path(tmp_path, monkeypatch):
    monkeypatch.setattr(export.shutil, "which", lambda name: "/opt/bin/ffmpeg")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Lapse" / "Lapse.exe"))
    assert export.find_ffmpeg() == Path("/opt/bin/ffmpeg")
    bundled = tmp_path / "Lapse" / "ffmpeg" / "ffmpeg.exe"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"")
    assert export.find_ffmpeg() == bundled
    chosen = tmp_path / "ffmpeg.exe"
    chosen.write_bytes(b"")
    i18n.write_settings(ffmpeg=str(chosen))
    assert export.find_ffmpeg() == chosen


def test_lightcraft_is_looked_for_only_where_its_installer_puts_it(tmp_path, monkeypatch):
    assert find_lightcraft() is None
    on_path = install(tmp_path / "path")
    assert find_lightcraft() == on_path
    usual = install(tmp_path / "LOCALAPPDATA" / "Programs" / "ArtCraft" / "LightCraft")
    assert find_lightcraft() == usual
    elsewhere = install(tmp_path / "D" / "LightCraft")
    assert find_lightcraft() == usual  # nothing points there
    monkeypatch.setattr(lightcraft, "_registry_folders", lambda: iter([elsewhere[0].parent]))
    assert find_lightcraft() == elsewhere
    elsewhere[1].unlink()  # one program alone is not an install
    assert find_lightcraft() == usual


@pytest.mark.lightcraft
@pytest.mark.skipif(sys.platform != "win32", reason="reads the Windows registry")
def test_the_real_install_is_found_without_any_variable(monkeypatch, tmp_path):
    """Whatever `find_lightcraft()` finds exists and says its version. It is the installed copy;
    `LAPSE_LIGHTCRAFT_CLI` may point at an unpacked portable one, so the two are not compared."""
    monkeypatch.undo()
    found = find_lightcraft()
    assert found is not None
    cli, app = found
    assert cli.is_file() and app.is_file()
    guard.init([tmp_path / "footage"])
    try:
        assert lightcraft.check_version(tmp_path, cli=cli).version is not None
    finally:
        guard.reset()


# the page


def test_first_start_finds_confirms_and_stores_outside_the_photo_folder(tmp_path, answers):
    cli, app = install(tmp_path / "path")
    photos = make_folder(tmp_path, "shoot", 2)
    session = Session()
    session.start_setup()
    shown = page(session)
    assert (shown["label"], shown["title"], shown["use"]) == (
        "SETUP",
        "第一次使用",
        "使用这个 LightCraft",
    )
    assert lightcraft.EXPECTED_VERSION in shown["condition"]["title"] and shown["download"] is None
    assert row(shown, "lightcraft")["paths"] == [str(app), str(cli)]
    assert "1568" in row(shown, "lightcraft")["notes"][0]["text"]
    assert not i18n.settings_file().exists()  # only a proposal until the user confirms
    assert not lightcraft_config().configured

    before = sorted(p.name for p in photos.iterdir())
    session.use_lightcraft()
    state = session.state(lightcraft_config())
    assert state["settings"] is None
    assert state["tools"]["lightcraft"]["on"]
    assert state["tools"]["lightcraft"]["label"] == f"LIGHTCRAFT {lightcraft.EXPECTED_VERSION}"
    assert stored() == {"lightcraft_cli": str(cli), "lightcraft_app": str(app)}
    assert sorted(p.name for p in photos.iterdir()) == before

    again = Session()  # the next start does not ask again
    again.start_setup()
    assert not again.settings_open
    again.open_settings()
    assert (page(again)["label"], page(again)["use"]) == ("SETTINGS", None)


def test_without_lightcraft_the_page_closes_and_a_folder_can_be_loaded(tmp_path, answers):
    rig = Rig(tmp_path)
    try:
        rig.session.lightcraft = lightcraft_config
        rig.session.start_setup()
        assert page(rig.session)["condition"]["tone"] == "plain"  # still looking
        rig.drain_until(lambda: not rig.session.looking)
        shown = page(rig.session)
        assert shown["condition"]["title"] == "没有找到 LightCraft"
        assert shown["download"]["orange"] and shown["use"] is None
        rig.session.close_settings()
        assert rig.session.load_folder(make_folder(tmp_path, "shoot", 3))
        rig.settle()
        state = rig.session.state(lightcraft_config())
        assert state["steps"][0]["state_code"] == "done" and state["settings"] is None
        assert state["steps"][2]["state_code"] == "not_configured"
        inside = {p.name for p in (tmp_path / "shoot").iterdir() if p.suffix != ".ARW"}
        assert inside == {".lapse"}
        assert not list((tmp_path / "shoot" / ".lapse").rglob("settings.json"))
    finally:
        rig.release.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_an_older_lightcraft_cannot_be_used_and_the_page_offers_the_download(tmp_path, answers):
    """LC-R1: older than the supported version is not usable, like a program that is not there."""
    session = Session()
    session.start_setup()
    install(tmp_path / "path")
    answers.says["--version"] = b"lightcraft-cli 0.19.2\n"
    session.check_programs()
    shown = page(session)
    text = shown["condition"]["text"]
    assert "0.19.2" in text and lightcraft.EXPECTED_VERSION in text
    assert not shown["use"] and shown["download"] is not None


def test_not_installed_wrong_version_and_not_lightcraft_read_differently(tmp_path, answers):
    session = Session()
    session.start_setup()
    missing = page(session)["condition"]

    cli, app = install(tmp_path / "path")
    answers.says["--version"] = b"lightcraft-cli 0.30.0\n"  # newer: a warning, it may be used
    session.check_programs()
    shown = page(session)
    wrong = shown["condition"]
    assert "0.30.0" in wrong["text"] and lightcraft.EXPECTED_VERSION in wrong["text"]
    assert shown["use"] and shown["download"] == {"label": "打开下载页", "orange": False}

    other = tmp_path / "notepad.exe"
    other.write_bytes(b"")
    answers.ran.clear()
    session.check_programs(("lightcraft", str(other)))
    refused = page(session)["condition"]
    assert other not in answers.ran  # a program with another name is never started
    assert "notepad.exe" in refused["text"] and not i18n.settings_file().exists()

    answers.says["--version"] = b"hello"
    session.check_programs()
    broken = page(session)
    assert broken["use"] is None and PROGRAM_NAMES[0] in broken["condition"]["text"]
    screens = [missing, wrong, refused, broken["condition"]]
    assert {screen["tone"] for screen in screens} == {"amber"}
    assert len({screen["title"] for screen in screens}) == 4


def test_a_chosen_file_is_stored_when_it_is_the_program_it_should_be(tmp_path, answers):
    cli, app = install(tmp_path / "elsewhere")
    session = Session()
    session.open_settings()
    session.check_programs(("lightcraft", str(app)))
    assert stored() == {"lightcraft_cli": str(cli), "lightcraft_app": str(app)}
    assert page(session)["condition"]["tone"] == "ok"

    ffmpeg = tmp_path / "ffmpeg.exe"
    ffmpeg.write_bytes(b"")
    session.check_programs(("ffmpeg", str(ffmpeg)))
    assert row(page(session), "ffmpeg")["notes"] == [{"text": "版本 7.1", "alert": False}]
    answers.says["-version"] = b"something else"
    session.check_programs(("ffmpeg", str(ffmpeg)))
    assert page(session)["condition"]["title"] == "这个文件不是 ffmpeg"
    assert stored()["ffmpeg"] == str(ffmpeg)


def test_a_value_from_the_environment_is_shown_and_cannot_be_changed(
    tmp_path, answers, monkeypatch
):
    cli, app = install(tmp_path / "a")
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(cli))
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(app))
    monkeypatch.setenv("LAPSE_LANG", "zh")
    session = Session()
    session.start_setup()
    assert not session.settings_open  # the environment counts as confirmed
    session.open_settings()
    shown = page(session)
    assert row(shown, "lightcraft")["enabled"] is False
    assert "LAPSE_LIGHTCRAFT_CLI" in row(shown, "lightcraft")["notes"][-1]["text"]
    assert row(shown, "ffmpeg")["enabled"] and row(shown, "photos")["enabled"]
    assert not shown["language"]["enabled"] and "LAPSE_LANG" in shown["language"]["note"]


def test_the_version_of_a_configured_lightcraft_shows_in_the_top_bar(tmp_path, answers):
    settings.use_lightcraft(*install(tmp_path / "a"))
    session = Session()
    assert session.state(lightcraft_config())["tools"]["lightcraft"]["label"] == "LIGHTCRAFT"
    answers.says["--version"] = b"lightcraft-cli 0.30.0\n"
    session.start_setup()
    tool = session.state(lightcraft_config())["tools"]["lightcraft"]
    assert (tool["label"], tool["on"], tool["tip_alert"]) == ("LIGHTCRAFT 0.30.0", True, True)
    assert "0.30.0" in tool["tip"]
    answers.says["--version"] = b""
    session.check_programs()
    tool = session.state(lightcraft_config())["tools"]["lightcraft"]
    assert (tool["label"], tool["on"], tool["tip_alert"]) == ("LIGHTCRAFT", False, True)


def test_language_and_photo_folder_are_stored(tmp_path, answers):
    root = tmp_path / "photos"
    root.mkdir()
    make_folder(root, "shoot", 2)
    session = Session()
    session.open_settings()
    session.set_photos_root(root)
    state = session.state(lightcraft_config())
    assert state["folders"]["root"] == str(root)
    assert [r["path"] for r in state["folders"]["rows"][str(root)]] == [str(root / "shoot")]
    session.set_language("en")
    session.set_language("de")
    assert stored() == {"photos_dir": str(root), "language": "en"}
    chosen = [o["value"] for o in page(session)["language"]["options"] if o["selected"]]
    assert chosen == ["en"] and i18n.language() == "zh"  # the next start speaks it
    session.set_language(settings.SYSTEM)
    assert stored() == {"photos_dir": str(root)}


def test_a_settings_file_that_cannot_be_written_is_reported(tmp_path, answers, monkeypatch):
    install(tmp_path / "path")
    session = Session()
    session.start_setup()

    def refuse(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(guard, "write_text", refuse)
    session.use_lightcraft()
    assert session.settings_open and page(session)["condition"]["title"] == "没有保存"
    session.check_programs(("lightcraft", session.programs.app))
    assert page(session)["condition"]["title"] == "没有保存"
    assert row(page(session), "lightcraft")["paths"]  # what was found is still shown


def test_a_program_that_never_answers_is_not_lightcraft(tmp_path, monkeypatch):
    install(tmp_path / "path")

    def hang(args, *, outputs, cwd, cancelled):
        raise guard.RunCancelled("stopped")

    monkeypatch.setattr(settings, "run", hang)
    session = Session()
    session.start_setup()
    assert page(session)["condition"]["title"] == "LightCraft 运行不了"


@pytest.mark.parametrize(
    ("code", "place"),
    [("zh", "设置 > 常规 > 镜头配置文件"), ("en", "Settings > General > Lens profiles")],
)
def test_without_lens_profiles_the_page_says_where_to_get_them(code, place):
    """UI-R26 item 2 (#321), with the names LightCraft uses in that language."""
    i18n.set_language(code)
    found = settings.Programs(check=lightcraft.VersionCheck("ok", "1", ""), lenses=0)
    shown = settings.settings_state(found, False, Path("photos"))
    assert place in row(shown, "lightcraft")["notes"][0]["text"]


def test_the_english_page_has_no_chinese(tmp_path, answers, english):
    session = Session()
    session.start_setup()
    screens = [page(session)]
    install(tmp_path / "path")
    for version in (b"lightcraft-cli 0.21.1", b"lightcraft-cli 0.19.2", b""):
        answers.says["--version"] = version
        session.check_programs()
        screens.append(page(session))
    session.check_programs(("ffmpeg", "notes.txt"))
    screens.append(page(session))
    assert CJK.findall(json.dumps(screens, ensure_ascii=False)) == []


# a file an environment variable names that is not there (#317)


def test_a_window_program_the_environment_names_that_is_gone_is_found_out(
    tmp_path, monkeypatch, answers
):
    cli, app = install(tmp_path / "a")
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(cli))
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(app))
    assert settings.look().gone == () and settings.look().usable
    app.unlink()
    found = settings.look()
    assert lightcraft_config().configured  # the variable still names it
    assert found.gone == ((app.name, "LAPSE_LIGHTCRAFT_APP"),)
    assert app.name in found.alert and "LAPSE_LIGHTCRAFT_APP" in found.alert
    assert "设置" in found.alert and str(tmp_path) not in found.alert
    assert found.usable is False
    assert found.version == lightcraft.EXPECTED_VERSION  # the command line program still answers


def test_a_command_line_program_that_is_gone_is_not_started(tmp_path, monkeypatch, answers):
    cli, app = install(tmp_path / "a")
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(cli))
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(app))
    cli.unlink()
    found = settings.look()
    assert found.gone == ((cli.name, "LAPSE_LIGHTCRAFT_CLI"),)
    assert cli not in answers.ran and found.version is None
    assert cli.name in found.alert


def test_the_settings_page_says_which_file_is_gone(tmp_path, monkeypatch, answers):
    cli, app = install(tmp_path / "a")
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(cli))
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(app))
    app.unlink()
    shown = settings.settings_state(settings.look(), False, tmp_path)
    assert shown["condition"]["title"] == "找不到 LightCraft 的程序"
    assert app.name in shown["condition"]["text"]
