"""#323 in the real window: the texts the first walk-through (#37) saw cut or running out of
their place now fit, in both languages, measured with the checks of `test_i18n_gui`. Run with
`--gui`."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from lapse import i18n
from lapse.core.project import Project
from lapse.core.workflow import Change
from lapse.ui_state import TableBase, build_scope, build_state, build_table
from tests.test_i18n_gui import MEASURE, STRIP, click_step
from tests.test_ui_shell import (
    CONFIGURED,
    TOOLS,
    evaluate,
    js_json,
    open_window,
    project,
    push,
    release_windows,
    state_of,
    viewport_or_skip,
)

pytestmark = pytest.mark.gui
SIZES = [(1440, 900), (1600, 1000)]


@pytest.fixture(autouse=True)
def window_teardown():
    yield
    release_windows()


def stale(*changes: Change) -> Project:
    p = project()
    for kind in Change:
        p.workflow.set_input(kind, "a")
    for step in (1, 3, 4, 5, 6):
        p.workflow.complete(step)
    for change in changes:
        p.workflow.set_input(change, "b")
    return p


def walked() -> list[tuple[str, dict, tuple[int, ...]]]:
    """The states of the walk whose text was cut: LightCraft open with steps 4 to 6 ready, one to
    three stale reasons, a step running beside the others, a stopped step."""
    return [
        ("LightCraft open", state_of(project(1, 3, 4, 5, 6), {3}), (3, 4, 5, 6, 7)),
        ("step 5 running", state_of(project(1, 3, 4, 6), {5}, progress={5: 40}), (4, 6, 7)),
        ("one reason", state_of(stale(Change.KEYFRAMES)), (4, 5, 6)),
        ("two reasons", state_of(stale(Change.KEYFRAMES, Change.CURVE)), (4, 5, 6)),
        (
            "three reasons",
            state_of(stale(Change.KEYFRAMES, Change.CURVE, Change.LEVEL)),
            (4, 5, 6),
        ),
        ("stopped", state_of(project(1, 3, 4), cancelled={5: 40}), (5,)),
    ]


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("code", ["zh", "en"])
def test_the_texts_of_the_walk_fit(code, size):
    i18n.set_language(code)
    states = walked()
    app, window = open_window(states[0][1], size)
    viewport_or_skip(app, window, size)
    bad = []
    for label, state, steps in states:
        push(app, window, state)
        for step in steps:
            click_step(app, window, step)
            for script in (MEASURE, STRIP):
                bad += [f"{label}, step {step}: {found}" for found in js_json(app, window, script)]
    window.close()
    assert bad == []


ADJUST = (
    "Array.from(document.querySelectorAll('[data-adjust]')).map((e) => ({"
    " off: e.classList.contains('off'), dead: e.getAttribute('aria-disabled'),"
    " tip: e.dataset.tip || e.getAttribute('data-tip-text') || '' }))"
)
FIELDS = (
    "Array.from(document.querySelectorAll('.strip .fld')).map((e) =>"
    " [e.dataset.param, e.classList.contains('off')])"
)


def test_the_parameters_and_their_keys_are_dead_together_while_a_step_runs():
    app, window = open_window(state_of(project(1, 3, 4, 5, 6), {3}))
    click_step(app, window, 4)
    assert js_json(app, window, FIELDS) == [
        ["level_enabled", True],
        ["level_strength", True],
        ["curve", True],
    ]
    keys = js_json(app, window, ADJUST)
    assert [(k["off"], k["dead"]) for k in keys] == [(True, "true"), (True, "true")]
    push(app, window, state_of(project(1, 3, 4, 5, 6)))
    click_step(app, window, 4)
    assert [off for _, off in js_json(app, window, FIELDS)][:2] == [False, False]
    assert [(k["off"], k["dead"]) for k in js_json(app, window, ADJUST)] == [(False, "false")] * 2
    window.close()


INSIDE = """(() => {
  const dialog = document.querySelector('[data-export]').getBoundingClientRect();
  return Array.from(document.querySelectorAll('[data-export] .warn, [data-export] .condition *'))
    .filter((e) => e.children.length === 0 && e.textContent.trim() !== '')
    .map((e) => {
      const range = document.createRange();
      range.selectNodeContents(e);
      const r = range.getBoundingClientRect();
      return r.left < dialog.left - 0.5 || r.right > dialog.right + 0.5 ? e.textContent : null;
    })
    .filter((text) => text !== null);
})()"""


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("code", ["zh", "en"])
def test_a_refused_output_stays_inside_the_dialog(code, size, tmp_path):
    i18n.set_language(code)
    p = project(1, 3, 4, 5)
    p.export.output = str(tmp_path / ("a_long_folder_name_" * 6) / "missing folder" / "film.mp4")
    app, window = open_window(state_of(p, export_open=True, export_dir=tmp_path), size)
    viewport_or_skip(app, window, size)
    shown = evaluate(app, window, "document.querySelector('[data-output-reason]').textContent")
    assert shown
    assert js_json(app, window, INSIDE) == []
    window.close()


def short(count: int, step_seconds: int) -> dict:
    p = Project(footage=Path("footage"))
    p.workflow.complete(1)
    start = datetime(2026, 1, 1, 16, 5, 24)
    base = TableBase(
        list(range(count)),
        [f"DSC{i:05d}.ARW" for i in range(count)],
        [start + timedelta(seconds=step_seconds * i) for i in range(count)],
        [0.01] * count,
        [8.0] * count,
        [100.0] * count,
        [0.1 * i for i in range(count)],
        [0.1] * count,
        [False] * count,
        [[] for _ in range(count)],
        [True] * count,
    )
    return build_state(
        p,
        CONFIGURED,
        name="p",
        frame_count=count,
        table=build_table(base),
        scope=build_scope(p, base),
        **TOOLS,
    )


TICKS = "Array.from(document.querySelectorAll('.scope .tick')).map((e) => e.textContent)"
TICK_BOXES = (
    "Array.from(document.querySelectorAll('.scope .tick')).map((e) => {"
    " const r = e.getBoundingClientRect(); return [r.left, r.right]; })"
)


def test_the_time_scale_has_no_label_twice_and_shows_seconds_when_it_must():
    app, window = open_window(short(60, 1))
    minute = js_json(app, window, TICKS)
    assert len(minute) == 7 and len(set(minute)) == 7 and minute[0] == "16:05:24"
    push(app, window, short(3, 1))  # fewer frames than labels: one label a frame
    assert js_json(app, window, TICKS) == ["16:05:24", "16:05:25", "16:05:26"]
    push(app, window, short(60, 1))  # and back: no label of the short one is left behind
    assert js_json(app, window, TICKS) == minute
    boxes = js_json(app, window, TICK_BOXES)
    assert all(a[1] <= b[0] for a, b in zip(boxes, boxes[1:], strict=False)), boxes
    push(app, window, short(60, 90))  # 90 s apart: hours and minutes tell them apart
    assert js_json(app, window, TICKS)[0] == "16:05"
    window.close()


STANDBY = (
    "[document.querySelector('.standby .title').textContent,"
    " document.querySelector('.standby .hint').textContent]"
)
HINT_INSIDE = """(() => {
  const screen = document.querySelector('[data-screen]').getBoundingClientRect();
  const range = document.createRange();
  range.selectNodeContents(document.querySelector('.standby .hint'));
  const r = range.getBoundingClientRect();
  return r.left >= screen.left && r.right <= screen.right;
})()"""


@pytest.mark.parametrize("code", ["zh", "en"])
def test_standby_points_to_the_settings_when_there_is_nothing_to_pick(code):
    i18n.set_language(code)
    row = {"name": "r", "path": "r", "count": None, "lapse": False, "children": False, "dim": False}
    empty = build_state(None, CONFIGURED, root_row=row, folder_root="r", **TOOLS)
    app, window = open_window(empty, (1440, 900))
    title, hint = js_json(app, window, STANDBY)
    assert title == i18n.t("web.standby.empty_title") and hint == i18n.t("web.standby.empty_hint")
    assert evaluate(app, window, HINT_INSIDE) is True
    push(app, window, build_state(None, CONFIGURED, root_row=row | {"count": 0, "children": True}))
    assert js_json(app, window, STANDBY)[0] == i18n.t("web.standby.title")
    window.close()


ROOT = """(() => {
  const name = document.querySelector('.ftree .frow[data-level="0"] .fname');
  const style = getComputedStyle(name);
  return { tail: name.classList.contains('tail'), direction: style.direction,
    cut: name.scrollWidth > name.clientWidth, text: name.textContent.replace(/\\u200e/g, '') };
})()"""


def test_the_root_row_is_cut_at_its_start():
    root = str(Path("D:/a folder/with a long name/and another one/a long way down/photos"))
    row = {"name": root, "path": root, "count": 0, "lapse": False, "children": True, "dim": False}
    state = build_state(None, CONFIGURED, root_row=row, folder_root=root, **TOOLS)
    app, window = open_window(state, (1440, 900))
    found = js_json(app, window, ROOT)
    assert found == {"tail": True, "direction": "rtl", "cut": True, "text": root}
    window.close()
