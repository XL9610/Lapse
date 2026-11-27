"""UI-AC1: the toolbar shows the state words of the pushed JSON. Run with `--gui`."""

import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from lapse.core.project import Project
from lapse.lightcraft import LightCraftConfig
from lapse.ui_state import LOCK_TIP, STATES, TIPS, TableBase, build_state, build_table

pytestmark = pytest.mark.gui

READ_STEPS = (
    "JSON.stringify(Array.from(document.querySelectorAll('[data-step]'))"
    ".map(e => [Number(e.dataset.step), e.dataset.state,"
    " (e.querySelector('.tag') || {textContent: ''}).textContent]))"
)

READ_DOTS = (
    "JSON.stringify(Array.from(document.querySelectorAll('.step')).map(e => {"
    " const d = e.querySelector('.dot'); const c = getComputedStyle(d);"
    " return {step: Number(e.dataset.step), state: e.dataset.state,"
    " selected: e.dataset.selected, text: d.textContent.trim(),"
    " label: (e.querySelector('.tag') || {textContent: ''}).textContent,"
    " bg: c.backgroundColor, image: c.backgroundImage, shadow: c.boxShadow, color: c.color,"
    " inner: d.querySelector('.disc') !== null}; }))"
)


def sample(words: tuple[str, ...]) -> dict:
    steps = [
        {
            "step": n,
            "name": f"步骤{n}",
            "state": word,
            "detail": "X" if n in (3, 4) else "",
            "progress": 35 if word == "运行中" else None,
            "advice": None,
            "tip": f"步骤{n}做什么\n{word}",
        }
        for n, word in enumerate(words, start=1)
    ]
    tips = {"controls": {"close_notice": "关闭提示"}, "columns": TIPS["columns"]}
    return {"project": None, "steps": steps, "recent": [], "notice": None, "tips": tips}


def with_project(state: dict) -> dict:
    info = {
        "name": "p",
        "footage": "f",
        "frame_count": 9,
        "clip_range": None,
        "caption": "9 帧",
        "frame": 0,
        "keyframe_frames": [],
        "table": build_table(None),
    }
    return {**state, "project": info}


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


def read(app, window, expected: int) -> list:
    got: list = []
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        window.view.page().runJavaScript(READ_STEPS, lambda value: got.append(value))
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            app.processEvents()
        if got and got[-1]:
            steps = json.loads(got[-1])
            if len(steps) == 7 and steps[0][1] == STATES[expected]:
                return steps
        got.clear()
    raise AssertionError("page did not show the pushed state")


def test_toolbar_shows_pushed_states():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    first = (*STATES, "可用")
    second = ("过期", "不需要", "未配置", "运行中", "已完成", "可用", "过期")
    window.state_changed.emit(with_project(sample(first)))
    window.show()
    shown = read(app, window, 0)
    assert [(n, state) for n, state, _ in shown] == list(enumerate(first, start=1))
    for _, state, label in shown[:6]:
        assert (label == "") == (state in ("可用", "已完成"))
    window.state_changed.emit(with_project(sample(second)))
    shown = read(app, window, 3)
    assert [(n, state) for n, state, _ in shown] == list(enumerate(second, start=1))
    window.close()
    assert Path(window.view.url().toLocalFile()).name == "index.html"


def test_no_project_hides_steps_and_menu_is_outside_glass():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.state_changed.emit(sample(("可用",) * 7))
    window.show()
    wait(app, 1.5)
    steps = json.loads(
        evaluate(
            app,
            window,
            "JSON.stringify(Array.from(document.querySelectorAll('[data-step]'))"
            ".map(e => [Number(e.dataset.step), e.disabled]))",
        )
    )
    assert steps == [[7, True]]
    shells = evaluate(
        app,
        window,
        "['.side', '.band'].filter(c => document.querySelector(c) !== null).length",
    )
    assert shells == 0
    centre = evaluate(
        app,
        window,
        "(() => { const r = document.querySelector('.none').getBoundingClientRect();"
        " return Math.abs((r.left + r.right) / 2 - window.innerWidth / 2) < 1; })()",
    )
    assert centre is True
    window.state_changed.emit(with_project(sample(("可用",) * 7)))
    wait(app, 0.5)
    shells = evaluate(
        app,
        window,
        "['.side', '.band'].filter(c => document.querySelector(c) !== null).length",
    )
    assert shells == 2
    evaluate(app, window, "document.querySelector('.name').click()")
    wait(app, 0.5)
    inside = evaluate(
        app,
        window,
        "(() => { const m = document.querySelector('[role=menu]');"
        " return m !== null && m.parentElement.closest('.glass') === null; })()",
    )
    assert inside is True
    window.close()


def test_no_project_scene_fills_the_window_and_is_absent_with_a_project():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    state = sample(("可用",) * 7)
    window.state_changed.emit(state)
    window.show()
    wait(app, 1.5)
    read_scene = (
        "(() => { const e = document.querySelector('[data-scene]'); if (!e) return null;"
        " const r = e.getBoundingClientRect(); const c = getComputedStyle(e);"
        " return JSON.stringify({w: r.width, h: r.height, iw: window.innerWidth,"
        " ih: window.innerHeight, image: c.backgroundImage, text: e.textContent.trim(),"
        " bad: e.querySelectorAll('img, table, canvas').length,"
        " hidden: e.getAttribute('aria-hidden'), events: c.pointerEvents,"
        " none: document.querySelector('.none').textContent}); })()"
    )
    scene = json.loads(evaluate(app, window, read_scene))
    assert scene["w"] == scene["iw"] and scene["h"] == scene["ih"]
    assert scene["image"].startswith("linear-gradient(")
    assert scene["text"] == "" and scene["bad"] == 0
    assert scene["hidden"] == "true" and scene["events"] == "none"
    assert scene["none"].startswith("没有打开的项目")
    window.state_changed.emit(with_project(state))
    wait(app, 0.5)
    assert not evaluate(app, window, read_scene)
    window.state_changed.emit(state)
    wait(app, 0.5)
    assert evaluate(app, window, read_scene)
    window.close()


def test_notice_is_centred_in_the_top_layer_and_clears_the_shells():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    state = with_project(sample(("可用",) * 7))
    state["notice"] = "该项目正被 命令行 使用（进程 4242）"
    window.state_changed.emit(state)
    window.show()
    wait(app, 1.5)
    result = json.loads(
        evaluate(
            app,
            window,
            "(() => { const n = document.querySelector('.notice');"
            " const r = n.getBoundingClientRect();"
            " const d = document.querySelector('.side').getBoundingClientRect();"
            " const mid = (d.right + 12 + window.innerWidth) / 2;"
            " return JSON.stringify({layer: n.closest('.layer') !== null,"
            " glass: n.parentElement.closest('.glass') === null,"
            " centred: Math.abs((r.left + r.right) / 2 - mid) < 1,"
            " clear: r.top >= 152,"
            " apart: r.left >= d.right || r.right <= d.left || r.top >= d.bottom"
            " || r.bottom <= d.top}); })()",
        )
    )
    assert result == {
        "layer": True,
        "glass": True,
        "centred": True,
        "clear": True,
        "apart": True,
    }
    window.close()


def dots(app, window) -> list[dict]:
    return json.loads(evaluate(app, window, READ_DOTS))


def test_six_dots_differ_and_labels_follow_the_state():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    words = ("可用", "运行中", "已完成", "过期", "不需要", "未配置", "可用")
    window.state_changed.emit(with_project(sample(words)))
    window.show()
    read(app, window, 0)
    wait(app, 0.5)
    found = {d["state"]: d for d in dots(app, window)}
    # step 1 is selected: read the other five now, step 1 (可用) after selecting step 2
    evaluate(app, window, "document.querySelector('[data-step=\"2\"]').click()")
    wait(app, 0.5)
    available = [d for d in dots(app, window) if d["step"] == 1][0]
    assert available["selected"] != "true" and available["state"] == "可用"
    keys = [
        (d["bg"], d["image"], d["shadow"], d["text"], d["inner"], d["color"])
        for d in (
            available,
            found["运行中"],
            found["已完成"],
            found["过期"],
            found["不需要"],
            found["未配置"],
        )
    ]
    assert len(set(keys)) == 6
    assert "conic-gradient" in found["运行中"]["image"]
    assert found["运行中"]["inner"] and found["运行中"]["text"] == "2"
    assert found["运行中"]["label"] == "35%"
    assert found["已完成"]["text"] == "\u2713" and found["已完成"]["label"] == ""
    assert found["过期"]["label"].startswith("过期 · ")
    assert found["未配置"]["label"].startswith("未配置 · ")
    assert found["不需要"]["label"] == "不需要"
    assert "linear-gradient" in found["未配置"]["image"]
    assert "linear-gradient" not in found["不需要"]["image"]
    selected = [d for d in dots(app, window) if d["step"] == 2][0]
    assert selected["selected"] == "true"
    window.close()


def test_clicking_a_step_only_selects_it_and_running_keeps_its_ring():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    calls: list = []
    for name in ("new_project", "open_project", "open_path", "dismiss_notice"):
        setattr(window, name, lambda *a, n=name: calls.append(n))
    words = ("可用", "运行中", "已完成", "过期", "不需要", "未配置", "可用")
    window.state_changed.emit(with_project(sample(words)))
    window.show()
    read(app, window, 0)
    wait(app, 0.5)
    amber = [d for d in dots(app, window) if d["step"] == 4][0]["bg"]
    evaluate(app, window, "document.querySelector('[data-step=\"4\"]').click()")
    wait(app, 0.5)
    chosen = [d["step"] for d in dots(app, window) if d["selected"] == "true"]
    assert chosen == [4]
    stale = [d for d in dots(app, window) if d["step"] == 4][0]
    assert stale["bg"] != amber and stale["label"].startswith("过期 · ")
    evaluate(app, window, "document.querySelector('[data-step=\"2\"]').click()")
    wait(app, 0.5)
    running = [d for d in dots(app, window) if d["step"] == 2][0]
    assert running["selected"] == "true"
    assert "conic-gradient" in running["image"] and running["text"] == "2" and running["inner"]
    wait(app, 0.3)
    assert calls == []
    window.close()


HOVER = (
    "(() => { const e = document.querySelector('[data-step=\"%d\"]');"
    " e.dispatchEvent(new PointerEvent('pointerover', {bubbles: true})); })()"
)
LEAVE = (
    "(() => { const e = document.querySelector('[data-step=\"%d\"]');"
    " e.dispatchEvent(new PointerEvent('pointerout', {bubbles: true, relatedTarget: null})); })()"
)
READ_TIP = (
    "(() => { const t = document.querySelector('.tip'); if (t === null) return 'null';"
    " return JSON.stringify({text: t.textContent, parent: t.parentElement.className,"
    " grand: t.parentElement.parentElement.tagName, glass: t.closest('.bar, .stage, .side, .band')"
    " !== null, events: getComputedStyle(t).pointerEvents}); })()"
)


def test_tip_shows_after_500_ms_in_the_layer_and_goes_at_once_on_leave():
    """UI-AC13."""
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    state = with_project(sample(("可用",) * 7))
    window.state_changed.emit(state)
    window.show()
    wait(app, 1.5)
    evaluate(app, window, HOVER % 2)
    wait(app, 0.3)
    assert evaluate(app, window, READ_TIP) == "null"
    shown = "null"
    deadline = time.monotonic() + 5
    while shown == "null" and time.monotonic() < deadline:
        wait(app, 0.05)
        shown = evaluate(app, window, READ_TIP)
    tip = json.loads(shown)
    assert tip["text"] == state["steps"][1]["tip"]
    assert tip["parent"] == "lg layer" and tip["grand"] == "BODY"
    assert tip["glass"] is False and tip["events"] == "none"
    evaluate(app, window, LEAVE % 2)
    assert evaluate(app, window, READ_TIP) == "null"
    evaluate(app, window, "document.querySelector('.name').click()")
    wait(app, 0.5)
    menu = evaluate(
        app,
        window,
        "(() => { const m = document.querySelector('[role=menu]');"
        " return m.parentElement.className === 'scrim'"
        " && m.parentElement.parentElement.className === 'lg layer'"
        " && m.parentElement.parentElement.parentElement.tagName === 'BODY'; })()",
    )
    assert menu is True
    window.close()


def test_showing_tip_follows_the_targets_new_tip_after_a_state_push():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    state = with_project(sample(("可用",) * 7))
    window.state_changed.emit(state)
    window.show()
    wait(app, 1.5)
    evaluate(app, window, HOVER % 2)
    wait(app, 0.7)
    assert json.loads(evaluate(app, window, READ_TIP))["text"] == state["steps"][1]["tip"]
    pushed = with_project(sample(("可用",) * 7))
    pushed["steps"][1]["tip"] = "步骤2做什么\n已完成"
    window.state_changed.emit(pushed)
    wait(app, 0.3)
    assert json.loads(evaluate(app, window, READ_TIP))["text"] == "步骤2做什么\n已完成"
    window.close()


def test_running_step_without_percent_says_running_and_steps_have_no_title():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    state = with_project(sample(("运行中",) + ("可用",) * 6))
    state["steps"][0]["progress"] = None
    window.state_changed.emit(state)
    window.show()
    wait(app, 1.5)
    got = json.loads(
        evaluate(
            app,
            window,
            "JSON.stringify([document.querySelector('[data-step=\"1\"] .tag').textContent,"
            " Array.from(document.querySelectorAll('[data-step]'))"
            ".some(e => e.hasAttribute('title')),"
            " getComputedStyle(document.querySelector('.tag')).textOverflow])",
        )
    )
    assert got == ["运行中", False, "ellipsis"]
    window.close()


def card_state(words: tuple[str, ...], pill: dict | None = None) -> dict:
    """A project state whose steps carry cards, as `lapse.ui_state` builds them."""
    state = with_project(sample(words))
    for step in state["steps"][:6]:
        n, word = step["step"], step["state"]
        button = None
        if n != 2 and word != "未配置":
            label = "取消" if word == "运行中" else "重跑" if word in ("过期", "已完成") else "运行"
            action = "cancel" if word == "运行中" else "run"
            button = {"label": label, "action": action, "style": "filled"}
        detail = "关键帧有改动、调色有改动" if n == 4 else step["detail"]
        step["card"] = {
            "title": f"{n} · 步骤{n}",
            "status": word + (f" · {detail}" if word in ("过期", "未配置") else ""),
            "facts": [{"text": f"事实{n}", "muted": False}],
            "controls": [],
            "lock_tip": None,
            "note": "需要在 .env.local 里设置：" if word == "未配置" else "",
            "missing": ["VAR_A", "VAR_B"] if word == "未配置" else [],
            "button": button,
        }
    state["stale_pill"] = pill
    return state


READ_CARD = (
    "(() => { const c = document.querySelector('.card'); if (c === null) return 'null';"
    " const r = c.getBoundingClientRect(); const bar = document.querySelector('.bar');"
    " return JSON.stringify({text: c.textContent, right: window.innerWidth - r.right, top: r.top,"
    " inLayer: c.closest('.layer') !== null, inBar: c.closest('.bar') !== null,"
    " button: c.querySelector('button') !== null, zCard: getComputedStyle(c).zIndex,"
    " zBar: getComputedStyle(bar).zIndex, title: c.querySelector('.card-title').textContent}); })()"
)


def read_card(app, window) -> dict | None:
    got = evaluate(app, window, READ_CARD)
    return json.loads(got) if got and got != "null" else None


def test_card_follows_the_selected_step_and_its_button_calls_the_bridge():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    calls: list = []
    window.run_step = lambda step: calls.append(("run", step))
    window.cancel_step = lambda step: calls.append(("cancel", step))
    words = ("已完成", "可用", "可用", "过期", "运行中", "未配置", "可用")
    window.state_changed.emit(card_state(words))
    window.show()
    read(app, window, 2)
    wait(app, 0.5)
    shown = read_card(app, window)
    assert shown["title"] == "1 · 步骤1" and shown["button"]
    assert 20 <= shown["right"] <= 28 and not shown["inLayer"] and not shown["inBar"]
    assert int(shown["zBar"]) > int(shown["zCard"])
    click = "document.querySelector('[data-step=\"%d\"]').click()"
    evaluate(app, window, click % 4)
    wait(app, 0.3)
    stale = read_card(app, window)
    assert stale["title"] == "4 · 步骤4" and "过期 · 关键帧有改动、调色有改动" in stale["text"]
    assert calls == []
    evaluate(app, window, click % 2)
    wait(app, 0.3)
    assert not read_card(app, window)["button"]
    evaluate(app, window, click % 6)
    wait(app, 0.3)
    missing = read_card(app, window)
    assert not missing["button"] and "VAR_A" in missing["text"] and "VAR_B" in missing["text"]
    evaluate(app, window, click % 4)
    wait(app, 0.3)
    evaluate(app, window, "document.querySelector('.card button').click()")
    evaluate(app, window, click % 5)
    wait(app, 0.3)
    evaluate(app, window, "document.querySelector('.card button').click()")
    wait(app, 0.5)
    assert calls == [("run", 4), ("cancel", 5)]
    window.close()


def test_step_seven_and_no_project_have_no_card_and_the_pill_reruns_its_step():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    calls: list = []
    window.run_step = lambda step: calls.append(step)
    window.state_changed.emit(sample(("可用",) * 7))
    window.show()
    wait(app, 0.5)
    assert read_card(app, window) is None
    pill = {"step": 5, "text": "过期 · 关键帧有改动"}
    window.state_changed.emit(
        card_state(("可用", "可用", "可用", "可用", "过期", "可用", "可用"), pill)
    )
    wait(app, 0.5)
    evaluate(app, window, "document.querySelector('.pill').click()")
    evaluate(app, window, "document.querySelector('[data-step=\"5\"]').click()")
    wait(app, 0.3)
    evaluate(app, window, "document.querySelector('.card button').click()")
    wait(app, 0.5)
    assert calls == [5, 5]
    window.close()


def test_notice_paints_above_the_card():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    state = card_state(("已完成", "可用", "可用", "可用", "可用", "可用", "可用"))
    state["notice"] = "该项目正被 命令行 使用（进程 4242）"
    window.state_changed.emit(state)
    window.show()
    wait(app, 1.0)
    got = json.loads(
        evaluate(
            app,
            window,
            "(() => { const n = document.querySelector('.notice');"
            " const c = document.querySelector('.card');"
            " const layer = n.closest('.layer');"
            " return JSON.stringify({zLayer: Number(getComputedStyle(layer).zIndex),"
            " zCard: Number(getComputedStyle(c).zIndex),"
            " layerAfterCard: !!(c.compareDocumentPosition(layer) & 4)}); })()",
        )
    )
    assert got["zLayer"] > got["zCard"] and got["layerAfterCard"]
    window.close()


def test_long_notice_stays_between_the_sidebar_and_the_card_and_the_button_works():
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    calls: list = []
    window.run_step = lambda step: calls.append(step)
    state = card_state(("已完成", "可用", "可用", "可用", "可用", "可用", "可用"))
    state["notice"] = "步骤 3 失败：" + "读回的关键帧调色和项目里的记录对不上，" * 12
    window.state_changed.emit(state)
    window.show()
    wait(app, 1.0)
    got = json.loads(
        evaluate(
            app,
            window,
            "(() => { const box = (s) => { const r = document.querySelector(s)"
            ".getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };"
            " return JSON.stringify({notice: box('.notice'), card: box('.card'),"
            " side: box('.side')}); })()",
        )
    )

    def apart(a, b):
        return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]

    assert apart(got["notice"], got["card"]) and apart(got["notice"], got["side"])
    assert got["side"][2] <= got["notice"][0] and got["notice"][2] <= got["card"][0]
    hit = evaluate(
        app,
        window,
        "(() => { const b = document.querySelector('.card button'); const r ="
        " b.getBoundingClientRect(); const e = document.elementFromPoint("
        "(r.left + r.right) / 2, (r.top + r.bottom) / 2); e.click(); return b.contains(e); })()",
    )
    wait(app, 0.3)
    assert hit is True and calls == [1]
    window.close()


CONTROLS = Path("controls-footage")
CONFIGURED = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
READ_CONTROLS = (
    "JSON.stringify(Array.from(document.querySelectorAll('.card [data-control]')).map(e => {"
    " const i = e.querySelector('input');"
    " return {key: e.dataset.control, text: e.textContent.trim(), tip: e.dataset.tip || null,"
    " disabled: i.disabled, value: i.type === 'checkbox' ? i.checked : i.value, type: i.type,"
    " accent: getComputedStyle(i).accentColor, width: i.getBoundingClientRect().width}; }))"
)
SELECT = "document.querySelector('[data-step=\"%d\"]').click()"


def controls_window(running=()):
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.state_changed.emit(build_state(Project(footage=CONTROLS), CONFIGURED, running, name="p"))
    window.show()
    read(app, window, 0)
    return app, window


def read_controls(app, window) -> list[dict]:
    wait(app, 0.3)
    return json.loads(evaluate(app, window, READ_CONTROLS))


def test_cards_of_step_four_and_six_draw_the_controls_with_the_states_values():
    """Trace (default Project, nothing running): `build_state` gives step 4 controls
    [level_enabled switch True, level_strength slider 100 "100%"] and step 6 [threshold 0.04
    "0.040", radius 7 "7 帧", strength 100 "100%"], none disabled and lock_tip None. Selecting step
    4 (index 3) shows the first two inside `.card`, step 6 the other three; a checkbox is 16 px
    wide with accent-color rgb(236, 236, 234) (#ececea); sliders are wider than the card's
    half, and the label text is the control's label followed by its text."""
    app, window = controls_window()
    evaluate(app, window, SELECT % 4)
    shown = read_controls(app, window)
    assert [c["key"] for c in shown] == ["level_enabled", "level_strength"]
    assert shown[0]["type"] == "checkbox" and shown[0]["value"] is True
    assert shown[0]["accent"] == "rgb(236, 236, 234)" and shown[0]["width"] == 16
    assert shown[0]["text"] == "自动平滑曝光"
    assert shown[1]["type"] == "range" and shown[1]["value"] == "100"
    assert shown[1]["text"] == "强度100%" and shown[1]["width"] > 150
    assert not any(c["disabled"] for c in shown)
    evaluate(app, window, SELECT % 6)
    shown = read_controls(app, window)
    assert [c["key"] for c in shown] == ["threshold", "radius", "strength"]
    assert [c["value"] for c in shown] == ["0.04", "7", "100"]
    assert [c["text"] for c in shown] == ["阈值0.040", "窗口半径7 帧", "强度100%"]
    evaluate(app, window, SELECT % 5)
    assert read_controls(app, window) == []
    window.close()


def test_running_state_disables_the_controls_and_the_tip_is_in_the_top_layer():
    """Trace (step 5 running; step 1 stays 可用, which `controls_window` waits for): every control
    of steps 4 and 6 has disabled True and the card's lock_tip is LOCK_TIP, set as `data-tip` on
    each label wrapper. Selecting step 4, both inputs are disabled and both wrappers carry
    LOCK_TIP. Hovering the second wrapper for 500 ms shows `.tip` with LOCK_TIP, a child of
    `.layer` (parent class "lg layer", grandparent BODY) and not inside `.card`."""
    app, window = controls_window(running=(5,))
    evaluate(app, window, SELECT % 4)
    shown = read_controls(app, window)
    assert [c["disabled"] for c in shown] == [True, True]
    assert [c["tip"] for c in shown] == [LOCK_TIP, LOCK_TIP]
    evaluate(
        app,
        window,
        "document.querySelectorAll('.card [data-control]')[1]"
        ".dispatchEvent(new PointerEvent('pointerover', {bubbles: true}))",
    )
    wait(app, 0.8)
    tip = json.loads(evaluate(app, window, READ_TIP))
    assert tip["text"] == LOCK_TIP and tip["parent"] == "lg layer" and tip["grand"] == "BODY"
    assert evaluate(app, window, "document.querySelector('.card .tip') === null") is True
    window.close()


def test_slider_drag_sends_nothing_before_release_and_one_call_after():
    """Trace (default project, step 4 selected, slider at 100): three `input` events with values
    80, 60, 50 set the in-between value; the label text reads "强度50%" and `calls` is still
    empty. A new state pushed mid-drag (the same default project, value 100) changes nothing: the
    text still reads "强度50%" and `calls` is empty. A native `change` event (what the browser
    fires on release) then sends once: the bridge slot runs `window.set_level_strength(50.0)`
    after QTimer.singleShot(0), so `calls == [("level_strength", 50.0)]`. The mocked window method
    does not push a state, so nothing else changes."""
    app, window = controls_window()
    calls: list = []
    window.set_level_strength = lambda value: calls.append(("level_strength", value))
    evaluate(app, window, SELECT % 4)
    read_controls(app, window)
    drag = (
        "(() => { const i = document.querySelector('[data-control=level_strength] input');"
        " const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;"
        " for (const v of [80, 60, 50]) { set.call(i, String(v));"
        " i.dispatchEvent(new Event('input', {bubbles: true})); } })()"
    )
    evaluate(app, window, drag)
    shown = read_controls(app, window)
    assert shown[1]["text"] == "强度50%" and calls == []
    window.state_changed.emit(build_state(Project(footage=CONTROLS), CONFIGURED, (), name="p"))
    shown = read_controls(app, window)
    assert shown[1]["text"] == "强度50%" and shown[1]["value"] == "50" and calls == []
    evaluate(
        app,
        window,
        "document.querySelector('[data-control=level_strength] input')"
        ".dispatchEvent(new Event('change', {bubbles: true}))",
    )
    wait(app, 0.5)
    assert calls == [("level_strength", 50.0)]
    window.close()


SIZES = ((1440, 900), (1920, 1080), (2560, 1440))
BOXES = (
    "(() => { const box = (s) => { const e = document.querySelector(s); if (!e) return null;"
    " const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };"
    " return JSON.stringify({side: box('.side'), band: box('.band'), photo: box('.photo'),"
    " bar: box('.bar'), notice: box('.notice'), card: box('.card')}); })()"
)


def sized_window(width, height, state):
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.resize(width, height)
    window.state_changed.emit(state)
    window.show()
    wait(app, 1.0)
    return app, window


def boxes(app, window) -> dict:
    return json.loads(evaluate(app, window, BOXES))


def test_sidebar_and_timeline_keep_their_pixel_sizes_at_any_window_size():
    """UI-AC1, UI-AC2 of #129: .side is 660 px wide, .band 300 px high, .photo the rest."""
    for width, height in SIZES:
        app, window = sized_window(width, height, card_state(("已完成",) * 7))
        got = boxes(app, window)
        view_height = evaluate(app, window, "window.innerHeight")
        view_width = evaluate(app, window, "window.innerWidth")
        side, band, photo = got["side"], got["band"], got["photo"]
        assert side[2] - side[0] == 660 and side[0] == 12
        assert band[3] - band[1] == 300 and photo[3] - photo[1] == view_height - 300
        assert got["bar"][3] - got["bar"][1] == 88
        assert view_width >= 1440 and view_height >= 900
        window.close()


def test_notice_centres_follow_the_fixed_pixel_formula_with_and_without_a_card():
    """UI-AC3 of #129: centre W/2 + 342 beside, W/2 + 174 aside, never wider than W - 1012."""
    for width, height in SIZES:
        for card in (False, True):
            state = card_state(("已完成",) * 7)
            state["notice"] = "步骤 3 失败：" + "读回的关键帧调色和项目里的记录对不上，" * 12
            if not card:
                state["steps"][0].pop("card")
            app, window = sized_window(width, height, state)
            got = boxes(app, window)
            view_width = evaluate(app, window, "window.innerWidth")
            notice = got["notice"]
            centre = (notice[0] + notice[2]) / 2
            assert abs(centre - (view_width / 2 + (174 if card else 342))) <= 1
            if card:
                assert notice[2] - notice[0] <= view_width - 1012 + 1
                assert notice[0] >= got["side"][2] + 8 - 1 and notice[2] <= got["card"][0] - 8 + 1
            window.close()


def timeline_window(frame_count=1062, keys=(17, 500)):
    state = with_project(sample(("已完成",) * 7))
    state["project"].update(frame_count=frame_count, keyframe_frames=list(keys), frame=10)
    app, window = sized_window(1600, 1000, state)
    calls: list = []
    window.set_frame = lambda frame: calls.append(frame)
    return app, window, calls


FIRE = (
    "(() => { const s = document.querySelector('.seek'); const r = s.getBoundingClientRect();"
    " const fire = (type, ratio) => s.dispatchEvent(new PointerEvent(type, {bubbles: true,"
    " pointerId: 1, clientX: r.left + r.width * ratio, clientY: r.top + 20}));"
    " const frame = () => document.querySelector('.stage').dataset.frame;"
    " const ph = () => document.querySelector('.grab').getBoundingClientRect().left;"
    " const got = []; fire('pointerdown', %s); got.push([frame(), ph()]);"
    " %s"
    " return JSON.stringify({got, r: [r.left, r.right]}); })()"
)


def test_dragging_the_timeline_calls_the_backend_once_on_release():
    """UI-AC5 to UI-AC7 of #129 with 1062 frames: 50% -> frame 531, 80% -> 849, then up."""
    app, window, calls = timeline_window()
    move = "fire('pointermove', 0.8); got.push([frame(), ph()]);"
    first = json.loads(evaluate(app, window, FIRE % ("0.5", move)))
    wait(app, 0.2)
    assert calls == [] and [int(f) for f, _ in first["got"]] == [531, 849]
    assert first["got"][1][1] > first["got"][0][1]
    evaluate(app, window, FIRE % ("0.8", "fire('pointerup', 0.8);"))
    wait(app, 0.3)
    assert calls == [849]
    # the released frame stays on screen until a pushed state carries it
    assert evaluate(app, window, "document.querySelector('.stage').dataset.frame") == "849"
    evaluate(app, window, FIRE % ("0.0", "fire('pointermove', -0.5); fire('pointerup', -0.5);"))
    evaluate(app, window, FIRE % ("1.0", "fire('pointermove', 1.5); fire('pointerup', 1.5);"))
    wait(app, 0.3)
    assert calls == [849, 0, 1061]
    window.close()


def test_keyframe_markers_are_centred_on_the_playhead_position_of_their_frame():
    """Marker centre = seek left + seek width * frame / last index, equal to the playhead centre."""
    keys = (0, 17, 531, 1061)
    for width, height in ((1440, 900), (2560, 1440)):
        state = with_project(sample(("已完成",) * 7))
        state["project"].update(frame_count=1062, keyframe_frames=list(keys), frame=0)
        app, window = sized_window(width, height, state)
        for k in keys:
            state["project"]["frame"] = k
            window.state_changed.emit(state)
            wait(app, 0.3)
            got = json.loads(
                evaluate(
                    app,
                    window,
                    "(() => { const c = (e) => { const r = e.getBoundingClientRect();"
                    " return (r.left + r.right) / 2; };"
                    " const s = document.querySelector('.seek').getBoundingClientRect();"
                    " const m = Array.from(document.querySelectorAll('.km'))"
                    f".find(b => b.getAttribute('aria-label').endsWith(' ' + '{k:04d}'));"
                    " const g = document.querySelector('.grab');"
                    " return JSON.stringify({marker: c(m), grab: c(g), left: s.left,"
                    " width: s.width}); })()",
                )
            )
            expected = got["left"] + got["width"] * k / 1061
            assert abs(got["marker"] - expected) <= 1
            assert abs(got["marker"] - got["grab"]) <= 1
        window.close()


def test_a_click_without_moving_calls_the_backend_only_when_the_frame_differs():
    app, window, calls = timeline_window(frame_count=11)
    evaluate(app, window, FIRE % ("1.0", "fire('pointerup', 1.0);"))
    wait(app, 0.3)
    assert calls == []
    evaluate(app, window, FIRE % ("0.0", "fire('pointerup', 0.0);"))
    wait(app, 0.3)
    assert calls == [0]
    window.close()


def test_keyframe_markers_are_24_px_buttons_that_set_their_frame_and_cannot_drag():
    app, window, calls = timeline_window()
    sizes = json.loads(
        evaluate(
            app,
            window,
            "JSON.stringify(Array.from(document.querySelectorAll('.km')).map(b => {"
            " const r = b.getBoundingClientRect(); return [r.width, r.height]; }))",
        )
    )
    assert sizes == [[24, 24], [24, 24]]
    evaluate(app, window, "document.querySelectorAll('.km')[1].click()")
    wait(app, 0.3)
    assert calls == [500]
    before = evaluate(app, window, "document.querySelector('.stage').dataset.frame")
    evaluate(
        app,
        window,
        "(() => { const b = document.querySelector('.km'); const r = b.getBoundingClientRect();"
        " for (const t of ['pointerdown', 'pointermove', 'pointerup']) b.dispatchEvent("
        "new PointerEvent(t, {bubbles: true, pointerId: 1, clientX: r.left + 200,"
        " clientY: r.top}));"
        " })()",
    )
    wait(app, 0.3)
    assert evaluate(app, window, "document.querySelector('.stage').dataset.frame") == before
    assert calls == [500]
    window.close()


def test_a_frame_without_a_preview_shows_the_missing_text_while_dragging():
    app, window, calls = timeline_window()
    text = evaluate(app, window, "document.querySelector('.photo').textContent.trim()")
    assert text == "未生成"
    got = json.loads(evaluate(app, window, FIRE % ("0.1", "fire('pointermove', 0.9);")))
    assert [int(f) for f, _ in got["got"]] == [106] and calls == []
    window.close()


TABLE_ROWS = 2000
AMBER = "rgb(242, 161, 46)"
ORANGE_RED = "rgb(255, 125, 82)"


def table_state(frame=0, rows=TABLE_ROWS):
    """A pushed state with a sample table: stray frame 5, gap frame 6, filled 7, row 10 over."""
    marks = {5: ["疑似乱帧"], 6: ["断档"], 7: ["补值"]}
    base = TableBase(
        frames=list(range(rows)),
        files=[f"F{i:04d}.ARW" for i in range(rows)],
        times=[datetime(2025, 1, 1, 18) + timedelta(seconds=2 * i) for i in range(rows)],
        shutter=[1 / 250] * rows,
        aperture=[8.0] * rows,
        iso=[100.0] * rows,
        lum=[None if i == 2 else 0.5 for i in range(rows)],
        corr=[None] * rows,
        key=[None] * rows,
        marks=[marks.get(i, []) for i in range(rows)],
    )
    scores = [0.01] * rows
    scores[10] = 0.9
    table = build_table(base, None, scores, list(range(rows)), 0.05)
    state = with_project(sample(("已完成",) * 7))
    state["project"].update(frame_count=rows, frame=frame, keyframe_frames=[3, 9], table=table)
    return state


def table_window(frame=0):
    app, window = sized_window(1600, 1000, table_state(frame))
    calls: list = []
    window.set_frame = lambda n: calls.append(n)
    return app, window, calls


READ_ROWS = (
    "(() => { const s = document.querySelector('.tbl-scroll'); const r = s.getBoundingClientRect();"
    " const rows = Array.from(document.querySelectorAll('.side [role=row][data-frame]'));"
    " const sel = rows.find(e => e.dataset.selected === 'true');"
    " const b = sel ? sel.getBoundingClientRect() : null;"
    " return JSON.stringify({n: rows.length, frames: rows.map(e => Number(e.dataset.frame)),"
    " top: s.scrollTop, height: s.scrollHeight, back: document.querySelector('.tbl-back') !== null,"
    " stage: document.querySelector('.stage').dataset.frame,"
    " selected: sel ? Number(sel.dataset.frame) : null,"
    " inView: b !== null && b.top >= r.top - 0.5 && b.bottom <= r.bottom + 0.5}); })()"
)


def read_rows(app, window) -> dict:
    return json.loads(evaluate(app, window, READ_ROWS))


def scroll_to(app, window, top: int, user: bool = True) -> None:
    """Set the scroll position; with `user`, a wheel event comes first (only user input pauses)."""
    wheel = "s.dispatchEvent(new WheelEvent('wheel', {bubbles: true, deltaY: 1}));" if user else ""
    evaluate(
        app,
        window,
        f"(() => {{ const s = document.querySelector('.tbl-scroll'); {wheel}"
        f" s.scrollTop = {top}; }})()",
    )
    wait(app, 0.4)  # the scroll event is asynchronous


def test_table_renders_only_the_visible_rows_and_scrolls_to_any_frame():
    app, window, calls = table_window()
    got = read_rows(app, window)
    assert 0 < got["n"] < 100 and got["height"] >= TABLE_ROWS * 24 and got["frames"][0] == 0
    scroll_to(app, window, 999 * 24)
    got = read_rows(app, window)
    assert 0 < got["n"] < 100 and got["frames"][0] <= 999 <= got["frames"][-1]
    scroll_to(app, window, TABLE_ROWS * 24)
    assert read_rows(app, window)["frames"][-1] == TABLE_ROWS - 1
    assert calls == []
    window.close()


def test_the_table_follows_the_frame_and_a_manual_scroll_pauses_it():
    app, window, calls = table_window()
    window.state_changed.emit(table_state(1500))
    wait(app, 0.5)
    got = read_rows(app, window)
    assert got["selected"] == 1500 and got["inView"] and not got["back"]
    scroll_to(app, window, 0)
    got = read_rows(app, window)
    assert got["back"] and got["stage"] == "1500" and calls == []
    window.state_changed.emit(table_state(700))
    wait(app, 0.5)
    got = read_rows(app, window)
    assert not got["back"] and got["selected"] == 700 and got["inView"]
    scroll_to(app, window, 0)
    assert read_rows(app, window)["back"]
    evaluate(app, window, "document.querySelector('.tbl-back').click()")
    wait(app, 0.5)
    got = read_rows(app, window)
    assert not got["back"] and got["inView"] and got["stage"] == "700" and calls == []
    window.close()


def test_a_scroll_the_program_or_the_browser_makes_does_not_pause_the_follow():
    app, window, calls = table_window()
    window.state_changed.emit(table_state(1900))
    wait(app, 0.5)
    scroll_to(app, window, 0, user=False)
    assert not read_rows(app, window)["back"]
    # a shorter table clamps scrollTop in the browser: that is not the user scrolling
    window.state_changed.emit(table_state(1100, rows=1200))
    wait(app, 0.8)
    got = read_rows(app, window)
    assert not got["back"] and got["selected"] == 1100 and got["inView"]
    window.close()


def test_a_new_table_with_the_same_row_count_is_followed_again():
    app, window, calls = table_window()
    window.state_changed.emit(table_state(1500))
    wait(app, 0.5)
    shifted = table_state(1500)
    table = shifted["project"]["table"]
    table["frames"] = [f + 300 for f in table["frames"]]
    shifted["project"]["frame"] = 1500
    window.state_changed.emit(shifted)
    wait(app, 0.5)
    got = read_rows(app, window)
    assert got["selected"] == 1500 and got["inView"] and not got["back"]
    window.close()


def test_clicking_a_row_calls_set_frame_once_and_a_timeline_drag_moves_the_table():
    app, window, calls = table_window()
    scroll_to(app, window, 100 * 24)
    evaluate(app, window, "document.querySelector('.side [data-frame=\"104\"]').click()")
    wait(app, 0.3)
    assert calls == [104]
    move = "fire('pointermove', 0.9);"
    evaluate(app, window, FIRE % ("0.1", move))
    wait(app, 0.4)
    got = read_rows(app, window)
    assert got["selected"] == int(got["stage"]) and got["selected"] > 1500 and got["inView"]
    evaluate(app, window, FIRE % ("0.9", "fire('pointerup', 0.9);"))
    window.close()


def test_table_colours_and_missing_values():
    app, window, _ = table_window()
    got = json.loads(
        evaluate(
            app,
            window,
            "(() => { const q = (f, c) => document.querySelector("
            '`.side [data-frame="${f}"] [data-col="${c}"]`);'
            " const color = (f, c) => getComputedStyle(q(f, c)).color;"
            " const amber = Array.from(document.querySelectorAll('.side [role=cell]'))"
            ".filter(e => getComputedStyle(e).color === 'rgb(242, 161, 46)')"
            ".map(e => e.dataset.col);"
            " return JSON.stringify({over: color(10, 'score'), plain: color(11, 'score'),"
            " stray: color(5, 'flags'), gap: color(6, 'flags'), filled: color(7, 'flags'),"
            " amber, none: q(1, 'correction').textContent, text: q(7, 'flags').textContent}); })()",
        )
    )
    assert got["over"] == AMBER and got["plain"] != AMBER
    assert got["stray"] == ORANGE_RED and got["gap"] == ORANGE_RED and got["filled"] != ORANGE_RED
    assert got["amber"] == ["score"] and got["none"] == "—" and got["text"] == "补值"
    window.close()


def test_column_headers_carry_the_tips_and_show_the_card_on_hover():
    app, window, _ = table_window()
    got = json.loads(
        evaluate(
            app,
            window,
            "JSON.stringify(Array.from(document.querySelectorAll('.side [role=columnheader]'))"
            ".map(e => [e.textContent, e.dataset.tip]))",
        )
    )
    assert len(got) == 12 and got[0] == ["序号", TIPS["columns"]["index"]]
    assert [tip for _, tip in got] == list(TIPS["columns"].values())
    evaluate(
        app,
        window,
        "document.querySelector('.side [role=columnheader]')"
        ".dispatchEvent(new PointerEvent('pointerover', {bubbles: true}))",
    )
    wait(app, 0.8)
    assert json.loads(evaluate(app, window, READ_TIP))["text"] == TIPS["columns"]["index"]
    window.close()
