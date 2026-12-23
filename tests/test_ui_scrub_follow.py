"""The monitor follows the scope drag (#250, step one of #207): while the scope is dragged the page
asks `set_frame` for the newest dragged frame, one request at a time. Run with `--gui`."""

import pytest

from lapse import guard
from tests.test_ui_shell import (
    SCOPE_COUNT,
    evaluate,
    open_window,
    pointer,
    push,
    release_windows,
    scope_info,
    scope_state,
    scope_x,
    wait,
    wait_for,
    write_photo,
)

pytestmark = pytest.mark.gui


@pytest.fixture(autouse=True)
def window_teardown():
    yield
    guard.reset()
    release_windows()


BADGE = "(document.querySelector('[data-overlay=tl] [data-tag]') || {textContent: ''}).textContent"
REASON = "(document.querySelector('[data-reason]') || {textContent: ''}).textContent"


def badge(app, window) -> str:
    return evaluate(app, window, BADGE)


def playhead(app, window) -> float:
    return scope_info(app, window)["playhead"]


def at(row: int) -> float:
    return row / (SCOPE_COUNT - 1)


def state_at(frame: int, photo=None) -> dict:
    """The scope state with the cursor on `frame`. With a photo the monitor draws it, with its
    badge (source and frame); without one it reads 未生成 and its reason names the frame."""
    state = scope_state(frame)
    monitor = state["project"]["monitor"]
    if photo is None:
        monitor["reason"] = f"帧 {frame:04d}"
    else:
        monitor.update(image=photo.as_uri(), size=[300, 200], aspect=1.5, missing=None, reason=None)
    return state


def emit(app, window, state: dict) -> None:
    window.state_changed.emit(state)
    wait(app, 0.05)


def quiet_window(tmp_path, frame: int = 30, *, image: bool = True):
    """A window on the scope state whose own session pushes nothing; returns the photo too."""
    photo = write_photo(tmp_path / "a.jpg", (300, 200)) if image else None
    app, window = open_window(state_at(frame, photo), (1600, 1000))
    window.session.on_change = None
    push(app, window, state_at(frame, photo))
    return app, window, photo


def test_scrub_the_monitor_badge_follows_the_pointer_before_release(tmp_path):
    app, window, photo = quiet_window(tmp_path)
    info = scope_info(app, window)
    calls: list = []

    def answer(n):
        calls.append(n)
        window.state_changed.emit(state_at(n, photo))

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


def test_scrub_a_slow_state_leaves_one_request_in_flight_for_the_newest_frame(tmp_path):
    from PySide6.QtCore import QTimer

    app, window, photo = quiet_window(tmp_path)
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
            window.state_changed.emit(state_at(n, photo))

        QTimer.singleShot(500, window, answer)

    window.set_frame = slow
    x, y = scope_x(info, 40)
    pointer(app, window, "press", x, y)
    for i, row in enumerate(rows):
        dragged[0] = i
        x, y = scope_x(info, row)
        pointer(app, window, "move", x, y)
        there = pytest.approx(at(row), abs=0.003)
        wait_for(app, lambda there=there: playhead(app, window) == there)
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


def test_scrub_release_sends_the_released_frame_last_and_the_playhead_never_moves_back(tmp_path):
    app, window, photo = quiet_window(tmp_path)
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
    emit(app, window, state_at(40, photo))  # the answer to the first request, an older frame
    assert playhead(app, window) == pytest.approx(at(80), abs=0.003)
    assert scope_info(app, window)["current"] == "80"
    assert calls == [40, 80]
    pointer(app, window, "release", x, y)
    assert calls == [40, 80]  # the release waits for the request in flight
    # a tick or a progress patch for another frame must not end the drag (it ends 500 ms after
    # the release at the latest, so these checks are quick)
    emit(app, window, state_at(60, photo))
    assert playhead(app, window) == pytest.approx(at(80), abs=0.003)
    assert scope_info(app, window)["current"] == "80"
    assert calls == [40, 80, 80]
    emit(app, window, state_at(80, photo))  # the released frame ends the drag
    assert badge(app, window).endswith("0080")
    assert playhead(app, window) == pytest.approx(at(80), abs=0.003)
    window.close()


def test_scrub_a_frame_without_an_image_is_drawn_and_the_drag_goes_on(tmp_path):
    app, window, photo = quiet_window(tmp_path, image=False)
    info = scope_info(app, window)
    calls: list = []

    def answer(n):
        calls.append(n)
        window.state_changed.emit(state_at(n))

    window.set_frame = answer
    x, y = scope_x(info, 40)
    pointer(app, window, "press", x, y)
    wait(app, 0.3)
    assert evaluate(app, window, REASON) == "帧 0040"  # drawn as 未生成, no picture
    x, y = scope_x(info, 70)
    pointer(app, window, "move", x, y)
    wait(app, 0.3)
    assert evaluate(app, window, REASON) == "帧 0070"
    assert calls[-1] == 70
    pointer(app, window, "release", x, y)
    wait(app, 0.3)
    assert evaluate(app, window, REASON) == "帧 0070"
    window.close()
