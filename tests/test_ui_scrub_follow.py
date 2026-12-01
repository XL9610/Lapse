"""The monitor follows the scope drag (#250, step one of #207): while the scope is dragged the page
asks `set_frame` for the newest dragged frame, one request at a time. Run with `--gui`."""

import pytest

from tests.test_ui_shell import (
    SCOPE_COUNT,
    evaluate,
    open_window,
    pointer,
    push,
    scope_info,
    scope_state,
    scope_x,
    wait,
)

pytestmark = pytest.mark.gui

BADGE = "(document.querySelector('[data-overlay=tl] [data-tag]') || {textContent: ''}).textContent"
MISSING = "(document.querySelector('[data-missing]') || {textContent: ''}).textContent"


def badge(app, window) -> str:
    return evaluate(app, window, BADGE)


def playhead(app, window) -> float:
    return scope_info(app, window)["playhead"]


def at(row: int) -> float:
    return row / (SCOPE_COUNT - 1)


def quiet_window(frame: int = 30):
    """A window on the scope state whose own session pushes nothing."""
    app, window = open_window(scope_state(frame), (1600, 1000))
    window.session.on_change = None
    push(app, window, scope_state(frame))
    return app, window


def test_scrub_the_monitor_badge_follows_the_pointer_before_release():
    app, window = quiet_window()
    info = scope_info(app, window)
    calls: list = []

    def answer(n):
        calls.append(n)
        window.state_changed.emit(scope_state(n))

    window.set_frame = answer
    assert badge(app, window).endswith("0030")
    x, y = scope_x(info, 40)
    pointer(app, window, "press", x, y)
    wait(app, 0.3)
    assert badge(app, window).endswith("0040")
    for row in (90, 120):
        x, y = scope_x(info, row)
        pointer(app, window, "move", x, y)
        wait(app, 0.3)
        assert badge(app, window).endswith(f"{row:04d}")  # before pointerup
        assert playhead(app, window) == pytest.approx(at(row), abs=0.003)
    pointer(app, window, "release", x, y)
    wait(app, 0.3)
    assert calls[-1] == 120
    assert badge(app, window).endswith("0120")
    window.close()


def test_scrub_a_slow_state_leaves_one_request_in_flight_for_the_newest_frame():
    from PySide6.QtCore import QTimer

    app, window = quiet_window()
    info = scope_info(app, window)
    rows = [50, 60, 70, 80, 90, 100, 110, 120]
    calls: list = []
    newest: list = []  # the index in `rows` the test had dragged to when each call arrived
    open_requests = [0]
    most = [0]
    dragged = [0]

    def slow(n):
        calls.append(n)
        newest.append(dragged[0])
        open_requests[0] += 1
        most[0] = max(most[0], open_requests[0])

        def answer():
            open_requests[0] -= 1
            window.state_changed.emit(scope_state(n))

        QTimer.singleShot(500, window, answer)

    window.set_frame = slow
    x, y = scope_x(info, 40)
    pointer(app, window, "press", x, y)
    for i, row in enumerate(rows):
        dragged[0] = i
        x, y = scope_x(info, row)
        pointer(app, window, "move", x, y)
    assert most[0] == 1
    assert len(calls) < len(rows) + 1
    assert calls[0] == 40
    # a call made after the first answer carries the newest frame dragged then (a move still on its
    # way to the page at that moment may be one row behind)
    for n, seen in zip(calls[1:], newest[1:], strict=True):
        assert n in rows[max(seen - 1, 0) : seen + 1]
    assert calls[1:] == sorted(calls[1:])
    wait(app, 1.2)
    pointer(app, window, "release", x, y)
    wait(app, 1.5)
    assert calls[-1] == 120 and most[0] == 1
    assert badge(app, window).endswith("0120")
    window.close()


def test_scrub_release_sends_the_released_frame_last_and_the_playhead_never_moves_back():
    app, window = quiet_window()
    info = scope_info(app, window)
    calls: list = []
    window.set_frame = lambda n: calls.append(n)  # the test answers by hand
    x, y = scope_x(info, 40)
    pointer(app, window, "press", x, y)
    wait(app, 0.2)
    assert calls == [40]
    x, y = scope_x(info, 80)
    pointer(app, window, "move", x, y)
    wait(app, 0.2)
    assert calls == [40]  # one request in flight: nothing more until a state arrives
    assert playhead(app, window) == pytest.approx(at(80), abs=0.003)
    push(app, window, scope_state(40))  # the answer to the first request, an older frame
    assert playhead(app, window) == pytest.approx(at(80), abs=0.003)
    assert scope_info(app, window)["current"] == "80"
    assert calls == [40, 80]
    pointer(app, window, "release", x, y)
    wait(app, 0.2)
    assert calls == [40, 80]  # the release waits for the request in flight
    push(app, window, scope_state(60))  # a state for an older frame does not end the drag
    assert playhead(app, window) == pytest.approx(at(80), abs=0.003)
    assert scope_info(app, window)["current"] == "80"
    assert calls == [40, 80, 80]
    push(app, window, scope_state(30))  # the answer to the released frame ends the drag
    assert scope_info(app, window)["current"] == "30"
    push(app, window, scope_state(80))
    assert badge(app, window).endswith("0080")
    assert playhead(app, window) == pytest.approx(at(80), abs=0.003)
    window.close()


def test_scrub_a_frame_without_an_image_is_drawn_and_the_drag_goes_on():
    app, window = quiet_window()
    info = scope_info(app, window)
    calls: list = []

    def answer(n):
        calls.append(n)
        window.state_changed.emit(scope_state(n))

    window.set_frame = answer
    x, y = scope_x(info, 40)
    pointer(app, window, "press", x, y)
    wait(app, 0.3)
    assert "未生成" in evaluate(app, window, MISSING)
    x, y = scope_x(info, 70)
    pointer(app, window, "move", x, y)
    wait(app, 0.3)
    assert "未生成" in evaluate(app, window, MISSING)
    assert badge(app, window).endswith("0070")
    assert calls[-1] == 70
    pointer(app, window, "release", x, y)
    wait(app, 0.3)
    assert badge(app, window).endswith("0070")
    window.close()
