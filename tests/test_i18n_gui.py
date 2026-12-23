"""I18N-AC7: in English the text of the process, execute, source and transport keys stays inside
its key, on one line, clear of the lamp; the section labels are the English codes. Run with
`--gui`."""

import pytest

from lapse.core.project import Project
from lapse.core.workflow import Change
from lapse.lightcraft import LightCraftConfig
from tests.test_ui_shell import (
    CONFIGURED,
    TOOLS,
    build_state,
    evaluate,
    js_json,
    open_window,
    project,
    push,
    release_windows,
    state_of,
    viewport_or_skip,
    wait,
)

pytestmark = pytest.mark.gui


@pytest.fixture(autouse=True)
def window_teardown():
    yield
    release_windows()


def click_step(app, window, step: int) -> None:
    evaluate(app, window, f"document.querySelector('[data-step=\"{step}\"]').click()")
    wait(app, 0.15)


CODES = ["FOLDERS", "LOG", "MONITOR", "PROGRAM", "FRAME", "TRANSPORT", "SCOPE"]

# Every piece of text in a key, measured against the key: one line (the text's line boxes have one
# top), inside the key's box, not cut off (scroll width), clear of the lamp and the icon.
MEASURE = """(() => {
  const out = [];
  const keys = document.querySelectorAll(
    '[data-step], [data-execute], [data-source], [data-transport]');
  keys.forEach((key) => {
    const id = key.dataset.step || key.dataset.source || key.dataset.transport || 'execute';
    const box = key.getBoundingClientRect();
    const marks = Array.from(key.querySelectorAll('.lamp, svg'))
      .map((e) => e.getBoundingClientRect());
    const walker = document.createTreeWalker(key, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
      if (node.textContent.trim() === '') {
        continue;
      }
      const range = document.createRange();
      range.selectNodeContents(node);
      const rects = Array.from(range.getClientRects());
      const text = node.textContent;
      const tops = new Set(rects.map((r) => Math.round(r.top)));
      const own = node.parentElement;
      const r = range.getBoundingClientRect();
      const problems = [];
      if (tops.size > 1) problems.push('wrapped');
      if (own.scrollWidth > own.clientWidth + 1 && own.clientWidth > 0) problems.push('cut off');
      if (r.left < box.left - 0.5 || r.right > box.right + 0.5 || r.top < box.top - 0.5
          || r.bottom > box.bottom + 0.5) problems.push('outside the key');
      marks.forEach((m) => {
        if (r.left < m.right - 0.5 && m.left < r.right - 0.5 && r.top < m.bottom - 0.5
            && m.top < r.bottom - 0.5) problems.push('over the lamp or icon');
      });
      if (problems.length > 0) out.push({key: id, text, problems});
    }
  });
  return out;
})()"""

LABELS = (
    "Array.from(document.querySelectorAll('[data-section] > .lbl:first-child')).map("
    "(e) => ({section: e.parentElement.dataset.section, text: e.textContent.trim(),"
    " names: e.querySelectorAll('b').length}))"
)
NO_FOLDER = LightCraftConfig(None, None, ("VAR_A", "VAR_B"))


def stale_project() -> Project:
    p = project(1, 3, 4, 5)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])  # steps 4 and 5 stale
    p.workflow.mark_not_needed(6)
    return p


def pending_range() -> dict:
    p = project(1)
    p.clip_range = (17, 1061)
    return state_of(p, suggested=(17, 1061))


def suggested_keys() -> dict:
    p = project(1)
    p.range_chosen = True
    return state_of(p, suggested=(17, 1061), suggested_keys=12)


def states() -> list[dict]:
    advice = {"scores": [0.01, 0.09], "frame_numbers": [0, 1]}
    p6 = project(1, 3, 4, 5)
    return [
        state_of(stale_project(), {2}, progress={2: 35}, cancelled={7: 12}),
        state_of(project(1), cancelled={4: 5}),
        build_state(project(1), NO_FOLDER, **TOOLS),
        state_of(p6, **advice),
        state_of(project(), {1}, metering=(10, 50, 5.0)),
        state_of(project(1, 3, 4, 5, 6, 7), {6}, progress={6: 40}),
        pending_range(),
        suggested_keys(),
        build_state(project(1), CONFIGURED, browse_only=True, name="p", frame_count=1062, **TOOLS),
    ]


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_english_keys_hold_their_text_and_sections_show_the_codes(english, size):
    scenarios = states()
    app, window = open_window(scenarios[0], size)
    viewport_or_skip(app, window, size)
    labels = js_json(app, window, LABELS)
    assert [(s["section"], s["text"], s["names"]) for s in labels] == [
        (name.lower(), name, 0) for name in CODES
    ]
    bad = []
    for number, state in enumerate(scenarios):
        push(app, window, state)
        for step in range(1, 8):
            click_step(app, window, step)
            bad += [
                {**found, "scenario": number, "step": step}
                for found in js_json(app, window, MEASURE)
            ]
    assert evaluate(app, window, "document.querySelectorAll('[data-source]').length") == 3
    assert not bad
    window.close()


# Text that sits side by side must not run together: the log headers each inside their own grid
# cell, and the siblings of a row (legend items and the section label, the status line and the
# hints, the path, name and caption of the top bar) must not intersect or be cut off.
CROWD = """(() => {
  const out = [];
  const textBox = (e) => {
    const range = document.createRange();
    range.selectNodeContents(e);
    return range.getBoundingClientRect();
  };
  const meet = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5
    && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  const row = (name, items, whole) => {
    const boxes = items.map((e) => (whole ? e.getBoundingClientRect() : textBox(e)));
    items.forEach((e, i) => {
      if (e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0) {
        out.push(name + ': cut off: ' + e.textContent);
      }
      for (let j = i + 1; j < items.length; j++) {
        if (meet(boxes[i], boxes[j])) {
          out.push(name + ': ' + e.textContent + ' meets ' + items[j].textContent);
        }
      }
    });
  };
  const head = Array.from(document.querySelectorAll('.row.head > span'));
  row('log headers', head, false);
  head.forEach((e) => {
    const cell = e.getBoundingClientRect();
    const text = textBox(e);
    if (text.left < cell.left - 0.5 || text.right > cell.right + 0.5) {
      out.push('log header outside its cell: ' + e.textContent);
    }
  });
  const scope = document.querySelector('[data-section=scope]');
  row('scope header', [scope.querySelector(':scope > .lbl'),
    ...Array.from(scope.querySelectorAll('.legend > button'))], false);
  const footer = document.querySelector('.footer');
  row('footer', Array.from(footer.querySelectorAll(':scope > .lbl')), false);
  const top = document.querySelector('.topbar .namescreen');
  row('top bar', Array.from(top.children), true);
  ['.name', '.meta'].forEach((s) => {
    const e = top.querySelector(s);
    if (e && e.scrollWidth > e.clientWidth + 1) out.push('top bar cut off: ' + e.textContent);
  });
  return out;
})()"""


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_english_rows_of_text_do_not_run_together(english, size):
    scenarios = states()
    app, window = open_window(scenarios[0], size)
    viewport_or_skip(app, window, size)
    bad = []
    for number, state in enumerate(scenarios):
        push(app, window, state)
        bad += [f"state {number}: {found}" for found in js_json(app, window, CROWD)]
    assert not bad
    window.close()
