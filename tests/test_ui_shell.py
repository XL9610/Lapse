"""UI-AC12, UI-AC16: the control panel shows the pushed JSON state. Run with `--gui`."""

import json
import time
from pathlib import Path

import pytest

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


def evaluate(app, window, script: str):
    got: list = []
    window.view.page().runJavaScript(script, got.append)
    deadline = time.monotonic() + 5
    while not got and time.monotonic() < deadline:
        app.processEvents()
    return got[0] if got else None


def open_window(state: dict, size: tuple[int, int] = (1600, 1000)):
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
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


def test_no_project_draws_every_section_dark_and_without_data():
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


def viewport_or_skip(app, window, size: tuple[int, int], *, always: bool) -> tuple[int, int]:
    """The page's real size. A size the screen cannot hold (2560x1440 logical on a 2560x1440 screen
    at 150% scaling is 1707x960) skips the test; the 1440 and 1600 sizes must always be honoured."""
    got = (evaluate(app, window, "window.innerWidth"), evaluate(app, window, "window.innerHeight"))
    if got != size:
        if always:
            raise AssertionError(f"asked for {size}, the page got {got}")
        window.close()
        pytest.skip(f"the screen cannot hold a {size[0]}x{size[1]} window (got {got[0]}x{got[1]})")
    return got


@pytest.mark.parametrize(
    ("size", "scale"), [((1440, 900), 0.9), ((1600, 1000), 1), ((2560, 1440), 1)]
)
def test_layout_scale_and_fixed_sizes(size, scale):
    app, window = open_window(state_of(project(1)), size)
    size = viewport_or_skip(app, window, size, always=size != (2560, 1440))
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
    viewport_or_skip(app, window, (2560, 1440), always=False)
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
    assert fields == [["平滑曝光 开", "true"], ["强度 100%", "false"]]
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
    assert evaluate(app, window, "document.querySelectorAll('.topbar button').length") == 0
    evaluate(
        app,
        window,
        "document.dispatchEvent(new KeyboardEvent('keydown',"
        " {key: 'n', ctrlKey: true, bubbles: true}))",
    )
    wait(app, 0.3)
    assert evaluate(app, window, "document.querySelector('.layer').children.length") == 0
    window.close()


def test_source_keys_sit_in_the_monitor_label_row_and_folder_screen_is_empty():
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
        " folders: document.querySelector('[data-folders]').children.length,"
        " standalone: document.querySelector('[data-section=source]') === null}; })()",
    )
    sizes = got.pop("sizes")
    assert got == {
        "n": 3,
        "right": True,
        "row": True,
        "flush": True,
        "folders": 0,
        "standalone": True,
    }
    # ui/previews/02-standby.jpg: 68, 79 and 68 px wide, 21 px high
    for (w, h), (want_w, want_h) in zip(sizes, [(68, 21), (79, 21), (68, 21)], strict=True):
        assert abs(w - want_w) <= 3 and abs(h - want_h) <= 1, sizes
    window.close()


def test_notice_sits_in_the_monitor_and_its_key_dismisses_it():
    state = state_of(project(1), notice="该项目正被 命令行 使用（进程 4242）")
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
    assert got["nil"] == "·" and got["key0"] == "◆"
    assert got["dim"] == "rgb(85, 112, 95)"  # row 1 is outside the clip range
    push(app, window, log_state(10))
    flag = evaluate(
        app,
        window,
        "getComputedStyle(document.querySelector("
        "'.lrow[data-frame=\"3\"] [data-col=flags]')).color",
    )
    assert flag == "rgb(255, 154, 122)"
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
