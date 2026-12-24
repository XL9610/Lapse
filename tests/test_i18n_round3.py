"""Round 3 of the English interface: the stage code of a stopped step, the shorter step display
texts, the full names in the display title, the plural texts and the wording fixes. The gui tests'
state builders are run here, so a wrong signature fails without a window."""

import json
import re
from pathlib import Path

import pytest

from lapse import headless, i18n, ui_state
from lapse.ui_session import StepProgress
from tests import test_i18n_gui as gui
from tests.test_step4_progress import CONFIG, EVENTS, _photos_root, _reset_guard, rig4  # noqa: F401
from tests.test_step56_progress import EVENTS5, EVENTS6, Marks, made, percents, rig  # noqa: F401

LANG_DIR = Path(__file__).resolve().parent.parent / "lapse" / "lang"
STAGE_ZH = {
    "restore": "读取项目",
    "readback": "读回关键帧",
    "transition": "计算过渡",
    "keyframes": "渲染关键帧",
    "preview": "渲染预览",
    "score": "打分",
    "deflicker": "计算去闪",
}
STAGE_EN = {
    "restore": "Loading",
    "readback": "Read Back",
    "transition": "Transition",
    "keyframes": "Keyframes",
    "preview": "Preview",
    "score": "Scoring",
    "deflicker": "Deflicker",
}


def display_of(state: dict, step: int) -> dict:
    return state["steps"][step - 1]["display"]


@pytest.mark.parametrize("code", ["zh", "en"])
def test_the_gui_state_builders_run_and_every_step_has_a_display(code):
    i18n.set_language(code)
    states = gui.strip_states()
    assert len(states) >= 24
    for _, state in states:
        assert len(state["steps"]) == 7
    assert len(gui.states()) == 9 and len(list(gui.dialog_states())) == 4
    for dialog_state in gui.dialog_states():
        assert dialog_state["project"]["export"]["open"] is True
    gui.pending_range()
    gui.suggested_keys()
    gui.top_bar_state(Path("footage"), "x" * 120)
    for script in (gui.MEASURE, gui.CROWD, gui.DIALOG, gui.NAME, gui.STRIP, gui.CUT):
        assert "/*CUT*/" not in script


@pytest.mark.parametrize("code", ["zh", "en"])
def test_a_stopped_step_names_its_stage_in_full(code):
    i18n.set_language(code)
    names = STAGE_ZH if code == "zh" else STAGE_EN
    seen = 0
    for label, state in gui.strip_states():
        match = re.fullmatch(r"stopped step (\d) at (\w+)", label)
        if match is None:
            continue
        step, stage = int(match[1]), match[2]
        text = display_of(state, step)["text"]
        want = (
            f"未完成 40% · 停在{names[stage]}"
            if code == "zh"
            else (f"Unfinished 40% · Stopped at {names[stage]}")
        )
        assert text == want
        seen += 1
    assert seen == 10


def test_english_step_6_texts_are_short():
    i18n.set_language("en")
    texts = {label: display_of(state, 6)["text"] for label, state in gui.strip_states()}
    assert texts["one frame over"] == "Suggested · 1 over · Top score 0.0900"
    assert texts["1000 over"] == "Suggested · 1000 over · Top score 0.0900"
    assert texts["not needed"] == "Not needed · Top score 0.0310"
    assert texts["done"] == "Done · Top score 0.031 → 0.019"
    assert texts["no help"] == "Done · Top 0.031 → 0.032, no better"
    assert texts["unfinished 6"] == "Unfinished 40%"
    for label, state in gui.strip_states():
        display = display_of(state, 6)
        assert display["title"] == "6 Deflicker"
        if label == "done":
            assert [p["label"] + " " + p["text"] for p in display["parameters"]] == [
                "Threshold 0.040",
                "Radius 15",
                "Strength 100%",
            ]


def test_english_titles_are_the_full_names_and_chinese_ones_are_unchanged():
    i18n.set_language("en")
    state = gui.state_of(gui.project(1))
    assert [s["display"]["title"] for s in state["steps"]] == [
        "1 Open Folder",
        "2 Keyframes",
        "3 Edit in LightCraft",
        "4 Read Back & Transition",
        "5 Visual Preview",
        "6 Deflicker",
        "7 Render & Export",
    ]
    i18n.set_language("zh")
    state = gui.state_of(gui.project(1))
    assert [s["display"]["title"] for s in state["steps"]] == [
        f"{n} {i18n.t(f'step.name.{n}')}" for n in range(1, 8)
    ]


@pytest.mark.parametrize("code", ["zh", "en"])
def test_window_and_command_line_name_a_step_the_same(code):
    """#321: one full name per step; only the keys of the page may be shorter."""
    i18n.set_language(code)
    for n in range(1, 8):
        assert headless.step_name(n) == ui_state.step_name(n) == i18n.t(f"step.name.{n}")
    for n in (4, 5, 6, 7):
        line = gui.state_of(gui.project(1), {n})["status_line"]
        assert line == i18n.t("running.step", name=ui_state.step_name(n))


def test_the_stage_code_follows_the_displayed_text():
    steps = StepProgress(4)
    assert steps.stage == "restore"
    for event in EVENTS:
        steps.feed(*event)
    assert steps.stage == "transition"  # the white balance event has no text of its own
    steps = StepProgress(6)
    for event in EVENTS6:
        steps.feed(*event)
    assert steps.stage == "deflicker"


STOP_AT = [
    (4, [("restore", 0, None), ("readback", 1, 3), ("transition", 0, None)], [1, 2, 3]),
    (5, EVENTS5, [1, 5, 8]),
    (6, EVENTS6, [1, 3, 6]),
]


@pytest.mark.parametrize("code", ["zh", "en"])
@pytest.mark.parametrize("step, events, counts", STOP_AT)
def test_a_cancelled_run_records_the_stage_code_and_shows_it_in_both_languages(
    rig4,  # noqa: F811
    code,
    step,
    events,
    counts,  # noqa: F811
):
    i18n.set_language(code)
    stages = {
        4: ["restore", "readback", "transition"],
        5: ["restore", "preview", "score"],
        6: ["restore", "score", "deflicker"],
    }[step]
    names = STAGE_ZH if code == "zh" else STAGE_EN
    for count, stage in zip(counts, stages, strict=True):
        marks = Marks(rig4, step)
        marks.start(events)
        rig4.step(count)
        assert rig4.session.cancel_step(step)
        rig4.wait(lambda: rig4.session.running is None)
        assert rig4.session.stopped_phase == {step: stage}
        word = "未完成" if code == "zh" else "Unfinished"
        tail = f"停在{names[stage]}" if code == "zh" else f"Stopped at {names[stage]}"
        text = marks.now()["display"]["text"]
        assert text.startswith(word) and text.endswith(" · " + tail), text


def table(code: str) -> dict:
    return json.loads((LANG_DIR / f"{code}.json").read_text(encoding="utf-8"))


def test_the_english_wording_fixes():
    en = table("en")
    assert en["notice.setting_not_saved.text"].startswith("{setting} was not saved: {error}.")
    assert [en[f"opener.{k}"] for k in ("cli", "mcp", "other", "ui")] == [
        "the command line",
        "the MCP server",
        "another program",
        "another Lapse window",
    ]
    assert "Edit in LightCraft" not in en["notice.lightcraft.format.text"]
    assert "Edit in LightCraft" not in en["notice.lightcraft.recovery.text"]
    assert en["notice.stale.changed"] == (
        "{text} The window is metering again; run the last operation again once it finishes."
    )
    assert en["tip.key.no_change"] == "Keyframes cannot be changed at the current frame"
    assert not [k for k, v in en.items() if "Smooth exposure" in v]
    assert en["setting.name.smooth"] == "Smoothing"
    assert en["tip.state.smooth_on"] == "Smoothing is on"


@pytest.mark.parametrize("code", ["zh", "en"])
def test_every_count_before_a_plural_noun_has_one_and_other(code):
    data = table(code)
    for key, value in data.items():
        if "{count}" in value and not key.endswith((".one", ".other")):
            # a count without a plural noun: a figure, a list length or a unit
            assert not re.search(r"\{count\} (frames|files|keyframes|photos|times)\b", value), key
    for base in ("notice.wb_jumps.text", "lc.xmp_notice", "execute.metered_will_keep_n"):
        assert base + ".one" in data and base + ".other" in data and base not in data


def test_english_plurals_of_one():
    i18n.set_language("en")
    assert "changes once" in i18n.tn("notice.wb_jumps.text", 1, listed="a", more="")
    assert "changes 3 times" in i18n.tn("notice.wb_jumps.text", 3, listed="a", more="")
    assert "has 1 XMP file; ignored. " in i18n.tn("lc.xmp_notice", 1)
    assert i18n.tn("run.sorted_by_name", 1).startswith("1 photo has no shooting time")
    assert i18n.tn("execute.metered_will_keep_n", 1) == "1 metered frame is kept"


def test_step_names_are_listed_with_and():
    i18n.set_language("en")
    p = gui.changed(gui.Change.KEYFRAMES)
    state = gui.state_of(p, export_open=True, export_dir=Path("."))
    text = state["project"]["export"]["condition"]["text"]
    assert text.startswith("Read Back & Transition and Visual Preview are stale")
