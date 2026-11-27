"""UI-AC9: the Qt-free UI state and the front-end files (UI-R1, UI-R1a, UI-R2, UI-R7)."""

import json
import math
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from lapse.core.project import Project
from lapse.core.workflow import Change, Status
from lapse.lightcraft import LightCraftConfig
from lapse.lock import refusal_message
from lapse.ui_state import STATES, TIPS, TableBase, build_state, build_table, state_json

WEB = Path(__file__).resolve().parent.parent / "lapse" / "web"
CONFIGURED = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
UNCONFIGURED = LightCraftConfig(
    cli=None, app=None, missing=("LAPSE_LIGHTCRAFT_CLI", "LAPSE_LIGHTCRAFT_APP")
)
BANNED = ("源亮度", "视觉层", "圣杯", "未实现")


def project(**fields) -> Project:
    return Project(footage=Path("footage"), **fields)


def states(state) -> list[str]:
    return [s["state"] for s in state["steps"]]


def check_complete(state) -> None:
    assert [s["step"] for s in state["steps"]] == [1, 2, 3, 4, 5, 6, 7]
    assert all(s["state"] in STATES for s in state["steps"])
    assert all(isinstance(s["detail"], str) for s in state["steps"])
    state_json(state)


def test_complete_state_for_several_situations():
    opened = project(clip_range=(3, 90))
    done = project()
    done.workflow.complete(1)
    done.workflow.mark_not_needed(6)
    for state in (
        build_state(None, CONFIGURED),
        build_state(None, UNCONFIGURED),
        build_state(opened, CONFIGURED, name="p", frame_count=100),
        build_state(done, UNCONFIGURED, {2}),
    ):
        check_complete(state)
    assert build_state(None, CONFIGURED)["project"] is None
    info = build_state(opened, CONFIGURED, name="p", frame_count=100)["project"]
    assert info == {
        "name": "p",
        "footage": "footage",
        "frame_count": 100,
        "clip_range": [3, 90],
        "caption": "88 帧 · 剪辑 0003–0090",
        "frame": 0,
        "keyframe_frames": [],
        "table": info["table"],
    }
    assert info["table"]["rows"] == 0


def test_equal_inputs_give_identical_text():
    def make():
        p = project(clip_range=(1, 5))
        p.workflow.complete(4)
        return build_state(p, UNCONFIGURED, [3], name="x", frame_count=9)

    assert state_json(make()) == state_json(make())


def test_no_project_states():
    assert states(build_state(None, CONFIGURED)) == ["可用"] * 7
    assert states(build_state(None, UNCONFIGURED)) == [
        "可用",
        "可用",
        "未配置",
        "未配置",
        "未配置",
        "可用",
        "可用",
    ]


def test_recent_is_capped_at_eight_newest_first():
    paths = [f"/p/project{n}" for n in range(12)]
    entries = build_state(None, CONFIGURED, recent=paths)["recent"]
    assert [e["path"] for e in entries] == paths[:8]
    assert [e["name"] for e in entries] == [f"project{n}" for n in range(8)]
    assert build_state(None, CONFIGURED)["recent"] == []


def test_notice_is_the_refusal_message_or_none():
    assert build_state(None, CONFIGURED)["notice"] is None
    text = refusal_message(4242, "cli")
    state = build_state(None, CONFIGURED, notice=text)
    assert state["notice"] == "该项目正被 cli 使用（进程 4242）"
    assert state["project"] is None


def test_caption_uses_absolute_four_digit_frames():
    def caption(clip, count):
        state = build_state(project(clip_range=clip), CONFIGURED, frame_count=count)
        return state["project"]["caption"]

    assert caption((17, 1061), 1200) == "1045 帧 · 剪辑 0017–1061"
    assert caption((3, 9), 20) == "7 帧 · 剪辑 0003–0009"
    assert caption(None, 20) == "20 帧"
    assert caption((3, 9), None) == ""
    assert build_state(None, CONFIGURED)["project"] is None


def test_all_six_states():
    p = project()
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    p.workflow.complete(1)
    p.workflow.complete(4)
    p.workflow.mark_not_needed(6)
    p.workflow.set_input(Change.KEYFRAMES, ["a", "b"])
    assert states(build_state(p, CONFIGURED, {2})) == [
        "已完成",
        "运行中",
        "可用",
        "过期",
        "可用",
        "不需要",
        "可用",
    ]
    assert states(build_state(p, UNCONFIGURED))[2:5] == ["未配置"] * 3


def test_lightcraft_detail_and_stale_propagation():
    steps = build_state(project(), UNCONFIGURED)["steps"]
    for step in steps:
        if step["step"] in (3, 4, 5):
            assert step["detail"] == "LAPSE_LIGHTCRAFT_CLI、LAPSE_LIGHTCRAFT_APP"
        else:
            assert step["detail"] == ""
    assert "未配置" not in states(build_state(project(), CONFIGURED))
    p = project()
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    for step in (4, 5, 6):
        p.workflow.complete(step)
    assert states(build_state(p, CONFIGURED))[3:6] == ["已完成"] * 3
    p.workflow.set_input(Change.KEYFRAMES, ["b"])
    assert states(build_state(p, CONFIGURED))[3:6] == ["过期"] * 3


def stale_details(*changes: Change) -> list[str]:
    p = project()
    for change in Change:
        p.workflow.set_input(change, "a")
    p.workflow.complete(4)
    for change in changes:
        p.workflow.set_input(change, "b")
    step = build_state(p, CONFIGURED)["steps"][3]
    return [step["state"], step["detail"]]


def test_stale_reason_text_for_each_change():
    phrases = {
        Change.CLIP_RANGE: "剪辑范围有改动",
        Change.KEYFRAMES: "关键帧有改动",
        Change.LC_GRADES: "调色有改动",
        Change.LEVEL: "亮度平滑设置有改动",
        Change.DEFLICKER_PARAMS: "去闪参数有改动",
    }
    for change, phrase in phrases.items():
        p = project()
        p.workflow.set_input(change, "a")
        p.workflow.complete(6)
        p.workflow.set_input(change, "b")
        step = build_state(p, CONFIGURED)["steps"][5]
        assert (step["state"], step["detail"]) == ("过期", phrase)


def test_keyframe_change_after_steps_4_to_6_and_joined_causes():
    p = project()
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    for step in (4, 5, 6):
        p.workflow.complete(step)
    p.workflow.set_input(Change.KEYFRAMES, ["b"])
    for step in build_state(p, CONFIGURED)["steps"][3:6]:
        assert (step["state"], step["detail"]) == ("过期", "关键帧有改动")
    assert stale_details(Change.KEYFRAMES, Change.LEVEL) == [
        "过期",
        "关键帧有改动、亮度平滑设置有改动",
    ]
    for step in build_state(p, CONFIGURED)["steps"]:
        assert "(" not in step["detail"] and not re.search(r"[A-Z]+-R\d", step["detail"])


def test_progress_only_on_running_steps():
    p = project()
    steps = build_state(p, CONFIGURED, {2}, progress={2: 35, 5: 80})["steps"]
    assert (steps[1]["state"], steps[1]["progress"]) == ("运行中", 35)
    assert [s["progress"] for s in steps if s["step"] != 2] == [None] * 6
    assert build_state(p, CONFIGURED, {2})["steps"][1]["progress"] is None
    assert state_json(build_state(p, CONFIGURED, {2}, progress={2: 35})) == state_json(
        build_state(p, CONFIGURED, {2}, progress={2: 35})
    )


def test_detail_is_empty_outside_unconfigured_and_stale():
    p = project()
    p.workflow.complete(1)
    p.workflow.mark_not_needed(6)
    for step in build_state(p, CONFIGURED, {2}, progress={2: 5})["steps"]:
        assert step["detail"] == ""


def test_importing_ui_state_does_not_import_pyside6():
    code = "import lapse.ui_state, sys; print('PySide6' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
    code = "import lapse.__main__, sys; print('PySide6' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_index_html_uses_file_references_only():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert not re.search(r"<script[^>]*\bsrc=[^>]*>\s*[^<\s]", html)
    assert "<style" not in html and "style=" not in html and "data:" not in html
    refs = re.findall(r'<script[^>]*\bsrc="([^"]+)"', html) + re.findall(
        r'<link[^>]*\bhref="([^"]+)"', html
    )
    assert refs
    for ref in refs:
        assert not ref.startswith(("/", "http")) and ":" not in ref
        assert (WEB / ref).is_file(), ref
    vendor = WEB / "vendor"
    for name in ("react.production.min.js", "react-dom.production.min.js", "htm.umd.js"):
        assert (vendor / name).is_file()
    for name in ("LICENSE-react.txt", "LICENSE-react-dom.txt", "LICENSE-htm.txt", "VERSIONS.md"):
        assert (vendor / name).is_file()


def own_files():
    for path in WEB.rglob("*"):
        if path.is_file() and "vendor" not in path.relative_to(WEB).parts:
            yield path


def test_no_network_references_and_no_banned_words():
    paths = list(own_files())
    assert {p.name for p in paths} >= {"index.html", "app.js", "lapse.css"}
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"https?://", text), path
        assert not any(word in text for word in BANNED), path
    for path in (WEB / "vendor").glob("*.js"):
        assert not any(word in path.read_text(encoding="utf-8") for word in BANNED), path


def all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from all_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from all_strings(item)


def test_every_step_has_a_two_line_tip_with_its_state_word():
    p = project()
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    p.workflow.complete(4)
    p.workflow.set_input(Change.KEYFRAMES, ["b"])
    p.workflow.complete(1)
    p.workflow.mark_not_needed(6)
    seen = set()
    for state in (
        build_state(p, CONFIGURED, {2}, progress={2: 35}),
        build_state(p, UNCONFIGURED),
        build_state(None, CONFIGURED),
    ):
        for step in state["steps"]:
            lines = step["tip"].split("\n")
            assert len(lines) == 2 and all(lines)
            if state["project"] is None and step["step"] == 7:
                assert lines[1] == "不可用：先打开一个项目"
                continue
            assert step["state"] in lines[1] or (step["state"] == "可用" and "可以运行" in lines[1])
            seen.add(step["state"])
    assert seen == set(STATES)


def test_tip_second_line_has_detail_percent_and_missing_variables():
    p = project()
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    p.workflow.complete(4)
    p.workflow.set_input(Change.KEYFRAMES, ["b"])
    steps = build_state(p, CONFIGURED)["steps"]
    assert steps[3]["tip"].split("\n")[1] == "过期 · 关键帧有改动"
    steps = build_state(None, UNCONFIGURED)["steps"]
    for step in steps[2:5]:
        second = step["tip"].split("\n")[1]
        assert "LAPSE_LIGHTCRAFT_CLI" in second and "LAPSE_LIGHTCRAFT_APP" in second
    running = build_state(p, CONFIGURED, {2, 5}, progress={2: 35})["steps"]
    assert running[1]["tip"].endswith("\n运行中 35%")
    assert running[4]["tip"].endswith("\n运行中")


def test_fixed_tips_are_complete_and_free_of_banned_words():
    tips = build_state(None, CONFIGURED)["tips"]
    expected = {
        "columns": 12,
        "legend": ("raw", "target", "rendered", "deflick", "keys", "suspect", "range"),
        "transport": ("previous", "play", "next", "speed", "add_key", "remove_key"),
        "controls": ("close_notice",),
    }
    assert len(tips["columns"]) == expected["columns"]
    for group in ("legend", "transport", "controls"):
        assert set(tips[group]) >= set(expected[group])
    assert tips["controls"]["close_notice"] == "关闭提示"
    texts = list(all_strings(tips))
    assert all(texts)
    text = state_json(build_state(project(), UNCONFIGURED, {1}, notice="x"))
    assert not any(word in text for word in BANNED)
    assert state_json(build_state(None, CONFIGURED)) == state_json(build_state(None, CONFIGURED))


def test_front_end_has_no_native_title_on_steps():
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "title=${title}" not in js
    step = js.split("function Step")[1].split("function App")[0]
    assert not re.search(r"^\s*title\s*[,:]", step, re.MULTILINE)
    assert js.count("createElement('div')") == 1


def test_step_seven_tip_uses_the_design_wording_and_says_why_it_is_unavailable():
    assert build_state(project(), CONFIGURED)["steps"][6]["tip"] == (
        "第 7 步：渲染导出。打开导出对话框\n可以运行"
    )
    assert build_state(None, CONFIGURED)["steps"][6]["tip"] == (
        "第 7 步：渲染导出。打开导出对话框\n不可用：先打开一个项目"
    )


def card(state, step):
    return state["steps"][step - 1].get("card")


def with_state(word: str) -> dict:
    """A state whose steps 1, 3, 4, 5, 6 are all in `word` (2 and 7 follow their own rules)."""
    p = project()
    config = CONFIGURED
    running: set[int] = set()
    if word == "运行中":
        running = {1, 3, 4, 5, 6}
    elif word == "未配置":
        config = UNCONFIGURED
    elif word in ("已完成", "过期"):
        for step in range(1, 7):
            p.workflow.complete(step)
        if word == "过期":
            p.workflow.set_input(Change.KEYFRAMES, ["a"])
    elif word == "不需要":
        for step in range(1, 7):
            p.workflow.mark_not_needed(step)
    return build_state(p, config, running, name="p", frame_count=10)


def test_card_button_follows_the_step_state():
    labels = {"可用": "运行", "运行中": "取消", "已完成": "重跑", "过期": "重跑", "不需要": "运行"}
    for word, label in labels.items():
        state = with_state(word)
        for step in (1, 3, 4, 5, 6):
            if (word == "可用" and step != 1) or (word == "过期" and step in (5, 6)):
                continue  # blocked by an earlier step, see the blocker tests
            got = card(state, step)["button"]
            if step == 3 and word != "运行中":
                assert got["label"] == "在 LightCraft 中打开" and got["action"] == "run"
            else:
                assert got["label"] == label
            assert got["action"] == ("cancel" if word == "运行中" else "run")
            outline = word in ("不需要", "运行中")
            assert got["style"] == ("outline" if outline else "filled")


def test_unconfigured_cards_list_the_variables_and_have_no_button():
    state = with_state("未配置")
    for step in (3, 4, 5):
        got = card(state, step)
        assert got["button"] is None
        assert got["missing"] == ["LAPSE_LIGHTCRAFT_CLI", "LAPSE_LIGHTCRAFT_APP"]
        assert got["status"] == "未配置 · LAPSE_LIGHTCRAFT_CLI、LAPSE_LIGHTCRAFT_APP"
    assert card(state, 1)["missing"] == [] and card(state, 1)["button"] is not None
    assert card(state, 6)["missing"] == []


def test_step_two_has_no_button_and_step_seven_no_card():
    for word in STATES:
        state = with_state(word)
        assert card(state, 2)["button"] is None
        assert card(state, 2)["missing"] == []
        assert "card" not in state["steps"][6]


def test_stale_card_shows_every_reason_and_no_banned_word():
    p = project()
    for step in range(1, 7):
        p.workflow.complete(step)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    p.workflow.set_input(Change.LEVEL, (True, 50.0))
    state = build_state(p, CONFIGURED)
    assert card(state, 4)["status"] == "过期 · 关键帧有改动、亮度平滑设置有改动"
    text = json.dumps([s.get("card") for s in state["steps"]], ensure_ascii=False)
    for word in STATES:
        text += json.dumps(with_state(word), ensure_ascii=False)
    assert not any(word in text for word in BANNED)


def test_card_facts_come_from_the_project():
    p = project(keyframes={"a": {}, "b": {}})
    state = build_state(p, CONFIGURED, frame_count=1062, previews=0)
    texts = lambda step: [f["text"] for f in card(state, step)["facts"]]  # noqa: E731
    assert texts(1) == ["素材文件夹", "footage", "footage", "1062 张 ARW"]
    assert texts(2)[0] == "2 个关键帧"
    assert "2 个关键帧" in texts(3)[0]
    assert texts(5) == ["还没有预览"]
    assert texts(4) == texts(6) == []
    state = build_state(p, CONFIGURED, previews=40)
    assert [f["text"] for f in card(state, 5)["facts"]] == ["已有 40 张预览"]


def test_running_card_shows_progress_and_state_json_is_stable():
    state = build_state(project(), CONFIGURED, {5}, progress={5: 30})
    assert card(state, 5)["status"] == "运行中 30%"
    assert state_json(state) == state_json(
        build_state(project(), CONFIGURED, {5}, progress={5: 30})
    )


def test_stale_pill_follows_the_source_and_the_step():
    p = project()
    for step in range(1, 7):
        p.workflow.complete(step)
    assert build_state(p, CONFIGURED, source="visual")["stale_pill"] is None
    p.workflow.set_input(Change.DEFLICKER_PARAMS, (0.05, 7, 100.0))
    pill = build_state(p, CONFIGURED, source="deflick")["stale_pill"]
    assert pill == {"step": 6, "text": "过期 · 去闪参数有改动"}
    assert build_state(p, CONFIGURED)["stale_pill"] is None
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    # steps 5 and 6 are stale behind a stale step 4: no button, so no pill that would fail
    for source in ("visual", "deflick"):
        assert build_state(p, CONFIGURED, source=source)["stale_pill"] is None


SCORES = [0.01, 0.05, 0.02, 0.06]


def with_previews(**fields) -> Project:
    p = project(**fields)
    for step in range(1, 6):
        p.workflow.complete(step)
    return p


def test_advice_lists_the_absolute_frames_over_the_threshold():
    p = with_previews(clip_range=(10, 13))
    state = build_state(p, CONFIGURED, scores=SCORES, frame_numbers=[10, 11, 12, 13])
    step = state["steps"][5]
    assert step["state"] == "可用" and step["detail"] == ""
    assert step["advice"] == {"text": "建议 · 2 帧超过阈值", "frames": [11, 13]}
    assert step["tip"].splitlines()[1] == "建议做视觉去闪：2 帧超过阈值"
    assert card(state, 6)["status"] == "建议 · 2 帧超过阈值"
    assert card(state, 6)["note"] == "建议做视觉去闪"
    assert card(state, 6)["button"] == {"label": "运行", "action": "run", "style": "filled"}
    assert [f["text"] for f in card(state, 6)["facts"]] == ["最高分 0.0600"]
    assert all(s["advice"] is None for s in state["steps"][:5])
    state_json(state)


def test_advice_frames_start_at_zero_without_a_clip_range():
    state = build_state(with_previews(), CONFIGURED, scores=SCORES, frame_numbers=[0, 1, 2, 3])
    assert state["steps"][5]["advice"]["frames"] == [1, 3]


def test_threshold_at_or_above_a_score_clears_the_advice():
    for threshold in (0.06, 0.1):
        p = with_previews()
        p.deflicker.threshold = threshold
        state = build_state(p, CONFIGURED, scores=SCORES, frame_numbers=[0, 1, 2, 3])
        assert state["steps"][5]["state"] == "不需要" and state["steps"][5]["advice"] is None
        assert card(state, 6)["note"] == ""
    p = with_previews()
    p.workflow.mark_not_needed(6)
    state = build_state(p, CONFIGURED, scores=SCORES, frame_numbers=[0, 1, 2, 3])
    assert state["steps"][5]["state"] == "可用"


def test_no_advice_without_scores_or_without_step_five_or_after_a_run():
    assert build_state(with_previews(), CONFIGURED)["steps"][5]["advice"] is None
    assert build_state(with_previews(), CONFIGURED)["steps"][5]["state"] == "可用"
    state = build_state(project(), CONFIGURED, scores=SCORES)
    assert state["steps"][5]["advice"] is None and state["steps"][5]["state"] == "可用"
    done = with_previews()
    done.workflow.complete(6)
    assert build_state(done, CONFIGURED, scores=SCORES)["steps"][5]["state"] == "已完成"
    assert build_state(with_previews(), CONFIGURED, {6}, scores=SCORES)["steps"][5]["state"] == (
        "运行中"
    )
    assert all(s["state"] in STATES for s in build_state(with_previews(), CONFIGURED)["steps"])


def test_controls_for_steps_four_and_six():
    state = build_state(project(), CONFIGURED)
    assert [len(card(state, n)["controls"]) for n in range(1, 7)] == [0, 0, 0, 2, 0, 3]
    four, six = card(state, 4)["controls"], card(state, 6)["controls"]
    assert [(c["key"], c["kind"], c["label"], c["value"], c["text"]) for c in four] == [
        ("level_enabled", "switch", "自动平滑曝光", True, ""),
        ("level_strength", "slider", "强度", 100.0, "100%"),
    ]
    assert [
        (c["key"], c["label"], c["value"], c["min"], c["max"], c["step"], c["text"]) for c in six
    ] == [
        ("threshold", "阈值", 0.04, 0.005, 0.2, 0.001, "0.040"),
        ("radius", "窗口半径", 7, 1, 15, 1, "7 帧"),
        ("strength", "强度", 100.0, 0, 100, 5, "100%"),
    ]
    assert not any(c["disabled"] for n in (4, 6) for c in card(state, n)["controls"])
    assert card(state, 4)["lock_tip"] is None
    assert state_json(state) == state_json(build_state(project(), CONFIGURED))


def test_running_locks_every_control_with_the_tip():
    state = build_state(project(), CONFIGURED, {5})
    assert all(c["disabled"] for n in (4, 6) for c in card(state, n)["controls"])
    assert card(state, 4)["lock_tip"] == card(state, 6)["lock_tip"] != None  # noqa: E711


def test_unconfigured_card_shows_no_controls():
    assert card(build_state(project(), UNCONFIGURED), 4)["controls"] == []


def done_through(*steps: int, project_: Project | None = None) -> Project:
    p = project_ or project()
    for step in steps:
        p.workflow.complete(step)
    return p


def test_cards_before_step_one_is_done_name_step_one():
    state = build_state(project(), CONFIGURED)
    for step in (3, 4, 5, 6):
        got = card(state, step)
        assert got["button"] is None and got["missing"] == []
        assert got["note"] == "需要先完成步骤 1 打开文件夹"
    assert card(state, 1)["button"]["label"] == "运行"
    assert card(state, 2)["button"] is None and card(state, 2)["note"] == ""
    assert build_state(None, CONFIGURED)["steps"][2]["card"]["button"] is not None


def test_step_five_needs_step_four_done_and_not_stale():
    p = done_through(1, 2, 3, 4)
    state = build_state(p, CONFIGURED)
    assert card(state, 5)["button"]["label"] == "运行" and card(state, 5)["note"] == ""
    assert card(state, 6)["note"] == "需要先完成步骤 5 视觉预览"
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    note = "需要先完成步骤 4 读回并过渡"
    assert card(build_state(p, CONFIGURED), 5)["button"] is None
    assert card(build_state(p, CONFIGURED), 5)["note"] == note
    # the toolbar keeps the step's own state
    assert build_state(p, CONFIGURED)["steps"][3]["state"] == "过期"
    q = done_through(1, 2, 3)
    assert card(build_state(q, CONFIGURED), 5)["note"] == note
    assert card(build_state(q, CONFIGURED), 5)["button"] is None


def test_blocker_matches_check_ready(tmp_path):
    import itertools

    from lapse import guard
    from lapse.headless import RunOptions, check_ready, first_blocking_step
    from lapse.project import save

    guard.init([tmp_path / "footage"])
    for done in itertools.chain.from_iterable(
        itertools.combinations(range(1, 6), n) for n in range(6)
    ):
        for stale in (False, True):
            p = done_through(*done)
            if stale:
                p.workflow.set_input(Change.KEYFRAMES, ["a"])
            save(tmp_path, p)
            state = build_state(p, CONFIGURED)
            for step in (3, 4, 5, 6):
                from_step = 3 if step == 3 else {4: 3, 5: 5, 6: 6}[step]
                options = RunOptions(
                    footage=tmp_path / "footage",
                    project=tmp_path,
                    output=tmp_path / "o.mp4",
                    from_step=from_step,
                    to_step=from_step,
                )
                try:
                    check_ready(options)
                    expected = None
                except Exception as error:  # NotReady
                    expected = error.step
                blocked = first_blocking_step(p.workflow, from_step)
                assert (None if blocked is None else blocked.step) == expected
                note = card(state, step)["note"]
                assert (expected is None) == (card(state, step)["button"] is not None)
                if expected is not None:
                    ui_step = {2: 1, 3: 4}.get(expected, expected)
                    assert note.startswith(f"需要先完成步骤 {ui_step} ")
    guard.reset()


def test_blocker_names_the_ui_step_whose_button_clears_it():
    state = build_state(done_through(1, 2), CONFIGURED)
    assert card(state, 3)["button"]["label"] == "在 LightCraft 中打开"
    assert card(state, 4)["button"]["label"] == "运行"
    for step in (5, 6):
        assert card(state, step)["button"] is None
        assert card(state, step)["note"] == "需要先完成步骤 4 读回并过渡"
    state = build_state(done_through(1), CONFIGURED)
    for step in (3, 4):
        assert card(state, step)["button"] is None
        assert card(state, step)["note"] == "需要先完成步骤 1 打开文件夹"


def test_stale_step_five_behind_a_fresh_step_four_keeps_its_button_and_pill():
    p = done_through(1, 2, 3, 4, 5, 6)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    p.workflow.complete(3)
    p.workflow.complete(4)
    state = build_state(p, CONFIGURED, source="visual")
    assert state["steps"][3]["state"] != "过期"
    assert state["steps"][4]["state"] == "过期"
    assert card(state, 5)["button"]["label"] == "重跑"
    assert state["stale_pill"]["step"] == 5 and state["stale_pill"]["text"].startswith("过期")


def test_deflicker_change_leaves_step_six_stale_with_a_rerun_button():
    p = done_through(1, 2, 3, 4, 5, 6)
    p.workflow.set_input(Change.DEFLICKER_PARAMS, (0.05, 7, 100.0))
    state = build_state(p, CONFIGURED)
    assert state["steps"][5]["state"] == "过期"
    assert card(state, 6)["button"] == {"label": "重跑", "action": "run", "style": "filled"}


def test_unconfigured_note_wins_over_the_blocked_note():
    got = card(build_state(project(), UNCONFIGURED), 4)
    assert got["note"] == "需要在 .env.local 里设置：" and got["button"] is None
    assert got["missing"]
    running = card(build_state(project(), CONFIGURED, {5}), 5)
    assert running["button"]["label"] == "取消"


def test_stale_pill_is_none_when_the_stale_step_is_blocked():
    p = done_through(1, 2, 3, 4, 5, 6)
    p.workflow.set_input(Change.DEFLICKER_PARAMS, (0.05, 7, 100.0))
    assert build_state(p, CONFIGURED, source="deflick")["stale_pill"]["step"] == 6
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    assert build_state(p, CONFIGURED, source="deflick")["stale_pill"] is None


def test_advice_frames_are_the_given_frame_numbers():
    p = with_previews(clip_range=(10, 15))
    state = build_state(p, CONFIGURED, scores=SCORES, frame_numbers=[10, 11, 14, 15])
    assert state["steps"][5]["advice"]["frames"] == [11, 15]
    for numbers in (None, [10, 11, 14]):
        assert (
            build_state(p, CONFIGURED, scores=SCORES, frame_numbers=numbers)["steps"][5]["advice"]
            is None
        )


def test_no_advice_while_step_five_is_stale():
    p = with_previews()
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    state = build_state(p, CONFIGURED, scores=SCORES, frame_numbers=[0, 1, 2, 3])
    assert state["steps"][5]["advice"] is None and state["steps"][5]["state"] != "不需要"


def exported(deflicker: bool = False) -> Project:
    p = project()
    for change in Change:
        p.workflow.set_input(change, "a")
    for step in (1, 2, 3, 4, 5):
        p.workflow.complete(step)
    if deflicker:
        p.workflow.complete(6)
        p.workflow.complete(7)
    else:
        p.workflow.mark_not_needed(6)
        p.workflow.complete(7)
    return p


def step7(p: Project) -> dict:
    return build_state(p, CONFIGURED)["steps"][6]


def test_step_7_stale_after_export_names_the_earliest_step():
    p = exported()
    assert (step7(p)["state"], step7(p)["detail"]) == ("已完成", "")
    assert step7(p)["rerun_text"] is None
    p.workflow.set_input(Change.LEVEL, "b")
    assert (step7(p)["state"], step7(p)["detail"]) == ("过期", "读回并过渡已过期")
    p.workflow.complete(4)
    assert step7(p)["detail"] == "读回并过渡重跑过"
    p.workflow.steps[4].status = Status.NOT_DONE
    assert step7(p)["detail"] == "读回并过渡没有跑完"
    p.workflow.complete(4)
    p.workflow.complete(5)
    assert step7(p)["detail"] == "读回并过渡重跑过"
    p.workflow.complete(7)
    assert (step7(p)["state"], step7(p)["detail"]) == ("已完成", "")


def test_step_7_rerun_of_5_with_same_inputs_is_stale():
    p = exported()
    p.workflow.complete(5)
    assert (step7(p)["state"], step7(p)["detail"]) == ("过期", "视觉预览重跑过")


def test_step_7_and_step_6_deflicker_record():
    p = exported(deflicker=True)
    assert step7(p)["state"] == "已完成"
    p.workflow.set_input(Change.DEFLICKER_PARAMS, "b")
    assert step7(p)["detail"] == "视觉去闪已过期"
    assert step7(p)["rerun_text"] == "重跑视觉去闪，然后导出"
    off = exported()
    off.workflow.complete(6)
    off.workflow.set_input(Change.DEFLICKER_PARAMS, "b")
    assert step7(off)["state"] == "已完成"


def test_step_7_without_export_record_is_as_before():
    p = exported()
    p.workflow.exported = {}
    p.workflow.set_input(Change.LEVEL, "b")
    assert step7(p)["state"] == "已完成"
    q = project()
    q.workflow.complete(5)
    q.workflow.set_input(Change.LEVEL, "b")
    assert step7(q)["state"] == "可用"


def test_step_7_rerun_text_names_steps_and_the_button_stays_enabled():
    p = exported()
    p.workflow.set_input(Change.LEVEL, "b")
    entry = step7(p)
    assert entry["rerun_text"] == "重跑读回并过渡、视觉预览，然后导出"
    assert not re.search(r"\d", entry["rerun_text"])
    p = exported(deflicker=True)
    p.workflow.set_input(Change.LEVEL, "b")
    assert step7(p)["rerun_text"] == "重跑读回并过渡、视觉预览、视觉去闪，然后导出"


def test_cancelled_upstream_shows_on_the_downstream_cards():
    p = exported(deflicker=True)
    p.workflow.reset_to_available(5)
    steps = build_state(p, CONFIGURED)["steps"]
    assert steps[4]["state"] == "可用"
    for step in (steps[5], steps[6]):
        assert (step["state"], step["detail"]) == ("过期", "视觉预览没有跑完")


def test_project_carries_the_frame_cursor_and_the_keyframe_marker_list():
    info = build_state(project(), CONFIGURED, frame_count=1062)["project"]
    assert info["frame"] == 0 and info["keyframe_frames"] == []
    state = build_state(project(), CONFIGURED, frame_count=1062, frame=7, keyframe_frames=(1, 900))
    assert state["project"]["frame"] == 7 and state["project"]["keyframe_frames"] == [1, 900]
    assert json.loads(state_json(state))["project"]["frame"] == 7


def base(n=3, **fields) -> TableBase:
    columns = dict(
        frames=list(range(10, 10 + n)),
        files=[f"A{i}.ARW" for i in range(n)],
        times=[datetime(2025, 1, 1, 9, 5, 7) + timedelta(seconds=i) for i in range(n)],
        shutter=[1 / 250, 0.5, 2.0][:n] + [None] * (n - 3),
        aperture=[8.0] * n,
        iso=[100.0] * n,
        lum=[0.5, -0.25, math.nan][:n] + [None] * (n - 3),
        corr=[None] * n,
        key=[None] * n,
        marks=[[] for _ in range(n)],
    )
    return TableBase(**(columns | fields))


def test_table_columns_are_the_chinese_names_in_ui_r3_order():
    table = build_table(base())
    assert [c["name"] for c in table["columns"]] == [
        "序号", "文件名", "时间", "快门", "光圈", "ISO", "◆", "拍摄亮度", "曝光修正", "渲染后",
        "去闪分数", "标记",
    ]  # fmt: skip
    assert [c["key"] for c in table["columns"]] == list(TIPS["columns"])
    shown = "".join(c["name"] for c in table["columns"])
    assert "lum" not in shown and "corr" not in shown
    assert table["rows"] == 3 and all(len(v) == 3 for v in table["cells"].values())


def test_table_display_strings_and_missing_values():
    cells = build_table(base(), {10: 0.123}, [0.01, 0.2, 0.0], [10, 11, 12], 0.05)["cells"]
    assert cells["index"] == ["0010", "0011", "0012"]
    assert cells["time"][0] == "09:05:07"
    assert cells["shutter"] == ["1/250", "0.5s", "2s"]
    assert cells["aperture"] == ["f/8"] * 3 and cells["iso"] == ["100"] * 3
    assert cells["raw"] == ["+0.50", "-0.25", None]
    assert cells["correction"] == [None] * 3 and cells["key"] == [None] * 3
    assert cells["rendered"] == ["0.12", None, None]
    assert cells["score"] == ["0.0100", "0.2000", "0.0000"]


def test_table_key_frames_and_over_threshold_rows_match_the_advice():
    key = [True, False, False]
    scores = [0.01, 0.09, 0.07]
    table = build_table(base(key=key, corr=[0.1, 0.0, 0.0]), None, scores, [10, 11, 12], 0.06)
    assert table["cells"]["key"] == ["◆", "", ""] and table["cells"]["correction"][0] == "+0.10"
    assert table["over"] == [1, 2]
    p = project(clip_range=(10, 12))
    p.workflow.complete(5)
    advice = build_state(p, CONFIGURED, scores=scores, frame_numbers=[10, 11, 12])["steps"][5]
    assert [table["frames"][i] for i in table["over"]] == advice["advice"]["frames"]


def test_table_is_empty_not_missing_without_data():
    assert build_table(None)["rows"] == 0
    for table in (None, build_table(None)):
        info = build_state(project(), CONFIGURED, table=table)["project"]
        assert info["table"]["rows"] == 0 and info["table"]["cells"]["index"] == []
        assert json.loads(state_json({"t": info["table"]})) == {"t": info["table"]}


def test_state_json_of_2000_frames_stays_small():
    n = 2000
    table = build_table(
        base(
            n,
            shutter=[1 / 250] * n,
            lum=[0.5] * n,
            corr=[0.01] * n,
            key=[False] * n,
            marks=[["疑似乱帧", "补值"]] * n,
        ),
        {10 + i: 1.234 for i in range(n)},
        [0.0123] * n,
        list(range(10, 10 + n)),
        0.05,
    )
    state = build_state(project(clip_range=(0, n - 1)), CONFIGURED, table=table)
    assert len(state_json(state)) < 300_000
