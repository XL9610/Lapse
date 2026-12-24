"""UI-AC19, UI-AC20 (automatic part): the folder screen's data, slots and the click rules. The
tests marked gui (`--gui`) draw the page and click its rows for real."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from lapse import guard
from lapse.lightcraft import LightCraftConfig
from lapse.recent import LIMIT
from lapse.ui_state import apply_patch, build_state, state_payload
from tests.test_load_folder import Rig, make_folder

CONFIG = LightCraftConfig(cli=None, app=None, missing=())


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


def build_tree(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    root.mkdir()
    make_folder(root, "leaf", 3)
    mixed = make_folder(root, "mixed", 2)
    (mixed / "inner").mkdir()
    only = root / "only_sub"
    only.mkdir()
    make_folder(only, "deep", 1)
    (root / "empty").mkdir()
    saved = make_folder(root, "saved", 1)
    (saved / ".lapse").mkdir()
    (root / ".hidden").mkdir()
    return root


@pytest.fixture
def world(tmp_path):
    rig = Rig(tmp_path)
    rig.session.root = build_tree(tmp_path)
    yield rig
    rig.release.set()
    rig.session.close()
    rig.scheduler.shutdown()


def listed(rig, path) -> list[dict]:
    rig.session.list_folders(path)
    rig.drain_until(lambda: str(path) in rig.session.folders and not rig.session._folder_pending)
    return rig.session.state(CONFIG)["folders"]["rows"][str(path)]


def by_name(rows: list[dict]) -> dict[str, dict]:
    return {row["name"]: row for row in rows}


def click(rig, path: str) -> bool:
    """What the `load_folder` slot does: only a path the session listed reaches `load_folder`."""
    known = rig.session.allowed_folder(path)
    return known is not None and rig.session.load_folder(known)


def test_rows_agree_with_the_tree(world):
    rows = by_name(listed(world, world.session.root))
    assert list(rows) == ["empty", "leaf", "mixed", "only_sub", "saved"]
    assert (rows["leaf"]["count"], rows["leaf"]["children"], rows["leaf"]["lapse"]) == (
        3,
        False,
        False,
    )
    assert (rows["mixed"]["count"], rows["mixed"]["children"], rows["mixed"]["dim"]) == (
        2,
        True,
        False,
    )
    assert (rows["only_sub"]["count"], rows["only_sub"]["children"]) == (0, True)
    assert rows["only_sub"]["dim"] is False
    assert (rows["empty"]["count"], rows["empty"]["dim"], rows["empty"]["children"]) == (
        0,
        True,
        False,
    )
    assert rows["saved"]["lapse"] is True and rows["leaf"]["lapse"] is False
    # the tip's path breaks after a separator and not inside a name (#323)
    plain = {"\u200b": "", "\u00a0": " "}
    for row in rows.values():
        shown = row["tip"].split("\n")[0]
        for mark, text in plain.items():
            shown = shown.replace(mark, text)
        assert shown == row["path"]
    assert "这里没有 ARW" in rows["empty"]["tip"] and "3 张 ARW" in rows["leaf"]["tip"]
    assert "已有 Lapse 数据" in rows["saved"]["tip"]


def test_root_row_is_the_root_itself(world):
    listed(world, world.session.root)
    top = world.session.state(CONFIG)["folders"]["top"]
    assert top["path"] == str(world.session.root) and top["children"] is True
    assert top["count"] == 0 and top["name"] == str(world.session.root)


def test_recent_is_eight_newest_first_with_found_and_lapse(world, tmp_path):
    session = world.session
    folders = [make_folder(tmp_path, f"r{i}", 1) for i in range(LIMIT + 1)]
    for folder in folders:
        session.note_loaded(folder, 1)
    state = session.state(CONFIG)
    assert [Path(item["path"]).name for item in state["recent"]] == [
        f"r{i}" for i in range(LIMIT, 0, -1)
    ]
    (folders[LIMIT] / ".lapse").mkdir()
    for child in folders[LIMIT - 1].iterdir():
        child.unlink()
    folders[LIMIT - 1].rmdir()
    recent = session.state(CONFIG)["recent"]
    assert recent[0]["lapse"] is True and recent[0]["found"] is True
    assert recent[1]["found"] is False and recent[1]["lapse"] is False
    assert recent[1]["tip_alert"] is True and "找不到" in recent[1]["tip"]
    assert not session.click_recent(recent[1]["path"])
    assert session.project is None and session.notice is None


def test_click_on_a_photo_folder_loads_it_without_a_dialog(world):
    rows = by_name(listed(world, world.session.root))
    assert click(world, rows["leaf"]["path"])
    state = world.session.state(CONFIG)
    assert world.session.running == 1
    assert state["project"]["name"] == "leaf" and state["notice"] is None
    current = [r["name"] for r in state["folders"]["rows"][str(world.session.root)] if r["current"]]
    assert current == ["leaf"]
    assert (
        "当前载入的文件夹"
        in by_name(state["folders"]["rows"][str(world.session.root)])["leaf"]["tip"]
    )
    world.settle()


def test_click_on_a_folder_without_photos_changes_nothing(world):
    rows = by_name(listed(world, world.session.root))
    assert not click(world, rows["empty"]["path"])
    assert not click(world, rows["only_sub"]["path"])
    assert world.session.project is None and world.session.running is None


def test_a_running_step_5_keeps_the_folder_and_shows_the_notice(world):
    rows = by_name(listed(world, world.session.root))
    assert click(world, rows["leaf"]["path"])
    world.settle()
    assert world.session.run_step(5)
    assert not click(world, rows["saved"]["path"])
    state = world.session.state(CONFIG)
    assert state["project"]["name"] == "leaf"
    assert state["notice"] == {
        "title": "没有载入",
        "text": "步骤 5 视觉预览 正在运行，先取消或等它结束",
    }
    assert world.session.load_folder(rows["leaf"]["path"])  # the open folder: nothing to do
    world.release.set()
    world.settle()
    assert world.session.state(CONFIG)["notice"] is None


def test_step_1_running_is_stopped_for_the_other_folder(world):
    rows = by_name(listed(world, world.session.root))
    assert click(world, rows["leaf"]["path"])
    assert click(world, rows["mixed"]["path"])
    world.settle()
    assert world.session.project.footage.name == "mixed"


def test_refresh_shows_the_dot_once_lapse_exists(world):
    rows = by_name(listed(world, world.session.root))
    assert rows["leaf"]["lapse"] is False
    (Path(rows["leaf"]["path"]) / ".lapse").mkdir()
    world.session.refresh_folders()
    world.drain_until(lambda: not world.session._folder_pending)
    assert by_name(world.session.state(CONFIG)["folders"]["rows"][str(world.session.root)])["leaf"][
        "lapse"
    ]


def test_loading_a_folder_refreshes_the_dots_by_itself(world):
    rows = by_name(listed(world, world.session.root))
    assert click(world, rows["leaf"]["path"])
    world.settle()
    world.drain_until(lambda: not world.session._folder_pending)
    shown = world.session.state(CONFIG)["folders"]["rows"][str(world.session.root)]
    assert by_name(shown)["leaf"]["lapse"] is True


def test_dot_shows_at_the_first_progress_not_only_at_the_end(tmp_path):
    from tests.test_sequence_cache import Stub

    hold = threading.Event()
    rig = Rig(tmp_path, decoder=Stub(on_call=lambda n: hold.wait(10) if n >= 2 else None))
    try:
        rig.session.root = build_tree(tmp_path)
        rows = by_name(listed(rig, rig.session.root))
        assert rig.session.load_folder(rows["leaf"]["path"])
        rig.drain_until(lambda: rig.session.percent is not None)
        rig.drain_until(lambda: not rig.session._folder_pending)
        shown = rig.session.state(CONFIG)["folders"]["rows"][str(rig.session.root)]
        assert rig.session.running == 1 and by_name(shown)["leaf"]["lapse"] is True
    finally:
        hold.set()
        rig.session.close()
        rig.scheduler.shutdown()


def test_a_dropped_listing_is_asked_again_for_the_same_folder(world):
    session = world.session
    rows = by_name(listed(world, session.root))
    inner = rows["mixed"]["path"]
    session.list_folders(inner)  # in flight when the folder reloads (browse-only reload)
    session._stop_lister()
    world.dispatcher.drain()
    assert inner not in session.folders
    session.refresh_folders()
    world.drain_until(lambda: inner in session.folders)


def test_allowed_folder_accepts_only_what_the_session_listed(world, tmp_path):
    session = world.session
    rows = by_name(listed(world, session.root))
    recent = make_folder(tmp_path, "elsewhere", 1)
    session.note_loaded(recent, 1)
    for good in (str(session.root), rows["leaf"]["path"], str(recent)):
        assert session.allowed_folder(good)
    deep = Path(rows["only_sub"]["path"]) / "deep"
    sibling = make_folder(tmp_path, "sibling", 1)
    for bad in (
        "",
        ".",
        "..",
        str(session.root / ".."),
        str(session.root / ".." / "root" / "leaf" / ".." / ".." / "sibling"),
        str(sibling),
        "leaf",
        str(deep),  # under the root, never listed
        str(tmp_path),
        str(session.root / "nothing"),
    ):
        assert not session.allowed_folder(bad), bad
    assert not session.allowed_folder(None)  # type: ignore[arg-type]


def test_allowed_folder_compares_by_the_state_key(world):
    rows = by_name(listed(world, world.session.root))
    leaf = rows["leaf"]["path"]
    allowed = world.session.allowed_folder
    # what comes back is the stored string, never the page's
    assert allowed(leaf) == leaf
    assert allowed(os.path.join(leaf, "x", "..")) == leaf
    assert allowed(leaf + os.sep) == leaf
    assert allowed(os.path.join(leaf, ".")) == leaf
    if os.name == "nt":  # file names match case-insensitively there
        assert allowed(leaf.upper()) == leaf
        assert allowed(leaf.replace("\\", "/")) == leaf


def test_a_patch_carries_new_rows_and_applies(world):
    session = world.session
    rows = listed(world, session.root)
    first = session.state(CONFIG)
    assert click(world, by_name(rows)["leaf"]["path"])
    world.settle()
    sent = session.state(CONFIG)
    listed(world, Path(by_name(rows)["mixed"]["path"]))
    new = session.state(CONFIG)
    assert new["project"]["footage"] == sent["project"]["footage"]
    assert new["project"]["rev"] == sent["project"]["rev"]
    text = state_payload(sent, new)
    assert text.startswith('{"patch"')
    assert apply_patch(sent, json.loads(text)["patch"]) == new
    assert first["folders"]["rows"].keys() != new["folders"]["rows"].keys()


def test_state_has_no_open_project_defaults():
    state = build_state(None, CONFIG, folder_root="r", recent=[])
    assert state["folders"]["top"]["path"] == "r" and state["recent"] == []


def test_ui_command_rejects_a_missing_folder_before_importing_qt(tmp_path):
    code = (
        "import sys; from lapse.__main__ import main; "
        "print(main(['ui', sys.argv[1]]), 'PySide6' in sys.modules)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path / "missing")],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert done.stdout.split() == ["2", "False"] and "不是文件夹" in done.stderr


# ---- the page (gui) ---------------------------------------------------------------------------

gui = pytest.mark.gui

TOOLS = {"lightcraft_version": "0.21.1", "ffmpeg": True}
SIZES = [(1600, 1000), (1440, 900)]
ROW_JS = (
    "(path, inTree) => Array.from(document.querySelectorAll('[data-folders] .frow'))"
    ".find(e => e.dataset.folder === path && (e.closest('.ftree') !== null) === inTree)"
)


def folder_state(root: Path, current: Path | None = None, recent=(), listed=(), rows=None):
    """A state with the real listing of the root and of every folder in `listed`."""
    from lapse import recent as recent_store
    from lapse.core.project import Project
    from lapse.ui_state import folder_row, list_folders

    project = None
    if current is not None:
        project = Project(footage=current, clip_range=(0, 1))
        project.workflow.complete(1)
    rows = rows if rows is not None else {str(p): list_folders(p) for p in (root, *listed)}
    entries = [{"path": str(p), "count": 1, "loaded": "2026-01-01T00:00:00"} for p in recent]
    return build_state(
        project,
        LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=()),
        name=None if current is None else current.name,
        frame_count=2,
        folder_root=str(root),
        folder_rows=rows,
        root_row=folder_row(root),
        recent=recent_store.listing(entries),
        **TOOLS,
    )


def open_folders(monkeypatch, root: Path, state: dict, size=(1600, 1000)):
    from tests.test_ui_shell import open_window

    monkeypatch.setenv("LAPSE_PHOTOS_DIR", str(root))
    app, window = open_window(state, size)
    calls: list = []
    for name in ("load_folder", "click_recent", "list_folders", "refresh_folders", "toggle_play"):
        setattr(window, name, lambda *args, name=name: calls.append((name, *args)))
    return app, window, calls


def rows_info(app, window, in_tree=True) -> list[dict]:
    from tests.test_ui_shell import js_json

    return js_json(
        app,
        window,
        "(() => { const scale = Number(document.querySelector('[data-panel]').dataset.scale);"
        " return Array.from(document.querySelectorAll('[data-folders] .frow[data-folder]'))"
        f".filter(e => (e.closest('.ftree') !== null) === {json.dumps(in_tree)}).map(e => {{"
        " const cs = getComputedStyle(e); const chip = e.querySelector('.fchip');"
        " const name = e.querySelector('.fname'); const r = e.getBoundingClientRect();"
        " const miss = e.querySelector('.fmiss');"
        " return {path: e.dataset.folder, h: r.height / scale, pad: parseFloat(cs.paddingLeft),"
        " bg: cs.backgroundColor, color: cs.color, weight: cs.fontWeight,"
        " chip: chip === null ? null : chip.textContent,"
        " chipBg: chip === null ? null : getComputedStyle(chip).backgroundColor,"
        " dot: e.querySelector('.dot') !== null, miss: miss === null ? null : miss.textContent,"
        " tip: e.dataset.tip, name: name.textContent, elided: name.scrollWidth > name.clientWidth,"
        " right: r.right, left: r.left}; }); })()",
    )


def row_click(app, window, path: str, part: str = ".fmain", in_tree: bool = True) -> None:
    from tests.test_ui_shell import evaluate, pointer, wait

    left, top, width, height = json.loads(
        evaluate(
            app,
            window,
            f"(() => {{ const e = ({ROW_JS})({json.dumps(path)}, {json.dumps(in_tree)})"
            f".querySelector({json.dumps(part)}); const r = e.getBoundingClientRect();"
            " return JSON.stringify([r.left, r.top, r.width, r.height]); })()",
        )
    )
    x, y = left + width / 2, top + height / 2
    pointer(app, window, "press", x, y)
    pointer(app, window, "release", x, y)
    wait(app, 0.3)


def tree_world(tmp_path: Path) -> Path:
    root = build_tree(tmp_path)
    (root / "mixed" / "inner").mkdir(exist_ok=True)
    return root


@gui
def test_slots_ignore_a_path_the_session_did_not_list(world):
    from types import SimpleNamespace

    from lapse.app import MainWindow

    session = world.session
    rows = by_name(listed(world, session.root))
    seen: list = []
    session.load_folder = lambda path: seen.append(("load", path))
    session.click_recent = lambda path: seen.append(("recent", path))
    session.list_folders = lambda path: seen.append(("list", path))
    # the slot methods only use the session and `refresh`: a stand-in for the window is enough
    window = SimpleNamespace(session=session, refresh=lambda: seen.append("refresh"))
    for bad in ("/", "..", "", str(session.root / ".." / "x"), str(session.root.parent)):
        MainWindow.load_folder(window, bad)
        MainWindow.click_recent(window, bad)
        MainWindow.list_folders(window, bad)
    assert [item for item in seen if item != "refresh"] == []
    assert seen.count("refresh") == 10  # a refused call still pushes the state
    leaf = rows["leaf"]["path"]
    for good in (str(session.root), leaf):
        MainWindow.load_folder(window, good)
    MainWindow.list_folders(window, leaf)
    assert [item for item in seen if item != "refresh"] == [
        ("load", str(session.root)),
        ("load", leaf),
        ("list", leaf),
    ]
    # a string that only names a listed row gives the Session the stored path
    seen.clear()
    MainWindow.load_folder(window, os.path.join(leaf, "x", ".."))
    MainWindow.click_recent(window, leaf + os.sep)
    MainWindow.list_folders(window, os.path.join(leaf, "x", ".."))
    if os.name == "nt":  # file names match case-insensitively there
        MainWindow.load_folder(window, leaf.upper())
    assert [item for item in seen if item != "refresh"] == [
        ("load", leaf),
        ("recent", leaf),
        ("list", leaf),
        *([("load", leaf)] if os.name == "nt" else []),
    ]


@gui
def test_rows_look_and_click_rules(tmp_path, monkeypatch):
    from tests.test_ui_shell import evaluate, js_json, push, wait

    root = tree_world(tmp_path)
    gone = tmp_path / "gone"
    state = folder_state(root, current=root / "leaf", recent=[root / "leaf", gone])
    app, window, calls = open_folders(monkeypatch, root, state)
    tree = {r["path"]: r for r in rows_info(app, window)}
    recent = {r["path"]: r for r in rows_info(app, window, False)}
    top = tree[str(root)]
    assert (
        abs(top["h"] - 26) <= 0.5 and top["pad"] == 10 and top["name"].strip("\u200e") == str(root)
    )
    leaf = tree[str(root / "leaf")]
    assert abs(leaf["h"] - 26) <= 0.5 and leaf["pad"] == 22
    assert leaf["bg"] == "rgb(201, 247, 214)" and leaf["weight"] == "600" and leaf["chip"] == "3"
    assert leaf["chipBg"] == "rgba(10, 13, 11, 0.16)"
    assert recent[str(root / "leaf")]["bg"] == "rgb(201, 247, 214)"
    assert tree[str(root / "saved")]["dot"] and not tree[str(root / "mixed")]["dot"]
    empty = tree[str(root / "empty")]
    assert empty["color"] == "rgb(85, 112, 95)" and empty["chip"] is None
    assert (
        recent[str(gone)]["color"] == "rgb(85, 112, 95)" and recent[str(gone)]["miss"] == "找不到"
    )
    assert tree[str(root / "mixed")]["chipBg"] == "rgba(125, 255, 176, 0.12)"
    assert str(root / "mixed") in tree[str(root / "mixed")]["tip"].replace("\u200b", "")
    # clicks: a photo row loads, the current, dim and missing rows and the root do nothing
    row_click(app, window, str(root / "mixed"))
    row_click(app, window, str(root / "leaf"))
    row_click(app, window, str(root / "empty"))
    row_click(app, window, str(gone), in_tree=False)
    row_click(app, window, str(root / "leaf"), in_tree=False)
    assert calls == [("load_folder", str(root / "mixed"))]
    calls.clear()
    other = tmp_path / "other"
    make_folder(tmp_path, "other", 1)
    push(app, window, folder_state(root, current=root / "leaf", recent=[other, root / "leaf"]))
    row_click(app, window, str(other), in_tree=False)
    assert calls == [("click_recent", str(other))]
    # after a mouse click the focus is not on a row and Space plays
    assert evaluate(app, window, "document.activeElement === document.body") is True
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Space)
    wait(app, 0.3)
    assert ("toggle_play",) in calls
    assert (
        js_json(app, window, "document.querySelectorAll('[data-folders] button:focus').length") == 0
    )
    window.close()


@gui
def test_triangle_expands_and_asks_once_and_placeholder_shows(tmp_path, monkeypatch):
    from tests.test_ui_shell import evaluate, push

    root = tree_world(tmp_path)
    state = folder_state(root, current=root / "leaf")
    app, window, calls = open_folders(monkeypatch, root, state)
    only = str(root / "only_sub")
    row_click(app, window, only)  # no photos, sub-folders: the whole row toggles
    assert calls == [("list_folders", only)]
    assert evaluate(app, window, "document.querySelectorAll('[data-wait]').length") == 1
    from lapse.ui_state import list_folders

    rows = {str(root): list_folders(root), only: list_folders(only)}
    push(app, window, folder_state(root, current=root / "leaf", rows=rows))
    assert evaluate(app, window, "document.querySelectorAll('[data-wait]').length") == 0
    assert str(Path(only) / "deep") in [r["path"] for r in rows_info(app, window)]
    mixed = str(root / "mixed")
    row_click(app, window, mixed, ".ftri")  # the triangle toggles, never loads
    assert [c[0] for c in calls] == ["list_folders", "list_folders"] and calls[1] == (
        "list_folders",
        mixed,
    )
    assert not any(c[0] == "load_folder" for c in calls)
    # a folder change drops the requests: the key is absent, the page asks once more
    calls.clear()
    other = make_folder(tmp_path, "other", 1)
    rows = {str(root): list_folders(root), only: list_folders(only)}
    push(app, window, folder_state(root, current=other, rows=rows))
    assert calls == [("list_folders", mixed)]
    push(app, window, folder_state(root, current=other, rows=rows))
    assert calls == [("list_folders", mixed)]
    window.close()


@gui
def test_focus_refreshes_and_scroll_stays_and_large_tree_is_virtual(tmp_path, monkeypatch):
    from tests.test_ui_shell import evaluate, push, wait

    root = tmp_path / "big"
    root.mkdir()
    rows = [
        {
            "name": f"folder {i:04d}",
            "path": str(root / f"folder {i:04d}"),
            "count": i % 7,
            "lapse": False,
            "children": False,
            "dim": i % 7 == 0,
        }
        for i in range(2000)
    ]
    state = folder_state(root, current=None, rows={str(root): rows})
    app, window, calls = open_folders(monkeypatch, root, state)
    assert evaluate(app, window, "document.querySelectorAll('[data-folders] .frow').length") < 60
    evaluate(app, window, "document.querySelector('.fscroll').scrollTop = 20000")
    wait(app, 0.4)
    top = evaluate(app, window, "document.querySelector('.fscroll').scrollTop")
    assert int(top) > 0
    push(app, window, folder_state(root, current=None, rows={str(root): rows[:]}))
    assert abs(evaluate(app, window, "document.querySelector('.fscroll').scrollTop") - top) <= 0.5
    assert evaluate(app, window, "document.querySelectorAll('[data-folders] .frow').length") < 60
    evaluate(app, window, "window.dispatchEvent(new Event('focus'))")
    wait(app, 0.3)
    assert ("refresh_folders",) in calls
    window.close()


@gui
@pytest.mark.parametrize("size", SIZES)
def test_long_names_stay_inside_the_screen_and_the_hint_has_the_path(tmp_path, monkeypatch, size):
    from tests.test_ui_shell import evaluate, js_json, move_to, wait

    root = tmp_path / "root"
    root.mkdir()
    long = "x" * 120 + " 很长的名字"
    make_folder(root, long, 4)
    state = folder_state(root, current=None)
    app, window, _ = open_folders(monkeypatch, root, state, size)
    screen = js_json(
        app,
        window,
        "(() => { const r = document.querySelector('[data-folders]').getBoundingClientRect();"
        " return {left: r.left, right: r.right}; })()",
    )
    for row in rows_info(app, window):
        assert row["right"] <= screen["right"] + 0.5 and row["left"] >= screen["left"] - 0.5
    assert [r["elided"] for r in rows_info(app, window) if r["name"] == long] == [True]
    move_to(app, window, '[data-folders] .frow[data-level="1"] .fname')
    wait(app, 0.7)
    shown = evaluate(app, window, "(document.querySelector('.tip') || {}).textContent")
    # the tip's path breaks after a separator and not inside a name (#323)
    assert str(root / long) in shown.replace("\u200b", "").replace("\u00a0", " ")
    window.close()


@gui
def test_enter_on_a_focused_row_loads_it(tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from tests.test_ui_shell import evaluate, wait

    root = tree_world(tmp_path)
    state = folder_state(root, current=root / "leaf")
    app, window, calls = open_folders(monkeypatch, root, state)
    evaluate(
        app,
        window,
        f"({ROW_JS})({json.dumps(str(root / 'mixed'))}, true).querySelector('.fmain').focus()",
    )
    QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Return)
    wait(app, 0.3)
    assert calls == [("load_folder", str(root / "mixed"))]
    window.close()


def test_no_test_touches_the_users_real_recent_file(tmp_path):
    from lapse import recent
    from lapse.guard import init
    from lapse.ui_session import Session

    real = Path.home() / ".lapse" / "recent.json"
    before = real.read_bytes() if real.exists() else None
    folder = make_folder(tmp_path, "footage", 2)
    session = Session()  # no recent file given: the default resolves at call time
    assert session.recent_file != real and recent.default_file() != real
    init([folder])
    session.note_loaded(folder, 2)  # saves the recent list
    assert session.recent_file.is_file() and recent.load()[0]["path"] == str(folder)
    after = real.read_bytes() if real.exists() else None
    assert after == before
