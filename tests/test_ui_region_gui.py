# ruff: noqa: E501  (the page scripts below are long lines of JavaScript)
"""UI-AC25 (UI-R25): the 参考区域 key, the dragged box, 清除, Esc, the 过渡 parameter and the new keys
and texts inside their boxes in both languages. Run with `--gui`. The session side is
`tests/test_ui_region.py`."""

from pathlib import Path

import pytest

from lapse import i18n
from lapse.core.project import Project
from lapse.ui_state import MonitorInput, TableBase, build_state, build_table, region_view
from tests.test_i18n_gui import CUT, click_step
from tests.test_ui_shell import (
    CONFIGURED,
    TOOLS,
    evaluate,
    js_json,
    open_window,
    pointer,
    project,
    push,
    release_windows,
    viewport_or_skip,
    wait,
    wait_for,
    write_photo,
)

pytestmark = pytest.mark.gui

COUNT = 6
STORED = (0.25, 0.25, 0.75, 0.75)


@pytest.fixture(autouse=True)
def window_teardown():
    yield
    release_windows()


@pytest.fixture(params=["zh", "en"])
def language(request):
    i18n.set_language(request.param)
    return request.param


def region_state(
    photo,
    *,
    active=False,
    current=None,
    can_edit=True,
    reason=None,
    remeter=False,
    curve="linear",
    notice=None,
) -> dict:
    """A state with steps 1, 4, 5 done, the browse image on the monitor and the region keys."""
    from datetime import datetime

    p = project(1, 4, 5)
    p.clip_range = (1, 4)
    p.region = current
    p.curve = curve
    base = TableBase(
        list(range(COUNT)),
        [f"DSC{i:04d}.ARW" for i in range(COUNT)],
        [datetime(2026, 1, 1, 17, 2, 5 + i) for i in range(COUNT)],
        [0.004] * COUNT,
        [8.0] * COUNT,
        [100.0] * COUNT,
        [0.1] * COUNT,
        [0.1] * COUNT,
        [False] * COUNT,
        [[] for _ in range(COUNT)],
        [True] * COUNT,
    )
    available = {"browse": True, "visual": True, "deflick": True}
    return build_state(
        p,
        CONFIGURED,
        name="p",
        frame_count=COUNT,
        frame=2,
        table=build_table(base),
        monitor=MonitorInput("browse", available, photo.as_uri(), (1920, 1080)),
        notice=notice,
        region=region_view(can_edit, reason, active, current, remeter),
        **TOOLS,
    )


def remeter_notice() -> dict:
    from lapse.ui_session import remeter_notice

    return remeter_notice()


def box_of(app, window, selector: str) -> list[float]:
    return js_json(
        app,
        window,
        f"(() => {{ const e = document.querySelector({selector!r}); if (e === null) return null;"
        " const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })()",
    )


def center(box: list[float]) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def press_key(app, window, selector: str, until=None) -> None:
    """Press the key and wait until ``until()`` holds; without it (a press that must do nothing has
    no condition to wait for) a fixed time."""
    x, y = center(box_of(app, window, selector))
    pointer(app, window, "press", x, y)
    pointer(app, window, "release", x, y)
    if until is None:
        wait(app, 0.3)
    else:
        wait_for(app, until)


def drag(app, window, photo_box, start, end, release=True) -> None:
    """Press at ``start`` and move to ``end`` (fractions of the photo box), then release."""
    left, top, right, bottom = photo_box
    point = lambda f: (left + (right - left) * f[0], top + (bottom - top) * f[1])  # noqa: E731
    pointer(app, window, "press", *point(start))
    pointer(app, window, "move", *point(end))
    if release:
        pointer(app, window, "release", *point(end))
        wait(app, 0.3)


def test_the_key_enters_the_mode_and_a_drag_saves_the_dragged_box(tmp_path):
    photo = write_photo(tmp_path / "a.jpg", (1920, 1080))
    app, window = open_window(region_state(photo), (1600, 1000))
    calls: list = []

    def enter():
        calls.append("enter")
        window.state_changed.emit(region_state(photo, active=True))

    window.enter_region = enter
    window.set_region = lambda *box: calls.append(("set_region", *box))
    assert evaluate(app, window, "document.querySelector('[data-region-box]') === null")
    selecting = "document.querySelector('[data-photo]').dataset.selecting"
    press_key(app, window, "[data-region-key]", lambda: evaluate(app, window, selecting) == "true")
    assert calls == ["enter"]
    assert evaluate(app, window, selecting) == "true"
    assert evaluate(app, window, "document.querySelector('[data-region-box]') === null")  # none set
    photo_box = box_of(app, window, "[data-photo]")
    drag(app, window, photo_box, (0.2, 0.2), (0.6, 0.7), release=False)
    drawn = box_of(app, window, "[data-region-box]")
    width, height = photo_box[2] - photo_box[0], photo_box[3] - photo_box[1]
    assert drawn[0] == pytest.approx(photo_box[0] + 0.2 * width, abs=2)  # the pointer's box
    assert drawn[3] == pytest.approx(photo_box[1] + 0.7 * height, abs=2)
    pointer(app, window, "release", photo_box[0] + 0.6 * width, photo_box[1] + 0.7 * height)
    wait_for(app, lambda: len(calls) == 2)
    assert len(calls) == 2 and calls[1][0] == "set_region"
    assert calls[1][1:] == pytest.approx((0.2, 0.2, 0.6, 0.7), abs=0.01)
    # the state brings the aligned box: the frame jumps to it
    window.state_changed.emit(region_state(photo, active=True, current=STORED))
    wait_for(
        app,
        lambda: abs(box_of(app, window, "[data-region-box]")[0] - photo_box[0] - 0.25 * width) <= 2,
    )
    drawn = box_of(app, window, "[data-region-box]")
    assert drawn[0] == pytest.approx(photo_box[0] + 0.25 * width, abs=2)
    assert drawn[2] == pytest.approx(photo_box[0] + 0.75 * width, abs=2)
    window.close()


def test_a_click_a_pointercancel_and_esc_during_a_drag_save_nothing(tmp_path):
    photo = write_photo(tmp_path / "a.jpg", (1920, 1080))
    app, window = open_window(region_state(photo, active=True, current=STORED), (1600, 1000))
    calls: list = []
    window.set_region = lambda *box: calls.append(("set_region", *box))
    window.leave_region = lambda: calls.append("leave")
    photo_box = box_of(app, window, "[data-photo]")
    drag(app, window, photo_box, (0.5, 0.5), (0.5, 0.5))  # a click without movement
    assert calls == [] and window.session.notice is None
    drag(app, window, photo_box, (0.1, 0.1), (0.4, 0.4), release=False)
    evaluate(
        app,
        window,
        "document.querySelector('[data-photo]').dispatchEvent("
        "new PointerEvent('pointercancel', {pointerId: 1, bubbles: true}))",
    )
    pointer(app, window, "release", photo_box[0] + 10, photo_box[1] + 10)
    wait(app, 0.3)
    assert calls == []
    drawn = box_of(app, window, "[data-region-box]")
    assert drawn[0] == pytest.approx(
        photo_box[0] + STORED[0] * (photo_box[2] - photo_box[0]), abs=2
    )  # back to the stored box
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    target = window.view.focusProxy() or window.view
    drag(app, window, photo_box, (0.1, 0.1), (0.4, 0.4), release=False)
    QTest.keyClick(target, Qt.Key.Key_Escape)  # drops the drag
    pointer(app, window, "release", photo_box[0] + 10, photo_box[1] + 10)
    wait(app, 0.3)
    assert calls == []
    QTest.keyClick(target, Qt.Key.Key_Escape)  # leaves the mode
    wait_for(app, lambda: calls == ["leave"])
    assert calls == ["leave"]
    window.close()


def test_clear_shows_only_in_the_mode_with_a_region_and_the_key_toggles(tmp_path):
    photo = write_photo(tmp_path / "a.jpg", (1920, 1080))
    app, window = open_window(region_state(photo, active=True), (1600, 1000))
    assert box_of(app, window, "[data-region-clear]") is None
    push(app, window, region_state(photo, active=False, current=STORED))
    assert box_of(app, window, "[data-region-clear]") is None
    assert box_of(app, window, "[data-region-box]") is None  # no frame outside the mode
    push(app, window, region_state(photo, active=True, current=STORED))
    assert box_of(app, window, "[data-region-clear]") is not None
    assert box_of(app, window, "[data-region-note]") is not None
    calls: list = []
    window.clear_region = lambda: calls.append("clear")
    window.leave_region = lambda: calls.append("leave")
    press_key(app, window, "[data-region-clear]", lambda: calls == ["clear"])
    press_key(app, window, "[data-region-key]", lambda: len(calls) == 2)  # pressed again: leaves
    assert calls == ["clear", "leave"]
    window.close()


def test_the_transition_parameter_switches_on_minus_and_plus(tmp_path):
    photo = write_photo(tmp_path / "a.jpg", (1920, 1080))
    app, window = open_window(region_state(photo), (1600, 1000))
    calls: list = []
    window.set_curve = lambda value: calls.append(value)
    click_step(app, window, 4)
    fields = js_json(
        app,
        window,
        "Array.from(document.querySelectorAll('.fld')).map(e => [e.textContent,"
        " e.getAttribute('aria-pressed')])",
    )
    assert len(fields) == 3 and fields[2][1] == "false"
    chosen = "document.querySelector('[data-param=curve]').getAttribute('aria-pressed')"
    press_key(app, window, '[data-param="curve"]', lambda: evaluate(app, window, chosen) == "true")
    press_key(app, window, '[data-adjust="minus"]', lambda: len(calls) == 1)
    press_key(app, window, '[data-adjust="plus"]', lambda: len(calls) == 2)
    assert calls == ["smooth", "smooth"]
    window.close()


def test_a_disabled_key_and_parameter_do_not_act_and_are_never_orange(tmp_path):
    photo = write_photo(tmp_path / "a.jpg", (1920, 1080))
    state = region_state(photo, can_edit=False, reason="步骤 5 视觉预览 正在运行")
    app, window = open_window(state, (1600, 1000))
    calls: list = []
    for name in ("enter_region", "leave_region", "clear_region", "remeter"):
        setattr(window, name, lambda name=name: calls.append(name))
    window.set_region = lambda *box: calls.append("set_region")
    window.set_curve = lambda value: calls.append("set_curve")
    window.set_level_enabled = lambda value: calls.append("level_enabled")
    window.set_level_strength = lambda value: calls.append("level_strength")
    press_key(app, window, "[data-region-key]")
    click_step(app, window, 4)
    press_key(app, window, '[data-param="curve"]')
    pressed = js_json(
        app,
        window,
        "Array.from(document.querySelectorAll('.fld')).map(e => e.getAttribute('aria-pressed'))",
    )
    assert pressed == ["true", "false", "false"]  # the disabled one is not highlighted
    # acts on the highlighted first parameter only
    press_key(app, window, '[data-adjust="plus"]', lambda: len(calls) > 0)
    assert calls == ["level_enabled"]
    look = js_json(
        app,
        window,
        "(() => { const k = document.querySelector('[data-region-key]');"
        " const f = document.querySelector('[data-param=curve]');"
        " return [k.className, k.getAttribute('aria-disabled'), getComputedStyle(k).backgroundImage,"
        " f.getAttribute('aria-disabled'), document.querySelectorAll('.key.go').length]; })()",
    )
    assert "go" not in look[0].split() and look[1] == "true" and look[3] == "true"
    assert "255, 143, 69" not in look[2] and "240, 106, 26" not in look[2]  # not the orange
    window.close()


def test_the_remeter_notice_key_is_the_one_orange_key_and_remeters(tmp_path):
    photo = write_photo(tmp_path / "a.jpg", (1920, 1080))
    state = region_state(photo, remeter=True, notice=remeter_notice())
    app, window = open_window(state, (1600, 1000))
    calls: list = []
    window.remeter = lambda: calls.append("remeter")
    window.repair = lambda: calls.append("repair")
    assert evaluate(app, window, "document.querySelectorAll('.key.go').length") == 1
    press_key(app, window, "[data-notice-action=remeter]", lambda: len(calls) > 0)
    assert calls == ["remeter"]
    window.close()


# The new keys and texts lie inside their boxes, the label row keys do not overlap, step 4's status
# stays within two lines (UI-AC25, I18N-R7). Real boxes, in design pixels scaled alike.
LAYOUT = (
    """(() => {
  """
    + CUT
    + """
  const out = [];
  const box = (e) => e.getBoundingClientRect();
  const q = (s) => document.querySelector(s);
  const inside = (a, b, what, slack = 0.5) => {
    if (a.left < b.left - 0.5 || a.right > b.right + 0.5 || a.top < b.top - 0.5 || a.bottom > b.bottom + slack)
      out.push(what + ' outside its box');
  };
  const meet = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5
    && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  const textBox = (e) => { const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect(); };
  const label = textBox(q('[data-section=monitor] > .lbl'));
  const row = q('.monrow');
  const keys = [q('[data-region-key]'), q('[data-region-clear]'), ...document.querySelectorAll('[data-source]')]
    .filter((e) => e !== null);
  keys.forEach((k) => {
    inside(textBox(k), box(k), 'text of ' + k.textContent);
    if (cut(k)) out.push('cut off: ' + k.textContent);
    inside(box(k), box(row), 'key ' + k.textContent, 3.5);  // a pressed key sits 3 px lower
    if (meet(box(k), label)) out.push('key ' + k.textContent + ' meets the label');
  });
  keys.forEach((a, i) => keys.slice(i + 1).forEach((b) => {
    if (meet(box(a), box(b))) out.push(a.textContent + ' meets ' + b.textContent);
  }));
  const screen = box(q('[data-screen]'));
  const note = q('[data-region-note]');
  if (note !== null) {
    inside(textBox(note), box(note), 'note text');
    inside(box(note), screen, 'note');
    if (meet(box(note), box(q('[data-overlay=bl]')))) out.push('note meets the exposure line');
  }
  const notice = q('[data-notice]');
  if (notice !== null) {
    inside(box(notice), screen, 'notice');
    ['.title', '.text', '[data-notice-action]', '.close'].forEach((s) => {
      const e = notice.querySelector(s);
      inside(box(e), box(notice), 'notice ' + s);
      if (cut(e) && s !== '.text') out.push('cut off: ' + e.textContent);
    });
    const action = box(notice.querySelector('[data-notice-action]'));
    if (meet(action, box(notice.querySelector('.close')))) out.push('notice keys overlap');
    if (meet(action, textBox(notice.querySelector('.text')))) out.push('notice text meets its key');
  }
  const strip = q('.strip');
  const fields = Array.from(strip.querySelectorAll('.fld'));
  fields.forEach((f) => {
    inside(textBox(f), box(f), 'parameter ' + f.textContent);
    inside(box(f), box(strip), 'parameter ' + f.textContent);
  });
  fields.forEach((a, i) => fields.slice(i + 1).forEach((b) => {
    if (meet(box(a), box(b))) out.push(a.textContent + ' meets ' + b.textContent);
  }));
  const status = strip.querySelector('.text');
  const range = document.createRange();
  range.selectNodeContents(status);
  const lines = new Set(Array.from(range.getClientRects()).map((r) => Math.round(r.top))).size;
  if (lines > 2) out.push('status has ' + lines + ' lines');
  fields.forEach((f) => { if (meet(range.getBoundingClientRect(), box(f))) out.push('status meets ' + f.textContent); });
  const disabled = q('[data-region-key][aria-disabled=true]');
  if (disabled !== null && disabled.className.split(' ').includes('go')) out.push('disabled key is orange');
  return out;
})()"""
)


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000), (1536, 780)])
@pytest.mark.parametrize("scenario", ["idle", "active", "disabled", "remeter"])
def test_the_new_keys_and_texts_lie_inside_their_boxes(tmp_path, language, size, scenario):
    photo = write_photo(tmp_path / "a.jpg", (1920, 1080))
    states = {
        "idle": region_state(photo),
        "active": region_state(photo, active=True, current=STORED, curve="smooth"),
        "disabled": region_state(photo, can_edit=False, reason=i18n.t("region.edit_not_done")),
        "remeter": region_state(photo, remeter=True, notice=remeter_notice()),
    }
    app, window = open_window(states[scenario], size)
    viewport_or_skip(app, window, size)
    click_step(app, window, 4)
    assert js_json(app, window, LAYOUT) == []
    window.close()


EQUAL_KEYS = (
    "(() => {"
    + CUT
    + """
  const keys = Array.from(document.querySelector('.keys').children);
  const widths = keys.map((k) => k.getBoundingClientRect().width);
  const names = Array.from(document.querySelectorAll('.keys .step .name'));
  const sub = document.querySelector('[data-execute] .sub');
  const key = document.querySelector('[data-execute]').getBoundingClientRect();
  const line = sub.getBoundingClientRect();
  const text = document.querySelector('.strip .text');
  const shown = {clamp: getComputedStyle(text).webkitLineClamp, height: text.getBoundingClientRect().height,
    over: text.scrollHeight > text.clientHeight + 1, value: text.textContent};
  return {shown, widths, cut: names.filter((n) => cut(n)).map((n) => n.textContent), sub: sub.textContent,
    lines: sub.getClientRects().length, inside: line.left >= key.left - 0.5 && line.right <= key.right + 0.5};
})()"""
)


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_three_stale_reasons_do_not_widen_the_execute_key_or_cut_a_step_name(language, size):
    """Several stale reasons are common with region and transition: the execute key's small line is
    one line with an ellipsis, the eight program keys keep equal widths, no step name is cut."""
    from lapse.core.workflow import Change
    from tests.test_ui_shell import state_of

    changed = (Change.CLIP_RANGE, Change.CURVE, Change.REGION)
    p = Project(footage=Path("footage"), clip_range=(17, 1061))
    for change in Change:
        p.workflow.set_input(change, "a")
    for step in (1, 2, 3, 4):
        p.workflow.complete(step)
    for change in changed:
        p.workflow.set_input(change, "b")
    app, window = open_window(state_of(p), size)
    viewport_or_skip(app, window, size)
    click_step(app, window, 4)
    got = js_json(app, window, EQUAL_KEYS)
    window.close()
    assert len(got["widths"]) == 8
    assert max(got["widths"]) - min(got["widths"]) <= 0.5
    assert got["cut"] == []
    # the step display: at most two lines; a longer English text ends with an ellipsis (line clamp)
    assert got["shown"]["height"] <= 32.5
    if language == "en":
        assert got["shown"]["clamp"] == "2"
        # #323: the display names the first reason and how many more, so nothing is cut any more
        assert not got["shown"]["over"], got["shown"]["value"]
    assert got["lines"] == 1 and got["inside"]
    assert got["sub"] in ("3 个原因", "3 reasons")  # their number; the step's tip lists them


def test_under_the_settings_page_esc_closes_the_page_and_selection_mode_takes_no_input(tmp_path):
    """A dialog over the window owns Esc and the pointer: selection mode stays as it is behind the
    settings page, Esc closes the page instead of leaving the mode, and a drag starts nothing."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from lapse import settings

    photo = write_photo(tmp_path / "a.jpg", (1920, 1080))
    state = region_state(photo, active=True, current=STORED)
    app, window = open_window(state, (1600, 1000))
    photo_box = box_of(app, window, "[data-photo]")
    calls: list = []
    window.set_region = lambda *box: calls.append(("set_region", *box))
    window.leave_region = lambda: calls.append("leave")
    window.enter_region = lambda: calls.append("enter")
    window.close_settings = lambda: calls.append("close_settings")
    page = settings.settings_state(settings.Programs(), False, Path("y"))
    push(app, window, state | {"settings": page})
    wait_for(app, lambda: evaluate(app, window, "!!document.querySelector('[data-settings]')"))
    drag(app, window, photo_box, (0.1, 0.1), (0.4, 0.4))
    wait(app, 0.3)  # nothing is expected to happen
    assert calls == []
    QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Escape)
    wait_for(app, lambda: calls != [])
    assert calls == ["close_settings"]
    window.close()
