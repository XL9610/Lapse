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
