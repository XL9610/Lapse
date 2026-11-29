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
