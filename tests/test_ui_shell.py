"""UI-AC1: the toolbar shows the state words of the pushed JSON. Run with `--gui`."""

import json
import time
from pathlib import Path

import pytest

from lapse.ui_state import STATES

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
    wait(app, 0.4)
    tip = json.loads(evaluate(app, window, READ_TIP))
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
