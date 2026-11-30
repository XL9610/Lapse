"""UI-AC18 (progress places, stop, resume): the page draws the pushed import states. Run with
`--gui`."""

from pathlib import Path

import pytest

from lapse.core.project import Project
from lapse.lightcraft import LightCraftConfig
from lapse.ui_state import build_state

pytestmark = pytest.mark.gui

CONFIG = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
EDGE = 0.5  # px of float noise in layout boxes at fractional display scaling
SIZES = [(1600, 1000), (1440, 900)]
LONGEST_FIGURE = "99999 / 99999 · 约 23 小时 59 分钟"
LONGEST_STOP = "已完成 99999 / 99999 帧，再次运行会从这里继续"


@pytest.fixture(autouse=True)
def window_teardown():
    yield
    from tests.test_ui_shell import release_windows

    release_windows()


def import_state(count=285, metering=None, cancelled=None, done=False):
    project = Project(footage=Path("footage"), clip_range=(0, count - 1))
    if done:
        project.workflow.complete(1)
    return build_state(
        project,
        CONFIG,
        () if done or cancelled else (1,),
        name="p",
        frame_count=count,
        metering=metering,
        cancelled=cancelled,
        lightcraft_version="0.21.1",
        ffmpeg=True,
    )


PLACES = (
    "(() => { const t = (s) => { const e = document.querySelector(s);"
    " return e === null ? null : e.textContent; };"
    " return {small: t('[data-step=\"1\"] .small'), label: t('[data-meta]'),"
    " title: t('.strip .title'), text: t('.strip .text'), figure: t('.strip .figure'),"
    " status: t('[data-status]'), caption: t('.namescreen .meta'),"
    " bar: document.querySelector('.strip .bar') !== null}; })()"
)
BOXES = (
    "(() => { const box = (e) => { const r = e.getBoundingClientRect();"
    " return {l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width,"
    " scroll: e.scrollWidth, client: e.clientWidth}; };"
    " const kids = (s) => Array.from(document.querySelector(s).children).map(box);"
    " return {row: box(document.querySelector('.stripline .strip')),"
    " strip: kids('.stripline .strip'),"
    " head: box(document.querySelector('[data-section=log]')),"
    " label: box(document.querySelector('[data-meta]'))}; })()"
)


def inside(inner, outer):
    return (
        outer["l"] <= inner["l"] + EDGE
        and inner["r"] <= outer["r"] + EDGE
        and outer["t"] <= inner["t"] + EDGE
        and inner["b"] <= outer["b"] + EDGE
    )


@pytest.mark.parametrize("size", SIZES)
def test_the_four_places_and_the_path_screen_show_exactly_the_states_texts(size):
    from tests.test_ui_shell import js_json, open_window, push

    app, window = open_window(import_state(metering=(0, 285, None)), size=size)
    got = js_json(app, window, PLACES)
    assert got["small"] == "0 / 285" and got["label"] == "已测光 0 / 285"
    assert got["title"] == "1 打开文件夹" and got["text"] == "测光和生成浏览图"
    assert got["figure"] == "0 / 285 · 正在估算" and got["bar"]
    assert got["status"] == "正在测光和生成浏览图 · 0 / 285"
    assert got["caption"] == "285 张 · 正在读取"
    push(app, window, import_state(metering=(87, 285, 90.0)))
    got = js_json(app, window, PLACES)
    assert got["small"] == "87 / 285" and got["label"] == "已测光 87 / 285"
    assert got["figure"] == "87 / 285 · 约 2 分钟"
    assert got["status"] == "正在测光和生成浏览图 · 87 / 285"
    push(app, window, import_state(cancelled={1: (87, 285)}))
    got = js_json(app, window, PLACES)
    assert got["small"] == "未完成 87 / 285"
    assert got["text"] == "已完成 87 / 285 帧，再次运行会从这里继续"
    assert not got["bar"] and got["label"] != "已测光 87 / 285"
    window.close()


def test_a_click_on_stop_and_on_run_step_1_calls_the_bridge():
    from tests.test_ui_shell import click_on, open_window, push

    app, window = open_window(import_state(metering=(87, 285, None)))
    calls = []
    window.run_step = lambda step: calls.append(("run", step))
    window.cancel_step = lambda step: calls.append(("cancel", step))
    click_on(app, window, "[data-execute]")
    push(app, window, import_state(cancelled={1: (87, 285)}))
    click_on(app, window, "[data-execute]")
    assert calls == [("cancel", 1), ("run", 1)]
    window.close()


@pytest.mark.parametrize("size", SIZES)
def test_the_longest_texts_stay_inside_their_rows(size):
    from tests.test_ui_shell import js_json, open_window, push

    app, window = open_window(
        import_state(count=99999, metering=(99999, 99999, 86340.0)), size=size
    )
    assert js_json(app, window, PLACES)["figure"] == LONGEST_FIGURE
    for state in (
        import_state(count=99999, metering=(99999, 99999, 86340.0)),
        import_state(count=99999, cancelled={1: (99999, 99999)}),
    ):
        push(app, window, state)
        info = js_json(app, window, BOXES)
        for box in info["strip"]:
            assert inside(box, info["row"])
        running = state["steps"][0]["display"]["bar"] is not None
        shown = [info["strip"][0]] + ([info["strip"][-1]] if running else [])
        for box in shown:  # the title and the figure are never cut; only the text may be
            assert box["scroll"] <= box["client"]
        for left, right in zip(info["strip"], info["strip"][1:], strict=False):
            assert left["r"] <= right["l"] + EDGE
        if running:
            bar = info["strip"][2]
            assert bar["w"] >= 40 - EDGE
        assert info["label"]["r"] <= info["head"]["r"] + EDGE
    window.close()


def test_the_page_renders_standby_then_an_import_then_standby_again():
    from tests.test_ui_shell import js_json, open_window, push

    standby = build_state(None, CONFIG, lightcraft_version="0.21.1", ffmpeg=True)
    app, window = open_window(standby)
    assert js_json(app, window, "document.querySelectorAll('[data-step]').length") == 7
    push(app, window, import_state(metering=(3, 285, None)))
    assert js_json(app, window, PLACES)["label"] == "已测光 3 / 285"
    push(app, window, standby)
    assert js_json(app, window, "document.querySelectorAll('[data-step]').length") == 7
    assert js_json(app, window, PLACES)["label"] in (None, "")
    window.close()


# the import's fill (UI-R20 items 1 and 2): rows at once, brightness per frame, the scope's front


def fill_state(count=285, values=None, front=None, done=False, standby=False, old=False):
    """The state of an import with ``values`` (row to brightness) already metered; ``old`` is a
    state from before the keys `project.log_note` and `scope.front` existed."""
    from datetime import datetime

    from lapse.core.frames import FrameMeta
    from lapse.ui_session import fill_table
    from lapse.ui_state import build_scope, build_table

    if standby:
        return build_state(None, CONFIG, lightcraft_version="0.21.1", ffmpeg=True)
    values = values or {}
    project = Project(footage=Path("footage"), clip_range=(0, count - 1))
    frames = [
        FrameMeta(Path(f"F{i:03d}.ARW"), datetime(2026, 1, 1, 10, i // 60 % 60, i % 60), 0.5, 8.0,
                  100.0, "Manual", "ILCE", False, 0.0)
        for i in range(count)
    ]  # fmt: skip
    base = fill_table(project, frames, values)
    colors = [(40 + i % 100, 90, 120) if i in values else None for i in range(count)]
    state = build_state(
        project,
        CONFIG,
        () if done else (1,),
        name="p",
        frame_count=count,
        metering=None if done else (len(values), count, None),
        table=build_table(base),
        scope=build_scope(project, base, colors=colors, front=front),
        rev=3,
        lightcraft_version="0.21.1",
        ffmpeg=True,
    )
    if old and state["project"] is not None:
        del state["project"]["log_note"]
        del state["project"]["scope"]["front"]
    return state


FRONT = (
    "(() => { const q = (s) => document.querySelector(s); const box = (e) => {"
    " const r = e.getBoundingClientRect();"
    " return {l: r.left, r: r.right, t: r.top, b: r.bottom}; };"
    " const line = q('[data-front-line]'); const text = q('[data-front-label]');"
    " return {line: line === null ? null : box(line), label: text === null ? null : box(text),"
    " text: text === null ? null : text.textContent, scope: box(q('[data-scope]')),"
    " plot: box(q('[data-plot]')), paths: Array.from(document.querySelectorAll('[data-curve=raw]'))"
    ".map(e => e.getAttribute('d')),"
    " rows: q('[data-section=log] [data-rows]') === null ? null"
    " : Number(q('[data-section=log] [data-rows]').dataset.rows),"
    " nodata: q('.nodata') === null ? null : q('.nodata').textContent,"
    " raw: Array.from(document.querySelectorAll('.lrow [data-col=raw]')).map(e => e.textContent),"
    " steps: document.querySelectorAll('[data-step]').length,"
    " errors: window.__errors || []}; })()"
)
WATCH = (
    "(() => { window.__errors = [];"
    " window.addEventListener('error', (e) => window.__errors.push(String(e.message)));"
    " window.addEventListener('unhandledrejection',"
    " (e) => window.__errors.push(String(e.reason))); return 1; })()"
)


def fill_values(n, count=285):
    return {i: 0.5 + i / 100 for i in range(n)}


@pytest.mark.parametrize("size", SIZES)
def test_standby_start_mid_done_standby_never_blank(size):
    from tests.test_ui_shell import evaluate, js_json, open_window, push

    app, window = open_window(fill_state(standby=True), size=size)
    evaluate(app, window, WATCH)
    steps = [
        ("standby", fill_state(standby=True)),
        ("start", fill_state(values={})),
        ("start-old", fill_state(values={}, old=True)),
        ("few", fill_state(values=fill_values(6))),
        ("mid", fill_state(values=fill_values(87), front=86)),
        ("mid-old", fill_state(values=fill_values(87), old=True)),
        ("done", fill_state(values=fill_values(285), done=True)),
        ("standby again", fill_state(standby=True)),
    ]
    for name, state in steps:
        push(app, window, state)
        got = js_json(app, window, FRONT)
        assert got["steps"] == 7 and got["errors"] == [], name
        if name.startswith("start"):  # the rows are there with no value yet
            assert got["rows"] == 285 and got["nodata"] is None, name
            assert set(got["raw"]) == {"·"}, name
        if name == "mid":
            assert got["label"] is not None and got["text"] == "已测到这里"
            assert any(v != "·" for v in got["raw"])
            line, label, scope, plot = got["line"], got["label"], got["scope"], got["plot"]
            assert plot["l"] - EDGE <= line["l"] <= plot["r"] + EDGE
            assert line["t"] >= plot["t"] - EDGE
            assert label["r"] <= line["l"] + EDGE and label["l"] >= scope["l"] - EDGE
            assert got["paths"] and got["paths"][0].startswith("M")
        if name in ("start", "start-old", "few", "mid-old", "done", "standby", "standby again"):
            assert got["line"] is None and got["label"] is None, name
        if name.startswith("standby"):
            assert got["rows"] is None or got["rows"] == 0
    window.close()


@pytest.mark.parametrize("size", SIZES)
def test_the_line_and_its_label_stay_inside_the_scope_near_the_start(size):
    from tests.test_ui_shell import js_json, open_window

    count = 5000
    app, window = open_window(fill_state(count=count, values=fill_values(10), front=9), size=size)
    got = js_json(app, window, FRONT)
    label, line, scope = got["label"], got["line"], got["scope"]
    assert label["l"] >= scope["l"] - EDGE and label["r"] <= scope["r"] + EDGE
    assert line["l"] >= got["plot"]["l"] - EDGE
    assert label["l"] >= line["r"] - EDGE  # too near the start for the left side: on the right
    window.close()


def test_the_log_says_it_is_reading_until_the_rows_exist():
    from tests.test_ui_shell import js_json, open_window, push

    def note(text):
        state = fill_state(count=0)
        state["project"]["log_note"] = text
        return state

    app, window = open_window(fill_state(standby=True))
    push(app, window, note("正在读取 200 张照片的拍摄信息…"))
    assert js_json(app, window, FRONT)["nodata"] == "正在读取 200 张照片的拍摄信息…"
    push(app, window, note(""))
    assert js_json(app, window, FRONT)["nodata"] == "— 没有数据 —"
    push(app, window, fill_state(standby=True))
    assert js_json(app, window, FRONT)["nodata"] == "— 没有数据 —"
    window.close()


def test_batches_keep_the_row_and_curve_elements_and_the_scroll(monkeypatch):
    import lapse.app as app_module
    from tests.test_ui_shell import evaluate, js_json, open_window, push, wait

    sent = []
    real = app_module.state_payload

    def record(held, state):
        text = real(held, state)
        sent.append(text)
        return text

    app, window = open_window(fill_state(values=fill_values(12), front=11))
    monkeypatch.setattr(app_module, "state_payload", record)
    scroll = "(() => { document.querySelector('.rows').scrollTop = 400; return 1; })()"
    mark = (
        "(() => { const all = document.querySelectorAll('.lrow, [data-curve]');"
        " all.forEach((e) => { e.__kept = true; }); return all.length; })()"
    )
    check = (
        "(() => ({ all: document.querySelectorAll('.lrow, [data-curve]').length,"
        " kept: Array.from(document.querySelectorAll('.lrow, [data-curve]'))"
        ".filter(e => e.__kept).length, top: document.querySelector('.rows').scrollTop,"
        " follow: document.querySelector('.rows').dataset.follow }))()"
    )
    evaluate(app, window, scroll)  # first the scroll and its render, then the marks
    wait(app, 0.5)
    assert evaluate(app, window, mark) > 10
    before = js_json(app, window, check)
    for n in (28, 44, 60):
        push(app, window, fill_state(values=fill_values(n), front=n - 1))
        got = js_json(app, window, check)
        assert sent[-1].startswith('{"patch"') and len(sent[-1].encode()) < 3000
        assert got["kept"] == got["all"] and got["top"] == before["top"]
        assert got["follow"] == before["follow"]
    window.close()


def test_a_patch_of_list_items_changes_the_text_and_no_shortcut_undoes_it():
    """The page holds a full state, then a patch with `i` nodes for `table.cells.raw`; a later
    patch with no table in it leaves the merged table alone (same rev)."""
    import json

    from lapse.ui_state import _diff
    from tests.test_ui_shell import evaluate, js_json, open_window, push, wait

    first = fill_state(values={})
    second = fill_state(values=fill_values(3))
    node = _diff(first, second)
    assert "i" in json.dumps(node)  # raw cells are patched as list items
    app, window = open_window(first)
    assert set(js_json(app, window, FRONT)["raw"]) == {"·"}
    evaluate(app, window, f"window.lapse.setState({json.dumps(json.dumps({'patch': node}))})")
    wait(app, 0.4)
    assert js_json(app, window, FRONT)["raw"][:3] == ["+0.50", "+0.51", "+0.52"]
    tick = _diff(second, fill_state(values=fill_values(3)) | {"notice": None})
    evaluate(
        app,
        window,
        f"window.lapse.setState({json.dumps(json.dumps({'patch': tick or {'d': {}}}))})",
    )
    wait(app, 0.4)
    assert js_json(app, window, FRONT)["raw"][:3] == ["+0.50", "+0.51", "+0.52"]
    push(app, window, second)
    assert js_json(app, window, FRONT)["raw"][:3] == ["+0.50", "+0.51", "+0.52"]
    window.close()


# the finished import (UI-R5, UI-R20 items 4, 6 and 8): quick-preview labels, the jump, the texts


def picture_state(*, importing, frame=92, token=1, step=1, refine=False, focus=True):
    """The workbench over 285 photos with a picture on the monitor, step 1 running or done."""
    import numpy as np

    from lapse.ui_session import _data_url
    from lapse.ui_state import MonitorInput

    url, size = _data_url(np.full((40, 60, 3), 90, np.uint8))
    project = Project(footage=Path("footage"), clip_range=(0, 284))
    if not importing:
        project.workflow.complete(1)
    state = build_state(
        project,
        CONFIG,
        (1,) if importing else (),
        name="p",
        frame_count=285,
        frame=frame,
        metering=(87, 285, 90.0) if importing else None,
        monitor=MonitorInput(image=url, size=size),
        suggested=None if importing else (12, 284),
        detection=None if importing else (1, 12),
        imported=not importing,
        focus_token=token,
        focus_refine=refine,
        lightcraft_version="0.21.1",
        ffmpeg=True,
    )
    if focus:
        state["project"]["focus"]["step"] = step
    else:
        del state["project"]["focus"]
    return state


MONITOR = (
    "(() => { const box = (e) => { const r = e.getBoundingClientRect();"
    " return {l: r.left, r: r.right, t: r.top, b: r.bottom}; };"
    " const t = (s) => { const e = document.querySelector(s);"
    " return e === null ? null : e.textContent; };"
    " const note = document.querySelector('[data-note]');"
    " const strip = document.querySelector('.strip');"
    " const text = document.querySelector('.strip .text');"
    " const status = document.querySelector('[data-status]');"
    " return {subs: Array.from(document.querySelectorAll('.source .ssub'))"
    ".map((e) => e.textContent),"
    " tag: t('[data-tag]'), note: note === null ? null : note.textContent,"
    " noteBox: note === null ? null : box(note),"
    " screen: box(document.querySelector('[data-screen]')),"
    " text: text === null ? null : text.textContent, textBox: text === null ? null : box(text),"
    " strip: box(strip), status: status.textContent,"
    " statusBox: box(status), body: box(document.body)}; })()"
)


@pytest.mark.parametrize("size", SIZES)
def test_standby_import_done_standby_never_blanks_and_shows_the_labels(size):
    import re

    from tests.test_ui_shell import js_json, open_window, push

    standby = build_state(None, CONFIG, lightcraft_version="0.21.1", ffmpeg=True)
    app, window = open_window(standby, size=size)
    steps = "document.querySelectorAll('[data-step]').length"
    assert js_json(app, window, steps) == 7
    mid = picture_state(importing=True)
    push(app, window, mid)
    got = js_json(app, window, MONITOR)
    assert got["subs"] == ["快速预览", "未生成", "未生成"]
    assert re.fullmatch(r"快速预览 · (帧 )?0092", got["tag"])
    assert got["note"] == "测光后换成浏览图"
    assert inside(got["noteBox"], got["screen"])
    done = picture_state(importing=False, frame=12)
    push(app, window, done)
    got = js_json(app, window, MONITOR)
    assert got["note"] is None and got["subs"] == ["", "", ""]
    assert re.fullmatch(r"浏览图 · (帧 )?0012", got["tag"])
    assert got["text"] == done["steps"][0]["display"]["text"]
    assert got["status"] == done["status_line"]
    assert inside(got["textBox"], got["strip"]) and inside(got["statusBox"], got["body"])
    push(app, window, standby)
    assert js_json(app, window, steps) == 7
    assert js_json(app, window, MONITOR)["note"] is None
    window.close()


def test_a_state_without_the_new_keys_renders_like_before():
    from tests.test_ui_shell import js_json, open_window

    app, window = open_window(picture_state(importing=True, focus=False))
    assert js_json(app, window, "document.querySelectorAll('[data-step]').length") == 7
    state = picture_state(importing=True, focus=False)
    del state["project"]["monitor"]["note"]
    from tests.test_ui_shell import push

    push(app, window, state)
    assert js_json(app, window, MONITOR)["note"] is None
    window.close()


def test_the_focus_token_selects_a_step_once_and_ticks_and_clicks_are_left_alone():
    from tests.test_ui_shell import click_on, js_json, open_window, push

    pressed = (
        "Array.from(document.querySelectorAll('[data-step]'))"
        ".filter((e) => e.getAttribute('aria-pressed') === 'true')"
        ".map((e) => Number(e.dataset.step))"
    )
    app, window = open_window(picture_state(importing=False, token=1, step=3))
    assert js_json(app, window, pressed) == [3]
    click_on(app, window, "[data-step='5']")
    assert js_json(app, window, pressed) == [5]
    push(app, window, picture_state(importing=False, token=1, step=3, frame=40))  # a tick
    assert js_json(app, window, pressed) == [5]
    push(app, window, picture_state(importing=False, token=1, step=2, focus=False))  # no focus
    assert js_json(app, window, pressed) == [5]
    push(app, window, picture_state(importing=False, token=2, step=4))  # a new folder
    assert js_json(app, window, pressed) == [4]
    click_on(app, window, "[data-step='6']")
    push(app, window, picture_state(importing=False, token=3, step=2, refine=True))  # yields
    assert js_json(app, window, pressed) == [6]
    push(app, window, picture_state(importing=False, token=4, step=2))  # a load again
    assert js_json(app, window, pressed) == [2]
    # a key pressed on this folder does not block the first token seen of the next load, even
    # when that one is the refine token (the page never saw the load's own)
    click_on(app, window, "[data-step='6']")
    push(app, window, picture_state(importing=False, token=9, step=3, refine=True))
    assert js_json(app, window, pressed) == [3]
    window.close()


def test_token_0_leaves_step_1_selected_and_a_session_token_selects_the_focus_step():
    from tests.test_ui_shell import js_json, open_window, push

    pressed = (
        "Array.from(document.querySelectorAll('[data-step]'))"
        ".filter((e) => e.getAttribute('aria-pressed') === 'true')"
        ".map((e) => Number(e.dataset.step))"
    )
    app, window = open_window(picture_state(importing=False, token=0, step=4))
    assert js_json(app, window, pressed) == [1]  # built without a load: never applied
    push(app, window, picture_state(importing=False, token=0, step=5, focus=True))
    assert js_json(app, window, pressed) == [1]
    push(app, window, picture_state(importing=False, token=1, step=4))  # issued by a load
    assert js_json(app, window, pressed) == [4]
    window.close()


# a folder held by another live process (#223): shown read-only, the notice inside the monitor


def held_state(notice=True, old=False):
    from lapse.ui_session import held_notice
    from lapse.ui_state import held_reason

    project = Project(footage=Path("footage"), clip_range=(0, 284))
    project.workflow.complete(1)
    state = build_state(
        project,
        CONFIG,
        (),
        name="p",
        frame_count=285,
        held=(4242, "命令行"),
        notice=held_notice("命令行", 4242) if notice else None,
        keys={"add": False, "remove": False, "reason": held_reason("命令行", 4242)},
        lightcraft_version="0.21.1",
        ffmpeg=True,
    )  # fmt: skip
    if old:
        del state["project"]["held"]
    return state


HELD_PAGE = (
    "(() => { const q = (s) => document.querySelector(s);"
    " const t = (s) => { const e = q(s); return e === null ? null : e.textContent; };"
    " const off = (s) => { const e = q(s); return e === null ? null"
    " : e.getAttribute('aria-disabled') === 'true'; };"
    " const notice = q('[data-section=monitor] .notice');"
    " return {notice: notice === null ? null : notice.textContent,"
    " close: q('.notice .close') !== null, status: t('[data-status]'),"
    " execute: off('[data-execute]'), steps: document.querySelectorAll('[data-step]').length}; })()"
)


@pytest.mark.parametrize("size", SIZES)
def test_a_held_folder_shows_the_notice_in_the_monitor_and_dead_keys(size):
    from tests.test_ui_shell import js_json, open_window, push

    standby = build_state(None, CONFIG, lightcraft_version="0.21.1", ffmpeg=True)
    app, window = open_window(standby, size=size)
    assert js_json(app, window, HELD_PAGE)["notice"] is None
    push(app, window, held_state())
    got = js_json(app, window, HELD_PAGE)
    assert "文件夹被占用" in got["notice"]
    assert "这个文件夹正被 命令行 使用（进程 4242），现在只能浏览" in got["notice"]
    assert got["close"] and got["status"] == "被 命令行 使用 · 只能浏览"
    push(app, window, held_state(notice=False))  # after 关闭: the status line still says why
    got = js_json(app, window, HELD_PAGE)
    assert got["notice"] is None and got["status"] == "被 命令行 使用 · 只能浏览"
    push(app, window, held_state(old=True))  # an older state without the key still renders
    assert js_json(app, window, HELD_PAGE)["steps"] == 7
    push(app, window, standby)
    assert js_json(app, window, HELD_PAGE)["notice"] is None
    window.close()


def test_the_held_keys_do_not_call_the_bridge():
    from tests.test_ui_shell import click_on, open_window, wait

    app, window = open_window(held_state())
    calls = []
    window.add_key = lambda: calls.append("add")
    window.remove_key = lambda: calls.append("remove")
    window.run_step = lambda step: calls.append(("run", step))
    window.open_export = lambda: calls.append("export")
    click_on(app, window, "[data-step='7']")
    click_on(app, window, "[data-execute]")
    wait(app, 0.3)
    assert calls == []
    window.close()


def test_a_stale_refusal_shows_the_one_notice_and_step_1_runs_again(tmp_path, monkeypatch):
    """#240: the open folder's photos change, a step 4 task ends with the stale refusal; the
    pushed state carries the notice, the monitor draws it, step 1 finishes, no folder click."""
    from tests.test_ui_session import StaleRig
    from tests.test_ui_shell import evaluate, open_window, push

    rig = StaleRig(tmp_path, monkeypatch)
    try:
        session = rig.session
        app, window = open_window(session.state(CONFIG))
        rig.change_photos()
        states = []
        session.on_change = lambda: states.append(session.state(CONFIG))
        assert session.run_step(4)
        rig.finish()
        assert session.project.workflow.status(1).name == "DONE"
        state = session.state(CONFIG)
        assert state["notice"]["title"] == "照片变了"
        assert {s["notice"]["title"] for s in states if s["notice"]} == {"照片变了"}
        push(app, window, state)
        found = evaluate(
            app, window, "document.querySelector('[data-section=monitor] .notice').textContent"
        )
        assert "照片变了" in found and "窗口已重新测光" in found and "关闭" in found
    finally:
        rig.close()
