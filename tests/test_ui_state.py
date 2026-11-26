"""UI-AC9: the Qt-free UI state and the front-end files (UI-R1, UI-R1a, UI-R2, UI-R7)."""

import re
import subprocess
import sys
from pathlib import Path

from lapse.core.project import Project
from lapse.core.workflow import Change
from lapse.lightcraft import LightCraftConfig
from lapse.lock import refusal_message
from lapse.ui_state import STATES, build_state, state_json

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
    }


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
