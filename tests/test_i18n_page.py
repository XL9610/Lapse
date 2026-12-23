"""The page logic of I18N-R5 to R7 without a window: `app.js` runs under QuickJS with a stub of
React (elements are plain objects, function components are called), on the states the gui tests
push. Needs the `quickjs` package (a dev dependency); the whole file is skipped without it."""

import json
from pathlib import Path

import pytest

quickjs = pytest.importorskip("quickjs")

from lapse import i18n  # noqa: E402
from lapse.ui_state import build_state  # noqa: E402
from tests.test_ui_shell import (  # noqa: E402
    CONFIGURED,
    TOOLS,
    monitor_state,
    project,
    state_of,
)

WEB = Path(__file__).resolve().parent.parent / "lapse" / "web"

STUB = """
globalThis.window = globalThis;
globalThis.self = globalThis;
class Element {}
globalThis.Element = Element;
const node = () => ({ className: '', style: {}, appendChild() {}, setAttribute() {} });
globalThis.document = {
  createElement: node,
  body: node(),
  documentElement: { lang: '' },
  title: '',
  addEventListener() {},
  getElementById: node,
};
window.addEventListener = () => {};
window.innerWidth = 1600;
window.innerHeight = 1000;
const flat = (list) =>
  list.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false);
globalThis.React = {
  createElement: (type, props, ...children) =>
    ({ type, props: props || {}, children: flat(children) }),
  Fragment: 'fragment',
  useState: (init) => [typeof init === 'function' ? init() : init, () => {}],
  useRef: (init) => ({ current: init }),
  useEffect() {},
  useLayoutEffect() {},
  useMemo: (make) => make(),
  useCallback: (fn) => fn,
  memo: (component) => component,
};
globalThis.ReactDOM = { createRoot: () => ({ render() {} }), createPortal: (x) => x };
"""

HELPERS = """
const expand = (n) => {
  if (n === null || n === undefined || typeof n === 'string' || typeof n === 'number') return n;
  if (Array.isArray(n)) return n.map(expand);
  if (typeof n.type === 'function') {
    return expand(n.type({ ...n.props, children: n.children }));
  }
  return { type: n.type, props: n.props, children: n.children.map(expand) };
};
const textOf = (n) => (n === null || n === undefined ? '' : typeof n === 'object'
  ? n.children.map(textOf).join('') : String(n));
const find = (n, pred, out = []) => {
  if (n !== null && typeof n === 'object') {
    if (pred(n)) out.push(n);
    n.children.forEach((c) => find(c, pred, out));
  }
  return out;
};
const withClass = (n, name) =>
  find(n, (e) => String(e.props.class || '').split(' ').includes(name));
const render = (name, props) => expand(window.__parts[name](props));
"""


def source() -> str:
    code = (WEB / "app.js").read_text(encoding="utf-8")
    marker = "  ReactDOM.createRoot("
    assert code.count(marker) == 1
    return code.replace(marker, "  window.__parts = { Sources, TopBar, Program };\n" + marker)


def page(state: dict):
    """A QuickJS context holding the page with ``state`` set."""
    context = quickjs.Context()
    context.eval(STUB)
    context.eval((WEB / "vendor" / "htm.umd.js").read_text(encoding="utf-8"))
    context.eval(source())
    context.eval(HELPERS)
    context.eval(f"window.lapse.setState({json.dumps(json.dumps(state))})")
    return context


def run(context, script: str):
    return json.loads(context.eval(f"JSON.stringify({script})"))


SOURCE_KEYS = """(() => {
  const tree = render('Sources', { state: JSON.parse(%s) });
  return find(tree, (e) => e.props['data-source'] !== undefined).map((key) => ({
    id: key.props['data-source'],
    sub: textOf(withClass(key, 'ssub')[0]),
    amber: withClass(key, 'ssub')[0].props['data-amber'],
    state: key.props['data-state'],
  }));
})()"""


def source_keys(state: dict) -> list[dict]:
    context = page(state)
    return run(context, SOURCE_KEYS % json.dumps(json.dumps(state)))


def test_the_hand_edited_state_of_the_existing_gui_test_shows_the_state_word(tmp_path):
    """tests/test_ui_shell.py::test_the_source_keys_show_the_current_one_pressed_and_each_state_word
    edits only the `state` word of a source whose `state_code` stays `normal`."""
    state = monitor_state(
        tmp_path, source="visual", available={"browse": True, "visual": True, "deflick": False}
    )
    keys = source_keys(state)
    assert [k["id"] for k in keys] == ["browse", "visual", "deflick"]
    assert [k["sub"] for k in keys] == ["", "", "未生成"]
    stale = monitor_state(tmp_path, source="browse", steps=(1, 4, 5))
    stale["project"]["sources"][1]["state"] = "过期"
    assert stale["project"]["sources"][1]["state_code"] == "normal"  # as the gui test leaves it
    keys = source_keys(stale)
    assert keys[1]["sub"] == "过期" and keys[1]["amber"] == "true"
    assert keys[0]["amber"] == "false" and keys[2]["amber"] == "false"


@pytest.mark.parametrize("code", ["zh", "en"])
def test_the_source_keys_follow_the_state_word_in_both_languages(code, tmp_path):
    i18n.set_language(code)
    for steps in ((1,), (1, 4), (1, 4, 5), (1, 4, 5, 6)):
        state = monitor_state(tmp_path, source="browse", steps=steps)
        if steps == (1, 4, 5):  # steps 4 and 5 stale
            state["project"]["sources"][1]["state"] = i18n.t("state.stale")
        normal = i18n.t("source.state.normal")
        for source, key in zip(state["project"]["sources"], source_keys(state), strict=True):
            sub = "" if source["state"] == normal else source["state"]
            assert key["sub"] == sub
            assert key["amber"] == ("true" if sub == i18n.t("state.stale") else "false")


def test_a_real_stale_source_is_amber_in_both_languages(tmp_path):
    for code in ("zh", "en"):
        i18n.set_language(code)
        state = monitor_state(tmp_path, steps=(1,))
        state["project"]["sources"][2]["state"] = i18n.t("state.stale")
        state["project"]["sources"][2]["state_code"] = "stale"
        keys = source_keys(state)
        assert keys[2]["sub"] == i18n.t("state.stale") and keys[2]["amber"] == "true"
        assert keys[1]["amber"] == "false"


# the step display, as the gui tests push it (the same states as tests/test_i18n_gui.py)
PROGRAM = """(() => {
  const state = JSON.parse(%s);
  const out = [];
  state.steps.forEach((s) => {
    const tree = render('Program', { state, selected: s.step, setSelected() {}, param: 0,
      setParam() {}, touched: { current: false } });
    const strip = withClass(tree, 'strip')[0];
    out.push({ step: s.step, title: textOf(withClass(strip, 'title')[0]),
      text: textOf(withClass(strip, 'text')[0]),
      keys: withClass(strip, 'fld').map(textOf) });
  });
  return out;
})()"""


def display_texts(state: dict) -> list[dict]:
    return run(page(state), PROGRAM % json.dumps(json.dumps(state)))


def test_the_step_display_title_is_the_full_name_and_step_6_is_deflicker(english):
    state = state_of(project(1))
    shown = display_texts(state)
    assert [d["title"] for d in shown] == [
        "1 Open Folder",
        "2 Keyframes",
        "3 Edit in LightCraft",
        "4 Read Back & Transition",
        "5 Visual Preview",
        "6 Deflicker",
        "7 Render & Export",
    ]
    for d, s in zip(shown, state["steps"], strict=True):
        assert d["title"] == s["display"]["title"]
        assert d["text"] == s["display"]["text"]


def test_the_chinese_step_display_title_is_the_step_name():
    state = state_of(project(1))
    assert [d["title"] for d in display_texts(state)] == [
        f"{n} {i18n.t(f'step.name.{n}')}" for n in range(1, 8)
    ]


def step6(state: dict) -> dict:
    return next(d for d in display_texts(state) if d["step"] == 6)


def test_step_6_english_texts_are_short(english):
    p = project(1, 3, 4, 5)
    advice = {"scores": [0.01, 0.09], "frame_numbers": [0, 1]}
    shown = step6(state_of(p, **advice))
    assert shown["text"] == "Suggested · 1 over · Top 0.0900"
    assert shown["keys"][1].startswith("Radius ") and "frames" not in shown["keys"][1]
    done = project(1, 3, 4, 5, 6)
    done_state = state_of(done, scores=[0.031], frame_numbers=[0], previews=1)
    assert step6(done_state)["text"] == "Done · Top 0.0310"
    needless = project(1, 3, 4, 5)
    needless.workflow.mark_not_needed(6)
    not_needed = state_of(needless, scores=[0.031], frame_numbers=[0], previews=1)
    assert step6(not_needed)["text"] == "Not needed · Top 0.0310"
    many = [0.01] + [0.09] * 1000
    over = state_of(p, scores=many, frame_numbers=list(range(len(many))))
    assert step6(over)["text"] == "Suggested · 1000 over · Top 0.0900"


TOP_BAR = """(() => {
  const tree = render('TopBar', { state: JSON.parse(%s) });
  const bar = withClass(tree, 'namescreen')[0];
  return { parent: textOf(withClass(bar, 'parent')[0]), name: textOf(withClass(bar, 'name')[0]),
           meta: textOf(withClass(bar, 'meta')[0]) };
})()"""


@pytest.mark.parametrize("code", ["zh", "en"])
def test_the_top_bar_shows_the_parent_name_and_caption(code):
    i18n.set_language(code)
    p = project(1)
    state = build_state(p, CONFIGURED, name="2026-05-03 sunrise", frame_count=60, **TOOLS)
    shown = run(page(state), TOP_BAR % json.dumps(json.dumps(state)))
    assert shown["name"] == "\u200e2026-05-03 sunrise\u200e"
    assert shown["parent"] == f"\u200e{state['project']['parent']}\u200e"
    assert shown["meta"] == state["project"]["caption"] and shown["meta"] != ""


def test_the_page_has_no_source_code_helper():
    assert "sourceCode" not in (WEB / "app.js").read_text(encoding="utf-8")
