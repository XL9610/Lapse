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
    " (e.dataset.state === '已完成' ? e.title : e.textContent).includes(e.dataset.state)]))"
)


def sample(words: tuple[str, ...]) -> dict:
    steps = [
        {"step": n, "name": f"步骤{n}", "state": word, "detail": "X" if n == 3 else ""}
        for n, word in enumerate(words, start=1)
    ]
    return {"project": None, "steps": steps, "recent": [], "notice": None}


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
    assert all(has_text for _, _, has_text in shown[:6])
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
