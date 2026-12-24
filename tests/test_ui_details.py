"""UI-R11, UI-R12: notice and tip data, the per-tick patch, and the small follow-ups of #143."""

import json
import os
import re
from datetime import datetime
from pathlib import Path

import pytest
from ui_viewport import check_viewport

from lapse.core.project import Project
from lapse.core.workflow import Change
from lapse.lightcraft import LightCraftConfig
from lapse.ui_state import (
    MonitorInput,
    TableBase,
    _diff,
    apply_patch,
    build_scope,
    build_state,
    build_table,
    state_json,
    state_payload,
)

WEB = Path(__file__).resolve().parent.parent / "lapse" / "web"
CONFIGURED = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
UNCONFIGURED = LightCraftConfig(cli=None, app=None, missing=("LAPSE_LIGHTCRAFT_CLI",))
BANNED = ("源亮度", "视觉层", "圣杯", "未实现")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def with_steps(*done: int) -> Project:
    p = Project(footage=Path("footage"), clip_range=(0, 9))
    for step in done:
        p.workflow.complete(step)
    return p


def all_tips(state):
    """Every tip of a state as (name, text, alert)."""
    found = []
    for group, entries in state["tips"].items():
        for key, tip in entries.items():
            found.append((f"tips.{group}.{key}", tip["text"], tip["alert"]))
    for step in state["steps"]:
        found.append((f"step{step['step']}", step["tip"], step["tip_alert"]))
        found.append(
            (f"execute{step['step']}", step["execute"]["tip"], step["execute"]["tip_alert"])
        )
    for name, tool in state["tools"].items():
        found.append((f"tool.{name}", tool["tip"], tool["tip_alert"]))
    return found


def test_every_tip_has_what_it_is_and_a_state_line_without_banned_words():
    p = with_steps(1, 4, 5)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])  # steps 4 and 5 stale
    cases = (
        build_state(None, CONFIGURED),
        build_state(p, UNCONFIGURED, frame_count=10),
        build_state(with_steps(1, 4, 5), CONFIGURED, {5}, progress={5: 10}, frame_count=10),
    )
    for state in cases:
        tips = all_tips(state)
        assert len(tips) >= 12 + 7 + 6 + 3 + 1 + 3 + 2 + 7 * 2
        for name, text, alert in tips:
            lines = text.split("\n")
            assert len(lines) == 2 and all(line.strip() for line in lines), (name, text)
            assert isinstance(alert, bool), name
            assert not any(word in text for word in BANNED), name
    groups = cases[0]["tips"]
    assert {k: len(v) for k, v in groups.items()} == {
        "columns": 12,
        "legend": 7,
        "transport": 6,
        "sources": 3,
        "controls": 7,
    }
    transport = groups["transport"]
    for key, shortcut in (("previous", "←"), ("play", "空格"), ("next", "→")):
        assert shortcut in transport[key]["text"].split("\n")[0]
    assert "1" in transport["add_key"]["text"] and "0" in transport["remove_key"]["text"]


def test_tips_are_amber_when_action_is_needed_and_plain_otherwise():
    p = with_steps(1, 4, 5)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])  # steps 4 and 5 stale
    state = build_state(p, UNCONFIGURED, frame_count=10)
    by = {s["step"]: s for s in state["steps"]}
    assert by[4]["tip_alert"] and by[5]["tip_alert"]  # stale
    assert by[3]["tip_alert"]  # not configured
    assert by[1]["tip_alert"] is False  # done
    assert by[4]["execute"]["tip_alert"] is True
    assert state["tools"]["lightcraft"]["tip_alert"] is True
    assert state["tools"]["ffmpeg"]["tip_alert"] is True
    assert state["tips"]["columns"]["rendered"]["text"].endswith("步骤 5 没有配置")
    state = build_state(p, CONFIGURED, frame_count=10)
    columns = state["tips"]["columns"]
    assert columns["correction"]["alert"] and columns["rendered"]["alert"]  # steps 4 and 5 stale
    assert "已过期" in columns["rendered"]["text"].split("\n")[1]
    assert state["tips"]["legend"]["rendered"]["alert"]
    # a finished project with everything current: nothing needs action on the keys
    done = Project(footage=Path("footage"))
    for step in (1, 4, 5, 6):
        done.workflow.complete(step)
    ready = build_state(done, CONFIGURED, frame_count=10, ffmpeg=True)
    by = {s["step"]: s for s in ready["steps"]}
    assert not by[1]["tip_alert"] and not by[4]["tip_alert"] and not by[6]["tip_alert"]
    assert ready["tools"]["ffmpeg"]["tip_alert"] is False
    assert ready["tips"]["legend"]["rendered"]["alert"] is False
    # advised step 6 is amber too
    advised = with_steps(1, 4, 5)
    state = build_state(advised, CONFIGURED, scores=[0.01, 0.09], frame_numbers=[0, 1])
    assert state["steps"][5]["suggested"] and state["steps"][5]["tip_alert"]
    # nothing open: the keys cannot be used yet
    assert all(s["tip_alert"] for s in build_state(None, CONFIGURED)["steps"])


def test_a_relative_folder_gives_an_absolute_parent_with_the_separator(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    state = build_state(Project(footage=Path("sub") / "20260101 shoot"), CONFIGURED)
    parent = state["project"]["parent"]
    assert os.path.isabs(parent) and parent.endswith(os.sep)
    assert parent == os.path.abspath(tmp_path / "sub").rstrip(os.sep) + os.sep
    absolute = build_state(Project(footage=tmp_path / "a" / "b"), CONFIGURED)["project"]["parent"]
    assert absolute == str(tmp_path / "a") + os.sep


def big_state(frame=3, percent=None, rev=1, count=2000, running=(), metering=None):
    """A project of ``count`` frames with its table and curves, as `Session` builds it."""
    p = with_steps(1, 4, 5)
    p.clip_range = (0, count - 1)
    frames = list(range(count))
    base = TableBase(
        frames,
        [f"DSC{i:05d}.ARW" for i in frames],
        [datetime(2026, 1, 1, 10, 0, 0)] * count,
        [0.004] * count,
        [8.0] * count,
        [100.0] * count,
        [0.1 + i / 1000 for i in frames],
        [0.01] * count,
        [i % 100 == 0 for i in frames],
        [[] for _ in frames],
        [True] * count,
    )
    rendered = {i: 1.0 + i / 1000 for i in frames}
    table = build_table(base, rendered, [0.01] * count, frames, 0.04)
    scope = build_scope(p, base, [], rendered, None, [(i % 255, 80, 120) for i in frames])
    progress = {} if percent is None else {1: percent}
    return build_state(
        p,
        CONFIGURED,
        running,
        name="shoot",
        frame_count=count,
        frame=frame,
        table=table,
        scope=scope,
        progress=progress,
        metering=metering,
        monitor=MonitorInput(image=f"file:///proj/cache/browse/DSC{frame:05d}.jpg"),
        rev=rev,
    )


def test_a_progress_tick_and_a_played_frame_send_a_small_patch_of_a_big_state():
    full = state_json(big_state())
    assert len(full.encode()) > 150_000
    first = big_state(percent=10, running={1})
    assert state_payload(None, first) == state_json(first)
    tick = state_payload(first, big_state(percent=11, running={1}))
    assert tick.startswith('{"patch"') and len(tick.encode()) <= 2048
    metered = big_state(percent=10, running={1}, metering=(200, 2000, 95.0))
    tick = state_payload(metered, big_state(percent=11, running={1}, metering=(201, 2000, 94.0)))
    assert tick.startswith('{"patch"') and len(tick.encode()) <= 2048
    played = state_payload(big_state(frame=3), big_state(frame=4))
    assert played.startswith('{"patch"') and len(played.encode()) <= 5120
    same = state_payload(big_state(), big_state())  # nothing changed: an empty patch, still sent
    assert json.loads(same) == {"patch": {"d": {}}}


def page_state(held, sent, state):
    """What the page holds after it receives the payload for ``state`` (the page's merge rules)."""
    got = json.loads(state_payload(sent, state))
    return apply_patch(held, got["patch"]) if "patch" in got else got


def test_partial_updates_leave_the_page_equal_to_the_full_state_at_every_step():
    sequence = [big_state(frame=0, count=60)]  # open
    sequence += [big_state(frame=0, count=60, percent=n, running={1}) for n in (5, 6, 40, 41)]
    sequence += [big_state(frame=f, count=60) for f in (1, 2, 3, 2, 10)]  # played frames
    sequence += [big_state(frame=10, count=60, percent=n, running={1}) for n in (1, 99)]
    sequence.append(big_state(frame=10, count=60, rev=2))  # the task ended, the table was rebuilt
    sequence.append(big_state(frame=11, count=60, rev=2))
    sequence.append(build_state(None, CONFIGURED))  # closed
    sequence.append(big_state(frame=0, count=60, rev=3))  # another folder opens
    held = sent = None
    kinds = []
    for state in sequence:
        held = page_state(held, sent, state)
        text = state_payload(sent, state)
        kinds.append("patch" if text.startswith('{"patch"') else "full")
        sent = state
        assert held == json.loads(state_json(state))
    assert kinds.count("patch") >= 9 and kinds.count("full") >= 4


def test_a_full_state_is_sent_when_the_table_inputs_or_the_folder_change():
    old = big_state(count=30)
    for new in (big_state(count=30, rev=2), build_state(None, CONFIGURED)):
        assert state_payload(old, new) == state_json(new)
    other = big_state(count=30)
    other["project"]["footage"] = "elsewhere"
    assert state_payload(old, other) == state_json(other)
    assert state_payload(build_state(None, CONFIGURED), old) == state_json(old)


def test_a_patch_changes_the_notice_and_the_steps_and_nothing_else():
    old = big_state(count=30)
    new = big_state(count=30, running={1}, percent=3)
    new["notice"] = {"title": "没有载入", "text": "x"}
    patch = json.loads(state_payload(old, new))["patch"]
    assert set(patch["d"]) == {"notice", "steps", "status_line", "tips"} | (
        {"project"} if "project" in patch["d"] else set()
    )
    assert apply_patch(json.loads(state_json(old)), patch) == json.loads(state_json(new))


def css_blocks(text):
    """(context, selector, declarations) of every rule; the context is the enclosing at-rule."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    found, stack, start = [], [], 0
    for at, char in enumerate(text):
        if char == "{":
            head = " ".join(text[start:at].split())
            stack.append((head, at + 1))
            start = at + 1
        elif char == "}":
            head, body_start = stack.pop()
            body = text[body_start:at]
            if "{" not in body:
                outer = stack[-1][0] if stack else ""
                found.append((outer, head, " ".join(body.split())))
            start = at + 1
    return found


def test_the_stylesheet_has_no_selector_written_twice():
    css = (WEB / "design-system" / "lapse.css").read_text(encoding="utf-8")
    rules = [r for r in css_blocks(css) if r[1] != "@font-face"]
    assert len(rules) > 100
    seen = set()
    for context, selector, _ in rules:
        assert (context, selector) not in seen, f"{selector} is written twice"
        seen.add((context, selector))
    assert len({(c, s, d) for c, s, d in rules}) == len(rules)


def test_viewport_check_skips_only_when_the_screen_cannot_hold_the_window():
    assert check_viewport((1600, 1000), (1600, 1000), (1707, 920)) is None
    assert check_viewport((1600, 1000), (1600, 1000), (800, 600)) is None  # honoured anyway
    reason = check_viewport((1707, 920), (2560, 1440), (1707, 920))
    assert reason is not None and "2560x1440" in reason
    with pytest.raises(AssertionError):
        check_viewport((1500, 900), (1600, 1000), (2560, 1400))  # a big screen: a real mismatch
    with pytest.raises(AssertionError):
        check_viewport((1600, 999), (1600, 1000), (1600, 1000))  # exactly enough room
    assert check_viewport((1600, 950), (1600, 1000), (1600, 999)) is not None


@pytest.mark.parametrize(
    ("remaining", "text"),
    [
        (None, "正在估算"),
        (0.2, "约 1 秒"),
        (4, "约 4 秒"),
        (90, "约 2 分钟"),
        (7200, "约 2 小时"),
        (3600, "约 1 小时"),
        (7800, "约 2 小时 10 分钟"),
    ],
)
def test_step_1_figure_has_the_count_and_the_remaining_time(remaining, text):
    state = big_state(running={1}, count=285, metering=(87, 285, remaining))
    steps, project = state["steps"], state["project"]
    assert steps[0]["small"] == "87 / 285"
    assert steps[0]["display"]["text"] == "测光和生成浏览图"
    assert steps[0]["display"]["bar"] == {"percent": 30, "text": f"87 / 285 · {text}"}
    assert state["status_line"] == "正在测光和生成浏览图 · 87 / 285"
    assert project["meter_label"] == "已测光 87 / 285"
    assert project["caption"] == "285 张 · 正在读取"
    assert (
        steps[0]["execute"]["tip"].split("\n")[1].endswith("已测的 87 帧会保留，再次运行从这里继续")
    )


def test_step_1_running_without_a_report_reads_zero_of_the_photo_count():
    state = big_state(running={1}, count=5)
    assert state["steps"][0]["small"] == "0 / 5"
    assert state["steps"][0]["display"]["bar"]["text"] == "0 / 5 · 正在估算"
    assert state["steps"][0]["execute"]["tip"].endswith("已测的会保留，再次运行从这里继续")


def test_step_1_running_without_a_photo_count_keeps_the_plain_texts():
    state = build_state(with_steps(), CONFIGURED, {1}, frame_count=None)
    assert state["steps"][0]["small"] == "运行中"
    assert state["steps"][0]["display"]["text"] == "运行中"
    assert state["project"]["meter_label"] == ""
    assert state["project"]["caption"] == "正在读取"


def test_a_stopped_step_1_offers_to_continue_from_the_measured_frames():
    state = build_state(with_steps(), CONFIGURED, (), frame_count=285, cancelled={1: (87, 285)})
    step = state["steps"][0]
    assert step["state"] == "未完成" and step["small"] == "未完成 87 / 285"
    assert step["display"]["text"] == "已完成 87 / 285 帧，再次运行会从这里继续"
    assert step["display"]["tone"] == "amber"
    assert step["execute"]["label"] == "运行步骤 1" and step["execute"]["style"] == "orange"
    assert step["execute"]["action"] == "run"
    assert state["project"]["meter_label"] == ""
    stopped_early = build_state(with_steps(), CONFIGURED, (), frame_count=285, cancelled={1: None})
    assert stopped_early["steps"][0]["display"]["text"] == "未完成"
    assert stopped_early["steps"][0]["tip"].splitlines()[1] == "上次没有跑完"


def test_the_page_reads_the_new_project_keys_only_under_a_guard():
    """Standby has `project: null`: a bare `project.meter_label` read blanks the window."""
    source = (Path(__file__).parent.parent / "lapse" / "web" / "app.js").read_text("utf-8")
    reads = [line for line in source.splitlines() if "project.meter_label" in line]
    assert reads
    for line in reads:
        assert "project === null" in line or "project !== null" in line, line


def test_the_page_reads_log_note_and_scope_front_only_under_a_guard():
    """An older state lacks both keys and standby has no project or scope: each read is guarded
    on its own line (an unguarded read once blanked the window)."""
    source = (Path(__file__).parent.parent / "lapse" / "web" / "app.js").read_text("utf-8")
    notes = [line for line in source.splitlines() if "project.log_note" in line]
    fronts = [line for line in source.splitlines() if "scope.front" in line]
    assert notes and fronts
    for line in notes:
        assert "project !== null" in line and "typeof project.log_note" in line, line
    for line in fronts:
        assert "n > 0" in line and "typeof scope.front" in line, line


def test_the_page_reads_monitor_note_and_project_focus_only_under_a_guard():
    """An older state lacks `monitor.note` and `project.focus`, standby has no project: each read
    is guarded on its own line (an unguarded read once blanked the window on standby)."""
    source = (Path(__file__).parent.parent / "lapse" / "web" / "app.js").read_text("utf-8")
    notes = [line for line in source.splitlines() if "monitor.note" in line]
    focuses = [line for line in source.splitlines() if "project.focus" in line]
    assert notes and focuses
    for line in notes:
        assert "typeof monitor.note === 'string'" in line, line
    for line in focuses:
        assert "project !== null" in line and "typeof current.project.focus" in line, line
    assert "focus.token > 0" in source  # token 0 (no folder load) never moves the selection
    assert "appliedFocus.current === focusToken - 1" in source  # a refine continues its load
    token = [line for line in source.splitlines() if "focus.token" in line]
    assert token and all("focus !== null" in line for line in token)


def test_a_state_from_before_these_keys_and_standby_build_without_them():
    standby = build_state(None, CONFIGURED)
    assert standby["project"] is None
    state = build_state(with_steps(1), CONFIGURED, frame_count=10)
    project = state["project"]
    assert project["monitor"]["note"] is None
    assert project["focus"] == {"step": 2, "token": 0, "refine": False}
    older = json.loads(state_json(state))
    older["project"].pop("focus")
    older["project"]["monitor"].pop("note")
    # the payload logic works on a held state without the keys (the page's merge does the same)
    assert json.loads(state_payload(older, state)) == json.loads(state_json(state)) or (
        apply_patch(older, json.loads(state_payload(older, state))["patch"])
        == json.loads(state_json(state))
    )


def test_step_1_text_is_the_detection_result_once_it_is_done():
    done = with_steps(1)
    done.clip_range = (0, 284)

    def text(**kwargs):
        state = build_state(done, CONFIGURED, frame_count=285, **kwargs)
        return state["steps"][0]["display"]["text"]

    assert text(detection=(1, 12), suggested=(12, 284)) == (
        "断档 1 处 · 疑似乱帧 12 张 · 建议剪辑 0012–0284"
    )
    assert text(detection=(0, 0), suggested=(0, 284)) == "285 帧 · 没有断档和乱帧"
    assert text() == "已完成 · 285 张 ARW"
    assert text(suggested=(12, 284)) == "已完成 · 285 张 ARW"
    fresh = build_state(with_steps(), CONFIGURED, frame_count=285, detection=(1, 12))
    assert fresh["steps"][0]["display"]["text"] == "可用 · 285 张 ARW"


def focus_of(project, **kwargs):
    return build_state(project, CONFIGURED, frame_count=10, **kwargs)["project"]["focus"]["step"]


def test_focus_picks_the_first_step_that_needs_work():
    assert focus_of(with_steps()) == 1  # nothing done
    assert focus_of(with_steps(1)) == 2  # range chosen below, steps 2 to 7 never run
    stale = with_steps(1, 4, 5)
    stale.workflow.set_input(Change.KEYFRAMES, ["a"])  # steps 4 and 5 stale
    assert focus_of(stale) == 4
    advised = with_steps(1, 4, 5)
    assert focus_of(advised, scores=[0.01, 0.09], frame_numbers=[0, 1]) == 6
    # the range choice pending: step 1
    pending = with_steps(1)
    assert focus_of(pending, suggested=(3, 9)) == 1
    # everything done, nothing to do: step 1
    everything = with_steps(1, 2, 3, 4, 5, 6, 7)
    assert focus_of(everything) == 1
    assert focus_of(with_steps(1), browse_only=True) == 1
    assert focus_of(with_steps(), running={1}) == 1
    assert focus_of(stale, running={1}) == 1  # a running step wins
    assert focus_of(with_steps(1), running={4}) == 4
    # a blocked or unconfigured step is never chosen: steps 3 to 5 need LightCraft, 6 needs 5
    unconfigured = build_state(with_steps(1, 2), UNCONFIGURED, frame_count=10)
    assert unconfigured["project"]["focus"]["step"] == 7
    assert unconfigured["steps"][5]["blocked"] == 4  # step 6 is 可用 yet blocked


def test_focus_carries_the_token_and_refine_flag_through():
    state = build_state(with_steps(1), CONFIGURED, frame_count=10, focus_token=7, focus_refine=True)
    assert state["project"]["focus"] == {"step": 2, "token": 7, "refine": True}


def test_the_status_line_reads_imported_only_with_step_1_done_and_nothing_running():
    done = with_steps(1)
    line = "已读取 285 张照片 · 数据保存在这个文件夹的 .lapse 里"
    assert build_state(done, CONFIGURED, frame_count=285, imported=True)["status_line"] == line
    assert build_state(done, CONFIGURED, frame_count=285)["status_line"] == "就绪"
    running = build_state(done, CONFIGURED, {4}, frame_count=285, imported=True)
    assert running["status_line"].startswith("正在")
    unfinished = build_state(with_steps(), CONFIGURED, frame_count=285, imported=True)
    assert unfinished["status_line"] == "就绪"
    browse = build_state(done, CONFIGURED, frame_count=285, imported=True, browse_only=True)
    assert browse["status_line"] == "只能浏览 · 结果不会保存"


def test_while_step_1_runs_the_sources_and_the_monitor_follow_the_importing_rule():
    state = build_state(with_steps(), CONFIGURED, {1}, frame_count=285)
    project = state["project"]
    assert [(s["name"], s["state"]) for s in project["sources"]] == [
        ("浏览图", "快速预览"),
        ("视觉预览", "未生成"),
        ("去闪后", "未生成"),
    ]
    assert project["monitor"]["source"] == "快速预览"
    assert project["monitor"]["note"] == "测光后换成浏览图"
    browse_only = build_state(with_steps(), CONFIGURED, {1}, frame_count=285, browse_only=True)
    assert browse_only["project"]["monitor"]["note"] is None
    assert browse_only["project"]["sources"][0]["state"] == "正常"


def test_a_metering_tick_with_the_new_keys_is_a_small_patch_without_focus_or_sources():
    first = big_state(percent=10, running={1}, metering=(200, 2000, 95.0))
    second = big_state(percent=11, running={1}, metering=(201, 2000, 94.0))
    text = state_payload(first, second)
    assert text.startswith('{"patch"') and len(text.encode()) <= 2048
    assert '"focus"' not in text and '"sources"' not in text and '"note"' not in text
    assert apply_patch(json.loads(state_json(first)), json.loads(text)["patch"]) == json.loads(
        state_json(second)
    )


def held_state(**kwargs):
    from lapse.ui_session import held_notice

    return build_state(
        with_steps(1),
        CONFIGURED,
        frame_count=10,
        held=(4242, "命令行"),
        notice=held_notice("命令行", 4242),
        **kwargs,
    )


def test_the_page_reads_no_held_key_without_a_guard():
    """`project.held` is null for a free folder, missing in an older state and the whole project is
    null on standby: any read of `held` in the page must be guarded on its own line. The page
    draws the holder from `notice` and `status_line`, so today it reads none."""
    source = (Path(__file__).parent.parent / "lapse" / "web" / "app.js").read_text("utf-8")
    reads = [line for line in source.splitlines() if re.search(r"\.held\b|\bheld\s*[:=]", line)]
    for line in reads:
        assert "project !== null" in line and "typeof" in line and "held" in line, line
    assert "dismiss_notice" in source and source.count("state.notice.title") == 1


def test_a_held_state_has_the_holder_and_older_states_none():
    state = held_state()
    assert state["project"]["held"] == {"opener": "命令行", "pid": 4242}
    assert state["status_line"] == "被 命令行 使用 · 只能浏览"
    assert state["notice"] == {
        "title": "文件夹被占用",
        "text": "这个文件夹正被 命令行 使用（进程 4242），现在只能浏览",
    }
    free = build_state(with_steps(1), CONFIGURED, frame_count=10)
    assert free["project"]["held"] is None
    assert build_state(None, CONFIGURED)["project"] is None
    for step in state["steps"][1:]:
        assert step["state"] == "还不能做" and step["execute"]["enabled"] is False
    texts = [state["notice"]["text"], state["status_line"]]
    texts += [step["tip"] for step in state["steps"]]
    assert not [t for t in texts if re.search(r"\b(ui|cli|mcp)\b", t)]
    assert "没有写入" not in json.dumps(state, ensure_ascii=False)


def test_a_held_state_patches_like_any_other():
    first, second = held_state(), held_state(frame=3)
    assert apply_patch(first, _diff(first, second)) == second


def test_the_held_range_choice_is_dead():
    state = held_state(suggested=(2, 8))
    step = state["steps"][0]
    assert step["execute"]["enabled"] is False
    assert step["display"]["choice"]["enabled"] is False
    assert "只能浏览" in step["execute"]["tip"] and "只能浏览" in step["display"]["choice"]["tip"]
