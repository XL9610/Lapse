"""UI-AC12, UI-AC16: the control panel shows the pushed JSON state. Run with `--gui`."""

import json
import time
from pathlib import Path

import pytest
from ui_viewport import check_viewport

from lapse.core.grading import GradeChange
from lapse.core.project import Project
from lapse.core.workflow import Change
from lapse.lightcraft import LightCraftConfig
from lapse.ui_state import build_state

pytestmark = pytest.mark.gui

CONFIGURED = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
TOOLS = {"lightcraft_version": "0.21.1", "ffmpeg": True}


def project(*done: int) -> Project:
    p = Project(footage=Path("footage"), clip_range=(17, 1061))
    for step in done:
        p.workflow.complete(step)
    return p


def state_of(p: Project | None, *args, **kwargs) -> dict:
    return build_state(p, CONFIGURED, *args, name="p", frame_count=1062, **TOOLS, **kwargs)


def wait(app, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()


def wait_for(app, condition, seconds: float = 5) -> None:
    """Until ``condition()`` is true; the asserts after it say what is wrong when it never is."""
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        wait(app, 0.02)


def evaluate(app, window, script: str):
    got: list = []
    window.view.page().runJavaScript(script, got.append)
    deadline = time.monotonic() + 5
    while not got and time.monotonic() < deadline:
        app.processEvents()
    return got[0] if got else None


OPENED: list = []


def release_windows() -> None:
    """Teardown of every window a test made: close it (the session and its scheduler stop),
    `deleteLater` it and process the event loop including `DeferredDelete`, so it is really gone
    before the next test. Closing a window the test already closed is harmless."""
    if not OPENED:
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    from shiboken6 import isValid

    windows = OPENED[:]
    OPENED.clear()
    for window in windows:
        if isValid(window):
            window.close()
            window.deleteLater()
    app = QApplication.instance()
    if app is not None:
        for _ in range(2):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()


@pytest.fixture(autouse=True)
def window_teardown():
    yield
    release_windows()


def open_window(state: dict, size: tuple[int, int] = (1600, 1000)):
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    OPENED.append(window)
    window.setMinimumSize(0, 0)
    window.resize(*size)
    window.state_changed.emit(state)
    window.show()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if evaluate(app, window, "document.querySelectorAll('[data-step]').length") == 7:
            break
        wait(app, 0.2)
    else:
        raise AssertionError("page did not show the pushed state")
    wait(app, 0.3)
    return app, window


def push(app, window, state: dict) -> None:
    window.state_changed.emit(state)
    wait(app, 0.5)


def js_json(app, window, script: str):
    return json.loads(evaluate(app, window, f"JSON.stringify({script})"))


KEYS = (
    "Array.from(document.querySelectorAll('[data-step]')).map(e => {"
    " const lamp = getComputedStyle(e.querySelector('.lamp'));"
    " const small = e.querySelector('.small');"
    " return {step: Number(e.dataset.step), state: e.dataset.state, blocked: e.dataset.blocked,"
    " pressed: e.getAttribute('aria-pressed'), lamp: lamp.backgroundColor,"
    " small: small === null ? '' : small.textContent,"
    " smallColor: small === null ? '' : getComputedStyle(small).color,"
    " name: getComputedStyle(e.querySelector('.name')).color,"
    " nameText: e.querySelector('.name').textContent}; })"
)
ORANGE = (
    "Array.from(document.querySelectorAll('button')).filter(e => e.classList.contains('go')"
    " && e.getBoundingClientRect().width > 0).length"
)
DEAD_ORANGE = (
    "Array.from(document.querySelectorAll('button.go')).filter(e =>"
    " e.getBoundingClientRect().width > 0 && e.getAttribute('aria-disabled') === 'true').length"
)


def key_state(app, window) -> list[dict]:
    return js_json(app, window, KEYS)


def test_nine_process_keys_differ_and_the_selected_one_is_pressed():
    p = project(1, 3, 4, 5)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])  # 4 and 5 stale
    p.workflow.mark_not_needed(6)
    app, window = open_window(state_of(p, {2}, progress={2: 35}, cancelled={7: 12}))
    shown = {k["step"]: k for k in key_state(app, window)}
    nine = [shown[2], shown[1], shown[4], shown[7], shown[6]]  # 运行中 已完成 过期 未完成 不需要
    assert [k["state"] for k in nine] == ["运行中", "已完成", "过期", "未完成", "不需要"]
    unconfigured = LightCraftConfig(None, None, ("VAR_A", "VAR_B"))
    push(app, window, build_state(project(1), unconfigured, **TOOLS))
    nine.append({k["step"]: k for k in key_state(app, window)}[3])  # 未配置
    assert nine[-1]["state"] == "未配置"
    push(app, window, state_of(project(1)))
    shown = {k["step"]: k for k in key_state(app, window)}
    assert shown[5]["blocked"] == "4"
    nine += [shown[5], shown[2]]  # 还不能做, 可用
    scores = {"scores": [0.01, 0.09], "frame_numbers": [0, 1]}
    push(app, window, state_of(project(1, 3, 4, 5), **scores))
    advice = {k["step"]: k for k in key_state(app, window)}[6]
    assert advice["small"] == "建议"
    nine.append(advice)
    marks = {(k["lamp"], k["small"], k["smallColor"], k["name"]) for k in nine}
    assert len(nine) == 9 and len(marks) == 9
    # UI-AC1 concrete values: 运行中 is the only white lamp; the small line is amber for 过期,
    # 未完成 and 建议; the name is lighter for 未配置 and 还不能做 only
    white = [k["state"] for k in nine if k["lamp"] == "rgb(255, 255, 255)"]
    assert white == ["运行中"]
    amber_small = "rgb(178, 86, 0)"
    assert [i for i, k in enumerate(nine) if k["smallColor"] == amber_small] == [2, 3, 8]
    light = "rgb(169, 168, 160)"
    assert [i for i, k in enumerate(nine) if k["name"] == light] == [5, 6]
    assert len({k["name"] for i, k in enumerate(nine) if i not in (5, 6)}) == 1
    window.close()


def test_each_key_shows_the_lamp_small_line_and_name_of_its_state():
    """UI-AC1: the rows of the UI-R2 table, from the state to the drawn key."""
    off, white = "rgb(170, 169, 161)", "rgb(255, 255, 255)"
    green, amber = "rgb(47, 200, 120)", "rgb(255, 154, 31)"
    p = project(1, 3, 4, 5)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])  # 4 and 5 stale
    p.workflow.mark_not_needed(6)
    app, window = open_window(build_state(None, CONFIGURED, **TOOLS))

    def drawn(state):  # small line, lamp, small line amber, name faded
        push(app, window, state)
        return {
            k["step"]: (
                k["small"],
                k["lamp"],
                k["smallColor"] == "rgb(178, 86, 0)",
                k["name"] == "rgb(169, 168, 160)",
            )
            for k in key_state(app, window)
        }

    assert drawn(state_of(p, {2}, progress={2: 35}, cancelled={7: 12})) == {
        1: ("已完成", green, False, False),
        2: ("运行中 35%", white, False, False),
        3: ("已完成", green, False, False),
        4: ("过期", amber, True, False),
        5: ("过期", amber, True, False),
        6: ("不需要", off, False, False),
        7: ("未完成 12%", amber, True, False),
    }
    unconfigured = LightCraftConfig(None, None, ("VAR_A", "VAR_B"))
    keys = drawn(build_state(project(1), unconfigured, **TOOLS))
    assert keys[3] == ("未配置", off, False, True)
    keys = drawn(state_of(project(1)))
    assert keys[2] == ("可用", amber, False, False)  # no key frames yet: the next thing to do
    assert keys[5] == ("", off, False, True)  # 还不能做
    scores = {"scores": [0.01, 0.09], "frame_numbers": [0, 1]}
    assert drawn(state_of(project(1, 3, 4, 5), **scores))[6] == ("建议", amber, True, False)
    keys = drawn(state_of(project(), {1}, metering=(87, 285, None)))
    assert keys[1] == ("87 / 285", white, False, False)
    keys = drawn(state_of(project(), cancelled={1: (87, 285)}))
    assert keys[1] == ("未完成 87 / 285", amber, True, False)
    window.close()


def test_selected_key_is_pressed_without_changing_lamp_or_small_line_and_runs_nothing():
    p = project(1, 3, 4)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    app, window = open_window(state_of(p))
    calls: list = []
    for name in ("run_step", "cancel_step"):
        setattr(window, name, lambda *a, n=name: calls.append(n))
    before = key_state(app, window)
    assert [k["pressed"] for k in before] == ["true"] + ["false"] * 6
    evaluate(app, window, "document.querySelector('[data-step=\"4\"]').click()")
    wait(app, 0.4)
    after = key_state(app, window)
    assert [k["pressed"] for k in after] == ["false"] * 3 + ["true"] + ["false"] * 3
    for old, new in zip(before, after, strict=True):
        assert (old["lamp"], old["small"], old["name"]) == (new["lamp"], new["small"], new["name"])
    title = evaluate(app, window, "document.querySelector('.strip .title').textContent")
    assert title == "4 读回并过渡"
    wait(app, 0.3)
    assert calls == []
    window.close()


def test_execute_key_calls_the_matching_bridge_method():
    p = project(1, 3, 4)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    app, window = open_window(state_of(p))
    calls: list = []
    window.run_step = lambda step: calls.append(("run", step))
    window.cancel_step = lambda step: calls.append(("cancel", step))
    click = "document.querySelector('[data-step=\"%d\"]').click()"
    execute = "document.querySelector('[data-execute]').click()"
    evaluate(app, window, click % 4)
    wait(app, 0.3)
    assert evaluate(app, window, "document.querySelector('.execute .label').textContent") == (
        "重跑步骤 4"
    )
    evaluate(app, window, execute)
    wait(app, 0.4)
    push(app, window, state_of(p, {4}, progress={4: 20}))
    assert evaluate(app, window, "document.querySelector('.execute .label').textContent") == "取消"
    evaluate(app, window, execute)
    wait(app, 0.4)
    evaluate(app, window, click % 2)
    wait(app, 0.3)
    evaluate(app, window, execute)  # step 2 has nothing to run
    wait(app, 0.4)
    assert calls == [("run", 4), ("cancel", 4)]
    assert js_json(app, window, ORANGE) <= 1
    window.close()


def test_no_project_draws_every_section_dark_and_without_data(tmp_path):
    """UI-AC17: the path screen reads 没有选择文件夹 (the text is the page's own)."""
    app, window = open_window(build_state(None, CONFIGURED, **TOOLS))
    calls: list = []
    window.run_step = lambda step: calls.append(step)
    sections = js_json(
        app,
        window,
        "Array.from(document.querySelectorAll('[data-section]')).map(e =>"
        " [e.dataset.section, e.querySelector('.lbl').textContent])",
    )
    assert [s[0] for s in sections] == [
        "folders",
        "log",
        "monitor",
        "program",
        "frame",
        "transport",
        "scope",
    ]
    assert [s[1] for s in sections] == [
        "FOLDERS 文件夹",
        "LOG 每帧记录",
        "MONITOR 监视器",
        "PROGRAM 流程",
        "FRAME 当前帧",
        "TRANSPORT 播放",
        "SCOPE 亮度曲线",
    ]
    text = evaluate(app, window, "document.body.innerText")
    for expected in (
        "没有选择文件夹",
        "没有数据",
        "STANDBY",
        "在左边选一个文件夹",
        "右边带数字的文件夹里有照片，点一下就载入",
        "等待选择",
        "没有载入序列",
        "在文件夹屏里点一个带数字的文件夹",
        "就绪",
    ):
        assert expected in text, expected
    for banned in ("未实现", "新建项目", "打开项目", "选择照片文件夹"):
        assert banned not in text, banned
    assert evaluate(app, window, "document.querySelector('[data-clock]').textContent") == "00:00:00"
    shoot = evaluate(app, window, "document.querySelector('[data-readout=shoot]').textContent")
    assert shoot == "--"
    # UI-R13: "播放区和画面来源的键都不可按": 8 transport keys (previous, play, next, 3 rates,
    # add and remove key) and the 3 source keys
    disabled = js_json(
        app,
        window,
        "Array.from(document.querySelectorAll('[data-transport], [data-source]')).map(e =>"
        " [e.dataset.transport || e.dataset.source, e.getAttribute('aria-disabled')])",
    )
    # the source keys sit in the monitor label row, before the transport in the page
    assert sorted(d[0] for d in disabled) == sorted(
        [
            "previous",
            "play",
            "next",
            "fps-24",
            "fps-25",
            "fps-30",
            "add_key",
            "remove_key",
            "browse",
            "visual",
            "deflick",
        ]
    )
    assert {d[1] for d in disabled} == {"true"}
    keys = key_state(app, window)
    assert keys[0]["pressed"] == "true"
    dim = js_json(
        app,
        window,
        "Array.from(document.querySelectorAll('[data-step]')).map(e => e.dataset.dim)",
    )
    assert dim == ["true"] * 7
    assert js_json(app, window, ORANGE) == 0  # standby has no orange key
    assert (
        evaluate(
            app, window, "document.querySelector('[data-execute]').getAttribute('aria-disabled')"
        )
        == "true"
    )
    evaluate(app, window, "document.querySelector('[data-execute]').click()")
    wait(app, 0.5)
    assert calls == []
    # UI-AC12: the folder screen stays usable on standby: it shows the folder rows
    from lapse.ui_state import list_folders

    root = folder_tree(tmp_path)
    push(
        app,
        window,
        build_state(
            None,
            CONFIGURED,
            folder_root=str(root),
            folder_rows={str(root): list_folders(root)},
            **TOOLS,
        ),
    )
    assert evaluate(app, window, "document.querySelector('[data-section=folders]') !== null")
    assert evaluate(
        app,
        window,
        "document.querySelector('[data-section=folders]').getBoundingClientRect().width > 0",
    )
    assert evaluate(app, window, "document.querySelectorAll('[data-folder]').length") >= 1
    window.close()


def test_at_most_one_orange_key_per_screen_in_every_state():
    app, window = open_window(build_state(None, CONFIGURED, **TOOLS))
    p = project(1, 3, 4)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    states = [
        build_state(None, CONFIGURED, **TOOLS),
        state_of(project(1)),
        state_of(p),
        state_of(p, {4}, progress={4: 3}),
        state_of(project(1, 3, 4, 5, 6)),
        state_of(project(1), cancelled={4: 5}),
    ]
    for state in states:
        push(app, window, state)
        for step in range(1, 8):
            evaluate(app, window, f"document.querySelector('[data-step=\"{step}\"]').click()")
            wait(app, 0.1)
            assert js_json(app, window, ORANGE) <= 1, (step, state["status_line"])
    # UI-R19: a key that cannot be pressed is never orange: no visible `button.go` is disabled
    held = (1, "命令行")
    dead = [
        state_of(project(1), {3}, suggested_keys=3),
        state_of(project(1), browse_only=True, suggested_keys=3),
        state_of(project(1), held=held, suggested_keys=3),
        state_of(project(1), browse_only=True, suggested=(20, 900)),
    ]
    for state in dead:
        push(app, window, state)
        for step in range(1, 8):
            evaluate(app, window, f"document.querySelector('[data-step=\"{step}\"]').click()")
            wait(app, 0.1)
            assert js_json(app, window, ORANGE) <= 1, (step, state["status_line"])
            assert js_json(app, window, DEAD_ORANGE) == 0, (step, state["status_line"])
    window.close()


LAYOUT = (
    "(() => { const panel = document.querySelector('[data-panel]');"
    " const scale = Number(panel.dataset.scale);"
    " const r = (e) => { const b = e.getBoundingClientRect();"
    "  return {x: b.left / scale, y: b.top / scale, w: b.width / scale, h: b.height / scale}; };"
    " const sections = {};"
    " document.querySelectorAll('[data-section]')"
    ".forEach(e => { sections[e.dataset.section] = r(e); });"
    " return {scale, sections, top: r(document.querySelector('.topbar')),"
    "  footer: r(document.querySelector('.footer')), panel: r(panel),"
    "  scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth,"
    "  vscroll: document.querySelector('.viewport').scrollHeight"
    "   > document.querySelector('.viewport').clientHeight + 1,"
    "  hscroll: document.querySelector('.viewport').scrollWidth"
    "   > document.querySelector('.viewport').clientWidth + 1}; })()"
)


def layout(app, window) -> dict:
    return js_json(app, window, LAYOUT)


def overlaps(a: dict, b: dict) -> bool:
    return (
        a["x"] < b["x"] + b["w"] - 0.5
        and b["x"] < a["x"] + a["w"] - 0.5
        and a["y"] < b["y"] + b["h"] - 0.5
        and b["y"] < a["y"] + a["h"] - 0.5
    )


def viewport_or_skip(app, window, size: tuple[int, int]) -> tuple[int, int]:
    """The page's real size. A size the screen's available area cannot hold (2560x1440 logical on a
    2560x1440 screen at 150% scaling is 1707x960) skips the test; a different size on a screen
    that could hold it fails."""
    got = (evaluate(app, window, "window.innerWidth"), evaluate(app, window, "window.innerHeight"))
    room = window.screen().availableGeometry()
    reason = check_viewport(got, size, (room.width(), room.height()))
    if reason is not None:
        window.close()
        pytest.skip(reason)
    return got


@pytest.mark.parametrize(
    ("size", "scale"),
    [
        ((1440, 900), 0.9),
        ((1600, 1000), 1),
        ((1920, 1040), 1),
        ((2560, 1440), 1),
        # 1920x1080 at 125 %, without the task bar and the title bar: the height decides
        ((1536, 780), 780 / 860),
        ((1280, 688), 0.8),
    ],
)
def test_layout_scale_and_fixed_sizes(size, scale):
    app, window = open_window(state_of(project(1)), size)
    size = viewport_or_skip(app, window, size)
    got = layout(app, window)
    assert got["scale"] == pytest.approx(scale)
    sections = got["sections"]
    assert sections["log"]["w"] == pytest.approx(664, abs=1)
    assert sections["program"]["w"] == pytest.approx(664, abs=1)
    assert sections["frame"]["w"] == pytest.approx(300, abs=1)
    assert sections["folders"]["w"] == pytest.approx(230, abs=1)
    assert got["top"]["h"] == pytest.approx(40, abs=1)
    assert sections["program"]["h"] == pytest.approx(162, abs=1)
    assert sections["scope"]["h"] == pytest.approx(198, abs=1)
    assert got["footer"]["h"] == pytest.approx(44, abs=1)
    panel_width = size[0] / scale
    assert sections["monitor"]["w"] == pytest.approx(
        panel_width - 24 * 2 - 230 - 24 - 664 - 24, abs=1
    )
    assert sections["transport"]["w"] == pytest.approx(
        panel_width - 24 * 2 - 230 - 24 - 664 - 24 - 300 - 24, abs=1
    )
    assert sections["log"]["h"] == pytest.approx(size[1] / scale - 520, abs=2)
    # the folder screen is the log row plus the program row (UI-R16)
    assert sections["folders"]["y"] == pytest.approx(sections["log"]["y"], abs=1)
    assert sections["folders"]["h"] == pytest.approx(
        sections["log"]["h"] + 26 + sections["program"]["h"], abs=1
    )
    assert not got["vscroll"] and not got["hscroll"]
    boxes = list(sections.values()) + [got["top"], got["footer"]]
    for i, a in enumerate(boxes):
        assert a["x"] >= -0.5 and a["x"] + a["w"] <= panel_width + 0.5
        for b in boxes[i + 1 :]:
            assert not overlaps(a, b)
    window.close()


def test_monitor_and_log_rows_grow_with_the_window():
    app, window = open_window(state_of(project(1)), (1600, 1000))
    small = layout(app, window)["sections"]
    window.resize(2560, 1440)
    wait(app, 0.6)
    viewport_or_skip(app, window, (2560, 1440))
    large = layout(app, window)["sections"]
    assert large["monitor"]["w"] > small["monitor"]["w"] + 900
    assert large["log"]["h"] > small["log"]["h"] + 400
    assert large["folders"]["h"] > small["folders"]["h"] + 400
    assert large["log"]["w"] == pytest.approx(small["log"]["w"], abs=1)
    assert large["folders"]["w"] == pytest.approx(small["folders"]["w"], abs=1)
    window.close()


def test_a_window_below_1280_px_keeps_scale_point_eight_and_scrolls():
    app, window = open_window(state_of(project(1)), (1200, 900))
    got = layout(app, window)
    assert got["scale"] == pytest.approx(0.8)
    assert got["hscroll"]
    window.resize(1280, 640)  # 1920x1080 at 150 %: the status line is reached by scrolling
    wait(app, 0.4)
    got = layout(app, window)
    assert got["scale"] == pytest.approx(0.8)
    assert got["vscroll"]
    # the scroll bar covers only the empty edge of the panel
    right = "document.querySelector('.viewport').clientWidth"
    edge = evaluate(app, window, right) / 0.8
    assert max(b["x"] + b["w"] for b in got["sections"].values()) <= edge
    window.close()


EDGE = 0.5  # px of float noise in layout boxes at fractional display scaling


def test_step_4_read_back_line_keeps_the_chip_and_keys_inside_the_display_row():
    changes = [
        GradeChange(f"DSC{n:04d}.ARW", ("color.vibrance", "light.contrast", "light.exposure"))
        for n in (18, 40, 77)
    ]
    p = project(1, 2, 3, 4)
    app, window = open_window(state_of(p, grade_changes=changes), size=(1440, 900))
    click_on(app, window, '[data-step="4"]')
    info = js_json(
        app,
        window,
        "(() => { const box = (e) => { const r = e.getBoundingClientRect();"
        " return {l: r.left, r: r.right, t: r.top, b: r.bottom}; };"
        " const q = (s) => document.querySelector(s);"
        " return {row: box(q('.stripline')), text: box(q('.strip .text')),"
        " text_value: q('.strip .text').textContent,"
        " chips: Array.from(document.querySelectorAll('.strip .fld')).map(box),"
        " keys: Array.from(document.querySelectorAll('.adjust')).map(box)}; })()",
    )
    assert info["text_value"] == "已完成 · 读回 3 个关键帧有改动"
    assert len(info["chips"]) == 3 and len(info["keys"]) == 2
    row = info["row"]
    for box in info["chips"] + info["keys"]:
        assert row["l"] <= box["l"] + EDGE and box["r"] <= row["r"] + EDGE
        assert row["t"] <= box["t"] + EDGE and box["b"] <= row["b"] + EDGE
    assert info["text"]["r"] <= info["chips"][0]["l"] + EDGE
    chips = sorted(info["chips"] + info["keys"], key=lambda b: b["l"])
    for left, right in zip(chips, chips[1:], strict=False):
        assert left["r"] <= right["l"] + EDGE
    window.close()


def test_parameters_and_adjust_keys_send_the_states_values():
    p = project(1, 4, 5)
    app, window = open_window(state_of(p))
    calls: list = []
    window.set_level_enabled = lambda v: calls.append(("level_enabled", v))
    window.set_level_strength = lambda v: calls.append(("level_strength", v))
    window.set_deflicker_threshold = lambda v: calls.append(("threshold", v))
    window.set_deflicker_radius = lambda v: calls.append(("radius", v))
    window.set_deflicker_strength = lambda v: calls.append(("strength", v))
    click = "document.querySelector('%s').click()"
    evaluate(app, window, click % '[data-step="4"]')
    wait(app, 0.3)
    fields = js_json(
        app,
        window,
        "Array.from(document.querySelectorAll('.fld'))"
        ".map(e => [e.textContent, e.getAttribute('aria-pressed')])",
    )
    assert fields == [["平滑曝光 开", "true"], ["强度 100%", "false"], ["过渡 直线", "false"]]
    evaluate(app, window, click % '[data-adjust="minus"]')
    evaluate(app, window, click % '[data-param="level_strength"]')
    evaluate(app, window, click % '[data-adjust="minus"]')
    evaluate(app, window, click % '[data-adjust="plus"]')  # at 100 the plus key sends nothing
    evaluate(app, window, click % '[data-step="6"]')
    wait(app, 0.3)
    evaluate(app, window, click % '[data-param="radius"]')
    evaluate(app, window, click % '[data-adjust="plus"]')
    evaluate(app, window, click % '[data-param="threshold"]')
    evaluate(app, window, click % '[data-adjust="minus"]')
    wait(app, 0.6)
    assert calls == [
        ("level_enabled", False),
        ("level_strength", 95),
        ("radius", 8),
        ("threshold", 0.035),
    ]
    assert evaluate(app, window, "document.querySelectorAll('input[type=range]').length") == 0
    push(app, window, state_of(p, {6}, progress={6: 10}))
    assert evaluate(app, window, "document.querySelectorAll('.fld, .adjust').length") == 0
    assert evaluate(app, window, "document.querySelector('[data-bar]') !== null")
    window.close()


RECT = (
    "(() => { const e = document.querySelector('%s'); const r = e.getBoundingClientRect();"
    " const c = getComputedStyle(e); return {x: r.x, y: r.y, w: r.width, h: r.height,"
    " size: c.fontSize, weight: c.fontWeight, text: e.textContent}; })()"
)


def test_range_choice_keys_sit_where_the_scene_puts_them_and_call_their_slots():
    p = project(1)
    p.clip_range = (0, 1061)
    shown = state_of(p, suggested=(12, 284))
    app, window = open_window(shown)
    calls: list = []
    window.adopt_suggested_range = lambda: calls.append("adopt")
    window.keep_all_frames = lambda: calls.append("keep")
    assert int(evaluate(app, window, ORANGE)) == 1
    go = js_json(app, window, RECT % "[data-execute]")
    assert go["text"] == "采用建议范围0012–0284 · 273 帧"
    keep = js_json(app, window, RECT % "[data-choice]")
    assert keep["text"] == "保留全部"
    assert (keep["w"], keep["h"], keep["size"], keep["weight"]) == (
        pytest.approx(92, abs=0.5),
        pytest.approx(40, abs=0.5),
        "12px",
        "600",
    )
    click = "document.querySelector('%s').click()"
    evaluate(app, window, click % "[data-choice]")
    evaluate(app, window, click % "[data-execute]")
    wait(app, 0.4)
    assert calls == ["keep", "adopt"]
    p.range_chosen = True
    push(app, window, state_of(p, suggested=(12, 284)))
    assert int(evaluate(app, window, ORANGE)) == 0
    assert evaluate(app, window, "document.querySelector('[data-choice]') === null")
    assert js_json(app, window, RECT % "[data-execute] .label")["text"] == "改回建议范围"
    # the - and + keys of a step with parameters stand where 保留全部 stood
    evaluate(app, window, click % '[data-step="4"]')
    wait(app, 0.3)
    p4 = project(1, 4)
    push(app, window, state_of(p4))
    minus = js_json(app, window, RECT % '[data-adjust="minus"]')
    plus = js_json(app, window, RECT % '[data-adjust="plus"]')
    assert minus["x"] == pytest.approx(keep["x"], abs=0.5)
    assert minus["y"] == pytest.approx(keep["y"], abs=0.5)
    assert plus["x"] + plus["w"] == pytest.approx(keep["x"] + keep["w"], abs=0.5)
    window.close()


HOVER = (
    "(() => { const e = document.querySelector('%s');"
    " e.dispatchEvent(new PointerEvent('pointerover', {bubbles: true})); })()"
)
LEAVE = (
    "(() => { const e = document.querySelector('%s');"
    " e.dispatchEvent(new PointerEvent('pointerout', {bubbles: true, relatedTarget: null})); })()"
)
READ_TIP = (
    "(() => { const t = document.querySelector('.tip'); if (t === null) return 'null';"
    " return JSON.stringify({text: t.textContent, inLayer: t.parentElement.className === 'layer',"
    " inPanel: t.closest('[data-panel]') !== null}); })()"
)


@pytest.mark.parametrize("target", ['[data-step="4"]', "[data-execute]", '[aria-label="减小"]'])
def test_hint_shows_after_500_ms_in_the_top_layer_and_goes_on_leave(target):
    p = project(1, 4)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    app, window = open_window(state_of(p))
    evaluate(app, window, "document.querySelector('[data-step=\"4\"]').click()")
    wait(app, 0.3)
    evaluate(app, window, HOVER % target)
    wait(app, 0.25)
    assert evaluate(app, window, READ_TIP) == "null"
    wait(app, 0.5)
    shown = json.loads(evaluate(app, window, READ_TIP))
    assert shown["inLayer"] and not shown["inPanel"] and shown["text"]
    if target == '[data-step="4"]':
        assert "过期 · 关键帧有改动" in shown["text"]
    evaluate(app, window, LEAVE % target)
    wait(app, 0.1)
    assert evaluate(app, window, READ_TIP) == "null"
    window.close()


def test_no_project_concept_in_the_top_bar_and_no_dialog_entry():
    app, window = open_window(state_of(project(1)))
    assert not hasattr(window, "new_project") and not hasattr(window, "open_project")
    top = evaluate(app, window, "document.querySelector('.topbar').innerText")
    assert "新建项目" not in top and "打开项目" not in top
    # the one key there is the settings key (UI-R26)
    assert js_json(
        app, window, "Array.from(document.querySelectorAll('.topbar button')).map(e => e.innerText)"
    ) == ["设置"]
    evaluate(
        app,
        window,
        "document.dispatchEvent(new KeyboardEvent('keydown',"
        " {key: 'n', ctrlKey: true, bubbles: true}))",
    )
    wait(app, 0.3)
    assert evaluate(app, window, "document.querySelector('.layer').children.length") == 0
    window.close()


def test_source_keys_sit_in_the_monitor_label_row():
    app, window = open_window(state_of(project(1)))
    got = js_json(
        app,
        window,
        "(() => { const m = document.querySelector('[data-section=monitor]');"
        " const mb = m.getBoundingClientRect(); const lb = m.querySelector('.lbl')"
        ".getBoundingClientRect(); const name = m.querySelector('.lbl b').getBoundingClientRect();"
        " const scale = Number(document.querySelector('[data-panel]').dataset.scale);"
        " const keys = Array.from(m.querySelectorAll('[data-source]'))"
        ".map(e => e.getBoundingClientRect());"
        " return {n: keys.length, right: keys.every(k => k.left > name.right),"
        " row: keys.every(k => k.bottom <= lb.bottom + 4 && k.top >= mb.top - 16),"
        " flush: Math.abs(Math.max(...keys.map(k => k.right)) - mb.right) < 1,"
        " sizes: keys.map(k => [Math.round(k.width / scale), Math.round(k.height / scale)]),"
        " lefts: keys.map(k => Math.round(k.left / scale)),"
        " standalone: document.querySelector('[data-section=source]') === null}; })()",
    )
    sizes = got.pop("sizes")
    # #129's `left == 696` described its old layout; here the keys sit flush right in the monitor
    # label row: 1576 - (68 + 79 + 68 + 2 * 8) = 1345 at scale 1 (ui/previews/02-standby.jpg)
    assert got.pop("lefts")[0] == 1345
    assert got == {
        "n": 3,
        "right": True,
        "row": True,
        "flush": True,
        "standalone": True,
    }
    # ui/previews/02-standby.jpg: 68, 79 and 68 px wide, 21 px high
    for (w, h), (want_w, want_h) in zip(sizes, [(68, 21), (79, 21), (68, 21)], strict=True):
        assert abs(w - want_w) <= 3 and abs(h - want_h) <= 1, sizes
    window.close()


def test_notice_sits_in_the_monitor_and_its_key_dismisses_it():
    state = state_of(
        project(1), notice={"title": "没有载入", "text": "这个文件夹正被 命令行 使用（进程 4242）"}
    )
    app, window = open_window(state)
    calls: list = []
    window.dismiss_notice = lambda: calls.append("dismiss")
    inside = evaluate(
        app, window, "document.querySelector('[data-section=monitor] .notice') !== null"
    )
    assert inside
    evaluate(app, window, "document.querySelector('.notice .close').click()")
    wait(app, 0.4)
    assert calls == ["dismiss"]
    window.close()


def test_fonts_load_from_the_stylesheet():
    app, window = open_window(build_state(None, CONFIGURED, **TOOLS))
    wait(app, 1.0)
    assert evaluate(app, window, "document.fonts.check('900 46px Doto')") is True
    assert evaluate(app, window, "document.fonts.check('600 12px \"IBM Plex Mono\"')") is True
    family = evaluate(app, window, "getComputedStyle(document.querySelector('.clock')).fontFamily")
    assert "Doto" in family
    window.close()


# The log rows (UI-R3, UI-R17, UI-AC8, UI-AC14).
def log_state(frame: int, count: int = 2000):
    from datetime import datetime

    from lapse.ui_state import TableBase, build_table

    base = TableBase(
        list(range(count)),
        [f"DSC{i:05d}" for i in range(count)],
        [datetime(2026, 1, 1, 10, 0, 0) if i % 7 else None for i in range(count)],
        [0.01] * count,
        [8.0] * count,
        [100.0] * count,
        [-0.5 if i % 5 else None for i in range(count)],
        [0.1] * count,
        [i % 50 == 0 for i in range(count)],
        [["断档"] if i == 3 else [] for i in range(count)],
        [i >= 2 for i in range(count)],
    )
    table = build_table(base, None, [0.01] * count, list(range(count)), 0.005)
    return build_state(
        project(1),
        CONFIGURED,
        name="p",
        frame_count=count,
        frame=frame,
        table=table,
        **TOOLS,
    )


LOG = "document.querySelector('.log .rows')"


def log_info(app, window):
    return js_json(
        app,
        window,
        f"(() => {{ const r = {LOG}; return {{ follow: r.dataset.follow, "
        "rendered: Number(r.dataset.rowsRendered), top: r.scrollTop, height: r.clientHeight, "
        "frames: Array.from(r.querySelectorAll('.lrow')).map(e => Number(e.dataset.frame)), "
        "back: (document.querySelector('[data-back]') || {}).textContent || null, "
        "paused: (document.querySelector('[data-follow-label]') || {}).textContent || null, "
        "pointer: (document.querySelector('[data-pointer]') || {}).textContent || null }; })()",
    )


def scroll_like_a_user(app, window, top: str):
    evaluate(
        app,
        window,
        f"(() => {{ const r = {LOG}; r.dispatchEvent(new WheelEvent('wheel', {{deltaY: 200}})); "
        f"r.scrollTop = {top}; }})()",
    )
    wait(app, 0.4)


def test_log_renders_only_the_rows_near_the_view_and_shows_the_matching_frames():
    app, window = open_window(log_state(0), (1600, 1000))
    info = log_info(app, window)
    assert 0 < info["rendered"] <= 100 and info["follow"] == "on"
    for top in ("0", f"{LOG}.scrollHeight / 2", f"{LOG}.scrollHeight"):
        evaluate(app, window, f"{LOG}.scrollTop = {top}")
        wait(app, 0.4)
        info = log_info(app, window)
        assert info["rendered"] <= 100
        assert info["frames"][0] <= round(info["top"] / 22) <= info["frames"][-1]
    assert log_info(app, window)["frames"][-1] == 1999
    window.close()


def test_log_follows_the_frame_and_a_scroll_pauses_without_changing_it():
    app, window = open_window(log_state(5), (1600, 1000))
    calls: list = []
    window.set_frame = lambda n: calls.append(n)
    push(app, window, log_state(1500))
    info = log_info(app, window)
    assert info["follow"] == "on" and 1500 in info["frames"]
    scroll_like_a_user(app, window, "100")
    info = log_info(app, window)
    assert info["follow"] == "paused" and info["paused"] == "跟随已暂停"
    assert "回到当前帧" in info["back"] and "1500" in info["back"]
    assert "▼ 当前帧 1500 在下方" == info["pointer"] and calls == []
    scroll_like_a_user(app, window, f"{LOG}.scrollHeight")
    assert log_info(app, window)["pointer"] is None or "在上方" in log_info(app, window)["pointer"]
    scroll_like_a_user(app, window, "100")
    evaluate(app, window, "document.querySelector('[data-back]').click()")
    wait(app, 0.4)
    info = log_info(app, window)
    assert info["follow"] == "on" and 1500 in info["frames"] and info["pointer"] is None
    scroll_like_a_user(app, window, "100")
    evaluate(app, window, "document.querySelector('[data-pointer]').click()")
    wait(app, 0.4)
    info = log_info(app, window)
    assert info["follow"] == "on" and 1500 in info["frames"]
    scroll_like_a_user(app, window, "100")
    push(app, window, log_state(1600))
    info = log_info(app, window)
    assert info["follow"] == "on" and 1600 in info["frames"]
    scroll_like_a_user(app, window, f"{LOG}.scrollHeight")
    assert "▲ 当前帧 1600 在上方" == log_info(app, window)["pointer"]
    window.close()


def test_log_rows_click_to_set_the_frame_and_show_missing_flags_and_amber():
    app, window = open_window(log_state(3), (1600, 1000))
    calls: list = []
    window.set_frame = lambda n: calls.append(n)
    evaluate(app, window, "document.querySelector('.lrow[data-frame=\"4\"]').click()")
    wait(app, 0.3)
    assert calls == [4]
    got = js_json(
        app,
        window,
        "(() => { const c = (n, sel) => getComputedStyle(document.querySelector("
        '`.lrow[data-frame="${n}"] ${sel}`)); const row = document.querySelector('
        "'.lrow[data-current=true]');"
        " return { current: getComputedStyle(row).backgroundColor,"
        " currentText: getComputedStyle(row).color,"
        " flag: c(3, '[data-col=flags]').color, over: c(4, '[data-col=score]').color,"
        " nil: document.querySelector('.lrow[data-frame=\"7\"] [data-col=time]').textContent,"
        " weight: c(4, '[data-col=score]').fontWeight,"
        " dim: getComputedStyle(document.querySelector('.lrow[data-frame=\"1\"]')).color,"
        " key0: document.querySelector('.lrow[data-frame=\"0\"] [data-col=key]').textContent };"
        " })()",
    )
    assert got["current"] == "rgb(201, 247, 214)" and got["currentText"] == "rgb(10, 13, 11)"
    assert got["flag"] == "rgb(10, 13, 11)"  # row 3 is the current row: dark flag
    assert got["over"] == "rgb(255, 184, 77)" and got["weight"] in ("600", "bold")
    assert got["nil"] == "·"
    # UI-R24 item 6: row 0 is a key frame outside the clip range (`inside` starts at row 2): hollow
    assert got["key0"] == "◇"
    assert got["dim"] == "rgb(85, 112, 95)"  # row 1 is outside the clip range
    push(app, window, log_state(10))
    flag = evaluate(
        app,
        window,
        "getComputedStyle(document.querySelector("
        "'.lrow[data-frame=\"3\"] [data-col=flags]')).color",
    )
    assert flag == "rgb(255, 154, 122)"
    push(app, window, log_state(50))  # row 50 is a key frame inside the clip: it stays solid
    assert (
        evaluate(
            app,
            window,
            "document.querySelector('.lrow[data-frame=\"50\"] [data-col=key]').textContent",
        )
        == "◆"
    )
    window.close()


def test_log_follow_stays_on_when_the_frame_is_near_the_end_and_row_stays_centred():
    app, window = open_window(log_state(5), (1600, 1000))
    for frame in (1999, 1990, 1000):
        push(app, window, log_state(frame))
        info = log_info(app, window)
        assert info["follow"] == "on" and info["paused"] is None and frame in info["frames"]
    centre = evaluate(
        app,
        window,
        "(() => { const r = document.querySelector('.log .rows');"
        " const e = r.querySelector('.lrow[data-current=true]');"
        " return e.offsetTop + 11 - r.scrollTop - r.clientHeight / 2; })()",
    )
    assert abs(centre) <= 11
    push(app, window, log_state(1001))
    assert log_info(app, window)["follow"] == "on"
    window.close()


# The curve screen (UI-R4, UI-R18, UI-AC8, UI-AC15).
SCOPE_COUNT = 200


def scope_state(frame: int, *, step6: bool = False, count: int = SCOPE_COUNT):
    from datetime import datetime, timedelta

    from lapse.ui_state import TableBase, build_scope, build_table

    p = Project(footage=Path("footage"), clip_range=(20, count - 21))
    for step in (1, 4, 5, 6) if step6 else (1,):
        p.workflow.complete(step)
    start = datetime(2026, 1, 1, 10, 0, 0)
    base = TableBase(
        list(range(count)),
        [f"DSC{i:05d}" for i in range(count)],
        [start + timedelta(seconds=30 * i) for i in range(count)],
        [0.01] * count,
        [8.0] * count,
        [100.0] * count,
        [i / 20 for i in range(count)],
        [0.1] * count,
        [i in (10, 100) for i in range(count)],
        [["乱帧?"] if i in (50, 51, 52, 120) else [] for i in range(count)],
        [20 <= i <= count - 21 for i in range(count)],
    )
    scores = [0.5 if i in (60, 61) else 0.01 for i in range(count)]
    table = build_table(base, None, scores, list(range(count)), 0.2)
    rendered = {i: i / 20 + 0.2 for i in range(0, count, 2)}
    colors = [(i % 256, 100, 50) if i % 3 else None for i in range(count)]
    deflick = {i: i / 20 + 0.1 for i in range(count)}
    scope = build_scope(p, base, table["over"], rendered, deflick, colors)
    return build_state(
        p,
        CONFIGURED,
        name="p",
        frame_count=count,
        frame=frame,
        keyframe_frames=[10, 100],
        table=table,
        scope=scope,
        **TOOLS,
    )


SCOPE_INFO = (
    "(() => { const q = (s) => document.querySelector(s); const all = (s) => Array.from("
    "document.querySelectorAll(s)); const plot = q('[data-plot]').getBoundingClientRect();"
    " const ph = q('[data-playhead]'); const hover = q('[data-hover]');"
    " return { plotW: plot.width, plotL: plot.left, plotT: plot.top, plotH: plot.height,"
    " curves: all('[data-curve]').map(e => e.dataset.curve),"
    " keys: all('[data-keyframe]').map(e => { const r = e.getBoundingClientRect();"
    " return { frame: Number(e.dataset.keyframe), w: r.width, h: r.height }; }),"
    " hatch: all('[data-hatch]').map(e => ({ side: e.dataset.hatch,"
    " w: e.getBoundingClientRect().width })),"
    " over: all('.overline').length, stripes: all('.stripes').length,"
    " ticks: all('.scope .tick').map(e => e.textContent),"
    " axis: all('.scope .axis').map(e => e.textContent),"
    " playhead: ph === null ? null :"
    " (ph.getBoundingClientRect().left + 1 - plot.left) / plot.width,"
    " hover: hover === null ? null : { text: hover.textContent, frame: Number(hover.dataset.frame),"
    " curves: Array.from(hover.querySelectorAll('[data-hover-curve]'))"
    ".map(e => e.dataset.hoverCurve),"
    " time: hover.querySelector('[data-hover-time]').textContent },"
    " hoverLine: q('[data-hover-line]') !== null,"
    " follow: q('.log .rows').dataset.follow,"
    " inView: (() => { const row = q('.lrow[data-current=true]'); if (row === null) return false;"
    " const a = row.getBoundingClientRect(); const b = q('.log .rows').getBoundingClientRect();"
    " return a.top >= b.top - 1 && a.bottom <= b.bottom + 1; })(),"
    " lastTick: (() => { const t = all('.scope .tick'); if (!t.length) return null;"
    " return { right: t[t.length - 1].getBoundingClientRect().right,"
    " scopeRight: q('[data-scope]').getBoundingClientRect().right }; })(),"
    " current: (q('.lrow[data-current=true]') || {dataset: {}}).dataset.frame,"
    " legend: all('[data-legend]').map(e => ({ id: e.dataset.legend,"
    " opacity: getComputedStyle(e).opacity })) }; })()"
)


def scope_info(app, window):
    return js_json(app, window, SCOPE_INFO)


def pointer(app, window, kind: str, x: float, y: float) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    target = window.view.focusProxy() or window.view
    point = QPoint(round(x), round(y))
    if kind == "press":
        QTest.mousePress(target, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    elif kind == "release":
        QTest.mouseRelease(target, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    elif kind == "hover":
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication

        local = QPointF(point)
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            local,
            target.mapToGlobal(local),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(target, event)
    else:
        QTest.mouseMove(target, point)
    wait(app, 0.15)


def scope_x(info: dict, row: int) -> tuple[float, float]:
    """Window coordinates of the plot at frame ``row``, in the middle of the plot's height."""
    return (
        info["plotL"] + info["plotW"] * row / (SCOPE_COUNT - 1),
        info["plotT"] + info["plotH"] / 2,
    )


def test_scope_draws_the_curves_diamonds_hatching_stripes_and_ticks():
    app, window = open_window(scope_state(30, step6=True), (1600, 1000))
    info = scope_info(app, window)
    assert info["curves"] == ["raw", "target", "rendered", "deflick"]
    assert [k["frame"] for k in info["keys"]] == [10, 100]
    assert all(k["w"] >= 16 and k["h"] >= 16 for k in info["keys"])
    hatch = {h["side"]: h["w"] / info["plotW"] for h in info["hatch"]}
    assert hatch["left"] == pytest.approx(20 / (SCOPE_COUNT - 1), abs=0.003)
    assert hatch["right"] == pytest.approx(20 / (SCOPE_COUNT - 1), abs=0.003)
    assert info["stripes"] == 2  # rows 50-52 and 120
    assert 5 <= len(info["ticks"]) <= 7 and info["ticks"][0] == "10:00"
    assert info["axis"] == ["11 EV", "5.5", "0"]
    assert info["playhead"] == pytest.approx(30 / (SCOPE_COUNT - 1), abs=0.003)
    over = scope_state(30)["project"]["scope"]["over"]
    assert over and info["over"] == 0
    push(app, window, scope_state(30))
    assert scope_info(app, window)["over"] == len(over)
    assert scope_info(app, window)["curves"] == ["raw", "target", "rendered", "deflick"]
    window.close()


def test_scope_diamond_click_jumps_to_its_frame():
    app, window = open_window(scope_state(30), (1600, 1000))
    calls: list = []
    window.set_frame = lambda n: calls.append(n)
    evaluate(app, window, "document.querySelector('[data-keyframe=\"100\"]').click()")
    wait(app, 0.3)
    assert calls == [100]
    window.close()


def test_scope_click_calls_set_frame_with_the_frame_under_the_pointer():
    app, window = open_window(scope_state(30), (1600, 1000))
    window.session.on_change = None
    info = scope_info(app, window)
    calls: list = []

    def answer(n):
        calls.append(n)
        window.state_changed.emit(scope_state(n))

    window.set_frame = answer
    x, y = scope_x(info, 77)
    pointer(app, window, "press", x, y)
    pointer(app, window, "release", x, y)
    wait(app, 0.3)
    assert calls and set(calls) == {77} and calls[-1] == 77
    window.close()


def test_scope_drag_follows_live_and_asks_set_frame_for_the_newest_frame():
    app, window = open_window(scope_state(30), (1600, 1000))
    window.session.on_change = None
    info = scope_info(app, window)
    calls: list = []

    def answer(n):
        calls.append(n)
        window.state_changed.emit(scope_state(n))

    window.set_frame = answer
    x, y = scope_x(info, 40)
    pointer(app, window, "press", x, y)
    assert scope_info(app, window)["current"] == "40"
    for row in (60, 90, 120):
        x, y = scope_x(info, row)
        pointer(app, window, "move", x, y)
        wait_for(app, lambda row=row: calls[-1] == row)
        wait_for(app, lambda row=row: scope_info(app, window)["current"] == str(row))
        now = scope_info(app, window)
        assert now["current"] == str(row)  # the log row follows
        assert now["follow"] == "on"
        assert now["playhead"] == pytest.approx(row / (SCOPE_COUNT - 1), abs=0.003)
        assert calls[-1] == row
    pointer(app, window, "release", x, y)
    wait(app, 0.3)
    assert calls[-1] == 120
    assert scope_info(app, window)["current"] == "120"
    push(app, window, scope_state(120))
    assert scope_info(app, window)["current"] == "120"
    window.close()


def test_scope_legend_hides_and_shows_a_curve_and_fades_its_item():
    app, window = open_window(scope_state(30, step6=True), (1600, 1000))
    calls: list = []
    window.set_frame = lambda n: calls.append(n)
    for legend, curve in (("raw", "raw"), ("deflick", "deflick")):
        evaluate(app, window, f"document.querySelector('[data-legend=\"{legend}\"]').click()")
        wait(app, 0.3)
        info = scope_info(app, window)
        assert curve not in info["curves"] and len(info["curves"]) == 3
        assert {e["id"]: e["opacity"] for e in info["legend"]}[legend] == "0.4"
        evaluate(app, window, f"document.querySelector('[data-legend=\"{legend}\"]').click()")
        wait(app, 0.3)
        info = scope_info(app, window)
        assert curve in info["curves"] and len(info["curves"]) == 4
        assert {e["id"]: e["opacity"] for e in info["legend"]}[legend] == "1"
    evaluate(app, window, "document.querySelector('[data-legend=\"keys\"]').click()")
    evaluate(app, window, "document.querySelector('[data-legend=\"suspect\"]').click()")
    wait(app, 0.3)
    info = scope_info(app, window)
    assert info["keys"] == [] and info["stripes"] == 0 and calls == []
    window.close()


def test_scope_axis_is_fitted_to_a_dark_sequence_of_less_than_one_ev():
    app, window = open_window(scope_state(30), (1600, 1000))
    state = scope_state(30)
    scope = state["project"]["scope"]
    for name in ("raw", "target", "rendered", "deflick"):
        scope[name] = [
            None if v is None else -5.76 + 0.85 * i / 120 for i, v in enumerate(scope[name])
        ]
    push(app, window, state)
    assert scope_info(app, window)["axis"] == ["-4 EV", "-5", "-6"]
    window.close()


def test_scope_hover_shows_the_line_frame_time_and_visible_values_and_leaves():
    app, window = open_window(scope_state(30, step6=True), (1600, 1000))
    info = scope_info(app, window)
    assert info["hover"] is None and info["hoverLine"] is False
    evaluate(app, window, "document.querySelector('[data-legend=\"target\"]').click()")
    x, y = scope_x(info, 80)
    pointer(app, window, "hover", x - 3, y)
    pointer(app, window, "hover", x, y)
    now = scope_info(app, window)
    assert now["hoverLine"] and now["hover"]["frame"] == 80
    assert now["hover"]["time"] == "10:40:00"
    assert now["hover"]["curves"] == ["raw", "rendered", "deflick"]  # not the hidden one
    assert "4.00" in now["hover"]["text"]
    pointer(app, window, "hover", 5, 5)
    now = scope_info(app, window)
    assert now["hover"] is None and now["hoverLine"] is False
    window.close()


def test_scope_with_no_folder_draws_only_the_grid_and_axis_ticks():
    app, window = open_window(state_of(None), (1600, 1000))
    info = scope_info(app, window)
    assert info["axis"] == ["12 EV", "6", "0"]
    assert info["curves"] == [] and info["keys"] == [] and info["playhead"] is None
    assert info["stripes"] == 0 and info["over"] == 0 and info["ticks"] == []
    calls: list = []
    window.set_frame = lambda n: calls.append(n)
    x, y = info["plotL"] + info["plotW"] / 2, info["plotT"] + info["plotH"] / 2
    pointer(app, window, "press", x, y)
    pointer(app, window, "release", x, y)
    evaluate(app, window, "document.querySelector('[data-legend=\"raw\"]').click()")
    wait(app, 0.3)
    after = scope_info(app, window)
    assert calls == [] and after["hover"] is None
    assert {e["id"]: e["opacity"] for e in after["legend"]}["raw"] == "1"
    window.close()


@pytest.mark.parametrize("frame", [100, SCOPE_COUNT - 1])
def test_log_follow_is_on_when_the_window_opens_on_a_later_frame(frame):
    app, window = open_window(scope_state(frame), (1600, 1000))
    wait(app, 0.6)
    info = scope_info(app, window)
    assert info["follow"] == "on" and info["current"] == str(frame) and info["inView"]
    assert evaluate(app, window, "document.querySelector('[data-back]') === null") is True
    window.close()


def test_scope_last_tick_stays_inside_the_screen():
    app, window = open_window(scope_state(30), (1600, 1000))
    tick = scope_info(app, window)["lastTick"]
    assert tick["right"] <= tick["scopeRight"] - 4
    window.close()


def test_scope_drag_ends_with_the_first_state_even_when_the_frame_is_clamped():
    app, window = open_window(scope_state(30), (1600, 1000))
    window.session.on_change = None
    info = scope_info(app, window)
    window.set_frame = lambda n: None
    x, y = scope_x(info, 120)
    pointer(app, window, "press", x, y)
    pointer(app, window, "release", x, y)
    assert scope_info(app, window)["current"] == "120"
    push(app, window, scope_state(150))  # answers the press; the release request follows
    # a clamped frame never matches the released one: the drag ends 500 ms after the release
    wait(app, 0.8)
    assert scope_info(app, window)["current"] == "150"
    # a clamp back to the frame shown before the press ends the drag too
    x, y = scope_x(info, 60)
    pointer(app, window, "press", x, y)
    pointer(app, window, "release", x, y)
    assert scope_info(app, window)["current"] == "60"
    push(app, window, scope_state(150))
    wait(app, 0.8)
    assert scope_info(app, window)["current"] == "150"
    window.close()


def test_a_real_page_down_after_clicking_a_log_row_pauses_the_log_follow():
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, window = open_window(scope_state(100), (1600, 1000))
    window.set_frame = lambda n: None
    wait(app, 0.6)
    assert scope_info(app, window)["follow"] == "on"
    box = js_json(
        app,
        window,
        "(() => { const r = document.querySelector('.lrow[data-frame=\"95\"]')"
        ".getBoundingClientRect(); return { x: r.left + 40, y: r.top + r.height / 2 }; })()",
    )
    pointer(app, window, "press", box["x"], box["y"])
    pointer(app, window, "release", box["x"], box["y"])
    wait(app, 0.4)
    target = window.view.focusProxy() or window.view
    QTest.keyClick(target, Qt.Key.Key_PageDown)
    wait(app, 0.5)
    assert scope_info(app, window)["follow"] == "paused"
    window.close()


def test_scope_hover_clears_when_the_table_shrinks_and_legend_resets_with_the_folder():
    app, window = open_window(scope_state(30), (1600, 1000))
    info = scope_info(app, window)
    x, y = scope_x(info, 150)
    pointer(app, window, "hover", x - 3, y)
    pointer(app, window, "hover", x, y)
    assert scope_info(app, window)["hover"]["frame"] == 150
    evaluate(app, window, "document.querySelector('[data-legend=\"raw\"]').click()")
    push(app, window, scope_state(30, count=100))
    now = scope_info(app, window)
    assert now["hover"] is None and now["hoverLine"] is False
    assert {e["id"]: e["opacity"] for e in now["legend"]}["raw"] == "0.4"
    push(app, window, state_of(None))
    assert {e["id"]: e["opacity"] for e in scope_info(app, window)["legend"]}["raw"] == "1"
    push(app, window, scope_state(30))
    now = scope_info(app, window)
    assert "raw" in now["curves"] and {e["id"]: e["opacity"] for e in now["legend"]}["raw"] == "1"
    window.close()


def test_space_on_a_focused_diamond_jumps_and_keeps_the_log_following():
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, window = open_window(scope_state(30), (1600, 1000))
    calls: list = []

    def jump(n):
        calls.append(n)
        window.state_changed.emit(scope_state(n))

    window.set_frame = jump

    box = js_json(
        app,
        window,
        "(() => { const r = document.querySelector('[data-keyframe=\"100\"]')"
        ".getBoundingClientRect();"
        " return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()",
    )
    pointer(app, window, "press", box["x"], box["y"])
    pointer(app, window, "release", box["x"], box["y"])
    wait(app, 0.4)
    assert calls == [100]
    evaluate(app, window, "document.querySelector('[data-keyframe=\"100\"]').focus()")
    window.state_changed.emit(scope_state(30))
    wait(app, 0.4)
    assert scope_info(app, window)["current"] == "30"
    QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Space)
    wait(app, 0.5)
    info = scope_info(app, window)
    assert calls == [100, 100] and info["current"] == "100" and info["follow"] == "on"
    window.close()


def test_log_follow_survives_a_resize_and_a_frame_near_either_end():
    app, window = open_window(scope_state(100), (1600, 1000))
    wait(app, 0.5)
    window.resize(1500, 900)
    wait(app, 0.6)
    assert scope_info(app, window)["follow"] == "on"
    for frame in (0, 1, SCOPE_COUNT - 1, SCOPE_COUNT - 2, 100):
        push(app, window, scope_state(frame))
        info = scope_info(app, window)
        assert info["follow"] == "on" and info["current"] == str(frame) and info["inView"]
    window.close()


# The monitor, the source keys, the readout and the transport (UI-R5, UI-R22, UI-AC8, UI-AC15).
def monitor_state(
    tmp_path, frame=2, *, source="browse", image=None, size=None, steps=(1,), **extra
):
    """A pushed state with a 6-frame table; `image` is a file the monitor shows."""
    from datetime import datetime

    from lapse.ui_state import MonitorInput, TableBase, build_table

    p = Project(footage=Path("footage"), clip_range=(1, 4))
    for name, value in extra.pop("export", {}).items():
        setattr(p.export, name, value)
    for step in steps:
        p.workflow.complete(step)
    count = 6
    base = TableBase(
        list(range(count)),
        [f"DSC{i:04d}.ARW" for i in range(count)],
        [datetime(2026, 1, 1, 17, 2, 5 + i) for i in range(count)],
        [0.004] * count,
        [8.0] * count,
        [100.0] * count,
        [None] * count,
        [0.1] * count,
        [False] * count,
        [[] for _ in range(count)],
        [True] * count,
    )
    available = extra.pop("available", {"browse": True, "visual": True, "deflick": True})
    url = None if image is None else image.as_uri()
    return build_state(
        p,
        CONFIGURED,
        name="p",
        frame_count=count,
        frame=frame,
        table=build_table(base),
        monitor=MonitorInput(source, available, url, size, **extra),
        **TOOLS,
    )


def write_photo(path: Path, size: tuple[int, int], color=(200, 90, 40)) -> Path:
    from PIL import Image

    Image.new("RGB", size, color).save(path, quality=95)
    return path


MONITOR_INFO = (
    "(() => { const q = (s) => document.querySelector(s); const box = (e) => { const r ="
    " e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };"
    " const img = q('[data-image]'); const tl = q('[data-overlay=tl]');"
    " const bl = q('[data-overlay=bl]'); const label = q('[data-output]');"
    " return { screen: box(q('[data-screen]')), img: img === null ? null : box(img),"
    " natural: img === null ? null : [img.naturalWidth, img.naturalHeight],"
    " imgCount: document.querySelectorAll('.glass-screen img').length,"
    " background: getComputedStyle(q('[data-screen]')).backgroundColor,"
    " tl: tl === null ? null : tl.innerText, bl: bl === null ? null : bl.innerText,"
    " stale: q('[data-stale]') === null ? null : q('[data-stale]').textContent,"
    " crops: Array.from(document.querySelectorAll('[data-crop]')).map(e => [e.dataset.crop,"
    " ...box(e)]), photo: q('[data-photo]') === null ? null : box(q('[data-photo]')),"
    " output: label === null ? null : label.textContent,"
    " missing: q('[data-missing]') === null ? null : q('[data-missing]').innerText,"
    " reason: q('[data-reason]') === null ? null : q('[data-reason]').textContent }; })()"
)


def monitor_info(app, window):
    return js_json(app, window, MONITOR_INFO)


@pytest.mark.parametrize("size", [(300, 200), (200, 300), (1920, 1080), (200, 200)])
def test_the_monitor_shows_the_photo_whole_in_its_own_ratio_on_black(tmp_path, size):
    photo = write_photo(tmp_path / "a.jpg", size)
    app, window = open_window(monitor_state(tmp_path, image=photo, size=size), (1600, 1000))
    wait(app, 0.5)
    info = monitor_info(app, window)
    sx0, sy0, sx1, sy1 = info["screen"]
    ix0, iy0, ix1, iy1 = info["img"]
    assert info["natural"] == list(size)
    assert ix0 >= sx0 - 0.5 and iy0 >= sy0 - 0.5 and ix1 <= sx1 + 0.5 and iy1 <= sy1 + 0.5
    assert abs((ix1 - ix0) - (iy1 - iy0) * size[0] / size[1]) <= 1
    # as large as fits: it touches the screen on one axis, the rest is the black screen
    assert abs((ix1 - ix0) - (sx1 - sx0)) <= 1 or abs((iy1 - iy0) - (sy1 - sy0)) <= 1
    assert info["background"] == "rgb(6, 8, 7)"
    window.close()


def test_the_monitor_overlays_the_source_frame_exposure_and_the_stale_line(tmp_path):
    photo = write_photo(tmp_path / "a.jpg", (300, 200))
    app, window = open_window(
        monitor_state(tmp_path, 2, source="visual", image=photo, size=(300, 200)), (1600, 1000)
    )
    info = monitor_info(app, window)
    assert "视觉预览" in info["tl"] and "帧 0002" in info["tl"] and info["stale"] is None
    assert info["bl"] == "1/250 · f/8 · ISO 100"
    assert info["imgCount"] == 1
    stale = monitor_state(
        tmp_path, 2, source="visual", image=photo, size=(300, 200), steps=(1, 4, 5)
    )
    stale["project"]["monitor"]["stale"] = True
    push(app, window, stale)
    assert monitor_info(app, window)["stale"] == "过期 · 需要重跑"
    window.close()


def test_the_output_range_is_two_amber_lines_and_a_label_only_when_the_ratio_differs(tmp_path):
    cases = [
        ((300, 200), ("auto", 0.5), "16:9 输出", "y"),
        ((200, 300), ("auto", 0.5), "9:16 输出", "x"),
        *(((300, 200), ("9:16", position), "9:16 输出", "x") for position in (0, 1)),  # at an end
        *(((200, 300), ("1:1", position), "1:1 输出", "y") for position in (0, 1)),
    ]
    for size, (aspect, position), label, axis in cases:
        photo = write_photo(tmp_path / "a.jpg", size)
        state = monitor_state(
            tmp_path, image=photo, size=size, export={"aspect": aspect, "crop_position": position}
        )
        app, window = open_window(state, (1600, 1000))
        info = monitor_info(app, window)
        assert info["output"] == label and len(info["crops"]) == 2
        px0, py0, px1, py1 = info["photo"]
        for _name, x0, y0, x1, y1 in info["crops"]:
            inside = px0 - 1 <= x0 and x1 <= px1 + 1 and py0 - 1 <= y0 and y1 <= py1 + 1
            assert inside
            if axis == "y":  # thin horizontal lines across the photo
                assert abs((x1 - x0) - (px1 - px0)) <= 1 and y1 - y0 <= 2
            else:
                assert abs((y1 - y0) - (py1 - py0)) <= 1 and x1 - x0 <= 2
        window.close()
    photo = write_photo(tmp_path / "b.jpg", (1920, 1080))
    app, window = open_window(monitor_state(tmp_path, image=photo, size=(1920, 1080)))
    info = monitor_info(app, window)
    assert info["crops"] == [] and info["output"] is None
    window.close()


def test_a_missing_image_shows_unmade_and_the_reason_and_no_picture(tmp_path):
    state = monitor_state(
        tmp_path, source="deflick", available={"browse": True, "visual": True, "deflick": False}
    )
    app, window = open_window(state, (1600, 1000))
    info = monitor_info(app, window)
    assert "未生成" in info["missing"] and info["reason"] == "视觉去闪还没有执行。"
    assert info["imgCount"] == 0 and info["tl"] is None and info["output"] is None
    window.close()


SOURCE_KEYS = (
    "Array.from(document.querySelectorAll('[data-source]')).map(e => ({ id: e.dataset.source,"
    " on: e.classList.contains('on'), checked: e.getAttribute('aria-checked'),"
    " lamp: getComputedStyle(e.querySelector('.lamp')).backgroundColor,"
    " sub: e.querySelector('.ssub').textContent,"
    " subColor: getComputedStyle(e.querySelector('.ssub')).color,"
    " disabled: e.getAttribute('aria-disabled'), left: e.getBoundingClientRect().left }))"
)


def test_the_source_keys_show_the_current_one_pressed_and_each_state_word(tmp_path):
    state = monitor_state(
        tmp_path, source="visual", available={"browse": True, "visual": True, "deflick": False}
    )
    app, window = open_window(state, (1600, 1000))
    keys = js_json(app, window, SOURCE_KEYS)
    assert [k["id"] for k in keys] == ["browse", "visual", "deflick"]
    assert [k["on"] for k in keys] == [False, True, False]
    assert [k["checked"] for k in keys] == ["false", "true", "false"]
    assert [k["sub"] for k in keys] == ["", "", "未生成"]
    assert keys[1]["lamp"] != keys[0]["lamp"] and {k["disabled"] for k in keys} == {"false"}
    calls: list = []
    window.set_source = calls.append
    evaluate(app, window, "document.querySelector('[data-source=deflick]').click()")
    wait(app, 0.4)
    assert calls == ["deflick"]
    stale = monitor_state(tmp_path, source="browse", steps=(1, 4, 5))
    stale["project"]["sources"][1]["state"] = "过期"
    push(app, window, stale)
    keys = js_json(app, window, SOURCE_KEYS)
    assert keys[1]["sub"] == "过期"
    amber = evaluate(
        app, window, "document.querySelector('[data-source=visual] .ssub').dataset.amber"
    )
    assert amber == "true"
    window.close()


TRANSPORT_KEYS = (
    "Array.from(document.querySelectorAll('[data-transport]')).map(e => [e.dataset.transport,"
    " e.getAttribute('aria-disabled'), e.getAttribute('aria-pressed'), e.textContent])"
)


def test_the_readout_and_the_transport_follow_the_state(tmp_path):
    state = monitor_state(tmp_path, 2, fps=30, playing=True)
    app, window = open_window(state, (1600, 1000))
    clock = evaluate(app, window, "document.querySelector('[data-clock]').textContent")
    assert clock == "00:00:01"  # frame 2 is the second frame of the clip range (1, 4) at 30 fps
    lines = js_json(
        app,
        window,
        "Array.from(document.querySelectorAll('[data-readout]')).map(e => e.textContent)",
    )
    assert lines == ["0002 / 0005", "1/250 · f/8 · ISO 100", "17:02:07"]
    frame = evaluate(app, window, "document.querySelector('.readout').innerText")
    assert "帧" in frame and "曝光" in frame
    keys = js_json(
        app,
        window,
        TRANSPORT_KEYS,
    )
    by = {k[0]: k for k in keys}
    for name in ("previous", "play", "next", "fps-24", "fps-25", "fps-30"):
        assert by[name][1] == "false", name
    for name in ("add_key", "remove_key"):
        assert by[name][1] == "true", name
    assert by["fps-30"][2] == "true" and by["fps-25"][2] == "false" and by["fps-24"][2] == "false"
    assert by["play"][2] == "true" and "暂停" in by["play"][3]
    push(app, window, monitor_state(tmp_path, 2, fps=24))
    keys = {
        k[0]: k
        for k in js_json(
            app,
            window,
            TRANSPORT_KEYS,
        )
    }
    assert keys["fps-24"][2] == "true" and "播放" in keys["play"][3]
    calls: list = []
    window.step_frame = lambda d: calls.append(("step", d))
    window.toggle_play = lambda: calls.append("play")
    window.set_fps = lambda n: calls.append(("fps", n))
    for name in ("previous", "next", "play", "fps-30", "add_key", "remove_key"):
        evaluate(app, window, f"document.querySelector('[data-transport={name}]').click()")
    wait(app, 0.4)
    assert calls == [("step", -1), ("step", 1), "play", ("fps", 30)]
    window.close()


# Real sessions: the window, the bridge, the timer and real key presses.
CLOCK_INFO = (
    "(() => { const c = document.querySelector('[data-clock]');"
    " const s = document.querySelector('[data-readout=shoot]');"
    " const f = document.querySelector('[data-readout=frame]');"
    " const e = document.querySelector('[data-readout=exposure]');"
    " return { clock: c.textContent, live: c.dataset.live,"
    " shoot: s === null ? null : s.textContent, frame: f === null ? null : f.textContent,"
    " exposure: e === null ? null : e.textContent }; })()"
)


def test_the_clock_shows_the_film_time_dim_outside_the_range_and_the_shooting_row(tmp_path):
    state = monitor_state(tmp_path, 2)
    app, window = open_window(state, (1600, 1000))
    got = js_json(app, window, CLOCK_INFO)
    assert got["clock"] == "00:00:01" and got["live"] == "true"
    assert got["shoot"] == "17:02:07"
    window.close()

    outside = monitor_state(tmp_path, 0)  # before the clip range (1, 4)
    assert outside["project"]["readout"]["clock"] == "--:--:--"
    app, window = open_window(outside, (1600, 1000))
    got = js_json(app, window, CLOCK_INFO)
    assert got["clock"] == "--:--:--" and got["live"] == "false"
    assert got["shoot"] == "17:02:05"
    window.close()

    older = monitor_state(tmp_path, 2)
    for key in ("clock_dim", "shoot", "shoot_value"):
        del older["project"]["readout"][key]
    app, window = open_window(older, (1600, 1000))
    got = js_json(app, window, CLOCK_INFO)
    assert got["frame"] == "0002 / 0005" and got["exposure"] == "1/250 · f/8 · ISO 100"
    assert got["shoot"] == "--"
    window.close()


def real_window(tmp_path, count=60, clip=None, size=(1600, 1000), photo_size=(300, 200)):
    from PySide6.QtWidgets import QApplication

    from lapse import guard
    from lapse.app import MainWindow
    from lapse.project import create, save

    footage = tmp_path / "footage"
    footage.mkdir()
    project_dir = footage / ".lapse"
    guard.init([footage])
    created = create(project_dir, footage)
    if clip is not None:
        created.clip_range = clip
        save(project_dir, created)
    browse = project_dir / "cache" / "browse"
    browse.mkdir(parents=True, exist_ok=True)
    lines = ["index,file,capture_time,shutter_s,aperture,iso,program,model,lum_ev"]
    for n in range(count):
        (footage / f"F{n}.ARW").write_bytes(b"")
        write_photo(browse / f"F{n}.jpg", photo_size, (n * 4 % 256, 80, 120))
        stamp = f"2026-01-01T10:{n // 60:02d}:{n % 60:02d}.000"
        lines.append(f"{n},F{n}.ARW,{stamp},0.01,8.0,100,,,{-0.5 + n / 100}")
    (project_dir / "cache" / "frames.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    OPENED.append(window)
    window.setMinimumSize(0, 0)
    window.resize(*size)
    assert window.session.open_dir(project_dir)
    window.refresh()
    window.show()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if evaluate(app, window, "document.querySelectorAll('[data-step]').length") == 7:
            break
        wait(app, 0.2)
    wait(app, 0.5)
    return app, window


def real_info(app, window) -> dict:
    return js_json(
        app,
        window,
        "(() => ({ follow: document.querySelector('.log .rows').dataset.follow,"
        " current: (document.querySelector('.lrow[data-current=true]')"
        " || {dataset: {}}).dataset.frame,"
        " play: document.querySelector('[data-transport=play]').getAttribute('aria-pressed'),"
        " active: document.activeElement === document.body,"
        " clock: document.querySelector('[data-clock]').textContent,"
        " tag: (document.querySelector('[data-tag]') || {}).textContent }))()",
    )


def key(window, which) -> None:
    from PySide6.QtTest import QTest

    QTest.keyClick(window.view.focusProxy() or window.view, which)


def test_real_space_plays_and_pauses_and_the_arrows_step_one_frame_without_pausing_follow(tmp_path):
    from PySide6.QtCore import Qt

    app, window = real_window(tmp_path)
    window.session.set_fps(30)
    window.session.set_frame(10)
    wait(app, 0.5)
    assert real_info(app, window)["follow"] == "on" and real_info(app, window)["current"] == "10"
    key(window, Qt.Key.Key_Space)
    wait(app, 0.5)
    info = real_info(app, window)
    assert info["play"] == "true" and window.session.playing and info["follow"] == "on"
    assert int(info["current"]) > 10
    key(window, Qt.Key.Key_Space)
    wait(app, 0.4)
    info = real_info(app, window)
    stopped = int(info["current"])
    assert info["play"] == "false" and not window.session.playing and info["follow"] == "on"
    wait(app, 0.4)
    assert real_info(app, window)["current"] == str(stopped)
    key(window, Qt.Key.Key_Right)
    wait(app, 0.4)
    assert real_info(app, window)["current"] == str(stopped + 1)
    key(window, Qt.Key.Key_Left)
    key(window, Qt.Key.Key_Left)
    wait(app, 0.5)
    info = real_info(app, window)
    assert info["current"] == str(stopped - 1) and info["follow"] == "on"
    assert not window.session.playing
    window.close()


def test_real_scroll_keys_and_the_wheel_still_pause_the_log_follow(tmp_path):
    from PySide6.QtCore import Qt

    app, window = real_window(tmp_path, count=2000)
    window.session.set_frame(1000)
    wait(app, 0.6)
    assert real_info(app, window)["follow"] == "on"
    box = js_json(
        app,
        window,
        "(() => { const r = document.querySelector('.lrow[data-frame=\"1000\"]')"
        ".getBoundingClientRect(); return { x: r.left + 40, y: r.top + r.height / 2 }; })()",
    )
    pointer(app, window, "press", box["x"], box["y"])
    pointer(app, window, "release", box["x"], box["y"])
    wait(app, 0.4)
    assert real_info(app, window)["follow"] == "on"
    key(window, Qt.Key.Key_PageDown)
    wait(app, 0.5)
    assert real_info(app, window)["follow"] == "paused"
    window.session.set_frame(1010)
    wait(app, 0.5)
    assert real_info(app, window)["follow"] == "on"
    key(window, Qt.Key.Key_Down)
    wait(app, 0.5)
    assert real_info(app, window)["follow"] == "paused"
    window.session.set_frame(1020)
    wait(app, 0.5)
    scroll_like_a_user(app, window, f"{LOG}.scrollTop + 300")
    assert real_info(app, window)["follow"] == "paused"
    window.close()


def test_real_space_on_a_button_presses_it_and_keys_typed_in_an_input_are_ignored(tmp_path):
    from PySide6.QtCore import Qt

    app, window = real_window(tmp_path)
    window.session.set_frame(5)
    wait(app, 0.4)
    evaluate(app, window, "document.querySelector('[data-transport=next]').focus()")
    key(window, Qt.Key.Key_Space)
    wait(app, 0.5)
    info = real_info(app, window)
    assert info["current"] == "6" and not window.session.playing and info["follow"] == "on"
    evaluate(
        app,
        window,
        "(() => { const i = document.createElement('input'); i.id = 'probe';"
        " document.body.appendChild(i); i.focus(); })()",
    )
    for which in (Qt.Key.Key_Space, Qt.Key.Key_Right, Qt.Key.Key_Left):
        key(window, which)
    wait(app, 0.5)
    assert real_info(app, window)["current"] == "6" and not window.session.playing
    assert evaluate(app, window, "document.getElementById('probe').value") == " "
    window.close()


def test_real_modifier_keys_do_not_play_or_step(tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, window = real_window(tmp_path)
    window.session.set_frame(5)
    wait(app, 0.4)
    target = window.view.focusProxy() or window.view
    QTest.keyClick(target, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(target, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
    wait(app, 0.5)
    assert real_info(app, window)["current"] == "5" and not window.session.playing
    window.close()


def test_real_playback_steps_by_one_stops_at_the_clip_end_and_restarts_from_its_start(tmp_path):
    app, window = real_window(tmp_path, clip=(10, 20))
    session = window.session
    assert session.set_fps(30) and session.set_frame(16)
    wait(app, 0.4)
    seen: list[int] = []
    inner = session.on_change

    def record():
        seen.append(session.frame)
        inner()

    session.on_change = record
    window.toggle_play()
    for _ in range(40):
        wait(app, 0.1)
        window.refresh()  # a state push in the middle of the play changes nothing
        if not session.playing:
            break
    assert seen[0] == 16 and 20 in seen
    steps = [b - a for a, b in zip(seen, seen[1:], strict=False) if b != a]
    assert steps and set(steps) == {1}
    assert not session.playing and session.frame == 20
    wait(app, 0.4)
    assert real_info(app, window)["play"] == "false" and real_info(app, window)["current"] == "20"
    seen.clear()
    window.toggle_play()
    wait(app, 0.15)
    assert seen[0] == 10  # restarts from the clip's first frame
    window.toggle_play()
    assert not session.playing
    window.close()


def test_real_source_key_press_moves_the_pressed_key_and_the_frame_follows_the_log(tmp_path):
    app, window = real_window(tmp_path)
    evaluate(app, window, "document.querySelector('[data-source=visual]').click()")
    wait(app, 0.5)
    keys = js_json(app, window, SOURCE_KEYS)
    assert [k["on"] for k in keys] == [False, True, False]
    assert [k["sub"] for k in keys] == ["", "未生成", "未生成"]
    info = monitor_info(app, window)
    assert "未生成" in info["missing"] and info["imgCount"] == 0
    evaluate(app, window, "document.querySelector('[data-source=browse]').click()")
    wait(app, 0.6)
    info = monitor_info(app, window)
    assert info["imgCount"] == 1 and info["natural"] == [300, 200]
    window.session.set_frame(7)
    wait(app, 0.5)
    state = real_info(app, window)
    assert state["current"] == "7" and "帧 0007" in state["tag"]
    assert state["clock"] == "00:00:07"  # no clip range: the table's first frame (0) counts as 0
    window.close()


# The notice bar and the hover tips (UI-R11, UI-R12, UI-AC13, UI-AC21).
AMBER = "rgb(255, 184, 77)"
NOTICE = {"title": "没有载入", "text": "这个文件夹正被 命令行 使用（进程 4242）"}


def center_of(app, window, selector: str) -> tuple[float, float]:
    left, top, width, height = js_json(
        app,
        window,
        f"(() => {{ const e = document.querySelector({json.dumps(selector)});"
        " const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()",
    )
    return left + width / 2, top + height / 2


def move_to(app, window, selector: str) -> None:
    x, y = center_of(app, window, selector)
    pointer(app, window, "hover", x - 3, y)
    pointer(app, window, "hover", x, y)


def click_on(app, window, selector: str) -> None:
    x, y = center_of(app, window, selector)
    pointer(app, window, "press", x, y)
    pointer(app, window, "release", x, y)
    wait(app, 0.3)


NOTICE_INFO = (
    "(() => { const all = document.querySelectorAll('.notice'); const n = all[0];"
    " if (n === undefined) return {count: 0};"
    " const box = (e) => { const r = e.getBoundingClientRect();"
    " return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; };"
    " const title = n.querySelector('.title'); const text = n.querySelector('.text');"
    " const screen = document.querySelector('[data-screen]');"
    " const cs = getComputedStyle(n);"
    " return { count: all.length, inMonitor: n.closest('[data-section=monitor]') !== null,"
    " inLog: document.querySelector('[data-section=log] .notice') !== null,"
    " inScope: document.querySelector('[data-section=scope] .notice') !== null,"
    " inScreen: n.parentElement === screen, notice: box(n), screen: box(screen),"
    " title: title.textContent, titleColor: getComputedStyle(title).color,"
    " titleSize: getComputedStyle(title).fontSize, titleWeight: getComputedStyle(title).fontWeight,"
    " text: text.textContent, textColor: getComputedStyle(text).color,"
    " background: cs.backgroundColor, shadow: cs.boxShadow,"
    " overflows: n.scrollWidth > n.clientWidth + 1, textBox: box(text),"
    " close: box(n.querySelector('.close')), closeText: n.querySelector('.close').textContent,"
    " role: n.getAttribute('role'),"
    " standby: document.querySelector('.standby') !== null,"
    " photo: document.querySelector('[data-image]') !== null }; })()"
)


def test_notice_is_one_component_in_the_monitor_over_standby_and_over_the_photo(tmp_path):
    app, window = open_window(build_state(None, CONFIGURED, notice=NOTICE, **TOOLS))
    info = js_json(app, window, NOTICE_INFO)
    assert info["count"] == 1 and info["inMonitor"] and info["inScreen"] and info["standby"]
    assert not info["inLog"] and not info["inScope"] and info["role"] == "alert"
    assert info["title"] == "没有载入" and info["text"] == NOTICE["text"]
    assert (
        info["titleColor"] == AMBER and info["titleSize"] == "13px" and info["titleWeight"] == "600"
    )
    assert info["textColor"] == "rgb(242, 223, 192)" and info["background"] == "rgb(28, 21, 8)"
    assert "rgb(255, 184, 77)" in info["shadow"] and info["closeText"] == "关闭"
    notice, screen = info["notice"], info["screen"]
    assert notice["l"] - screen["l"] == pytest.approx(12, abs=1)
    assert screen["r"] - notice["r"] == pytest.approx(12, abs=1)
    assert notice["t"] - screen["t"] == pytest.approx(12, abs=1)
    assert notice["h"] >= 43.5
    photo = write_photo(tmp_path / "a.jpg", (300, 200))
    long = {"title": "没有载入", "text": "很长的一句话。" * 30 + "x" * 20}
    assert len(long["text"]) >= 200
    state = monitor_state(tmp_path, image=photo, size=(300, 200))
    state["notice"] = long
    push(app, window, state)
    wait(app, 0.4)
    info = js_json(app, window, NOTICE_INFO)
    assert info["count"] == 1 and info["photo"] and not info["standby"]
    assert info["inMonitor"] and not info["inLog"] and not info["inScope"]
    notice, screen = info["notice"], info["screen"]
    assert notice["l"] >= screen["l"] and notice["r"] <= screen["r"] + 0.5
    assert not info["overflows"] and info["textBox"]["r"] <= notice["r"]
    assert info["close"]["r"] <= notice["r"] and info["textBox"]["h"] > 30  # it wrapped
    assert notice["h"] > 44 and notice["b"] <= screen["b"]
    window.close()


def test_notice_close_key_dismisses_with_a_real_click_and_has_a_tip():
    app, window = open_window(build_state(None, CONFIGURED, notice=NOTICE, **TOOLS))
    calls: list = []
    window.dismiss_notice = lambda: calls.append("dismiss")
    move_to(app, window, ".notice .close")
    wait(app, 0.7)
    shown = js_json(app, window, TIP_INFO)
    assert shown is not None and shown["what"] == "关闭提示" and shown["state"]
    click_on(app, window, ".notice .close")
    assert calls == ["dismiss"]
    push(app, window, build_state(None, CONFIGURED, **TOOLS))
    assert evaluate(app, window, "document.querySelector('.notice') === null")
    window.close()


TIP_INFO = (
    "(() => { const all = document.querySelectorAll('.tip'); const t = all[0];"
    " if (t === undefined) return null;"
    " const s = t.querySelector('.state'); const n = t.querySelector('.nib');"
    " const box = (e) => { const r = e.getBoundingClientRect();"
    " return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; };"
    " const cs = getComputedStyle(t);"
    " return { count: all.length, inLayer: t.parentElement.className === 'layer',"
    " inSection: t.closest('[data-section], .scr, [data-panel]') !== null,"
    " what: t.querySelector('.what').textContent, state: s === null ? null : s.textContent,"
    " stateColor: s === null ? null : getComputedStyle(s).color,"
    " stateFont: s === null ? null : getComputedStyle(s).fontFamily,"
    " stateSize: s === null ? null : getComputedStyle(s).fontSize,"
    " stateAlert: s === null ? null : s.dataset.alert,"
    " nib: n === null ? null : box(n), nibBottom: getComputedStyle(n).bottom,"
    " nibTop: getComputedStyle(n).top, nibShadow: getComputedStyle(n).boxShadow,"
    " nibTurn: getComputedStyle(n).transform, nibBackground: getComputedStyle(n).backgroundColor,"
    " animation: cs.animationDuration, shadow: cs.boxShadow, background: cs.backgroundColor,"
    " radius: cs.borderRadius, padding: cs.padding, side: t.dataset.side, tip: box(t),"
    " win: [window.innerWidth, window.innerHeight] }; })()"
)


def tip_after(app, window, selector: str):
    """Hover ``selector`` with the real mouse: nothing before 500 ms, the tip's facts after."""
    move_to(app, window, selector)  # two moves of 150 ms: the pointer entered 300 ms ago
    assert evaluate(app, window, "document.querySelectorAll('.tip').length") == 0
    wait_for(app, lambda: evaluate(app, window, "document.querySelectorAll('.tip').length") == 1)
    wait(app, 0.2)  # the fade-in
    return js_json(app, window, TIP_INFO)


def leave(app, window) -> None:
    pointer(app, window, "hover", 3, 3)
    wait(app, 0.1)


def test_a_flow_key_tip_after_500_ms_with_a_pointer_an_amber_state_and_no_ring():
    p = project(1, 4)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])  # step 4 is stale
    app, window = open_window(state_of(p))
    shown = tip_after(app, window, '[data-step="4"]')
    assert shown["count"] == 1 and shown["inLayer"] and not shown["inSection"]
    assert shown["what"] == "读回关键帧的调色参数，在关键帧之间过渡，并自动平滑曝光"
    assert shown["state"] == "过期 · 关键帧有改动" and shown["stateAlert"] == "true"
    assert shown["stateColor"] == AMBER and shown["stateSize"] == "11px"
    assert "Plex Mono" in shown["stateFont"]
    assert shown["nib"] is not None and shown["nibTurn"] != "none"
    assert shown["nibBackground"] == shown["background"] == "rgb(34, 34, 31)"
    assert (
        shown["radius"] == "6px" and shown["padding"] == "10px 12px" and shown["tip"]["w"] <= 286.5
    )
    assert shown["animation"] == "0.12s" and shown["side"] == "below"
    assert "0.16" not in shown["shadow"]  # a key on the plate has no ring
    tip, nib = shown["tip"], shown["nib"]
    assert nib["t"] < tip["t"] and nib["l"] >= tip["l"] and nib["r"] <= tip["r"]
    key_x, _ = center_of(app, window, '[data-step="4"]')
    assert nib["l"] < key_x  # the pointer is near the key's left, not the box's right end
    leave(app, window)
    assert evaluate(app, window, "document.querySelectorAll('.tip').length") == 0
    shown = tip_after(app, window, '[data-step="1"]')
    assert shown["state"] == "已完成" and shown["stateAlert"] == "false"
    assert shown["stateColor"] != AMBER
    window.close()


@pytest.mark.parametrize(
    "selector", [".row.head span[data-col], .row.head span:nth-child(8)", "[data-legend=raw]"]
)
def test_a_log_column_head_and_a_legend_item_tip_have_the_thin_ring(tmp_path, selector):
    app, window = open_window(monitor_state(tmp_path))
    shown = tip_after(app, window, selector.split(", ")[-1])
    assert shown["count"] == 1 and shown["inLayer"] and not shown["inSection"]
    assert shown["state"] and shown["nib"] is not None and shown["animation"] == "0.12s"
    assert "rgba(255, 255, 255, 0.16)" in shown["shadow"]
    assert "rgba(255, 255, 255, 0.16)" in shown["nibShadow"]
    assert shown["stateColor"] in (AMBER, "rgba(242, 242, 238, 0.7)")
    leave(app, window)
    assert evaluate(app, window, "document.querySelectorAll('.tip').length") == 0
    window.close()


def test_a_source_key_tip_is_a_free_floating_box_and_leaves_with_the_pointer(tmp_path):
    app, window = open_window(monitor_state(tmp_path))
    shown = tip_after(app, window, "[data-source=visual]")
    assert shown["count"] == 1 and shown["inLayer"] and not shown["inSection"]
    assert shown["what"] and shown["state"]
    leave(app, window)
    assert evaluate(app, window, "document.querySelectorAll('.tip').length") == 0
    window.close()


def test_the_tip_stays_inside_the_window_and_flips_above_with_the_pointer_on_the_bottom_edge():
    app, window = open_window(state_of(project(1)), (1600, 1000))
    window.setMinimumSize(1, 1)  # lower than a user can make it: puts the key on the edge
    window.resize(1600, 420)
    wait(app, 0.6)
    evaluate(
        app,
        window,
        "document.querySelector('[data-transport=play]').scrollIntoView({block: 'end'})",
    )
    wait(app, 0.4)
    shown = tip_after(app, window, "[data-transport=play]")
    width, height = shown["win"]
    tip = shown["tip"]
    assert shown["side"] == "above" and shown["nibBottom"] == "-5px"
    assert tip["l"] >= 0 and tip["r"] <= width and tip["t"] >= 0 and tip["b"] <= height
    top = js_json(
        app,
        window,
        "document.querySelector('[data-transport=play]').getBoundingClientRect().top",
    )
    assert tip["b"] <= top and shown["nib"]["b"] > tip["b"] - 1
    leave(app, window)
    # a key at the right edge keeps the box inside the window
    evaluate(
        app, window, "window.scrollTo(0, 0); document.querySelector('.viewport').scrollTop = 0"
    )
    wait(app, 0.3)
    window.close()


def test_the_top_bar_lamp_tip_names_its_state_in_amber_when_missing():
    unconfigured = LightCraftConfig(None, None, ("LAPSE_LIGHTCRAFT_CLI",))
    app, window = open_window(build_state(project(1), unconfigured, name="p", ffmpeg=False))
    shown = tip_after(app, window, "[data-tool=lightcraft]")
    assert shown["state"].startswith("未配置") and shown["stateColor"] == AMBER
    assert "0.16" not in shown["shadow"]
    window.close()


def test_a_long_folder_name_is_cut_at_its_left_and_keeps_its_right_end():
    name = "前缀" + "长" * 102 + "-20260101-结尾0042"
    assert len(name) >= 120
    p = Project(footage=Path("/photos/2026") / name, clip_range=(0, 9))
    app, window = open_window(build_state(p, CONFIGURED, name=name, frame_count=10, **TOOLS))
    info = js_json(
        app,
        window,
        "(() => { const s = document.querySelector('.namescreen');"
        " const n = s.querySelector('.name'); const m = s.querySelector('.meta');"
        " const p = s.querySelector('.parent'); const css = getComputedStyle(n);"
        " const box = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.right]; };"
        " const text = n.firstChild; const at = (i) => { const r = document.createRange();"
        " r.setStart(text, i); r.setEnd(text, i + 1); const b = r.getBoundingClientRect();"
        " return [b.left, b.right]; };"
        " return { screen: box(s), name: box(n), meta: box(m), parent: box(p),"
        " direction: css.direction, overflow: css.textOverflow, hidden: css.overflowX,"
        " last: at(text.length - 2), first: at(1), text: n.textContent,"
        " narrow: n.scrollWidth > n.clientWidth }; })()",
    )
    assert info["direction"] == "rtl" and info["overflow"] == "ellipsis" and info["narrow"]
    assert info["name"][0] >= info["screen"][0] and info["name"][1] <= info["screen"][1]
    assert info["name"][1] <= info["meta"][0] + 0.5  # does not run under the caption
    assert info["name"][0] >= info["parent"][1] - 12  # nor under the parent path
    assert info["last"][1] <= info["name"][1] + 0.5 and info["last"][0] >= info["name"][0]
    assert info["first"][1] <= info["name"][0] + 0.5  # the left end is cut away
    assert info["text"].strip("‎") == name
    window.close()


@pytest.mark.parametrize("step", [1, 5])
def test_progress_ticks_and_played_frames_patch_the_page_and_end_equal_to_a_full_push(
    tmp_path, monkeypatch, step
):
    """Step 1 ticks arrive as `Session.metering` (done of total); step 5 still as a percent."""
    import lapse.app as app_module

    app, window = real_window(tmp_path, count=200)
    sent: list = []
    real = app_module.state_payload

    def record(held, state):
        text = real(held, state)
        sent.append(text)
        return text

    monkeypatch.setattr(app_module, "state_payload", record)
    mark = (
        "(() => { const all = document.querySelectorAll('.lrow, [data-curve]');"
        " all.forEach((e) => { e.__kept = true; }); return all.length; })()"
    )
    kept = (
        "(() => ({ all: document.querySelectorAll('.lrow, [data-curve]').length,"
        " kept: Array.from(document.querySelectorAll('.lrow, [data-curve]'))"
        ".filter(e => e.__kept).length,"
        " bar: (document.querySelector('[data-display] .figure') || {}).textContent }))()"
    )

    def tick(value):
        if step == 1:
            window.session.metering = (value, 200, None)
        else:
            window.session.percent = value

    window.session.running = step
    tick(20 if step == 1 else 10)
    window.refresh()
    if step != 1:
        click_on(app, window, f'[data-step="{step}"]')
    wait(app, 0.4)
    assert evaluate(app, window, mark) > 10
    for value in (22, 24, 80) if step == 1 else (11, 12, 40):
        tick(value)
        window.refresh()
        wait(app, 0.15)
        assert sent[-1].startswith('{"patch"') and len(sent[-1].encode()) < 3000
    got = js_json(app, window, kept)
    assert got["kept"] == got["all"] and got["bar"]
    assert got["bar"].startswith("80 / 200") if step == 1 else "40" in got["bar"]
    for frame in (3, 4, 5, 6):
        window.session.set_frame(frame)
        wait(app, 0.15)
        assert sent[-1].startswith('{"patch"')
    wait(app, 0.4)
    snapshot = "document.querySelector('[data-panel]').outerHTML"
    before = evaluate(app, window, snapshot)
    window._sent = None  # the same state once more, complete
    window.refresh()
    wait(app, 0.5)
    assert not sent[-1].startswith('{"patch"')
    after = evaluate(app, window, snapshot)
    assert before == after
    # the task ends: the state drops its running step and a full push corrects it
    window.session.running = window.session.percent = window.session.metering = None
    window.refresh()
    wait(app, 0.4)
    assert js_json(app, window, "document.querySelectorAll('[data-state=运行中]').length") == 0
    window.close()


def test_a_full_push_replaces_the_patched_page_when_another_folder_opens(tmp_path):
    app, window = open_window(monitor_state(tmp_path, 2))
    push(app, window, monitor_state(tmp_path, 3))
    push(app, window, monitor_state(tmp_path, 4))
    other = monitor_state(tmp_path, 1, steps=(1, 4))
    other["project"]["footage"] = "elsewhere"
    other["project"]["name"] = "other"
    push(app, window, other)
    again = open_window(other)
    facts = (
        "(() => ({ name: document.querySelector('.namescreen').innerText,"
        " keys: document.querySelector('[data-section=program]').innerText,"
        " frame: document.querySelector('[data-section=frame]').innerText,"
        " rows: document.querySelector('.log .rows').innerText }))()"
    )
    assert js_json(app, window, facts) == js_json(again[0], again[1], facts)
    again[1].close()
    window.close()


def test_a_mouse_click_on_a_source_or_rate_key_leaves_no_focus_and_space_plays(tmp_path):
    from PySide6.QtCore import Qt

    app, window = real_window(tmp_path)
    window.session.set_frame(5)
    wait(app, 0.4)
    for selector in ("[data-source=browse]", "[data-transport=fps-30]", "[data-source=visual]"):
        click_on(app, window, selector)
        assert evaluate(app, window, "document.activeElement === document.body")
        was = window.session.playing
        key(window, Qt.Key.Key_Space)
        wait_for(app, lambda was=was: window.session.playing is not was)
        assert window.session.playing is (not was)
        key(window, Qt.Key.Key_Space)
        wait_for(app, lambda was=was: window.session.playing is was)
        assert window.session.playing is was
    # reach a source key with Tab: Space presses that key and does not play
    window.session.set_source("browse")
    wait(app, 0.4)
    for _ in range(80):
        key(window, Qt.Key.Key_Tab)
        if evaluate(app, window, "document.activeElement.dataset.source") == "deflick":
            break
    assert evaluate(app, window, "document.activeElement.dataset.source") == "deflick"
    playing = window.session.playing
    key(window, Qt.Key.Key_Space)
    wait(app, 0.5)
    assert window.session.playing is playing
    assert evaluate(app, window, "document.activeElement.dataset.source") == "deflick"
    window.close()


# The key frame keys and the shortcuts 1 and 0 (KF-R2, KF-AC6, UI-R6, UI-R22), by real key input.
def record_keys(window) -> list[str]:
    calls: list[str] = []
    window.add_key = lambda: calls.append("add_key")
    window.remove_key = lambda: calls.append("remove_key")
    return calls


def transport_disabled(app, window, name: str) -> str:
    return evaluate(
        app,
        window,
        f"document.querySelector('[data-transport={name}]').getAttribute('aria-disabled')",
    )


def center(app, window, name: str) -> tuple[float, float]:
    box = js_json(
        app,
        window,
        f"(() => {{ const r = document.querySelector('[data-transport={name}]')"
        ".getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()",
    )
    return box[0], box[1]


def test_real_one_and_zero_call_add_and_remove_once_and_a_held_key_once(tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, window = real_window(tmp_path)
    window.session.set_frame(5)
    wait(app, 0.4)
    calls = record_keys(window)
    assert transport_disabled(app, window, "add_key") == "false"
    assert transport_disabled(app, window, "remove_key") == "true"
    key(window, Qt.Key.Key_1)
    wait(app, 0.4)
    assert calls == ["add_key"]
    key(window, Qt.Key.Key_0)  # the frame is not a key frame: 0 is disabled and sends nothing
    wait(app, 0.4)
    assert calls == ["add_key"]
    assert window.session.add_key()  # now a key frame
    window.refresh()
    wait(app, 0.5)
    assert transport_disabled(app, window, "remove_key") == "false"
    assert transport_disabled(app, window, "add_key") == "true"
    key(window, Qt.Key.Key_1)  # already a key frame: nothing
    key(window, Qt.Key.Key_0)
    wait(app, 0.4)
    assert calls == ["add_key", "remove_key"]
    # a held key: the first press counts, the auto-repeat presses after it do not
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    target = window.view.focusProxy() or window.view
    for repeat in (False, True, True, True):
        press = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_0,
            Qt.KeyboardModifier.NoModifier,
            "0",
            repeat,
        )
        QApplication.sendEvent(target, press)
    QTest.keyRelease(target, Qt.Key.Key_0)
    wait(app, 0.4)
    assert calls == ["add_key", "remove_key", "remove_key"]
    window.close()


def test_real_one_and_zero_ignore_modifiers_and_text_inputs(tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, window = real_window(tmp_path)
    window.session.set_frame(5)
    assert window.session.add_key()
    window.refresh()
    wait(app, 0.5)
    window.session.set_frame(6)
    wait(app, 0.4)
    calls = record_keys(window)
    target = window.view.focusProxy() or window.view
    for modifier in (
        Qt.KeyboardModifier.ControlModifier,
        Qt.KeyboardModifier.AltModifier,
        Qt.KeyboardModifier.MetaModifier,
    ):
        QTest.keyClick(target, Qt.Key.Key_1, modifier)
    window.session.set_frame(5)
    wait(app, 0.4)
    for modifier in (
        Qt.KeyboardModifier.ControlModifier,
        Qt.KeyboardModifier.AltModifier,
        Qt.KeyboardModifier.MetaModifier,
    ):
        QTest.keyClick(target, Qt.Key.Key_0, modifier)
    wait(app, 0.4)
    assert calls == []
    evaluate(
        app,
        window,
        "(() => { const i = document.createElement('input'); i.id = 'probe';"
        " document.body.appendChild(i); i.focus(); })()",
    )
    window.session.set_frame(6)
    wait(app, 0.4)
    key(window, Qt.Key.Key_1)
    key(window, Qt.Key.Key_0)
    wait(app, 0.4)
    assert calls == [] and evaluate(app, window, "document.getElementById('probe').value") == "10"
    window.close()


def test_real_one_and_zero_work_after_a_mouse_click_on_a_key(tmp_path):
    from PySide6.QtCore import Qt

    app, window = real_window(tmp_path)
    window.session.set_frame(5)
    wait(app, 0.4)
    calls = record_keys(window)
    window.toggle_play = lambda: None  # the click only gives the key the focus
    x, y = center(app, window, "play")
    pointer(app, window, "press", x, y)
    pointer(app, window, "release", x, y)
    wait(app, 0.4)
    key(window, Qt.Key.Key_1)
    wait(app, 0.4)
    assert calls == ["add_key"]
    # clicking the enabled add key calls the slot; the disabled remove key sends nothing
    for name in ("add_key", "remove_key"):
        x, y = center(app, window, name)
        pointer(app, window, "press", x, y)
        pointer(app, window, "release", x, y)
        wait(app, 0.4)
    assert calls == ["add_key", "add_key"]
    window.close()


def test_real_one_and_zero_leave_the_log_follow_alone(tmp_path):
    from PySide6.QtCore import Qt

    app, window = real_window(tmp_path, count=2000)
    window.session.set_frame(1000)
    wait(app, 0.6)
    calls = record_keys(window)
    assert real_info(app, window)["follow"] == "on"
    key(window, Qt.Key.Key_1)
    key(window, Qt.Key.Key_0)
    wait(app, 0.4)
    assert real_info(app, window)["follow"] == "on"
    scroll_like_a_user(app, window, f"{LOG}.scrollTop + 300")
    assert real_info(app, window)["follow"] == "paused"
    top = evaluate(app, window, f"{LOG}.scrollTop")
    key(window, Qt.Key.Key_1)
    key(window, Qt.Key.Key_0)
    wait(app, 0.4)
    assert real_info(app, window)["follow"] == "paused"
    assert evaluate(app, window, f"{LOG}.scrollTop") == top
    assert calls  # the shortcuts did reach the bridge
    window.close()


def test_a_disabled_key_sends_nothing_by_click_or_shortcut_and_space_still_plays(tmp_path):
    from PySide6.QtCore import Qt

    app, window = real_window(tmp_path)
    window.session.set_frame(5)
    window.session.running = 3  # a step is running: both keys are disabled
    window.refresh()
    wait(app, 0.5)
    calls = record_keys(window)
    assert transport_disabled(app, window, "add_key") == "true"
    assert transport_disabled(app, window, "remove_key") == "true"
    key(window, Qt.Key.Key_1)
    key(window, Qt.Key.Key_0)
    evaluate(app, window, "document.querySelector('[data-transport=add_key]').click()")
    evaluate(app, window, "document.querySelector('[data-transport=remove_key]').click()")
    wait(app, 0.5)
    assert calls == []
    window.session.running = None
    window.refresh()
    wait(app, 0.4)
    key(window, Qt.Key.Key_Space)
    wait(app, 0.4)
    assert window.session.playing
    window.close()


def test_the_hovered_key_marker_scales_to_1_35_and_keeps_a_16_px_box(tmp_path):
    app, window = real_window(tmp_path)
    window.session.set_frame(10)
    assert window.session.add_key()
    window.refresh()
    wait(app, 0.6)
    selector = "document.querySelector('.scope .keymark')"
    still = evaluate(app, window, f"getComputedStyle({selector}).transform")
    assert still in ("none", "matrix(1, 0, 0, 1, 0, 0)")
    box = js_json(
        app,
        window,
        f"(() => {{ const r = {selector}.getBoundingClientRect();"
        " return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()",
    )
    pointer(app, window, "hover", box["x"], box["y"])
    wait(app, 0.4)
    matrix = evaluate(app, window, f"getComputedStyle({selector}).transform")
    scale = float(matrix.removeprefix("matrix(").split(",")[0])
    assert abs(scale - 1.35) < 0.02
    size = js_json(
        app,
        window,
        f"(() => ({{ w: {selector}.offsetWidth, h: {selector}.offsetHeight }}))()",
    )
    assert size["w"] >= 16 and size["h"] >= 16
    window.close()


def lane_names() -> list[str]:
    import threading

    return [t.name for t in threading.enumerate() if t.name in ("lapse-heavy", "lapse-preview")]


def test_thread_opening_and_closing_a_window_twenty_times_leaves_no_threads_behind():
    import threading

    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    release_windows()
    wait(app, 0.2)
    start = threading.active_count()
    for _ in range(20):
        window = MainWindow()
        OPENED.append(window)
        window.close()
        release_windows()
        wait(app, 0.05)
    assert lane_names() == []
    # margin 0: a window's own lanes are joined on close; Qt's pool threads are shared and stay
    assert threading.active_count() <= start


def test_thread_close_ends_the_lanes_clears_on_change_and_closing_twice_is_harmless():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    QApplication.instance() or QApplication([])
    before = lane_names()
    window = MainWindow()
    OPENED.append(window)
    assert len(lane_names()) == len(before) + 2
    scheduler = window._scheduler
    window.close()
    window.close()
    assert lane_names() == before
    assert window.session.on_change is None
    scheduler.shutdown()


def test_thread_an_injected_session_keeps_its_scheduler_on_close():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow
    from lapse.tasks import QueueDispatcher, TaskScheduler
    from lapse.ui_session import Session

    QApplication.instance() or QApplication([])
    scheduler = TaskScheduler(QueueDispatcher())
    try:
        window = MainWindow(Session(scheduler=scheduler))
        OPENED.append(window)
        window.close()
        assert window._scheduler is None
        names = lane_names()
        assert "lapse-heavy" in names and "lapse-preview" in names
        scheduler.submit_preview(lambda data, ctx: None, {})  # still accepts tasks
    finally:
        scheduler.shutdown()


def test_thread_the_dispatcher_is_destroyed_on_the_ui_thread_after_close():
    from PySide6.QtWidgets import QApplication
    from shiboken6 import isValid

    from lapse.app import MainWindow

    QApplication.instance() or QApplication([])
    window = MainWindow()
    OPENED.append(window)
    dispatcher = window._dispatcher
    window.close()
    release_windows()
    assert not isValid(window)
    assert not isValid(dispatcher)


# The export dialog (EXP-R2, EXP-AC9, issue #32 part 1): real clicks and keys through the window.
DIALOG_INFO = (
    "(() => { const d = document.querySelector('[role=dialog]');"
    " const go = Array.from(document.querySelectorAll('button.go')).filter(e =>"
    " e.getBoundingClientRect().width > 0 && e.closest('[inert]') === null"
    " && e.getAttribute('aria-disabled') !== 'true');"
    " const primary = document.querySelector('[data-primary]');"
    " const active = document.activeElement;"
    " return { dialog: d !== null, label: d === null ? null : d.getAttribute('aria-label'),"
    " scrim: document.querySelector('[data-scrim]') !== null,"
    " title: d === null ? null : d.querySelector('[data-export-title]').textContent,"
    " orange: go.length, orangeIsPrimary: go.length === 1 && go[0].hasAttribute('data-primary'),"
    " inert: document.querySelector('[data-workbench]').hasAttribute('inert'),"
    " inside: active !== null && active.closest('[role=dialog]') !== null,"
    " onExecute: active !== null && active.hasAttribute('data-execute'),"
    " primaryDisabled: primary === null ? null : primary.getAttribute('aria-disabled'),"
    " outputReason: (document.querySelector('[data-output-reason]') || {}).textContent || null,"
    " sizeNote: (document.querySelector('[data-note=size]') || {}).textContent || null,"
    " stripTitle: document.querySelector('.strip .title').textContent }; })()"
)


def export_window(tmp_path, monkeypatch, size=(1600, 1000)):
    """A real window on a project whose step 1 is done, ffmpeg found and no native dialog."""
    from lapse import ui_session

    monkeypatch.setattr(ui_session, "_ffmpeg_found", lambda: True)
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "lightcraft-cli"))
    monkeypatch.setenv("LAPSE_LIGHTCRAFT_APP", str(tmp_path / "lightcraft-app"))
    app, window = real_window(tmp_path, size=size)
    window.session.project.workflow.complete(1)
    window.refresh()
    window.export_chooser = lambda start: ""
    wait(app, 0.4)
    return app, window


def open_export(app, window) -> None:
    click_on(app, window, '[data-step="7"]')
    click_on(app, window, "[data-execute]")
    wait(app, 0.3)


def dialog_info(app, window) -> dict:
    return js_json(app, window, DIALOG_INFO)


def test_export_dialog_opens_over_an_inert_workbench_with_one_actionable_orange_key(
    tmp_path, monkeypatch
):
    app, window = export_window(tmp_path, monkeypatch)
    assert dialog_info(app, window)["dialog"] is False
    open_export(app, window)
    info = dialog_info(app, window)
    assert window.session.export_open
    assert info["dialog"] and info["label"] == "渲染导出" and info["scrim"] and info["inert"]
    assert info["title"] == "footage · 60 帧"
    assert info["orange"] == 1 and info["orangeIsPrimary"]
    assert info["inside"]  # focus moved into the dialog
    box = js_json(
        app,
        window,
        "(() => { const r = document.querySelector('[role=dialog]').getBoundingClientRect();"
        " const p = document.querySelector('[data-panel]').getBoundingClientRect();"
        " return {l: r.left, t: r.top, w: r.width, pw: p.width, scale: p.width / 1600}; })()",
    )
    assert box["w"] == pytest.approx(600 * box["scale"], abs=0.5)
    assert box["l"] == pytest.approx((box["pw"] - box["w"]) / 2, abs=0.5)
    window.close()


def test_export_scrim_click_closes_and_never_presses_a_workbench_key(tmp_path, monkeypatch):
    app, window = export_window(tmp_path, monkeypatch)
    calls: list = []
    window.run_step = lambda step: calls.append(step)
    open_export(app, window)
    before = dialog_info(app, window)["stripTitle"]
    click_on(app, window, '[data-step="5"]')  # under the scrim, outside the plate
    info = dialog_info(app, window)
    assert not info["dialog"] and not window.session.export_open
    assert info["stripTitle"] == before == "7 渲染导出" and calls == []
    open_export(app, window)
    assert dialog_info(app, window)["dialog"]
    window.close()


def test_export_esc_and_cancel_close_and_focus_returns_to_the_execute_key(tmp_path, monkeypatch):
    from PySide6.QtCore import Qt

    app, window = export_window(tmp_path, monkeypatch)
    open_export(app, window)
    key(window, Qt.Key.Key_Escape)
    wait(app, 0.5)
    assert not dialog_info(app, window)["dialog"] and not window.session.export_open
    open_export(app, window)
    click_on(app, window, "[data-cancel]")
    info = dialog_info(app, window)
    assert not info["dialog"] and not window.session.export_open and info["onExecute"]
    window.close()


def test_export_tab_stays_inside_the_dialog(tmp_path, monkeypatch):
    from PySide6.QtCore import Qt

    app, window = export_window(tmp_path, monkeypatch)
    open_export(app, window)
    count = evaluate(
        app, window, "document.querySelectorAll('[role=dialog] button, [role=dialog] input').length"
    )
    count = int(count)
    assert count > 5
    key(window, Qt.Key.Key_Tab)
    wait(app, 0.1)
    first = evaluate(app, window, "document.activeElement.outerHTML")
    assert "data-option" in first  # from the plate, Tab goes to the first key
    for _ in range(count + 2):
        key(window, Qt.Key.Key_Tab)
        wait(app, 0.05)
        assert dialog_info(app, window)["inside"]
    for _ in range(count - 2):  # count + 2 + count - 2: whole turns
        key(window, Qt.Key.Key_Tab)
        wait(app, 0.05)
    assert evaluate(app, window, "document.activeElement.outerHTML") == first
    window.close()


def test_export_dialog_keys_do_not_reach_the_workbench(tmp_path, monkeypatch):
    from PySide6.QtCore import Qt

    app, window = export_window(tmp_path, monkeypatch)
    session = window.session
    session.set_frame(10)
    wait(app, 0.4)
    open_export(app, window)
    keyframes = dict(session.project.keyframes)
    for which in (Qt.Key.Key_Space, Qt.Key.Key_Right, Qt.Key.Key_1, Qt.Key.Key_0):
        key(window, which)
        wait(app, 0.2)
    assert session.frame == 10 and not session.playing
    assert session.project.keyframes == keyframes and session.export_open
    assert real_info(app, window)["follow"] == "on"
    window.close()


def test_export_size_key_changes_the_setting_and_the_text_follows_the_state(tmp_path, monkeypatch):
    app, window = export_window(tmp_path, monkeypatch)
    open_export(app, window)
    assert dialog_info(app, window)["sizeNote"] == "1920 × 1080"
    click_on(app, window, '[data-option=size][data-value="4K"]')
    assert window.session.project.export.size == (3840, 2160)
    assert dialog_info(app, window)["sizeNote"] == "3840 × 2160"
    assert window.session.export_open
    window.close()


def test_export_slider_arrows_set_the_crf_from_the_state(tmp_path, monkeypatch):
    from PySide6.QtCore import Qt

    app, window = export_window(tmp_path, monkeypatch)
    open_export(app, window)
    evaluate(app, window, "document.querySelector('[role=dialog] .quality input').focus()")
    wait(app, 0.2)
    key(window, Qt.Key.Key_Right)  # towards 高: a smaller CRF
    wait(app, 0.5)
    assert window.session.project.export.crf == 17
    assert evaluate(app, window, "document.querySelector('[data-crf-text]').textContent") == (
        "CRF 17"
    )
    window.close()


CROP_INFO = (
    "(() => { const box = (s) => { const r = document.querySelector(s).getBoundingClientRect();"
    " return [r.left, r.top, r.right, r.bottom]; };"
    " const c = document.querySelector('[data-crop-position]');"
    " return { picture: box('[data-crop-picture]'), keep: box('[data-keep]'),"
    " focused: document.activeElement === c, disabled: c.disabled,"
    " text: document.querySelector('[data-crop-text]').textContent }; })()"
)


@pytest.mark.parametrize(
    ("aspect", "axis", "kept", "keys"),
    [("1:1", 0, 2 / 3, ("Key_Left", "Key_Right")), ("16:9", 1, 27 / 32, ("Key_Up", "Key_Down"))],
)
def test_export_crop_frame_follows_the_mouse_and_the_arrow_keys(
    tmp_path, monkeypatch, aspect, axis, kept, keys
):
    """#290: the frame lies where the film's crop is; it is dragged along the side that is cut."""
    from PySide6.QtCore import Qt

    app, window = export_window(tmp_path, monkeypatch)
    window.session.set_export_aspect(aspect)
    window.refresh()
    open_export(app, window)

    def shown() -> dict:
        info = js_json(app, window, CROP_INFO)
        low, high = info["picture"][axis], info["picture"][axis + 2]
        length = high - low
        value = window.session.project.export.crop_position
        assert info["keep"][axis] == pytest.approx(low + length * (1 - kept) * value, abs=1)
        assert info["keep"][axis + 2] - info["keep"][axis] == pytest.approx(length * kept, abs=1)
        assert info["keep"][1 - axis] == pytest.approx(info["picture"][1 - axis], abs=1)
        assert info["text"] == f"{value:.2f}"
        return {**info, "value": value, "free": length * (1 - kept)}

    start = shown()
    assert start["value"] == 0.5
    x, y = start["keep"][0] + 8, start["keep"][1] + 8  # near the corner: the frame must not jump
    pointer(app, window, "press", x, y)
    for part in (0.1, 0.2, 0.3):  # of the way the frame can go
        way = start["free"] * part
        pointer(app, window, "move", x + (way if axis == 0 else 0), y + (way if axis else 0))
    pointer(app, window, "release", x + (way if axis == 0 else 0), y + (way if axis else 0))
    wait(app, 0.5)
    dragged = shown()["value"]
    assert dragged == pytest.approx(0.8, abs=0.03) and shown()["focused"]
    pointer(app, window, "move", x, y)  # let go: the frame stays
    wait(app, 0.4)
    assert shown()["value"] == dragged
    for which, step in ((keys[1], 0.01), (keys[0], -0.01), (keys[0], -0.01)):
        dragged += step
        key(window, getattr(Qt.Key, which))
        wait(app, 0.4)
        assert shown()["value"] == pytest.approx(dragged, abs=1e-6)
    evaluate(  # faster than the state comes back: no step is lost
        app,
        window,
        "for (let i = 0; i < 20; i++) document.activeElement.dispatchEvent("
        f"new KeyboardEvent('keydown', {{ key: 'Arrow{keys[0][4:]}', bubbles: true }}))",
    )
    wait(app, 0.6)
    assert shown()["value"] == pytest.approx(dragged - 0.2, abs=1e-6)
    window.session.set_export_crop_position(1)
    window.refresh()
    wait(app, 0.4)
    key(window, getattr(Qt.Key, keys[1]))  # already at the end
    wait(app, 0.4)
    assert shown()["value"] == 1
    window.close()


def test_export_crop_is_shown_on_the_preview_while_the_monitor_shows_the_browse_image(
    tmp_path, monkeypatch
):
    """#290: the film is made from what the preview shows, a LightCraft crop included."""
    app, window = export_window(tmp_path, monkeypatch)
    preview = window.session.project_dir / "preview"
    preview.mkdir()
    write_photo(preview / "F0.jpg", (200, 200))
    open_export(app, window)
    info = js_json(app, window, CROP_INFO)
    box = info["picture"]
    assert box[2] - box[0] == pytest.approx(box[3] - box[1], abs=1)
    for selector, folder in (
        ("[data-crop-picture] img", "/preview/"),
        ("[data-image]", "/browse/"),
    ):
        assert folder in evaluate(app, window, f"document.querySelector('{selector}').src")
    window.close()


def test_export_output_chooser_refused_path_and_the_primary_key(tmp_path, monkeypatch):
    app, window = export_window(tmp_path, monkeypatch)
    starts: list = []
    window.start_export = lambda: starts.append(1)
    asked: list = []
    open_export(app, window)
    inside = str(tmp_path / "footage" / "x.mp4")
    window.export_chooser = lambda start: asked.append(start) or inside
    click_on(app, window, "[data-choose]")
    info = dialog_info(app, window)
    assert info["outputReason"] == "不能导出到照片文件夹里面，请另选一个位置"
    assert info["primaryDisabled"] == "true" and len(asked) == 1
    click_on(app, window, "[data-primary]")
    assert starts == [] and window.session.export_open
    (tmp_path / "out").mkdir()
    window.export_chooser = lambda start: asked.append(start) or str(tmp_path / "out" / "f.mp4")
    click_on(app, window, "[data-choose]")
    assert asked[1] == inside  # the chooser starts at the current output
    info = dialog_info(app, window)
    assert info["outputReason"] is None and info["primaryDisabled"] == "false"
    replaces = "document.querySelector('[data-replaces]')"
    assert evaluate(app, window, f"{replaces} === null")
    (tmp_path / "out" / "f.mp4").write_bytes(b"a film")
    window.refresh()
    wait(app, 0.3)
    assert evaluate(app, window, f"{replaces}.textContent") == "这个文件已经存在，导出会替换它。"
    click_on(app, window, "[data-primary]")
    assert starts == [1] and window.session.export_open
    window.export_chooser = lambda start: ""  # cancelled: nothing changes
    before = window.session.project.export.output
    click_on(app, window, "[data-choose]")
    assert window.session.project.export.output == before
    window.close()


def test_export_key_tip_is_two_lines_in_the_top_layer(tmp_path, monkeypatch):
    app, window = export_window(tmp_path, monkeypatch)
    open_export(app, window)
    shown = tip_after(app, window, "[data-cancel]")
    assert shown["inLayer"] and not shown["inSection"]
    assert shown["what"] and shown["state"]
    window.close()


def test_opening_another_folder_closes_the_export_dialog(tmp_path, monkeypatch):
    from lapse import guard
    from lapse.project import create

    app, window = export_window(tmp_path, monkeypatch)
    open_export(app, window)
    other = tmp_path / "other"
    other.mkdir()
    guard.init([other])
    create(other / ".lapse", other)
    assert window.session.open_dir(other / ".lapse")
    window.refresh()  # as run_ui does after opening a folder
    wait(app, 0.5)
    assert not dialog_info(app, window)["dialog"] and not window.session.export_open
    window.close()


def test_export_dialog_children_stay_inside_the_plate_with_a_long_output_path(
    tmp_path, monkeypatch
):
    for size in ((1600, 1000), (1440, 900)):
        home = tmp_path / f"w{size[0]}"
        home.mkdir()
        app, window = export_window(home, monkeypatch, size)
        out = home / "out"
        window.session.set_export_output(str(out / ("a" * 200 + "film.mp4")))
        open_export(app, window)
        info = js_json(
            app,
            window,
            "(() => { const p = document.querySelector('[role=dialog]').getBoundingClientRect();"
            " const out = [];"
            " document.querySelectorAll('[role=dialog] *').forEach(e => {"
            " const r = e.getBoundingClientRect();"
            " if (r.width > 0 && (r.left < p.left - 0.5 || r.right > p.right + 0.5"
            " || r.top < p.top - 0.5 || r.bottom > p.bottom + 0.5))"
            " out.push(e.outerHTML.slice(0, 80)); });"
            " const t = document.querySelector('[data-path-text]'); const cs = getComputedStyle(t);"
            " const label = document.querySelector('[data-choose]').getBoundingClientRect();"
            " return {outside: out, dir: cs.direction, ellipsis: cs.textOverflow,"
            " ends: t.textContent.endsWith('film.mp4\u200e'),"
            " clipped: t.scrollWidth > t.clientWidth,"
            " choose: label.right, plate: p.right, inner: p.right - 24 * (p.width / 600)}; })()",
        )
        assert info["outside"] == []
        assert info["dir"] == "rtl" and info["ellipsis"] == "ellipsis" and info["ends"]
        assert info["clipped"] and info["choose"] == pytest.approx(info["inner"], abs=0.5)
        window.close()


# Exporting from the dialog (EXP-R3 to R6, issue #181): a stand-in task body in place of the real
# sequence (tests/test_export_run.py covers that), real clicks and keys through the window.
EXPORT_STATE = (
    "(() => { const d = document.querySelector('[role=dialog]');"
    " const p = d.getBoundingClientRect(); const outside = [];"
    " d.querySelectorAll('*').forEach(e => { const r = e.getBoundingClientRect();"
    " if (r.width > 0 && (r.left < p.left - 0.5 || r.right > p.right + 0.5"
    " || r.top < p.top - 0.5 || r.bottom > p.bottom + 0.5))"
    " outside.push(e.outerHTML.slice(0, 80)); });"
    " const c = d.querySelector('[data-condition]');"
    " const t = c.querySelector('[data-condition-text]');"
    " const off = (sel) => Array.from(d.querySelectorAll(sel)).map(e =>"
    " e.getAttribute('aria-disabled') === 'true' && e.classList.contains('off'));"
    " const crf = d.querySelector('.quality input');"
    " const bar = c.querySelector('[data-bar] span');"
    " const cancel = d.querySelector('[data-cancel]');"
    " const primary = d.querySelector('[data-primary]');"
    " return { outside, title: c.querySelector('.title').textContent, text: t.textContent,"
    " tone: c.dataset.tone, bar: bar === null ? null : bar.style.width,"
    " options: off('[data-option]'), choose: off('[data-choose]'),"
    " deflicker: off('[data-deflicker]'), slider: crf.disabled,"
    " cancel: cancel.textContent, cancelOff: cancel.classList.contains('off'),"
    " primary: primary.textContent, primaryOff: primary.getAttribute('aria-disabled'),"
    " rtl: getComputedStyle(t).direction, clipped: t.scrollWidth > t.clientWidth,"
    " ringed: d.querySelector(':focus-visible') !== null,"
    " plate: {l: p.left, r: p.right, t: p.top, w: p.width, scale: p.width / 600} }; })()"
)


class ExportTask:
    """The stand-in body of the export task: a tick, then it waits to be released or cancelled."""

    def __init__(self):
        import threading

        self.release = threading.Event()
        self.started = threading.Event()
        self.fail: str | None = None

    def __call__(self, job, context):
        from lapse.headless import RunCancelledError

        context.publish(("export", "render", 4, 12, None))
        self.started.set()
        while not self.release.is_set():
            if context.cancelled():
                raise RunCancelledError(job.step, "导出")
            time.sleep(0.01)
        if self.fail:
            raise RuntimeError(self.fail)


def exporting_window(tmp_path, monkeypatch, size):
    """The export dialog open over a project whose steps are fresh; the output path is long."""
    from lapse.project import save

    app, window = export_window(tmp_path, monkeypatch, size)
    session = window.session
    for step in (2, 3, 4, 5):
        session.project.workflow.complete(step)
    session.project.keyframes = {"F0.ARW": {}}  # the export chain re-runs 4 (WF-R6a)
    save(session.project_dir, session.project)
    task = ExportTask()
    session.work = task
    path = tmp_path / "out" / ("a" * 200 + "film.mp4")
    path.parent.mkdir()
    assert session.set_export_output(str(path))
    window.refresh()
    open_export(app, window)
    return app, window, task, path


def export_state(app, window) -> dict:
    return js_json(app, window, EXPORT_STATE)


@pytest.mark.parametrize("size", [(1600, 1000), (1440, 900)])
def test_export_runs_from_the_dialog_and_every_state_stays_inside_the_plate(
    tmp_path, monkeypatch, size
):
    from PySide6.QtCore import Qt

    app, window, task, path = exporting_window(tmp_path, monkeypatch, size)
    assert export_state(app, window)["primary"] == "导出"
    click_on(app, window, "[data-primary]")
    assert task.started.wait(5)
    wait(app, 0.5)
    shown = export_state(app, window)
    assert window.session.running == 7 and shown["outside"] == []
    assert shown["title"] == "渲染中间帧" and shown["text"] == "4 / 12 · 正在估算"
    assert shown["bar"] == "33%" and shown["primary"] == "导出中" and shown["primaryOff"] == "true"
    assert shown["cancel"] == "取消导出" and not shown["cancelOff"] and not shown["ringed"]
    assert all(shown["options"]) and shown["choose"] == [True] and shown["deflicker"] == [True]
    assert shown["slider"] is True
    plate = shown["plate"]
    assert plate["w"] == pytest.approx(600 * plate["scale"], abs=0.5)
    before = window.session.project.export.size
    click_on(app, window, '[data-option=size][data-value="4K"]')
    click_on(app, window, "[data-choose]")
    assert window.session.project.export.size == before
    key(window, Qt.Key.Key_Escape)
    wait(app, 0.4)
    click_on(app, window, '[data-step="5"]')  # the scrim, outside the plate
    assert window.session.export_open and dialog_info(app, window)["dialog"]
    task.release.set()
    wait(app, 0.8)
    shown = export_state(app, window)
    assert shown["title"] == "导出完成" and shown["tone"] == "ok" and shown["outside"] == []
    assert shown["text"].endswith("film.mp4\u200e") and shown["rtl"] == "rtl" and shown["clipped"]
    assert shown["cancel"] == "关闭" and not any(shown["options"]) and not shown["ringed"]
    assert shown["slider"] is False
    key(window, Qt.Key.Key_Escape)
    wait(app, 0.4)
    assert not dialog_info(app, window)["dialog"] and not window.session.export_open
    window.close()


@pytest.mark.parametrize("size", [(1536, 780), (1024, 688)])
def test_the_export_keys_can_be_reached_after_a_long_error_on_a_low_window(
    tmp_path, monkeypatch, size
):
    app, window, _, _ = exporting_window(tmp_path, monkeypatch, size)
    session = window.session
    (tmp_path / "film.mp4").write_bytes(b"x")  # the line that it will be replaced
    session.set_export_output(str(tmp_path / "film.mp4"))
    session.set_export_aspect("9:16")
    line = "[concat @ 000001] Impossible to open 'DSC00006.jpg': Invalid data found\n"
    session.export_result = {"kind": "failed", "text": line * 6}
    window.refresh()
    wait(app, 0.4)
    bottom = (
        "(() => { const box = document.querySelector('[data-export]'); box.scrollTop = 9999;"
        " const key = box.querySelector('[data-primary]').getBoundingClientRect();"
        " return key.bottom - innerHeight })()"
    )
    assert js_json(app, window, bottom) <= 0
    window.close()


@pytest.mark.parametrize("size", [(1600, 1000), (1440, 900)])
def test_export_cancel_and_failure_states_stay_inside_the_plate(tmp_path, monkeypatch, size):
    app, window, task, path = exporting_window(tmp_path, monkeypatch, size)
    click_on(app, window, "[data-primary]")
    assert task.started.wait(5)
    wait(app, 0.4)
    click_on(app, window, "[data-cancel]")  # 取消导出
    wait(app, 0.8)
    shown = export_state(app, window)
    assert shown["title"] == "已取消导出" and shown["tone"] == "amber" and shown["outside"] == []
    assert shown["text"] == "没有生成文件。已渲染的中间帧保留，下次导出不用重新渲染。"
    assert shown["cancel"] == "关闭" and not shown["ringed"] and not any(shown["options"])
    assert window.session.export_open
    diagnostics = "document.querySelector('[data-export] [data-export-diagnostics]') !== null"
    assert not evaluate(app, window, diagnostics)  # a cancel is not a failure (DIAG-AC4)
    click_on(app, window, "[data-cancel]")  # 关闭
    assert not dialog_info(app, window)["dialog"]
    open_export(app, window)
    assert not evaluate(app, window, diagnostics)
    task.fail = "编码失败，没有生成视频"
    task.started.clear()
    click_on(app, window, "[data-primary]")
    assert task.started.wait(5)
    task.release.set()
    wait(app, 0.8)
    shown = export_state(app, window)
    assert shown["title"] == "导出没有完成" and shown["text"] == "编码失败，没有生成视频"
    assert shown["tone"] == "amber" and shown["outside"] == [] and not shown["ringed"]
    assert shown["cancel"] == "关闭" and not any(shown["options"])
    click_on(app, window, "[data-export] [data-export-diagnostics]")
    listed = "document.querySelector('[data-diagnostics] [data-files]').textContent"
    assert "about.txt" in evaluate(app, window, listed)
    window.close()


def test_export_settings_work_again_after_a_result(tmp_path, monkeypatch):
    app, window, task, path = exporting_window(tmp_path, monkeypatch, (1600, 1000))
    task.release.set()
    click_on(app, window, "[data-primary]")
    wait(app, 0.8)
    assert export_state(app, window)["title"] == "导出完成"
    assert not evaluate(app, window, "document.querySelector('[data-export-diagnostics]') !== null")
    click_on(app, window, '[data-option=size][data-value="4K"]')
    assert window.session.project.export.size == (3840, 2160)
    assert dialog_info(app, window)["dialog"] and export_state(app, window)["title"] != "导出完成"
    window.close()


# The export chain and the 清理中间帧 key (issue #186): stand-in step bodies, real clicks.
CLEAN_STATE = (
    "(() => { const d = document.querySelector('[role=dialog]');"
    " const k = d.querySelector('[data-clean]'); const s = d.querySelector('[data-cleaned]');"
    " return { key: k === null ? null : k.textContent,"
    " keyOff: k === null ? null : k.getAttribute('aria-disabled'),"
    " cleaned: s === null ? null : s.textContent }; })()"
)


class ChainTask(ExportTask):
    """Steps 4 and 5 hold until released or cancelled, then complete in the project; 7 as before."""

    def __call__(self, job, context):
        from lapse.headless import RunCancelledError
        from lapse.project import open_project, save

        if job.step == 7:
            return super().__call__(job, context)
        context.publish(40)
        self.started.set()
        while not self.release.is_set():
            if context.cancelled():
                raise RunCancelledError(job.step, "步骤")
            time.sleep(0.01)
        if self.fail:
            raise RuntimeError(self.fail)
        opened = open_project(job.project_dir).project
        opened.workflow.complete(job.step)
        save(job.project_dir, opened)


def stale_chain_window(tmp_path, monkeypatch, size):
    from lapse.core.workflow import StepRecord
    from lapse.project import save

    app, window, task, path = exporting_window(tmp_path, monkeypatch, size)
    session = window.session
    task.__class__ = ChainTask
    session.project.workflow.steps[4] = StepRecord()
    save(session.project_dir, session.project)
    window.refresh()
    wait(app, 0.3)
    return app, window, task


@pytest.mark.parametrize("size", [(1600, 1000), (1440, 900)])
def test_export_chain_states_stay_inside_the_plate_and_the_settings_stay_dead(
    tmp_path, monkeypatch, size
):
    from PySide6.QtCore import Qt

    app, window, task = stale_chain_window(tmp_path, monkeypatch, size)
    assert export_state(app, window)["primary"] == "重跑步骤 4，然后导出"
    click_on(app, window, "[data-primary]")
    assert task.started.wait(5)
    wait(app, 0.5)
    shown = export_state(app, window)
    assert window.session.running == 4 and shown["outside"] == [] and not shown["ringed"]
    assert shown["title"] == "步骤 4 读回并过渡 · 1 / 1" and shown["text"] == "40%"
    assert shown["tone"] == "plain" and shown["bar"] == "40%"
    assert shown["cancel"] == "取消导出" and shown["primary"] == "导出中"
    assert all(shown["options"]) and shown["slider"] is True
    size_before = window.session.project.export.size
    click_on(app, window, '[data-option=size][data-value="4K"]')
    key(window, Qt.Key.Key_Escape)
    wait(app, 0.3)
    click_on(app, window, '[data-step="5"]')  # the scrim
    assert window.session.export_open and window.session.project.export.size == size_before
    click_on(app, window, "[data-cancel]")
    wait(app, 0.8)
    shown = export_state(app, window)
    assert shown["title"] == "已取消导出" and shown["outside"] == [] and not shown["ringed"]
    assert shown["text"] == "停在步骤 4 读回并过渡，已取消。已完成的步骤保留，没有导出。"
    assert not window.session.running and not shown["clipped"]
    click_on(app, window, "[data-cancel]")  # 关闭
    open_export(app, window)
    task.fail = "boom"
    task.started.clear()
    click_on(app, window, "[data-primary]")
    assert task.started.wait(5)
    task.release.set()
    wait(app, 0.8)
    shown = export_state(app, window)
    assert (
        shown["text"]
        == "停在步骤 4 读回并过渡：运行出错，可以再运行一次。已完成的步骤保留，没有导出。"
    )
    assert shown["tone"] == "amber" and shown["outside"] == [] and not shown["ringed"]
    window.close()


def test_the_whole_export_dialog_shows_on_a_low_window(tmp_path, monkeypatch):
    app, window, _, _ = exporting_window(tmp_path, monkeypatch, (1536, 780))
    old = tmp_path / "film.mp4"
    old.write_bytes(b"made before")  # one more line under the output file
    assert window.session.set_export_output(str(old))
    window.session.set_export_aspect("9:16")
    window.refresh()
    wait(app, 0.3)
    box = "document.querySelector('[data-export]').getBoundingClientRect()"
    assert evaluate(app, window, f"{box}.height") > 600
    assert evaluate(app, window, f"{box}.top") >= 8
    assert evaluate(app, window, f"{box}.bottom") <= 780 - 8
    assert (
        evaluate(app, window, "document.querySelector('[data-panel]').parentElement.offsetTop") == 0
    )
    window.close()


@pytest.mark.parametrize("size", [(1600, 1000), (1440, 900)])
def test_export_clean_key_cleans_once_and_is_dead_while_a_task_runs(tmp_path, monkeypatch, size):
    app, window, task = stale_chain_window(tmp_path, monkeypatch, size)
    task.release.set()
    render = window.session.project_dir / "render"
    render.mkdir()
    (render / "a.jpg").write_bytes(b"x" * 2048)
    click_on(app, window, "[data-primary]")
    wait(app, 1.2)
    shown = export_state(app, window)
    assert shown["title"] == "导出完成" and shown["outside"] == [] and not shown["ringed"]
    clean = js_json(app, window, CLEAN_STATE)
    assert clean["key"] == "清理中间帧" and clean["keyOff"] == "false" and clean["cleaned"] is None
    click_on(app, window, "[data-clean]")
    wait(app, 0.5)
    clean = js_json(app, window, CLEAN_STATE)
    assert clean["key"] is None and clean["cleaned"] == "已释放 2 KB"
    assert not render.exists() and export_state(app, window)["outside"] == []
    window.close()


def test_the_window_start_path_pushes_the_state_without_a_manual_refresh(tmp_path, monkeypatch):
    from lapse import lock

    app, window, task, path = exporting_window(tmp_path, monkeypatch, (1600, 1000))
    window.start_export()  # the path of the bridge slot, no window.refresh()
    assert task.started.wait(5)
    wait(app, 0.4)
    shown = export_state(app, window)
    assert shown["primary"] == "导出中" and shown["cancel"] == "取消导出"
    task.release.set()
    wait(app, 0.8)
    assert export_state(app, window)["title"] == "导出完成"
    key = "[data-cancel]"
    click_on(app, window, key)  # 关闭
    open_export(app, window)
    lock.release(window.session.project_dir)
    window.session._locked = False

    def refuse(*args, **kwargs):
        raise PermissionError("[Errno 13] Permission denied")

    monkeypatch.setattr(lock, "acquire", refuse)
    window.start_export()
    wait(app, 0.4)
    shown = export_state(app, window)
    assert shown["title"] == "导出没有完成" and "不能写入" in shown["text"]
    assert "Errno" not in shown["text"] and shown["outside"] == []
    window.close()


SELECTION = (
    "(() => { const s = window.getSelection();"
    " return {text: s.toString(), collapsed: s.isCollapsed}; })()"
)


def assert_no_selection(app, window, where: str) -> None:
    got = js_json(app, window, SELECTION)
    assert got == {"text": "", "collapsed": True}, where


def select_attempts(app, window, selector: str) -> None:
    """Real drag, double click, triple click on the element's text and then Ctrl+A."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    left, top, width, height = js_json(
        app,
        window,
        f"(() => {{ const r = document.querySelector({json.dumps(selector)})"
        ".getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()",
    )
    target = window.view.focusProxy() or window.view
    y = round(top + height / 2)
    a = QPoint(round(left + 2), y)
    b = QPoint(round(left + max(width - 2, 3)), y)
    pointer(app, window, "press", a.x(), a.y())
    pointer(app, window, "move", b.x(), b.y())
    pointer(app, window, "release", b.x(), b.y())
    assert_no_selection(app, window, f"drag on {selector}")
    mid = QPoint(round(left + width / 2), y)
    for clicks in (2, 3):
        for _ in range(clicks):
            QTest.mouseClick(target, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, mid)
            wait(app, 0.03)
        wait(app, 0.2)
        assert_no_selection(app, window, f"{clicks} clicks on {selector}")
    QTest.keyClick(target, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    wait(app, 0.2)
    assert_no_selection(app, window, f"Ctrl+A after {selector}")


def folder_tree(tmp_path):
    root = tmp_path / "tree"
    for name in ("alpha", "beta"):
        (root / name).mkdir(parents=True)
    return root


def test_noselect_on_standby_logo_and_folder_screen(tmp_path):
    from lapse.ui_state import list_folders

    root = folder_tree(tmp_path)
    state = build_state(
        None,
        CONFIGURED,
        folder_root=str(root),
        folder_rows={str(root): list_folders(root)},
        **TOOLS,
    )
    app, window = open_window(state)
    assert evaluate(app, window, "document.querySelectorAll('[data-folder]').length") >= 1
    for selector in (".brand", "[data-screen]", "[data-folder]"):
        select_attempts(app, window, selector)
    window.close()


def test_noselect_on_the_loaded_workbench(tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, window = real_window(tmp_path)
    root = folder_tree(tmp_path)
    window.session.root = root
    window.session.list_folders(root)
    wait(app, 1.0)
    window.refresh()
    wait(app, 0.5)
    assert evaluate(app, window, "document.querySelectorAll('[data-folder]').length") >= 1
    for selector in (
        "[data-folder]",
        ".lrow",
        "[data-display]",
        "[data-step] .name",
        "[data-status]",
    ):
        select_attempts(app, window, selector)
    click_on(app, window, ".lrow")
    for modifier_key in (Qt.Key.Key_Right, Qt.Key.Key_Left):
        QTest.keyClick(
            window.view.focusProxy() or window.view,
            modifier_key,
            Qt.KeyboardModifier.ShiftModifier,
        )
        wait(app, 0.2)
        assert_no_selection(app, window, "Shift+arrow")
    x, y = center_of(app, window, "[data-status]")
    QTest.mouseClick(
        window.view.focusProxy() or window.view,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ShiftModifier,
        QPoint_of(x, y),
    )
    wait(app, 0.2)
    assert_no_selection(app, window, "Shift+click")
    window.close()


def QPoint_of(x: float, y: float):
    from PySide6.QtCore import QPoint

    return QPoint(round(x), round(y))


def test_noselect_in_the_export_dialog_with_a_tip_and_a_notice(tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, window = export_window(tmp_path, monkeypatch)
    open_export(app, window)
    for selector in ("[data-export-title]", "[data-condition-text]", "[data-path-text]"):
        select_attempts(app, window, selector)
    x, y = center_of(app, window, "[data-choose]")
    pointer(app, window, "hover", x, y)
    wait(app, 0.7)
    assert evaluate(app, window, "document.querySelectorAll('.tip').length") == 1
    QTest.keyClick(
        window.view.focusProxy() or window.view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier
    )
    wait(app, 0.2)
    assert_no_selection(app, window, "Ctrl+A with a tip shown")
    window.session.close_export()
    window.session.notice = {"title": "标题", "text": "一句话。"}
    window.refresh()
    wait(app, 0.4)
    assert evaluate(app, window, "document.querySelectorAll('[data-notice-text]').length") == 1
    select_attempts(app, window, "[data-notice-text]")
    window.close()


def test_noselect_blocks_image_drag_and_the_context_menu(tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMenu

    app, window = real_window(tmp_path)
    assert window.view.contextMenuPolicy() == Qt.ContextMenuPolicy.NoContextMenu
    evaluate(
        app,
        window,
        "window.__drag = 0; window.__menu = [];"
        "document.addEventListener('dragstart', () => { window.__drag += 1; }, true);"
        "document.addEventListener('contextmenu', (e) => { window.__menu.push(e.defaultPrevented);"
        " }, false); true",
    )
    before = js_json(
        app, window, "document.querySelector('[data-image]').getBoundingClientRect().left"
    )
    x, y = center_of(app, window, "[data-image]")
    pointer(app, window, "press", x, y)
    pointer(app, window, "move", x + 40, y)
    pointer(app, window, "release", x + 40, y)
    assert js_json(app, window, "window.__drag") == 0
    assert (
        js_json(app, window, "document.querySelector('[data-image]').getBoundingClientRect().left")
        == before
    )
    assert (
        evaluate(
            app, window, "getComputedStyle(document.querySelector('[data-image]')).webkitUserDrag"
        )
        == "none"
    )
    target = window.view.focusProxy() or window.view
    for selector in (".brand", "[data-image]"):
        x, y = center_of(app, window, selector)
        QTest.mouseClick(
            target, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, QPoint_of(x, y)
        )
        wait(app, 0.3)
    assert js_json(app, window, "window.__menu") == [True, True]
    assert not [m for m in QApplication.allWidgets() if isinstance(m, QMenu) and m.isVisible()]
    window.close()


def test_noselect_keeps_text_inputs_selectable(tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, window = real_window(tmp_path)
    evaluate(
        app,
        window,
        "(() => { const a = document.createElement('input'); a.type = 'text';"
        " a.value = 'hello world'; a.id = 'tin';"
        " const b = document.createElement('textarea'); b.value = 'one two'; b.id = 'tta';"
        " for (const e of [a, b]) {"
        " e.style.cssText = 'position:fixed;left:20px;width:240px;z-index:99';"
        " document.body.appendChild(e); } a.style.top = '300px'; b.style.top = '360px';"
        " return 1; })()",
    )
    wait(app, 0.2)
    target = window.view.focusProxy() or window.view
    for ident in ("tin", "tta"):
        x, y = center_of(app, window, f"#{ident}")
        QTest.mouseClick(
            target, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint_of(x, y)
        )
        QTest.keyClick(target, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        wait(app, 0.2)
        assert js_json(app, window, f"document.getElementById('{ident}').selectionEnd") > 0
        assert js_json(
            app,
            window,
            f"(() => {{ const e = document.getElementById('{ident}');"
            " return e.selectionEnd - e.selectionStart; })()",
        ) == len(("hello world", "one two")[ident == "tta"])
    evaluate(
        app,
        window,
        "document.getElementById('tin').remove(); document.getElementById('tta').remove(); 1",
    )
    window.close()


def test_noselect_scope_drag_and_slider_still_work_with_the_real_mouse(tmp_path, monkeypatch):
    app, window = open_window(scope_state(30), (1600, 1000))
    window.session.on_change = None
    info = scope_info(app, window)
    calls: list = []

    def answer(n):
        calls.append(n)
        window.state_changed.emit(scope_state(n))

    window.set_frame = answer
    x, y = scope_x(info, 40)
    pointer(app, window, "press", x, y)
    x, y = scope_x(info, 90)
    pointer(app, window, "move", x, y)
    pointer(app, window, "release", x, y)
    wait(app, 0.3)
    assert calls[-1] == 90 and scope_info(app, window)["current"] == "90"
    assert_no_selection(app, window, "scope drag")
    window.close()

    app, window = export_window(tmp_path, monkeypatch)
    open_export(app, window)
    left, top, width, height = js_json(
        app,
        window,
        "(() => { const r = document.querySelector('[role=dialog] .quality input')"
        ".getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()",
    )
    before = window.session.project.export.crf
    pointer(app, window, "press", left + width / 2, top + height / 2)
    pointer(app, window, "move", left + width * 0.9, top + height / 2)
    pointer(app, window, "release", left + width * 0.9, top + height / 2)
    wait(app, 0.4)
    assert window.session.project.export.crf != before
    assert_no_selection(app, window, "slider drag")
    window.close()


def test_damaged_notice_shows_an_orange_repair_key_that_repairs_and_goes(tmp_path):
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow
    from tests.test_load_folder import Rig, done_folder

    rig = Rig(tmp_path)
    try:
        folder = done_folder(rig, tmp_path, range(4))
    finally:
        rig.session.close()
        rig.scheduler.shutdown()
    path = folder / ".lapse" / "project.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["export"]["fps"] = 0
    path.write_text(json.dumps(data), encoding="utf-8")
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    OPENED.append(window)
    window.setMinimumSize(0, 0)
    window.resize(1600, 1000)
    assert window.session.load_folder(folder)
    window.refresh()
    window.show()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if evaluate(app, window, "document.querySelectorAll('[data-step]').length") == 7:
            break
        wait(app, 0.2)
    wait(app, 0.5)
    info = js_json(
        app,
        window,
        "(() => { const n = document.querySelector('.notice');"
        " const k = n.querySelector('.repair');"
        " return { title: n.querySelector('.title').textContent, key: k.textContent,"
        " background: getComputedStyle(k).backgroundImage,"
        " close: n.querySelector('.close').textContent,"
        " dead: [...document.querySelectorAll('[data-step]')]"
        ".map((e) => e.dataset.state) }; })()",
    )
    assert info["title"] == "项目文件损坏" and info["key"] == "一键修复" and info["close"] == "关闭"
    assert "rgb(255, 143, 69)" in info["background"] and "rgb(240, 106, 26)" in info["background"]
    assert set(info["dead"]) == {"还不能做"}
    click_on(app, window, ".notice .repair")
    wait(app, 0.5)
    after = js_json(
        app,
        window,
        "(() => { const n = document.querySelector('.notice');"
        " return { title: n.querySelector('.title').textContent,"
        " text: n.querySelector('.text').textContent,"
        " repair: n.querySelector('.repair') !== null,"
        " states: [...document.querySelectorAll('[data-step]')]"
        ".map((e) => e.dataset.state) }; })()",
    )
    assert after["title"] == "已修复" and "project.damaged.json" in after["text"]
    assert after["repair"] is False and after["states"][0] == "已完成"
    assert (folder / ".lapse" / "project.damaged.json").is_file()
    window.close()
