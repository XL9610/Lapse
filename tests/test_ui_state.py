"""UI-AC9: the Qt-free UI state and the front-end files (UI-R1, UI-R1a, UI-R2, UI-R7)."""

import builtins
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from lapse import guard
from lapse.core.grading import GradeChange
from lapse.core.project import DeflickerSettings, LevelSettings, Project
from lapse.core.workflow import Change, Status
from lapse.lightcraft import LightCraftConfig
from lapse.ui_state import (
    STATES,
    TableBase,
    build_scope,
    build_state,
    build_table,
    busy_text,
    caption,
    list_folders,
    photos_root,
    state_json,
)

WEB = Path(__file__).resolve().parent.parent / "lapse" / "web"
CONFIGURED = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
UNCONFIGURED = LightCraftConfig(
    cli=None, app=None, missing=("LAPSE_LIGHTCRAFT_CLI", "LAPSE_LIGHTCRAFT_APP")
)
NOTICE = {"title": "没有载入", "text": "x"}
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
    """UI-AC17: no frames without a folder; the parent path and the name of a loaded one."""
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
    assert info.pop("table")["rows"] == 0
    assert info.pop("scope")["raw"] == []
    assert [x["id"] for x in info.pop("sources")] == ["browse", "visual", "deflick"]
    parts = ("monitor", "readout", "play", "rev", "keys", "export_output", "export", "focus")
    assert set(parts) <= info.keys()
    for part in parts:
        info.pop(part)
    assert info == {
        "name": "p",
        "parent": os.path.abspath(".").rstrip(os.sep) + os.sep,
        "footage": "footage",
        "frame_count": 100,
        "clip_range": [3, 90],
        "caption": "88 帧 · 剪辑 0003–0090",
        "meter_label": "",
        "log_note": "",
        "frame": 0,
        "keyframe_frames": [],
        "browse_only": False,
        "held": None,
        "damaged": None,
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


def test_notice_is_a_title_and_a_sentence_or_none():
    assert build_state(None, CONFIGURED)["notice"] is None
    notice = {"title": "没有载入", "text": "这个文件夹正被 命令行 使用（进程 4242）"}
    state = build_state(None, CONFIGURED, notice=notice)
    assert state["notice"] == notice
    assert state["project"] is None


def _caption(clip, count, seconds=None, missing=()):
    """The caption of `count` photos taken every `seconds` from 17:02:05 on."""
    taken = {}
    if seconds is not None:
        start = datetime(2026, 1, 1, 17, 2, 5)
        taken = {i: (start + timedelta(seconds=seconds * i)).isoformat() for i in range(count)}
    return caption(count, clip, taken | dict.fromkeys(missing))


def test_caption_of_a_clip_has_the_frames_in_it_and_its_first_and_last_time():
    """UI-R14: absolute 4-digit numbers, the count with a comma, the times of the clip."""
    assert _caption((17, 1061), 1200, 4) == "1,045 帧 · 剪辑 0017–1061 · 17:03–18:12"
    assert _caption((3, 9), 20, 60) == "7 帧 · 剪辑 0003–0009 · 17:05–17:11"
    assert _caption((3, 9), 20) == "7 帧 · 剪辑 0003–0009"
    assert _caption((3, 9), None) == ""
    assert build_state(None, CONFIGURED)["project"] is None


def test_caption_of_every_frame_has_the_interval_instead_of_the_clip():
    """UI-R14: the main interval is the median, so one gap does not change it."""
    assert _caption(None, 285, 8) == "285 帧 · 17:02–17:39 · 8 s 间隔"
    assert _caption((0, 284), 285, 8) == "285 帧 · 17:02–17:39 · 8 s 间隔"
    assert _caption(None, 20, 2.5, missing=(7,)) == "20 帧 · 17:02–17:02 · 2.5 s 间隔"
    assert _caption(None, 20) == "20 帧"
    assert _caption(None, 1) == "1 帧"
    assert _caption(None, 1, 8) == "1 帧 · 17:02–17:02"


def test_the_state_gives_the_caption_the_capture_times_of_the_table():
    """UI-AC17: the path screen's line of UI-R14 in the state the window gets."""
    count = 20
    start = datetime(2026, 1, 1, 17, 2, 5)
    none = [None] * count
    base = TableBase(
        frames=list(range(count)),
        files=[f"DSC{i:04d}.ARW" for i in range(count)],
        times=[start + timedelta(minutes=i) for i in range(count)],
        shutter=none,
        aperture=none,
        iso=none,
        lum=none,
        corr=none,
        key=[False] * count,
        marks=[[]] * count,
        inside=[True] * count,
    )
    p = project(clip_range=(3, 9))
    more = {"table": build_table(base), "scope": build_scope(p, base), "frame_count": count}
    state = build_state(p, CONFIGURED, **more)
    assert state["project"]["caption"] == "7 帧 · 剪辑 0003–0009 · 17:05–17:11"


def test_caption_without_the_first_or_last_time_leaves_the_times_out():
    assert _caption((3, 9), 20, 60, missing=(3,)) == "7 帧 · 剪辑 0003–0009"
    assert _caption(None, 20, 8, missing=(19,)) == "20 帧 · 8 s 间隔"


def test_all_six_states():
    p = project()
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    p.workflow.complete(1)
    p.workflow.complete(4)
    p.workflow.set_input(Change.KEYFRAMES, ["a", "b"])
    p.workflow.mark_not_needed(6)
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
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", check=True
    )
    assert out.stdout.strip() == "False"
    code = "import lapse.__main__, sys; print('PySide6' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", check=True
    )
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
    """UI-AC10: the front-end files."""
    paths = list(own_files())
    assert {p.name for p in paths} >= {"index.html", "app.js", "lapse.css"}
    for path in paths:
        if path.suffix not in (".html", ".js", ".css"):
            continue
        text = path.read_text(encoding="utf-8")
        if path.suffix in (".html", ".js", ".css"):
            assert not re.search(r"https?://|[\"'(=]\s*//", text), path
        assert not any(word in text for word in BANNED), path
    for path in (WEB / "vendor").glob("*.js"):
        assert not any(word in path.read_text(encoding="utf-8") for word in BANNED), path


def test_no_banned_words_in_english():
    """UI-AC10: the English names, in the front-end files and in both language tables (I18N-R1)."""
    banned = ("source luminance", "visual layer", "holy grail", "not implemented", *BANNED)
    pages = [p for p in own_files() if p.suffix in (".html", ".js", ".css")]
    for path in (*pages, *(WEB.parent / "lang").glob("*.json")):
        text = path.read_text(encoding="utf-8").lower()
        assert not [word for word in banned if word in text], path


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
    p.workflow.complete(5)
    p.workflow.set_input(Change.KEYFRAMES, ["b"])
    p.workflow.complete(1)
    p.workflow.mark_not_needed(6)
    p.keyframes = {"a.ARW": {}}  # steps 3 and 4 need key frames (WF-R6a)
    seen = set()
    for state in (
        build_state(p, CONFIGURED, {2}, progress={2: 35}),
        build_state(p, UNCONFIGURED),
        build_state(None, CONFIGURED),
    ):
        for step in state["steps"]:
            lines = step["tip"].split("\n")
            assert len(lines) == 2 and all(lines)
            if step["blocked"] is not None or state["project"] is None:
                assert "还不能做" in lines[1]
                continue
            assert step["state"] in lines[1] or (step["state"] == "可用" and "可以运行" in lines[1])
            seen.add(step["state"])
    assert seen == set(STATES) - {"未完成"}


def test_tip_second_line_has_detail_percent_and_missing_variables():
    p = project()
    p.workflow.complete(1)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    p.workflow.complete(4)
    p.workflow.set_input(Change.KEYFRAMES, ["b"])
    steps = build_state(p, CONFIGURED)["steps"]
    assert steps[3]["tip"].split("\n")[1] == "过期 · 关键帧有改动"
    steps = build_state(p, UNCONFIGURED)["steps"]
    for step in steps[2:5]:
        second = step["tip"].split("\n")[1]
        assert "LAPSE_LIGHTCRAFT_CLI" in second and "LAPSE_LIGHTCRAFT_APP" in second
    running = build_state(p, CONFIGURED, {2, 5}, progress={2: 35})["steps"]
    assert running[1]["tip"].endswith("\n运行中 35%")
    assert running[4]["tip"].endswith("\n运行中")


def test_step_4_shows_the_read_back_only_in_a_plain_state():
    p = done_through(1, 2, 3, 4)
    changes = [
        GradeChange(
            "DSC0004.ARW", ("light.exposure", "wb.temp", "light.contrast", "color.vibrance")
        ),
        GradeChange("DSC0010.ARW", ("light.shadows",)),
    ]
    step = build_state(p, CONFIGURED, grade_changes=changes)["steps"][3]
    assert step["tip"].splitlines()[1].startswith("读回：DSC0004的")
    assert step["tip"].splitlines()[1].endswith("DSC0010的阴影")
    text = step["display"]["text"]
    assert text == "已完成 · 读回 2 个关键帧有改动"
    none = build_state(p, CONFIGURED, grade_changes=[])["steps"][3]
    assert none["display"]["text"] == "已完成 · 读回没有变化"
    assert none["tip"].splitlines()[1] == "读回：没有变化"
    plain = build_state(p, CONFIGURED)["steps"][3]
    assert "读回：" not in plain["tip"] and "读回" not in plain["display"]["text"]
    stale = done_through(1, 2, 3, 4)
    stale.workflow.set_input(Change.LC_GRADES, {"a": 1})
    for running, state in (((4,), "运行中"), ((), "过期")):
        shown = build_state(stale, CONFIGURED, running, grade_changes=changes)["steps"][3]
        assert shown["state"] == state
        assert "读回：" not in shown["tip"] and "读回" not in shown["display"]["text"]
    for text in (step["tip"], step["display"]["text"]):
        assert not re.search(r"[A-Za-z_]+\.[a-z_]+|exposure|light|wb", text)
        assert not any(word in text for word in BANNED)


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
    assert tips["controls"]["close_notice"]["text"].split("\n")[0] == "关闭提示"
    texts = list(all_strings(tips))
    assert all(texts)
    text = state_json(build_state(project(), UNCONFIGURED, {1}, notice=NOTICE))
    assert not any(word in text for word in BANNED)
    assert state_json(build_state(None, CONFIGURED)) == state_json(build_state(None, CONFIGURED))


def test_step_seven_tip_uses_the_design_wording_and_says_why_it_is_unavailable():
    opened = project()
    opened.workflow.complete(1)
    assert build_state(opened, CONFIGURED)["steps"][6]["tip"] == (
        "第 7 步：渲染导出。打开导出对话框\n可以运行"
    )
    assert build_state(None, CONFIGURED)["steps"][6]["tip"] == (
        "第 7 步：渲染导出。打开导出对话框\n还不能做：需要先完成步骤 1 打开文件夹"
    )


SCORES = [0.01, 0.05, 0.02, 0.06]


def with_previews(**fields) -> Project:
    p = project(**fields)
    for step in range(1, 6):
        p.workflow.complete(step)
    return p


def test_advice_lists_the_absolute_frames_over_the_threshold():
    """VIS-AC9, UI-AC6: 建议 with the frames over the threshold."""
    p = with_previews(clip_range=(10, 13))
    state = build_state(p, CONFIGURED, scores=SCORES, frame_numbers=[10, 11, 12, 13])
    step = state["steps"][5]
    assert step["state"] == "可用" and step["detail"] == ""
    assert step["advice"] == {"text": "建议 · 2 帧超过阈值", "frames": [11, 13]}
    assert step["tip"].splitlines()[1] == "建议做视觉去闪：2 帧超过阈值"
    assert step["suggested"] and step["lamp"] == "amber" and step["small"] == "建议"
    assert step["display"]["text"] == "建议 · 2 帧超过阈值 · 最高分 0.0600"
    assert step["execute"]["label"] == "运行步骤 6" and step["execute"]["style"] == "orange"
    assert step["execute"]["sub"] == "2 帧超过阈值"
    assert all(s["advice"] is None for s in state["steps"][:5])
    state_json(state)


def test_step_6_done_shows_the_top_before_and_after_and_whether_it_helped():
    """VIS-R8: the score after step 6 is never the one of the uncorrected previews."""
    p = with_previews()
    p.workflow.complete(6)

    def shown(corrected):
        state = build_state(
            p, CONFIGURED, scores=SCORES, corrected=corrected, frame_numbers=[0, 1, 2, 3]
        )
        return state["steps"][5]["display"]["text"]

    assert shown([0.01, 0.02, 0.019, 0.01]) == "已完成 · 最高分 0.060 → 0.020"
    assert shown([0.01, 0.06, 0.02, 0.01]) == "已完成 · 没有改善 0.060 → 0.060"
    assert shown(None) == "已完成"
    p.workflow.set_input(Change.DEFLICKER_PARAMS, (9, 100.0))
    assert "最高分" not in shown([0.01, 0.02, 0.019, 0.01])  # stale: the reason stands there


def test_advice_frames_start_at_zero_without_a_clip_range():
    state = build_state(with_previews(), CONFIGURED, scores=SCORES, frame_numbers=[0, 1, 2, 3])
    assert state["steps"][5]["advice"]["frames"] == [1, 3]


def test_threshold_at_or_above_a_score_clears_the_advice():
    """VIS-AC9: no frame over the threshold is 不需要."""
    for threshold in (0.06, 0.1):
        p = with_previews()
        p.deflicker.threshold = threshold
        state = build_state(p, CONFIGURED, scores=SCORES, frame_numbers=[0, 1, 2, 3])
        assert state["steps"][5]["state"] == "不需要" and state["steps"][5]["advice"] is None
        assert not state["steps"][5]["suggested"]
    p = with_previews()
    p.workflow.mark_not_needed(6)
    state = build_state(p, CONFIGURED, scores=SCORES, frame_numbers=[0, 1, 2, 3])
    assert state["steps"][5]["state"] == "可用"


def test_an_old_not_needed_is_stale_until_step_five_ran_again_and_then_judged_anew():
    """WF-R5: with the scores of the new previews the window knows the answer itself."""
    p = with_previews()
    p.workflow.mark_not_needed(6)
    p.workflow.set_input(Change.LEVEL, "changed")
    shown = {"scores": SCORES, "frame_numbers": [0, 1, 2, 3]}
    step = build_state(p, CONFIGURED, **shown)["steps"][5]
    assert (step["state"], step["detail"]) == ("过期", "亮度平滑设置有改动")
    p.workflow.complete(4)
    p.workflow.complete(5)
    step = build_state(p, CONFIGURED, **shown)["steps"][5]
    assert (step["state"], step["detail"], step["suggested"]) == ("可用", "", True)
    p.deflicker.threshold = 0.1
    step = build_state(p, CONFIGURED, **shown)["steps"][5]
    assert (step["state"], step["detail"], step["suggested"]) == ("不需要", "", False)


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


def done_through(*steps: int, project_: Project | None = None) -> Project:
    p = project_ or project()
    for step in steps:
        p.workflow.complete(step)
    return p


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
    p.export.apply_deflicker = True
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
    p.export.apply_deflicker = True
    p.workflow.set_input(Change.LEVEL, "b")
    assert step7(p)["rerun_text"] == "重跑读回并过渡、视觉预览、视觉去闪，然后导出"
    q = exported(deflicker=True)
    q.workflow.set_input(Change.LEVEL, "b")
    assert step7(q)["rerun_text"] == "重跑读回并过渡、视觉预览，然后导出"


def test_project_carries_the_frame_cursor_and_the_keyframe_marker_list():
    info = build_state(project(), CONFIGURED, frame_count=1062)["project"]
    assert info["frame"] == 0 and info["keyframe_frames"] == []
    state = build_state(project(), CONFIGURED, frame_count=1062, frame=7, keyframe_frames=(1, 900))
    assert state["project"]["frame"] == 7 and state["project"]["keyframe_frames"] == [1, 900]
    assert json.loads(state_json(state))["project"]["frame"] == 7


def step(state, n) -> dict:
    return state["steps"][n - 1]


def opened(*done: int, **fields) -> Project:
    p = project(**fields)
    for n in done:
        p.workflow.complete(n)
    return p


def test_each_of_the_seven_states_with_lamp_and_small_line():
    """UI-AC6: the seven states."""
    p = opened(1, 3, 4, 5)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])  # 4 and 5 stale
    p.workflow.mark_not_needed(6)
    state = build_state(p, CONFIGURED, {2}, progress={2: 35}, cancelled={7: 12})
    assert states(state) == ["已完成", "运行中", "已完成", "过期", "过期", "不需要", "未完成"]
    seen = {n: (step(state, n)["lamp"], step(state, n)["small"]) for n in range(1, 8)}
    assert seen == {
        1: ("green", "已完成"),
        2: ("white", "运行中 35%"),
        3: ("green", "已完成"),
        4: ("amber", "过期"),
        5: ("amber", "过期"),
        6: ("off", "不需要"),
        7: ("amber", "未完成 12%"),
    }
    assert step(state, 4)["small_amber"] and not step(state, 1)["small_amber"]
    assert step(state, 7)["cancelled"] == 12
    unconfigured = build_state(opened(1), UNCONFIGURED)
    assert [step(unconfigured, n)["state"] for n in (3, 4, 5)] == ["未配置"] * 3
    assert step(unconfigured, 3)["small"] == "未配置" and step(unconfigured, 3)["lamp"] == "off"
    available = build_state(opened(1), CONFIGURED)
    assert (step(available, 2)["lamp"], step(available, 2)["small"]) == ("amber", "可用")
    assert step(build_state(opened(1), CONFIGURED, {2}), 2)["small"] == "运行中"


def test_unconfigured_steps_name_the_missing_variables():
    """UI-AC6, UI-AC10, UI-AC17: 未配置 names what to configure and its key is dead."""
    state = build_state(opened(1), UNCONFIGURED)
    for n in (3, 4, 5):
        text = step(state, n)["display"]["text"]
        assert "LAPSE_LIGHTCRAFT_CLI" in text and "LAPSE_LIGHTCRAFT_APP" in text
        execute = step(state, n)["execute"]
        assert (execute["label"], execute["enabled"]) == ("未配置", False)


def test_cancelled_step_is_unfinished_with_its_progress_except_a_done_step_3():
    """UI-AC17: a cancelled step is 未完成 with its progress."""
    p = opened(1, keyframes={"a.ARW": {}})
    state = build_state(p, CONFIGURED, cancelled={4: 35, 1: (87, 285)})
    assert (step(state, 4)["state"], step(state, 4)["small"]) == ("未完成", "未完成 35%")
    assert step(state, 4)["display"]["text"].startswith("未完成 35%")
    assert step(state, 4)["lamp"] == "amber" and step(state, 4)["small_amber"]
    # step 1 is done here, so its cancelled mark is ignored; with step 1 undone it reads 87 / 285
    assert step(state, 1)["state"] == "已完成"
    fresh = build_state(project(), CONFIGURED, cancelled={1: (87, 285)})
    assert step(fresh, 1)["small"] == "未完成 87 / 285"
    done3 = opened(1, 3)
    assert step(build_state(done3, CONFIGURED, cancelled={3: 50}), 3)["state"] == "已完成"
    assert step(build_state(opened(1), CONFIGURED, cancelled={3: 50}), 3)["state"] == "未完成"


def test_a_cancelled_rerun_of_a_done_step_marks_later_steps_stale():
    p = opened(1, 3, 4, 5, 6)
    p.workflow.reset_to_available(4)
    state = build_state(p, CONFIGURED, cancelled={4: 40})
    assert step(state, 4)["state"] == "未完成"
    assert [step(state, n)["state"] for n in (5, 6)] == ["过期", "过期"]
    assert step(state, 5)["detail"] == "读回并过渡没有跑完"


def test_redoing_an_earlier_step_makes_downstream_steps_stale():
    """UI-AC6: a change in an earlier step makes the later ones 过期."""
    for change, stale in (
        (Change.KEYFRAMES, (4, 5, 6)),
        (Change.LEVEL, (4, 5, 6)),
        (Change.DEFLICKER_PARAMS, (6,)),
    ):
        p = opened(1, 3, 4, 5, 6)
        p.workflow.set_input(change, "a")
        p.workflow.complete(4)
        p.workflow.complete(5)
        p.workflow.complete(6)
        p.workflow.set_input(change, "b")
        got = {n for n in range(1, 8) if step(build_state(p, CONFIGURED), n)["state"] == "过期"}
        assert got == set(stale)


def test_blocked_flag_follows_whether_a_step_ever_completed():
    """UI-AC6: the flag 还不能做."""
    no_project = build_state(None, CONFIGURED)
    assert step(no_project, 1)["blocked"] is None
    for n in range(1, 8):
        assert step(no_project, n)["dim"] is True
        assert (step(no_project, n)["lamp"], step(no_project, n)["small"]) == ("off", "")
    for n in range(2, 8):
        assert step(no_project, n)["blocked"] == 1
    running = build_state(opened(1, 4, 5), CONFIGURED, {1})
    assert [step(running, n)["blocked"] for n in range(2, 8)] == [1] * 6
    only_one = build_state(opened(1, keyframes={"a.ARW": {}}), CONFIGURED)
    assert [step(only_one, n)["blocked"] for n in range(2, 8)] == [None, None, None, 4, 4, None]
    no_keys = build_state(opened(1), CONFIGURED)  # WF-R6a: 3 and 4 need key frames or step 2
    assert [step(no_keys, n)["blocked"] for n in range(2, 8)] == [None, 2, 2, 4, 4, None]
    step_four = build_state(opened(1, 4), CONFIGURED)
    assert (step(step_four, 5)["blocked"], step(step_four, 6)["blocked"]) == (None, 5)
    assert step(build_state(opened(1, 4, 5), CONFIGURED), 6)["blocked"] is None


def test_a_stale_upstream_step_does_not_block():
    p = opened(1, 3, 4, 5)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    state = build_state(p, CONFIGURED)
    assert (step(state, 4)["state"], step(state, 5)["state"]) == ("过期", "过期")
    assert all(step(state, n)["blocked"] is None for n in range(1, 8))
    # a step whose re-run was cancelled has completed before, so it does not block either
    q = opened(1, 3, 4)
    q.workflow.reset_to_available(4)
    assert step(build_state(q, CONFIGURED), 5)["blocked"] is None


def test_defaults_and_step_sizes_clamp_at_both_ends():
    state = build_state(opened(1, keyframes={"a.ARW": {}}), CONFIGURED)
    level = {p["key"]: p for p in step(state, 4)["display"]["parameters"]}
    assert (level["level_enabled"]["value"], level["level_strength"]["value"]) == (True, 100)
    assert level["level_enabled"]["text"] == "开" and level["level_strength"]["text"] == "100%"
    assert level["level_enabled"]["minus"] is False and level["level_enabled"]["plus"] is False
    assert (level["level_strength"]["minus"], level["level_strength"]["plus"]) == (95, 100)
    deflicker = {
        p["key"]: p
        for p in step(build_state(opened(1, 4, 5), CONFIGURED), 6)["display"]["parameters"]
    }
    assert [deflicker[k]["value"] for k in ("threshold", "radius", "strength")] == [0.04, 7, 100]
    assert [deflicker[k]["text"] for k in ("threshold", "radius", "strength")] == [
        "0.040",
        "7 帧",
        "100%",
    ]
    assert (deflicker["threshold"]["minus"], deflicker["threshold"]["plus"]) == (0.035, 0.045)
    assert (deflicker["radius"]["minus"], deflicker["radius"]["plus"]) == (6, 8)
    ends = project()
    ends.level = LevelSettings(enabled=False, strength=0)
    ends.deflicker = DeflickerSettings(threshold=0.2, radius=1, strength=0)
    for n in (1, 4, 5):
        ends.workflow.complete(n)
    state = build_state(ends, CONFIGURED)
    four = {p["key"]: p for p in step(state, 4)["display"]["parameters"]}
    assert four["level_enabled"]["minus"] is True
    assert (four["level_strength"]["minus"], four["level_strength"]["plus"]) == (0, 5)
    six = {p["key"]: p for p in step(state, 6)["display"]["parameters"]}
    assert (six["threshold"]["minus"], six["threshold"]["plus"]) == (0.195, 0.2)
    assert (six["radius"]["minus"], six["radius"]["plus"]) == (1, 2)
    assert (six["strength"]["minus"], six["strength"]["plus"]) == (0, 5)
    low = opened(1, 4, 5)
    low.deflicker = DeflickerSettings(threshold=0.005, radius=15, strength=100)
    six = {p["key"]: p for p in step(build_state(low, CONFIGURED), 6)["display"]["parameters"]}
    assert (six["threshold"]["minus"], six["threshold"]["plus"]) == (0.005, 0.01)
    assert (six["radius"]["minus"], six["radius"]["plus"]) == (14, 15)


def test_parameters_show_only_on_steps_4_and_6_and_not_while_running_or_blocked():
    state = build_state(opened(1, 4, 5), CONFIGURED)
    assert [len(step(state, n)["display"]["parameters"]) for n in range(1, 8)] == [
        0,
        0,
        0,
        3,
        0,
        3,
        0,
    ]
    running = build_state(opened(1, 4, 5), CONFIGURED, {4})
    assert step(running, 4)["display"]["parameters"] == []
    assert step(running, 6)["display"]["parameters"] != []
    assert step(build_state(None, CONFIGURED), 4)["display"]["parameters"] == []
    assert step(build_state(opened(1), UNCONFIGURED), 4)["display"]["parameters"] == []


def execute(state, n) -> tuple:
    e = step(state, n)["execute"]
    return e["label"], e["sub"], e["enabled"], e["style"], e["action"]


def test_execute_key_table_rows():
    """UI-AC17: the UI-R15 table."""
    # runnable: 可用 / 过期 / 未完成 / 建议 -> orange "运行步骤 N" or "重跑步骤 N" with the reason
    state = build_state(opened(1, keyframes={"a.ARW": {}}), CONFIGURED)
    assert execute(state, 4) == ("运行步骤 4", "", True, "orange", "run")
    p = opened(1, 3, 4, 5)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    state = build_state(p, CONFIGURED)
    assert execute(state, 4) == ("重跑步骤 4", "关键帧有改动", True, "orange", "run")
    state = build_state(opened(1, keyframes={"a.ARW": {}}), CONFIGURED, cancelled={4: 10})
    assert execute(state, 4) == ("运行步骤 4", "上次没有跑完", True, "orange", "run")
    q = opened(1, 3, 4)
    q.workflow.reset_to_available(4)
    assert execute(build_state(q, CONFIGURED, cancelled={4: 10}), 4)[0] == "重跑步骤 4"
    # running
    assert execute(build_state(opened(1), CONFIGURED, {4}), 4) == (
        "取消",
        "已完成的保留",
        True,
        "plain",
        "cancel",
    )
    assert execute(build_state(opened(), CONFIGURED, {1}), 1) == (
        "停止测光",
        "已测的保留",
        True,
        "plain",
        "cancel",
    )
    # 4-6 done and fresh
    assert execute(build_state(opened(1, 3, 4), CONFIGURED), 4) == (
        "重跑步骤 4",
        "结果是最新的",
        True,
        "plain",
        "run",
    )
    # step 1 done: placeholder until UI-R20
    assert execute(build_state(opened(1), CONFIGURED), 1) == ("已完成", "", False, "plain", None)
    # step 2: nothing to run once key frames exist (WF-R6a: with none, the adopt key)
    keyed = opened(1)
    keyed.keyframes = {"a.ARW": {}}
    assert execute(build_state(keyed, CONFIGURED), 2) == ("—", "", False, "plain", None)
    assert execute(build_state(opened(1), CONFIGURED, suggested_keys=3), 2) == (
        "采用建议关键帧",
        "3 个",
        True,
        "orange",
        "adopt_keys",
    )
    # step 3
    assert execute(build_state(keyed, CONFIGURED), 3) == (
        "在 LightCraft 中打开",
        "",
        True,
        "orange",
        "run",
    )
    assert execute(build_state(opened(1, 3), CONFIGURED), 3) == (
        "在 LightCraft 中打开",
        "再次编辑",
        True,
        "plain",
        "run",
    )
    # step 7
    assert execute(build_state(opened(1), CONFIGURED), 7) == (
        "打开导出…",
        "",
        True,
        "orange",
        "open_export",
    )
    # 不需要, 未配置, 还不能做
    nothing = opened(1, 3, 4, 5)
    nothing.workflow.mark_not_needed(6)
    assert execute(build_state(nothing, CONFIGURED), 6) == (
        "不需要运行",
        "没有帧超过阈值",
        False,
        "plain",
        None,
    )
    assert execute(build_state(opened(1), UNCONFIGURED), 4) == (
        "未配置",
        "",
        False,
        "plain",
        None,
    )
    blocked = build_state(opened(1), CONFIGURED)
    assert execute(blocked, 5) == ("—", "", False, "plain", None)
    assert step(blocked, 5)["display"]["text"] == "需要先完成步骤 4 读回并过渡"
    # standby
    standby = build_state(None, CONFIGURED)
    assert execute(standby, 1) == ("等待选择", "", False, "plain", None)
    assert step(standby, 1)["display"]["title"] == "没有载入序列"
    assert step(standby, 1)["display"]["text"] == "在文件夹屏里点一个带数字的文件夹"
    assert execute(standby, 2) == ("—", "", False, "plain", None)


def test_while_lightcraft_is_open_steps_3_and_4_say_to_close_it():
    """UI-R15 (#321): step 3 ends when the user closes LightCraft; its cancel key closes it."""
    state = build_state(opened(1, keyframes={"a.ARW": {}}), CONFIGURED, {3})
    text = "正在 LightCraft 中调色，关掉 LightCraft 才能继续"
    assert step(state, 3)["display"]["text"] == text
    assert step(state, 4)["display"]["text"] == "关掉 LightCraft 才能继续"  # beside its parameters
    for n in (3, 4):
        assert step(state, n)["tip"].splitlines()[1] == text
    assert execute(state, 3) == ("取消", "会关掉 LightCraft", True, "plain", "cancel")
    assert step(state, 5)["display"]["text"] == "需要先完成步骤 4 读回并过渡"


def test_stale_step_four_after_a_keyframe_change_reads_rerun_with_the_reason():
    p = opened(1, 3, 4)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    state = build_state(p, CONFIGURED)
    assert execute(state, 4) == ("重跑步骤 4", "关键帧有改动", True, "orange", "run")
    assert step(state, 4)["display"]["text"] == "过期 · 关键帧有改动"
    assert step(state, 4)["display"]["tone"] == "amber"


def test_running_display_has_a_bar_and_the_status_line_follows():
    state = build_state(opened(1, 3), CONFIGURED, {4}, progress={4: 35})
    display = step(state, 4)["display"]
    assert display["bar"] == {"percent": 35, "text": "35%"}
    assert display["title"] == "4 读回并过渡"
    assert state["status_line"] == "正在读回并过渡 · 35%"
    assert build_state(opened(1, 3), CONFIGURED, {4})["status_line"] == "正在读回并过渡"
    assert step(build_state(opened(1), CONFIGURED), 4)["display"]["bar"] is None


def test_status_line_is_ready_or_counts_stale_steps():
    assert build_state(None, CONFIGURED)["status_line"] == "就绪"
    p = opened(1, 3, 4, 5)
    assert build_state(p, CONFIGURED)["status_line"] == "就绪"
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    assert build_state(p, CONFIGURED)["status_line"] == "就绪 · 2 个步骤需要重跑"


def test_tool_lamps_and_their_hints():
    state = build_state(None, UNCONFIGURED, lightcraft_version="0.21.1", ffmpeg=False)
    assert state["tools"]["lightcraft"]["on"] is False
    assert "LAPSE_LIGHTCRAFT_CLI" in state["tools"]["lightcraft"]["tip"]
    assert (
        state["tools"]["ffmpeg"]["on"] is False
        and "LAPSE_FFMPEG" in state["tools"]["ffmpeg"]["tip"]
    )
    state = build_state(None, CONFIGURED, lightcraft_version="0.21.1", ffmpeg=True)
    assert state["tools"]["lightcraft"]["label"] == "LIGHTCRAFT 0.21.1"
    assert state["tools"]["lightcraft"]["on"] and state["tools"]["ffmpeg"]["on"]


def test_state_json_is_valid_stable_and_free_of_banned_words_in_every_situation():
    """UI-AC10: the text of the state."""
    p = opened(1, 3, 4, 5)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    cases = (
        build_state(None, CONFIGURED),
        build_state(None, UNCONFIGURED, notice=NOTICE),
        build_state(p, CONFIGURED, {5}, progress={5: 3}, name="p", frame_count=9),
        build_state(p, UNCONFIGURED, cancelled={4: 5}),
        build_state(
            with_previews(clip_range=(10, 13)),
            CONFIGURED,
            scores=SCORES,
            frame_numbers=[10, 11, 12, 13],
        ),
    )
    for state in cases:
        text = state_json(state)
        assert json.loads(text) == state
        assert not any(word in text for word in BANNED)
        assert all(isinstance(s, str) for s in all_strings(state))
    assert state_json(cases[2]) == state_json(
        build_state(p, CONFIGURED, {5}, progress={5: 3}, name="p", frame_count=9)
    )


def test_font_files_and_licences_exist_and_the_table_matches_their_hashes():
    fonts = WEB / "design-system" / "fonts"
    table = (fonts / "VERSIONS.md").read_text(encoding="utf-8")
    rows = re.findall(
        r"^\| `([^`]+)` \| (.+?) \| (.+?) \| (https://\S+) \| `([0-9a-f]{64})` \|$", table, re.M
    )
    names = {row[0] for row in rows}
    assert names >= {
        "Doto-Black.woff2",
        "IBMPlexMono-Regular.woff2",
        "IBMPlexMono-Medium.woff2",
        "IBMPlexMono-SemiBold.woff2",
        "LICENSE-Doto.txt",
        "LICENSE-IBMPlexMono.txt",
    }
    for name, family, version, source, digest in rows:
        assert family and version and source
        assert hashlib.sha256((fonts / name).read_bytes()).hexdigest() == digest, name
    css = (WEB / "design-system" / "lapse.css").read_text(encoding="utf-8")
    for url in re.findall(r'url\("([^"]+)"\)', css):
        assert (WEB / "design-system" / url).is_file(), url
    assert '"Doto"' in css and '"IBM Plex Mono"' in css


def test_pinned_font_and_vendor_files_are_checked_out_byte_for_byte():
    root = WEB.parent.parent
    if shutil.which("git") is None:
        pytest.skip("git is not on PATH")
    inside = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        pytest.skip("not a git work tree")
    for folder in (WEB / "design-system" / "fonts", WEB / "vendor"):
        table = (folder / "VERSIONS.md").read_text(encoding="utf-8")
        names = re.findall(r"^\| `([^`]+)` \|", table, re.M) + ["VERSIONS.md"]
        assert len(names) > 1
        for name in names:
            path = (folder / name).relative_to(root).as_posix()
            out = subprocess.run(
                ["git", "check-attr", "text", "--", path],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
            ).stdout
            assert out.strip().endswith(": text: unset"), out


def test_front_end_has_no_sliders_cards_or_glass():
    js = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "design-system" / "lapse.css").read_text(encoding="utf-8")
    # the export dialog's quality control (EXP-R2) and, invisible, what drags its crop frame (#290)
    assert js.count('type="range"') == 2 and "stale_pill" not in js and ".card" not in css
    assert "backdrop-filter" not in css and "blur(" not in css


def test_a_step_that_completed_before_and_is_not_done_now_is_unfinished_after_reopening():
    p = opened(1, 3, 4, 5)
    p.workflow.reset_to_available(5)  # a re-run cut short by closing the window
    state = build_state(p, CONFIGURED)
    assert (step(state, 5)["state"], step(state, 5)["small"]) == ("未完成", "未完成")
    assert execute(state, 5)[0] == "重跑步骤 5"
    assert step(build_state(opened(1), CONFIGURED), 5)["state"] == "可用"


# The monitor, the sources, the readout and the stepping rules (UI-R5, UI-R22, UI-AC8).
def monitor_table(count: int = 6, first: int = 0):

    from lapse.ui_state import TableBase, build_table

    frames = list(range(first, first + count))
    base = TableBase(
        frames,
        [f"DSC{i:04d}.ARW" for i in frames],
        [
            datetime(2026, 1, 1, 17, 2, 5) + timedelta(seconds=i) if i != first + 3 else None
            for i in range(count)
        ],
        [0.004] * count,
        [8.0] * count,
        [100.0] * count,
        [None] * count,
        [0.1] * count,
        [False] * count,
        [[] for _ in frames],
        [True] * count,
    )
    return build_table(base)


def shown(monitor, p=None, frame=2, **kwargs):
    from lapse.ui_state import MonitorInput

    p = p if p is not None else project(clip_range=(1, 4))
    state = build_state(
        p,
        CONFIGURED,
        name="p",
        frame_count=6,
        frame=frame,
        table=monitor_table(),
        monitor=MonitorInput(**monitor),
        **kwargs,
    )
    return state["project"]


NONE_BUT_BROWSE = {"browse": True, "visual": False, "deflick": False}


def test_each_source_without_its_image_is_unmade_with_a_reason_and_no_other_image():
    from lapse.ui_state import SOURCE_IDS

    reasons = {}
    for source in SOURCE_IDS:
        info = shown({"source": source, "available": dict.fromkeys(SOURCE_IDS, False)})
        monitor = info["monitor"]
        assert monitor["image"] is None and monitor["missing"] == "未生成"
        assert monitor["stale"] is False and monitor["output"] is None and monitor["crop"] is None
        assert [s["state"] for s in info["sources"]] == ["未生成"] * 3
        reasons[source] = monitor["reason"]
    assert reasons["browse"].startswith("浏览图") and "步骤 1" in reasons["browse"]
    assert reasons["visual"].startswith("视觉预览") and "步骤 5" in reasons["visual"]
    assert reasons["deflick"] == "视觉去闪还没有执行。"
    # only the chosen source's image is ever given
    info = shown(
        {"source": "visual", "available": NONE_BUT_BROWSE, "image": None},
        done_through(4, 5),
    )
    assert info["monitor"]["image"] is None
    assert [s["state"] for s in info["sources"]] == ["正常", "未生成", "未生成"]
    assert [s["current"] for s in info["sources"]] == [False, True, False]


def test_a_stale_step_marks_its_source_and_the_monitor_only_with_an_image():
    p = done_through(4, 5, 6)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])  # 4, 5, 6 stale
    everything = {"browse": True, "visual": True, "deflick": True}
    for source, states in (
        ("browse", ["正常", "过期", "过期"]),
        ("visual", ["正常", "过期", "过期"]),
        ("deflick", ["正常", "过期", "过期"]),
    ):
        info = shown(
            {"source": source, "available": everything, "image": "file:///a.jpg", "size": (30, 20)},
            p,
        )
        assert [s["state"] for s in info["sources"]] == states
        assert info["monitor"]["stale"] is (source != "browse")
    p6 = done_through(4, 5, 6)
    p6.workflow.set_input(Change.DEFLICKER_PARAMS, (0.08, 3, 50.0))  # only step 6 is stale
    info = shown({"source": "deflick", "available": everything, "image": "x", "size": (3, 2)}, p6)
    assert [s["state"] for s in info["sources"]] == ["正常", "正常", "过期"]
    assert info["monitor"]["stale"] is True
    gone = shown({"source": "visual", "available": {**everything, "visual": False}}, p)
    assert gone["monitor"]["stale"] is False and gone["sources"][1]["state"] == "未生成"


def test_the_deflicker_reason_counts_the_frames_over_the_threshold_only_with_advice():
    p = done_through(4, 5)
    scores = {"scores": [0.01, 0.2, 0.01, 0.3, 0.4], "frame_numbers": [1, 2, 3, 4, 5]}
    got = shown({"source": "deflick", "available": NONE_BUT_BROWSE}, p, **scores)
    assert got["monitor"]["reason"] == "视觉去闪还没有执行。3 帧超过阈值，建议执行步骤 6。"
    quiet = {"scores": [0.001] * 5, "frame_numbers": [1, 2, 3, 4, 5]}
    got = shown({"source": "deflick", "available": NONE_BUT_BROWSE}, p, **quiet)
    assert got["monitor"]["reason"] == "视觉去闪还没有执行。"
    assert shown({"source": "deflick", "available": NONE_BUT_BROWSE}, p)["monitor"]["reason"] == (
        "视觉去闪还没有执行。"
    )
    done = shown({"source": "deflick", "available": NONE_BUT_BROWSE}, done_through(4, 5, 6))
    assert "视觉去闪还没有执行" not in done["monitor"]["reason"]


def test_readout_and_monitor_text_come_from_the_table_cells():
    info = shown({"available": NONE_BUT_BROWSE, "image": "u", "size": (3, 2)}, frame=2)
    assert info["readout"] == {
        "clock": "00:00:01",
        "clock_dim": False,
        "frame": "帧 0002 / 0005",
        "frame_value": "0002 / 0005",
        "exposure": "曝光 1/250 · f/8 · ISO 100",
        "exposure_value": "1/250 · f/8 · ISO 100",
        "shoot": "拍摄 17:02:07",
        "shoot_value": "17:02:07",
    }
    monitor = info["monitor"]
    assert monitor["source"] == "浏览图" and monitor["frame"] == "帧 0002"
    assert (monitor["shutter"], monitor["aperture"], monitor["iso"]) == ("1/250", "f/8", "100")
    assert monitor["exposure"] == "1/250 · f/8 · ISO 100"
    no_time = shown({}, frame=3)["readout"]  # inside the range, no shooting time
    assert no_time["clock"] == "00:00:02" and no_time["clock_dim"] is False
    assert no_time["shoot"] == "拍摄 --" and no_time["shoot_value"] == "--"
    no_clip = build_state(
        project(), CONFIGURED, frame=1, frame_count=6, table=monitor_table(first=10)
    )["project"]
    assert no_clip["readout"]["frame"] == "帧 0001 / 0015"  # not in the table: no values
    assert no_clip["readout"]["exposure"] == "曝光 --"
    assert no_clip["readout"]["clock"] == "--:--:--" and no_clip["readout"]["clock_dim"] is True
    assert no_clip["readout"]["shoot"] == "拍摄 --"
    assert build_state(None, CONFIGURED)["project"] is None


def clock_of(frame, clip_range, fps=30, table=None, **kwargs):
    p = project(clip_range=clip_range)
    p.export.fps = fps
    state = build_state(
        p,
        CONFIGURED,
        frame=frame,
        frame_count=2000,
        table=monitor_table() if table is None else table,
        **kwargs,
    )
    state_json(state)
    return state["project"]["readout"]


def test_the_film_clock_counts_from_the_first_clip_frame_at_the_export_fps():
    assert clock_of(1, (1, 4)) == {**clock_of(1, (1, 4)), "clock": "00:00:00", "clock_dim": False}
    table = monitor_table(count=2000)
    for frame, fps, text in (
        (29, 30, "00:00:29"),
        (30, 30, "00:01:00"),
        (24, 24, "00:01:00"),
        (49, 25, "00:01:24"),
        (50, 25, "00:02:00"),
        (1900, 30, "01:03:10"),
        (1500, 25, "01:00:00"),
        (1499, 25, "00:59:24"),
    ):
        got = clock_of(frame, (0, 1999), fps, table)
        assert (got["clock"], got["clock_dim"]) == (text, False), (frame, fps)
    assert clock_of(1009, (10, 1999), 30, table)["clock"] == "00:33:09"


def test_the_clock_is_dim_outside_the_clip_range_but_not_on_its_ends():
    for frame, text, dim in (
        (0, "--:--:--", True),
        (1, "00:00:00", False),
        (4, "00:00:03", False),
        (5, "--:--:--", True),
    ):
        got = clock_of(frame, (1, 4))
        assert (got["clock"], got["clock_dim"]) == (text, dim), frame
    assert clock_of(2, (2, 2))["clock"] == "00:00:00"
    assert clock_of(1, (2, 2))["clock_dim"] and clock_of(3, (2, 2))["clock_dim"]


def test_the_clock_without_a_clip_range_counts_from_the_first_table_frame():
    table = monitor_table(first=10)
    assert clock_of(10, None, 30, table)["clock"] == "00:00:00"
    got = clock_of(14, None, 30, table)
    assert (got["clock"], got["clock_dim"]) == ("00:00:04", False)
    for frame in (3, 16):  # not in the table
        got = clock_of(frame, None, 30, table)
        assert (got["clock"], got["clock_dim"]) == ("--:--:--", True)
    empty = clock_of(0, None, 30, build_table_empty())
    assert (empty["clock"], empty["clock_dim"]) == ("--:--:--", True)
    importing = clock_of(2, None, 30, monitor_table(), running={1})
    assert importing["clock"] == "00:00:02" and importing["clock_dim"] is False
    waiting = clock_of(2, None, 30, build_table_empty(), running={1})
    assert waiting["clock"] == "--:--:--"


def build_table_empty():
    from lapse.ui_state import _empty_table

    return _empty_table()


def test_the_shooting_row_follows_the_frame_time():
    got = clock_of(2, (1, 4))
    assert (got["shoot"], got["shoot_value"]) == ("拍摄 17:02:07", "17:02:07")
    got = clock_of(3, (1, 4))
    assert (got["shoot"], got["shoot_value"]) == ("拍摄 --", "--")
    assert got["clock"] == "00:00:02"


def test_a_new_export_fps_changes_the_clock_as_a_patch():
    from lapse.ui_state import state_payload

    def build(fps):
        p = project(clip_range=(0, 1999))
        p.export.fps = fps
        return build_state(
            p, CONFIGURED, frame=30, frame_count=2000, table=monitor_table(count=2000)
        )

    old, new = build(30), build(24)
    assert old["project"]["readout"]["clock"] == "00:01:00"
    assert new["project"]["readout"]["clock"] == "00:01:06"
    assert old["project"]["rev"] == new["project"]["rev"]
    sent = json.loads(state_payload(None, old))
    payload = json.loads(state_payload(sent, new))
    assert "patch" in payload
    assert "00:01:06" in json.dumps(payload["patch"], ensure_ascii=False)


def test_an_unusable_export_fps_dims_the_clock_instead_of_failing():
    from lapse.ui_state import build_readout

    table = monitor_table()
    for fps in (0, -30, 2.5):
        got = build_readout(table, 2, 2, (1, 4), 6, fps)
        assert (got["clock"], got["clock_dim"]) == ("--:--:--", True)
        assert got["shoot"] == "拍摄 17:02:07"
    state_json({"readout": got})


def test_browse_only_and_held_states_carry_the_readout_fields():
    for kwargs in ({"browse_only": True}, {"held": (4242, "命令行")}):
        got = clock_of(2, (1, 4), **kwargs)
        assert got["clock"] == "00:00:01" and got["shoot"] == "拍摄 17:02:07"
    assert build_state(None, CONFIGURED)["project"] is None


def test_output_range_for_landscape_portrait_and_matching_photos():
    from lapse.ui_state import output_range

    label, crop = output_range((3000, 2000))
    assert label == "16:9 输出" and crop["x0"] == 0 and crop["x1"] == 1
    assert crop["y0"] == pytest.approx((1 - (1.5 / (16 / 9))) / 2, abs=1e-4)
    assert crop["y1"] == pytest.approx(1 - crop["y0"], abs=1e-4)
    label, crop = output_range((2000, 3000))
    assert label == "9:16 输出" and crop["y0"] == 0 and crop["y1"] == 1
    assert crop["x0"] == pytest.approx((1 - (9 / 16) / (2 / 3)) / 2, abs=1e-4)
    label, crop = output_range((4000, 1500))  # wider than 16:9: the sides go
    assert label == "16:9 输出" and crop["y0"] == 0 and crop["x0"] > 0
    assert output_range((1920, 1080)) is None and output_range((1080, 1920)) is None
    assert output_range(None) is None and output_range((0, 0)) is None
    info = shown({"image": "u", "size": (3000, 2000)})
    assert info["monitor"]["output"] == "16:9 输出" and info["monitor"]["crop"]["y0"] > 0
    assert info["monitor"]["aspect"] == 1.5
    assert shown({"image": "u", "size": (1920, 1080)})["monitor"]["crop"] is None
    assert shown({})["monitor"]["output"] is None


def test_play_steps_one_frame_per_tick_over_the_clip_range_at_each_rate():
    from lapse.ui_state import FPS_CHOICES, play_start, play_step

    frames = list(range(100, 140))
    clip = (105, 130)
    assert FPS_CHOICES == (24, 25, 30)  # the window ticks every 1000 / export fps ms
    frame = play_start(105, clip, frames)
    visited = [frame]
    while True:
        frame, stopped = play_step(frame, clip, frames)
        visited.append(frame)
        if stopped:
            break
    assert visited == list(range(105, 131))
    assert play_step(130, clip, frames) == (130, True)
    assert play_start(130, clip, frames) == 105  # at the last clip frame: from the first
    assert play_start(131, clip, frames) == 105
    assert play_start(102, clip, frames) == 102  # before the clip: from the cursor
    assert play_step(102, clip, frames)[0] == 103
    assert play_start(120, None, frames) == 120
    assert play_start(139, None, frames) == 100 and play_start(5, None, []) is None


def test_play_visits_every_cached_frame_with_gaps_in_the_numbers():
    from lapse.ui_state import play_start, play_step

    frames = [3, 4, 9, 10, 20]
    frame, seen = play_start(3, (3, 20), frames), [3]
    while True:
        frame, stopped = play_step(frame, (3, 20), frames)
        seen.append(frame)
        if stopped:
            break
    assert seen == frames


def test_previous_and_next_clamp_at_the_ends_of_the_cached_frames():
    from lapse.ui_state import step_frame

    frames = [3, 4, 9, 10, 20]
    assert [step_frame(f, 1, frames) for f in (3, 4, 10, 20)] == [4, 9, 20, 20]
    assert [step_frame(f, -1, frames) for f in (3, 4, 10, 20)] == [3, 3, 9, 10]
    assert step_frame(6, 1, frames) == 9 and step_frame(6, -1, frames) == 4
    assert step_frame(0, -1, frames) == 3 and step_frame(99, 1, frames) == 20
    assert step_frame(5, 1, []) == 6


# The key frame keys (KF-R2, UI-R6, UI-R22).
def key_session(tmp_path, count=5):
    from lapse import guard
    from lapse.project import create
    from lapse.ui_session import Session

    footage = tmp_path / "footage"
    footage.mkdir()
    guard.init([footage])
    create(footage / ".lapse", footage)
    guard.reset()
    for n in range(count):
        (footage / f"F{n}.ARW").write_bytes(b"")
    lines = ["index,file,capture_time,shutter_s,aperture,iso,program,model,lum_ev"]
    lines += [
        f"{i},F{i}.ARW,2026-01-01T10:00:{2 * i:02d}.000,0.01,8.0,100,,,-0.5" for i in range(count)
    ]
    (footage / ".lapse" / "cache").mkdir()
    (footage / ".lapse" / "cache" / "frames.csv").write_text("\n".join(lines) + "\n")
    session = Session(tmp_path / "recent.json")
    assert session.open_dir(footage / ".lapse")
    return session


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    from lapse import guard

    guard.reset()


def keys_of(session):
    return session.state(CONFIGURED)["project"]["keys"]


def test_key_flags_follow_the_cursor_frame(tmp_path):
    session = key_session(tmp_path)
    assert keys_of(session) == {"add": True, "remove": False, "reason": "这一帧不是关键帧"}
    assert session.add_key()
    assert keys_of(session) == {"add": False, "remove": True, "reason": "这一帧已经是关键帧"}
    assert session.set_frame(1)
    assert keys_of(session)["add"] is True and keys_of(session)["remove"] is False


def test_key_flags_and_remove_follow_a_case_only_rename_on_windows(tmp_path, monkeypatch):
    from lapse import guard

    session = key_session(tmp_path)
    assert session.add_key()
    (stored,) = session.project.keyframes
    session.project.keyframes = {stored.swapcase(): {}}
    monkeypatch.setattr(guard, "WINDOWS", True)
    assert keys_of(session) == {"add": False, "remove": True, "reason": "这一帧已经是关键帧"}
    assert session.remove_key()
    assert session.project.keyframes == {}
    monkeypatch.setattr(guard, "WINDOWS", False)
    session.project.keyframes = {stored.swapcase(): {}}
    assert keys_of(session)["add"] is True


def test_key_flags_are_off_without_a_folder_frames_or_while_a_step_runs(tmp_path):
    from lapse.ui_session import Session

    assert Session(tmp_path / "r.json").state(CONFIGURED)["project"] is None
    none = build_state(project(), CONFIGURED)["project"]["keys"]
    assert none["add"] is none["remove"] is False
    session = key_session(tmp_path)
    session.running = 4
    keys = keys_of(session)
    assert keys["add"] is keys["remove"] is False and "步骤 4" in keys["reason"]
    session.running = None
    session._base = None
    keys = keys_of(session)
    assert keys["add"] is keys["remove"] is False and keys["reason"]


def test_key_tips_are_two_lines_and_plain(tmp_path):
    session = key_session(tmp_path)
    assert session.add_key()
    state = session.state(CONFIGURED)
    for key, shortcut in (("add_key", "（1）"), ("remove_key", "（0）")):
        tip = state["tips"]["transport"][key]
        assert len(tip["text"].split("\n")) == 2 and tip["text"].split("\n")[0].endswith(shortcut)
        assert "暂时" not in tip["text"] and not any(w in tip["text"] for w in BANNED)
    assert state["tips"]["transport"]["add_key"]["text"].endswith("这一帧已经是关键帧")
    assert state["tips"]["transport"]["add_key"]["alert"] is False
    session.running = 2
    assert session.state(CONFIGURED)["tips"]["transport"]["add_key"]["alert"] is True


def test_keyframe_frames_are_real_numbers_ascending_and_empty_when_unknown(tmp_path):
    session = key_session(tmp_path)
    session.project.clip_range = (1, 3)
    for frame in (4, 0, 2):
        assert session.set_frame(frame) and session.add_key()
    assert session.state(CONFIGURED)["project"]["keyframe_frames"] == [0, 2, 4]
    session._base = None
    assert session.state(CONFIGURED)["project"]["keyframe_frames"] == []


def test_a_key_change_sends_the_complete_state_and_a_frame_move_a_patch(tmp_path):
    from lapse.ui_state import state_payload

    session = key_session(tmp_path)
    old = session.state(CONFIGURED)
    assert session.add_key()
    new = session.state(CONFIGURED)
    assert new["project"]["rev"] != old["project"]["rev"]
    assert "patch" not in json.loads(state_payload(old, new))
    assert session.set_frame(2)
    moved = session.state(CONFIGURED)
    assert moved["project"]["rev"] == new["project"]["rev"]
    assert "patch" in json.loads(state_payload(new, moved))


def _tree(tmp_path):
    root = tmp_path / "photos"
    for name, files in {
        "a": ["a.ARW", "b.arw", "c.Arw", "x.jpg"],
        "b": ["one.ARW"],
        "empty": [],
        "photoless": ["x.jpg"],
    }.items():
        (root / name).mkdir(parents=True)
        for file in files:
            (root / name / file).write_bytes(b"fake")
    (root / "a" / "nested").mkdir()
    (root / "a" / "nested" / "n1.ARW").write_bytes(b"fake")
    (root / "a" / "nested" / "n2.ARW").write_bytes(b"fake")
    (root / "b" / ".lapse").mkdir()
    (root / ".hidden").mkdir()
    (root / "stray.ARW").write_bytes(b"fake")
    return root


def _by_name(rows):
    return {row["name"]: row for row in rows}


def test_list_folders_counts_first_level_arw_and_flags(tmp_path):
    """SEQ-AC25: the counts, the `.lapse` flag and no dot-named folder."""
    root = _tree(tmp_path)
    rows = _by_name(list_folders(root))
    assert set(rows) == {"a", "b", "empty", "photoless"}  # no .hidden, no files
    assert rows["a"]["count"] == 3
    assert rows["b"]["count"] == 1
    assert rows["photoless"]["count"] == 0
    assert {name for name, row in rows.items() if row["lapse"]} == {"b"}
    assert rows["a"]["path"] == str(root / "a")
    assert (rows["a"]["dim"], rows["b"]["dim"]) == (False, False)
    assert rows["empty"]["dim"] is True and rows["empty"]["count"] == 0


def test_list_folders_dim_rules(tmp_path):
    """SEQ-AC25: a `.lapse` folder is not listed as a sub-folder."""
    root = tmp_path / "r"
    (root / "only_folders" / "sub").mkdir(parents=True)
    (root / "only_hidden" / ".lapse").mkdir(parents=True)
    (root / "none").mkdir()
    rows = _by_name(list_folders(root))
    assert rows["only_folders"]["dim"] is False
    assert rows["only_hidden"]["dim"] is True
    assert rows["none"]["dim"] is True


def test_list_folders_natural_order(tmp_path):
    for name in ("d2", "d10", "d1"):
        (tmp_path / name).mkdir()
    assert [row["name"] for row in list_folders(tmp_path)] == ["d1", "d2", "d10"]


def test_list_folders_opens_and_writes_nothing(tmp_path, monkeypatch):
    """SEQ-AC25: listing opens no file and writes nothing."""
    root = _tree(tmp_path)
    before = sorted(
        (str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()
    )
    calls = []

    def refuse(*args, **kwargs):
        calls.append(args)
        raise AssertionError("opened or wrote")

    monkeypatch.setattr(builtins, "open", refuse)
    monkeypatch.setattr(io, "open", refuse)
    monkeypatch.setattr(Path, "open", refuse)
    for name in ("write_bytes", "write_text", "delete", "remove_dir", "make_dir", "move", "run"):
        monkeypatch.setattr(guard, name, refuse)
    assert len(list_folders(root)) == 4
    monkeypatch.undo()
    assert calls == []
    after = sorted(
        (str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()
    )
    assert after == before


def test_list_folders_unreadable_folder_has_no_count(tmp_path, monkeypatch):
    root = _tree(tmp_path)
    real = os.scandir

    def scandir(path):
        if Path(path).name == "b":
            raise PermissionError(path)
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    rows = _by_name(list_folders(root))
    assert rows["b"]["count"] is None and rows["b"]["dim"] is False
    assert rows["a"]["count"] == 3
    assert list_folders(root / "b") == []


@pytest.mark.skipif(sys.platform != "win32", reason="hidden attribute is Windows only")
def test_list_folders_skips_system_hidden_folders(tmp_path):
    (tmp_path / "shown").mkdir()
    (tmp_path / "secret").mkdir()
    subprocess.run(["attrib", "+h", str(tmp_path / "secret")], check=True)
    assert [row["name"] for row in list_folders(tmp_path)] == ["shown"]


def test_photos_root(tmp_path):
    home = tmp_path / "home"
    photos = tmp_path / "photos"
    photos.mkdir()
    assert photos_root({"LAPSE_PHOTOS_DIR": str(photos)}, home) == photos
    assert photos_root({}, home) == home / "Pictures"
    assert photos_root({"LAPSE_PHOTOS_DIR": str(tmp_path / "missing")}, home) == home / "Pictures"
    assert photos_root({"LAPSE_PHOTOS_DIR": ""}, home) == home / "Pictures"


def test_photos_root_reads_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPSE_PHOTOS_DIR", str(tmp_path))
    assert photos_root() == tmp_path
    monkeypatch.setenv("LAPSE_PHOTOS_DIR", str(tmp_path / "missing"))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "h"))
    assert photos_root() == tmp_path / "h" / "Pictures"


def test_build_state_defaults_have_empty_folders_and_recent():
    state = build_state(None, LightCraftConfig(cli=None, app=None, missing=()))
    assert state["folders"]["root"] == "" and state["folders"]["rows"] == {}
    assert state["folders"]["top"]["count"] is None and not state["folders"]["top"]["current"]
    assert state["recent"] == []


def test_recent_entry_at_a_drive_root_is_named_by_its_path():
    root = str(Path(Path.cwd().anchor))
    item = {"path": root, "count": None, "loaded": False, "found": True, "lapse": False}
    state = build_state(None, LightCraftConfig(cli=None, app=None, missing=()), recent=[item])
    assert state["recent"][0]["name"] == root


def test_browse_only_state_of_the_steps_keys_and_sources():
    done = project()
    done.workflow.complete(1)
    state = build_state(done, CONFIGURED, name="p", frame_count=3, browse_only=True)
    reason = "这个文件夹不能写入，只能浏览"
    assert state["project"]["browse_only"] is True
    assert states(state) == ["已完成"] + ["还不能做"] * 6
    assert all(reason in s["tip"] and s["tip_alert"] and s["dim"] for s in state["steps"][1:])
    assert not any(s["execute"]["enabled"] for s in state["steps"][1:])
    browse = state["project"]["sources"][0]
    assert (browse["name"], browse["state"]) == ("快速预览", "正常")
    assert state["status_line"] == "只能浏览 · 结果不会保存"
    state_json(state)
    plain = build_state(done, CONFIGURED, name="p", frame_count=3)
    assert plain["project"]["browse_only"] is False
    assert states(plain)[0] == "已完成" and "还不能做" not in states(plain)


# --- a damaged project.json (PRJ-R11, #238) ---

DAMAGED = ["项目文件损坏：导出帧率是 0", "项目文件损坏：导出 CRF是 99"]
REPAIR = {"label": "一键修复", "key": "repair"}


def test_damaged_state_shows_no_checked_value_and_kills_every_key():
    stand_in = project(clip_range=(3, 90))
    stand_in.workflow.complete(1)
    notice = {"title": "项目文件损坏", "text": "\n".join(DAMAGED), "action": REPAIR}
    state = build_state(
        stand_in,
        CONFIGURED,
        name="p",
        frame_count=100,
        notice=notice,
        damaged=DAMAGED,
        suggested=(5, 50),
        suggested_keys=3,
        keys={"add": True, "remove": True, "reason": "x"},
    )
    state_json(state)
    info = state["project"]
    assert info["damaged"] == {"items": DAMAGED}
    assert state["notice"] == notice
    assert state["status_line"] == "项目文件损坏 · 先修复"
    for step in state["steps"]:
        assert step["state"] == "还不能做" and step["detail"] == "项目文件损坏，先修复"
        assert step["display"]["text"] == "项目文件损坏，先修复"
        assert step["tip"].endswith("项目文件损坏，先修复") and step["tip_alert"]
        assert step["execute"]["enabled"] is False
        assert step["execute"]["tip"].endswith("项目文件损坏，先修复")
        assert step["execute"]["style"] != "orange" and step["display"].get("choice") is None
    assert "0004" not in info["caption"] and "0090" not in info["caption"]
    assert info["export"] == {"open": False, "locked": False}
    assert info["export_output"]["allowed"] is False
    assert info["readout"]["clock_dim"] is True
    clean = build_state(stand_in, CONFIGURED, name="p", frame_count=100)["project"]
    assert clean["damaged"] is None and clean["export"]["open"] is False


def test_only_a_notice_with_an_action_has_one_and_a_patch_carries_it():
    from lapse.ui_state import apply_patch, state_payload

    plain = build_state(project(), CONFIGURED, name="p", frame_count=3, notice=NOTICE)
    assert "action" not in plain["notice"]
    with_action = build_state(
        project(), CONFIGURED, name="p", frame_count=3, notice=NOTICE | {"action": REPAIR}
    )
    assert with_action["notice"]["action"] == REPAIR
    none = build_state(project(), CONFIGURED, name="p", frame_count=3)
    assert none["notice"] is None
    for old, new in (
        (plain, with_action),
        (with_action, plain),
        (with_action, none),
        (none, with_action),
    ):
        payload = json.loads(state_payload(old, new))
        assert apply_patch(old, payload["patch"]) == new


def speed_of(state):
    return state["project"]["play"]["can_set"], state["tips"]["transport"]["speed"]


def test_the_rate_keys_follow_the_export_fps_and_the_tip_says_when_they_cannot_be_pressed():
    p = project()
    p.export.fps = 24
    from lapse.ui_state import MonitorInput

    def build(**kwargs):
        return build_state(p, CONFIGURED, monitor=MonitorInput(fps=24), **kwargs)

    state = build()
    can, tip = speed_of(state)
    assert state["project"]["play"]["fps"] == 24
    assert can and tip == {"text": "成片帧率，播放也按它走\n当前 24 帧/秒", "alert": False}
    reasons = {
        "只能浏览": {"browse_only": True},
        "被 命令行 使用": {"held": (123, "命令行")},
        "项目文件损坏，先修复": {"damaged": ["x"]},
        "正在运行步骤 5": {"running": {5}},
        "正在运行步骤 7": {"running": {7}},
    }
    for reason, kwargs in reasons.items():
        can, tip = speed_of(build(**kwargs))
        assert not can and tip == {"text": f"成片帧率，播放也按它走\n{reason}", "alert": True}
        assert not any(word in tip["text"] for word in BANNED)
    none = build_state(None, CONFIGURED)
    assert none["project"] is None
    assert none["tips"]["transport"]["speed"]["alert"]


# --- step 2 lamp (UI-R2) and keys that cannot be pressed (UI-R19) ---


def lamp2(p, *args, **kwargs):
    entry = step(build_state(p, CONFIGURED, *args, **kwargs), 2)
    return entry["lamp"], entry["small"], entry["small_amber"], entry["execute"]


def test_step_two_lamp_is_amber_with_no_key_frames_and_no_suggestion():
    lamp, small, small_amber, key = lamp2(opened(1))
    assert (lamp, small, small_amber) == ("amber", "可用", False)
    assert (key["label"], key["enabled"], key["style"]) == ("—", False, "plain")


def test_step_two_lamp_with_a_suggestion_is_unchanged():
    lamp, small, small_amber, key = lamp2(opened(1), suggested_keys=3)
    assert (lamp, small, small_amber) == ("amber", "建议", True)
    assert (key["label"], key["enabled"], key["style"]) == ("采用建议关键帧", True, "orange")


@pytest.mark.parametrize("suggested_keys", [None, 3])
def test_step_two_lamp_is_off_while_running_browse_only_or_held(suggested_keys):
    kwargs = {"suggested_keys": suggested_keys}
    assert lamp2(opened(1), {3}, **kwargs)[0] == "off"
    assert lamp2(opened(1), browse_only=True, **kwargs)[0] == "off"
    assert lamp2(opened(1), held=(1, "命令行"), **kwargs)[0] == "off"


def test_step_two_lamp_is_not_amber_with_key_frames_or_a_recorded_step_two():
    keyed = opened(1)
    keyed.keyframes = {"a.ARW": {}}
    assert lamp2(keyed)[0] == "off"
    assert lamp2(opened(1, 2))[0] == "green"


def test_the_adopt_keys_key_is_orange_only_when_it_can_be_pressed():
    key = lamp2(opened(1), suggested_keys=3)[3]
    assert (key["enabled"], key["style"]) == (True, "orange")
    for kwargs in ({"browse_only": True}, {"held": (1, "命令行")}):
        key = lamp2(opened(1), suggested_keys=3, **kwargs)[3]
        assert (key["enabled"], key["style"]) == (False, "plain")
    key = lamp2(opened(1), {3}, suggested_keys=3)[3]
    assert (key["enabled"], key["style"]) == (False, "plain")


def test_the_pending_range_key_is_orange_only_when_it_can_be_pressed():
    def first(chosen, running=(), **kwargs):
        p = opened(1, clip_range=(0, 9), range_chosen=chosen)
        state = build_state(p, CONFIGURED, set(running), frame_count=10, suggested=(2, 7), **kwargs)
        return step(state, 1)["execute"]

    key = first(False)
    assert (key["label"], key["enabled"], key["style"]) == ("采用建议范围", True, "orange")
    for kwargs in ({"browse_only": True}, {"held": (1, "命令行")}, {"running": {3}}):
        key = first(False, **kwargs)
        assert (key["label"], key["enabled"], key["style"]) == ("采用建议范围", False, "plain")
    assert first(True)["style"] == "plain"


def test_nothing_can_be_started_while_another_step_runs():
    """UI-R15: a press would be refused, so the key is dead and names the step it waits for."""
    project = opened(1, 3, 4, 5, keyframes={"a.ARW": {}})
    state = build_state(project, CONFIGURED, {3})
    assert execute(state, 3) == ("取消", "会关掉 LightCraft", True, "plain", "cancel")
    assert execute(state, 4) == ("重跑步骤 4", "先关掉 LightCraft", False, "plain", None)
    state = build_state(project, CONFIGURED, {5})
    assert execute(state, 3) == ("在 LightCraft 中打开", "等步骤 5 结束", False, "plain", None)
    assert execute(state, 7)[2:] == (True, "plain", "open_export")  # the dialog says why not yet


def test_a_refusal_during_step_3_says_to_close_lightcraft():
    """UI-R15: step 3 does not end by itself."""
    for kind in ("notice.setting_unchanged", "notice.not_loaded", "export.blocker"):
        assert "关掉 LightCraft" in busy_text(kind, 3)
        assert "步骤 5 视觉预览 正在运行" in busy_text(kind, 5)


def test_no_execute_key_is_orange_unless_it_can_be_pressed():
    cases = [
        {},
        {"suggested_keys": 3},
        {"suggested_keys": 3, "running": {3}},
        {"suggested_keys": 3, "browse_only": True},
        {"suggested_keys": 3, "held": (1, "命令行")},
        {"suggested": (2, 7), "browse_only": True},
        {"suggested": (2, 7), "held": (1, "命令行")},
        {"suggested": (2, 7), "running": {3}},
        {"suggested": (2, 7)},
    ]
    for case in cases:
        running = case.get("running", set())
        kwargs = {k: v for k, v in case.items() if k != "running"}
        state = build_state(opened(1), CONFIGURED, running, frame_count=10, **kwargs)
        for entry in state["steps"]:
            key = entry["execute"]
            assert key["style"] != "orange" or key["enabled"], (case, entry["step"])
