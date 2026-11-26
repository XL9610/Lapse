"""UI-AC1: the toolbar shows the state words of the pushed JSON. Run with `--gui`."""

import json
import time
from pathlib import Path

import pytest

from lapse.core.project import Project
from lapse.lightcraft import LightCraftConfig
from lapse.ui_state import LOCK_TIP, STATES, build_state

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
    tips = {"controls": {"close_notice": "关闭提示"}}
    return {"project": None, "steps": steps, "recent": [], "notice": None, "tips": tips}


def with_project(state: dict) -> dict:
    info = {"name": "p", "footage": "f", "frame_count": 9, "clip_range": None, "caption": "9 帧"}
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
        "['.side', '.source', '.band'].filter(c => document.querySelector(c) !== null).length",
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
        "['.side', '.source', '.band'].filter(c => document.querySelector(c) !== null).length",
    )
    assert shells == 3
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
    assert evaluate(app, window, read_scene) is None
    window.state_changed.emit(state)
    wait(app, 0.5)
    assert evaluate(app, window, read_scene) is not None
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
            " const s = document.querySelector('.source').getBoundingClientRect();"
            " const d = document.querySelector('.side').getBoundingClientRect();"
            " const mid = (d.right + 12 + window.innerWidth) / 2;"
            " return JSON.stringify({layer: n.closest('.layer') !== null,"
            " glass: n.parentElement.closest('.glass') === null,"
            " centred: Math.abs((r.left + r.right) / 2 - mid) < 1,"
            " clear: r.top >= s.bottom,"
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
    return None if got in (None, "null") else json.loads(got)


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
