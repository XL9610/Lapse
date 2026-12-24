"""I18N-AC7: in English the text of the process, execute, source and transport keys stays inside
its key, on one line, clear of the lamp; the section labels are the English codes. Run with
`--gui`."""

from pathlib import Path

import pytest

from lapse import i18n
from lapse.core.project import DeflickerSettings, Project
from lapse.core.workflow import Change
from lapse.lightcraft import LightCraftConfig
from lapse.ui_state import caption
from tests.test_ui_shell import (
    CONFIGURED,
    TOOLS,
    build_state,
    evaluate,
    js_json,
    monitor_state,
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


# Whether the text of an element is cut: the width of a Range over its contents against the width
# of its content box (tolerance 0.05 px, so a squeeze of a fraction of a pixel counts too).
CUT = """const cut = (e) => {
  const range = document.createRange();
  range.selectNodeContents(e);
  const style = getComputedStyle(e);
  const box = e.getBoundingClientRect().width;  // not clientWidth: that is a whole number, unscaled
  const scale = box / e.offsetWidth;
  const room = box - scale * (parseFloat(style.paddingLeft) + parseFloat(style.paddingRight));
  // only a clipping box shows an ellipsis for a fraction of a pixel; elsewhere nothing is lost
  const slack = style.overflowX === 'visible' ? 1.5 : 0.05;
  return e.clientWidth > 0 && range.getBoundingClientRect().width > room + slack;
};
"""

CODES = ["FOLDERS", "LOG", "MONITOR", "PROGRAM", "FRAME", "TRANSPORT", "SCOPE"]

# Every piece of text in a key, measured against the key: one line (the text's line boxes have one
# top), inside the key's box, not cut off (scroll width), clear of the lamp and the icon.
MEASURE = """(() => {
  /*CUT*/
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
      if (cut(own)) problems.push('cut off');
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
})()""".replace("/*CUT*/", CUT)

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
  /*CUT*/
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
      if (cut(e)) {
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
    if (e && cut(e)) out.push('top bar cut off: ' + e.textContent);
  });
  return out;
})()""".replace("/*CUT*/", CUT)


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


# ---- round 2: the owner's Windows review (screenshots of every state in English and Chinese)

# The font of each kind of key text, to compare the two languages: same size, weight and family.
FONTS = """(() => {
  const out = {};
  ['[data-step] .name', '[data-step] .small', '[data-execute] .label', '[data-execute] .sub',
   '[data-source] .sname', '[data-source] .ssub', '[data-transport]', '.strip .title',
   '.strip .text', '[data-section] > .lbl'].forEach((selector) => {
    const e = document.querySelector(selector);
    if (e !== null) {
      const c = getComputedStyle(e);
      out[selector] = [c.fontSize, c.fontWeight, c.fontFamily];
    }
  });
  return out;
})()"""


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_english_uses_the_same_fonts_as_chinese_and_chinese_keeps_its_names(size):
    seen = {}
    for code in ("zh", "en"):
        i18n.set_language(code)
        scenario = states()[0]
        app, window = open_window(scenario, size)
        viewport_or_skip(app, window, size)
        click_step(app, window, 4)
        seen[code] = js_json(app, window, FONTS)
        if code == "zh":
            labels = js_json(app, window, LABELS)
            assert [(s["section"], s["names"]) for s in labels] == [(c.lower(), 1) for c in CODES]
            named = js_json(
                app,
                window,
                "Array.from(document.querySelectorAll('[data-section] > .lbl:first-child'))"
                ".map((e) => [e.parentElement.dataset.section, e.textContent.trim()])",
            )
            for section, text in named:
                assert text == f"{section.upper()} {i18n.t('web.section.' + section)}"
        window.close()
    assert seen["zh"].keys() == seen["en"].keys() and len(seen["en"]) >= 8
    assert seen["en"] == seen["zh"]


# The step display (the strip under the keys): its status text wraps to at most two lines (16 px
# each), is not cut, stays inside the display and clear of the title, the bar and the parameter
# keys.
STRIP = """(() => {
  const out = [];
  const strip = document.querySelector('.strip');
  const text = strip.querySelector('.text');
  const full = text.textContent;
  const box = (e) => e.getBoundingClientRect();
  const range = document.createRange();
  range.selectNodeContents(text);
  const mine = range.getBoundingClientRect();
  const lines = new Set(Array.from(range.getClientRects()).map((r) => Math.round(r.top))).size;
  if (lines > 2 || mine.height > 32.5) out.push('more than two lines: ' + full);
  if (text.scrollHeight > text.clientHeight + 0.05) out.push('status cut off: ' + full);
  if (mine.width > box(text).width + 0.05) out.push('status wider than its box: ' + full);
  if (mine.left < box(strip).left - 0.5 || mine.right > box(strip).right + 0.5
      || mine.top < box(strip).top - 0.5 || mine.bottom > box(strip).bottom + 0.5) {
    out.push('status outside the display: ' + full);
  }
  Array.from(strip.children).filter((e) => e !== text).forEach((e) => {
    const r = box(e);
    if (r.width > 0 && mine.left < r.right - 0.5 && r.left < mine.right - 0.5
        && mine.top < r.bottom - 0.5 && r.top < mine.bottom - 0.5) {
      out.push('status meets ' + e.className + ' ' + e.textContent + ': ' + full);
    }
  });
  const fields = Array.from(strip.querySelectorAll('.fld'));
  if (fields.length > 0) {
    const scale = box(strip).width / strip.offsetWidth;
    const end = box(strip).right - scale * parseFloat(getComputedStyle(strip).paddingRight);
    const off = box(fields[fields.length - 1]).right - end;
    if (Math.abs(off) > 1) out.push('parameters not at the right end (' + off + '): ' + full);
  }
  return out;
})()"""


def widest(*done: int) -> Project:
    """A project with the widest deflicker parameters: radius 15, strength 100%."""
    p = project(*done)
    p.deflicker = DeflickerSettings(radius=15, strength=100.0)
    return p


def changed(change: Change, steps=(1, 3, 4, 5, 6)) -> Project:
    """A project whose finished steps are stale for one change (every input recorded first)."""
    p = widest()
    for kind in Change:
        p.workflow.set_input(kind, "a")
    for step in steps:
        p.workflow.complete(step)
    p.workflow.set_input(change, "b")
    return p


def strip_states() -> list[tuple[str, dict]]:
    """The states whose step display text must wrap and not be cut: suggested, not needed, done,
    every stale reason, stopped at every stage, unfinished, running; radius 15, strength 100%."""
    found: list[tuple[str, dict]] = []
    few, many = [0.01, 0.09], [0.01] + [0.09] * 1000
    for label, scores in (("one frame over", few), ("1000 over", many)):
        found.append(
            (
                label,
                state_of(widest(1, 3, 4, 5), scores=scores, frame_numbers=list(range(len(scores)))),
            )
        )
    top = {"scores": [0.031], "frame_numbers": [0], "previews": 1}
    not_needed = widest(1, 3, 4, 5)
    not_needed.workflow.mark_not_needed(6)
    found.append(("not needed", state_of(not_needed, **top)))
    done = widest(1, 3, 4, 5, 6)
    found.append(("done", state_of(done, corrected=[0.019], **top)))
    found.append(("no help", state_of(done, corrected=[0.032], **top)))
    for change in Change:
        found.append((f"stale {change.value}", state_of(changed(change), **top)))
    found.append(("unfinished", state_of(widest(1, 2, 3), cancelled={4: 40})))
    found.append(("unfinished 6", state_of(widest(1, 3, 4, 5), cancelled={6: 40})))
    for step, stages in STOPPED.items():
        for stage in stages:
            p = widest(*range(1, step)) if step != 4 else widest(1, 2, 3)
            found.append(
                (
                    f"stopped step {step} at {stage}",
                    state_of(p, cancelled={step: 40}, stopped_phase={step: stage}),
                )
            )
    found.append(("running", state_of(widest(1, 3, 4, 5), {6}, progress={6: 40})))
    return found


STOPPED = {
    4: ("restore", "readback", "transition", "keyframes"),
    5: ("restore", "preview", "score"),
    6: ("restore", "score", "deflicker"),
}


def display_problems(app, window, only_step=None):
    bad = []
    for label, state in strip_states():
        push(app, window, state)
        for step in range(1, 8):
            if only_step is not None and step != only_step:
                continue
            click_step(app, window, step)
            bad += [f"{label} step {step}: {found}" for found in js_json(app, window, STRIP)]
    return bad


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_english_step_display_status_is_readable(english, size):
    app, window = open_window(strip_states()[0][1], size)
    viewport_or_skip(app, window, size)
    assert display_problems(app, window) == []
    window.close()


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_english_step_6_display_status_is_readable(english, size):
    app, window = open_window(strip_states()[0][1], size)
    viewport_or_skip(app, window, size)
    problems = display_problems(app, window, only_step=6)
    window.close()
    assert problems == []


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_chinese_top_score_before_and_after_fits_on_its_line(size):
    """VIS-R8: Chinese texts of the step display do not wrap, so the whole result must fit."""
    results = [state for label, state in strip_states() if label in ("done", "no help")]
    app, window = open_window(results[0], size)
    viewport_or_skip(app, window, size)
    bad = []
    for state in results:
        push(app, window, state)
        click_step(app, window, 6)
        bad += js_json(app, window, STRIP)
    window.close()
    assert len(results) == 2 and bad == []


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
@pytest.mark.parametrize("code", ["zh", "en"])
def test_the_texts_a_first_user_meets_fit(code, size):
    """#321: the two suggestion keys, step 3 while LightCraft is open, the longest step name."""
    i18n.set_language(code)
    grading, preparing = state_of(widest(1), {3}), state_of(project(1, 3), {4}, progress={4: 35})
    app, window = open_window(grading, size)
    viewport_or_skip(app, window, size)
    bad = []
    for state, steps in (
        (grading, (3, 4)),
        (pending_range(), (1,)),
        (suggested_keys(), (2,)),
        (preparing, (4,)),
    ):
        push(app, window, state)
        for step in steps:
            click_step(app, window, step)
            for script in (MEASURE, STRIP, CROWD):
                bad += [f"step {step}: {found}" for found in js_json(app, window, script)]
    window.close()
    assert bad == []


# The export dialog: the format line beside the keys of its foot, and each label of the settings
# grid clear of the key after it.
DIALOG = """(() => {
  /*CUT*/
  const out = [];
  const dialog = document.querySelector('[data-export]');
  if (dialog === null) return ['no export dialog'];
  const textBox = (e) => {
    const range = document.createRange();
    range.selectNodeContents(e);
    return range.getBoundingClientRect();
  };
  const meet = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5
    && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  const foot = document.querySelector('.export .foot');
  const format = foot.querySelector('[data-footer]');
  const format_box = textBox(format);
  Array.from(foot.querySelectorAll('.key, .cleaned')).forEach((k) => {
    if (meet(format_box, k.getBoundingClientRect())) {
      out.push('format line meets ' + k.textContent);
    }
  });
  const inside = dialog.getBoundingClientRect();
  if (format_box.right > inside.right + 0.5 || format_box.left < inside.left - 0.5) {
    out.push('format line outside the dialog');
  }
  Array.from(document.querySelectorAll('.export .settings > .name')).forEach((name) => {
    const next = name.nextElementSibling;
    if (textBox(name).right > next.getBoundingClientRect().left - 4) {
      out.push('label ' + name.textContent + ' touches ' + next.textContent);
    }
  });
  Array.from(foot.querySelectorAll('.key')).forEach((k) => {
    if (cut(k)) out.push('key cut off: ' + k.textContent);
  });
  return out;
})()""".replace("/*CUT*/", CUT)


def dialog_states():
    done = project(1, 3, 4, 5, 6, 7)
    stale = project(1, 3, 4, 5, 6, 7)
    stale.workflow.set_input(Change.KEYFRAMES, ["b"])  # steps 4 and 5 stale: "Rerun Steps 4 and 5"
    for p in (done, stale):
        for frame in ((3, 2), (2, 3)):
            yield state_of(p, export_open=True, export_frame=frame, export_dir=Path("."))


@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_english_export_dialog_texts_stay_clear_of_the_keys(english, size):
    scenarios = list(dialog_states())
    app, window = open_window(scenarios[0], size)
    viewport_or_skip(app, window, size)
    bad = []
    for number, state in enumerate(scenarios):
        push(app, window, state)
        bad += [f"state {number}: {found}" for found in js_json(app, window, DIALOG)]
    assert bad == []
    window.close()


# The top bar: the folder name is never cut (a Range over it is as wide as its box), whatever the
# parent path, unless the name itself is longer than 60% of the screen (then it is elided); the
# caption on the right stays inside the screen.
NAME = """(() => {
  /*CUT*/
  const top = document.querySelector('.topbar .namescreen');
  const name = top.querySelector('.name');
  const parent = top.querySelector('.parent');
  const meta = top.querySelector('.meta');
  const screen = top.getBoundingClientRect();
  const m = meta.getBoundingClientRect();
  return {name: name.textContent, cut: cut(name), parent_cut: cut(parent),
          meta_inside: m.right <= screen.right + 0.5 && m.left >= screen.left - 0.5,
          meta_cut: cut(meta), width: name.getBoundingClientRect().width};
})()""".replace("/*CUT*/", CUT)

LONG_PATH = Path("/" + "/".join(["a_long_shoot_folder_name"] * 8)) / "footage"
NAMES = ["leaf", "2026-05-03 sunrise", "x" * 120]


def top_bar_state(parent: Path, name: str) -> dict:
    """The longest caption: a clip of more than 1,000 frames with its two times (UI-R14)."""
    p = Project(footage=parent / name, clip_range=(17, 1061))
    p.workflow.complete(1)
    state = build_state(p, CONFIGURED, name=name, frame_count=1200, **TOOLS)
    times = {17: "2026-01-01T17:02:05", 1061: "2026-01-01T18:11:41"}
    state["project"]["caption"] = caption(1200, p.clip_range, times)
    return state


@pytest.mark.parametrize("code", ["zh", "en"])
@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_top_bar_keeps_the_folder_name_whole_and_the_caption_inside(code, size):
    i18n.set_language(code)
    app, window = open_window(top_bar_state(Path("footage"), "leaf"), size)
    viewport_or_skip(app, window, size)
    bad = []
    for parent in (Path("footage"), LONG_PATH):
        for name in NAMES:
            push(app, window, top_bar_state(parent, name))
            info = js_json(app, window, NAME)
            if len(name) > 100:
                if not info["cut"]:
                    bad.append(("long name must be elided", name[:10], info))
            elif info["cut"]:
                bad.append(("name cut", name, parent.name, info))
            if parent is LONG_PATH and not info["parent_cut"]:
                bad.append(("long parent path must be elided", name, info))
            if not info["meta_inside"] or info["meta_cut"]:
                bad.append(("caption pushed out", name, info))
    window.close()
    assert bad == []


# The "not made" explanation under the monitor's title: a line longer than 360 px wraps inside the
# 360 px box and its centre line is the title's, in both languages.
HINT = """(() => {
  const title = document.querySelector('[data-missing] .title');
  const hint = document.querySelector('[data-missing] .hint');
  hint.textContent = hint.textContent.repeat(4);
  const t = title.getBoundingClientRect();
  const h = hint.getBoundingClientRect();
  return {title_centre: (t.left + t.right) / 2, hint_centre: (h.left + h.right) / 2,
          width: h.width, height: h.height, line: parseFloat(getComputedStyle(hint).lineHeight)
            || parseFloat(getComputedStyle(hint).fontSize) * 1.2};
})()"""


@pytest.mark.parametrize("code", ["zh", "en"])
@pytest.mark.parametrize("size", [(1440, 900), (1600, 1000)])
def test_a_long_not_made_explanation_wraps_and_stays_centred(code, size, tmp_path):
    i18n.set_language(code)
    app, window = open_window(monitor_state(tmp_path, source="visual", image=None), size)
    viewport_or_skip(app, window, size)
    wait(app, 0.3)
    info = js_json(app, window, HINT)
    window.close()
    assert info["width"] <= 361 and info["height"] > info["line"] * 1.5, info
    assert abs(info["title_centre"] - info["hint_centre"]) <= 1.5, info
