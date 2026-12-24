"""#323: what the first walk-through (#37) found in the window. The state says the true reason a
key is dead, names what is missing in the monitor, and keeps its texts short enough to show."""

from pathlib import Path

import pytest

from lapse import i18n
from lapse.core.project import Project
from lapse.core.workflow import Change
from lapse.ui_state import (
    MonitorInput,
    TableBase,
    _folder_tip,
    _text,
    build_state,
    build_table,
    region_view,
)
from tests.test_range_choice import loaded, rig  # noqa: F401
from tests.test_ui_details import CONFIGURED

TOOLS = {"lightcraft_version": "0.21.1", "ffmpeg": True}
COUNT = 60


def project(*done: int, clip=(4, 56)) -> Project:
    p = Project(footage=Path("footage"), clip_range=clip)
    for step in done:
        p.workflow.complete(step)
    return p


def state_of(p: Project | None, *args, **kwargs) -> dict:
    kwargs.setdefault("frame_count", COUNT)
    return build_state(p, CONFIGURED, *args, name="p", **TOOLS, **kwargs)


def step(state: dict, n: int) -> dict:
    return state["steps"][n - 1]


def second(tip: str) -> str:
    return tip.split("\n")[1]


# --- a dead key says the true reason


def test_while_lightcraft_is_open_the_other_execute_keys_say_to_close_it():
    state = state_of(project(1, 3, 4, 5), {3})
    for n in (4, 5):
        execute = step(state, n)["execute"]
        assert (execute["sub"], execute["enabled"]) == ("先关掉 LightCraft", False)
        assert second(execute["tip"]).endswith("先关掉 LightCraft")


def test_while_another_step_runs_the_execute_key_waits_for_it():
    execute = step(state_of(project(1, 3, 4, 5), {5}), 4)["execute"]
    assert (execute["sub"], execute["enabled"]) == ("等步骤 5 结束", False)


def test_english_names_the_wait(english):
    state = state_of(project(1, 3, 4, 5), {3})
    assert step(state, 4)["execute"]["sub"] == "Close LightCraft first"
    assert step(state_of(project(1, 3, 4, 5), {5}), 4)["execute"]["sub"] == "Waiting for Step 5"


def test_while_lightcraft_is_open_the_displays_of_steps_4_to_6_say_so():
    state = state_of(project(1, 3, 4, 5), {3})
    full, short = "正在 LightCraft 中调色，关掉 LightCraft 才能继续", "关掉 LightCraft 才能继续"
    assert step(state, 3)["display"]["text"] == full
    assert step(state, 4)["display"]["text"] == short  # beside its three parameters
    assert step(state, 5)["display"]["text"] == full  # no parameters: the room of the whole line
    assert step(state, 6)["display"]["text"] == short
    for n in (3, 4, 5, 6):
        assert second(step(state, n)["tip"]) == full


def test_a_step_that_is_blocked_keeps_its_own_reason_while_lightcraft_is_open():
    state = state_of(project(1), {3})
    assert step(state, 5)["display"]["text"].startswith("需要先完成步骤")


@pytest.mark.parametrize("running", [{3}, {5}])
def test_the_parameters_go_dead_together_while_a_step_runs(running):
    state = state_of(project(1, 3, 4, 5, 6), running)
    parameters = step(state, 4)["display"]["parameters"]
    assert [p["key"] for p in parameters] == ["level_enabled", "level_strength", "curve"]
    assert [p["enabled"] for p in parameters] == [False, False, False]
    locked = step(state, 4)["display"]["locked"]  # said once, the page puts it in every tip
    assert ("关掉 LightCraft" in locked) == (running == {3}) and "再改设置" in locked
    assert step(state, 5)["display"]["locked"] is None  # no parameters
    assert step(state_of(project(1, 3, 4, 5, 6)), 4)["display"]["locked"] is None


def test_every_parameter_has_a_tip_that_says_what_more_and_less_do():
    state = state_of(
        project(1, 3, 4, 5, 6),
        range_edit={"can_edit": True, "reason": None},
        region=region_view(True, None, False, None, False),
    )
    seen = {}
    for n in (1, 4, 6):
        for p in step(state, n)["display"]["parameters"]:
            about, now = p["tip"].split("\n")
            seen[p["key"]] = about
            assert p.get("enabled", True) and not p["tip_alert"]
            assert now == f"{p['label']} {p['text']}" or p["key"] == "curve"
    assert set(seen) == {
        "range_in",
        "range_out",
        "level_enabled",
        "level_strength",
        "curve",
        "threshold",
        "radius",
        "strength",
    }
    for key in ("range_in", "range_out", "level_strength", "threshold", "radius", "strength"):
        assert "调大" in seen[key] and "调小" in seen[key], key
    assert seen["level_strength"] != seen["strength"]


def test_open_export_is_not_orange_while_a_step_runs():
    assert step(state_of(project(1, 3, 4, 5)), 7)["execute"]["style"] == "orange"
    execute = step(state_of(project(1, 3, 4), {5}), 7)["execute"]
    assert (execute["style"], execute["enabled"], execute["action"]) == (
        "plain",
        True,
        "open_export",
    )


# --- the export dialog


def dialog(p: Project, *args, **kwargs) -> dict:
    return state_of(p, *args, export_open=True, export_dir=Path("."), **kwargs)["project"]["export"]


def test_the_dialog_says_first_why_its_key_is_dead():
    shown = dialog(project(1, 3, 4), {5})
    assert not shown["primary"]["enabled"]
    # and not that the running step has not run
    assert shown["condition"]["text"] == "步骤 5 视觉预览 正在运行，等它完成后再导出。"
    grading = dialog(project(1, 3, 4), {3})
    assert grading["condition"]["text"].startswith(
        "正在 LightCraft 中调色，关掉 LightCraft 后再导出。"
    )
    ready = dialog(project(1, 3, 4))  # the key can be pressed: only the steps to run are named
    assert ready["primary"]["enabled"] and ready["condition"]["text"] == "视觉预览还没有运行。"


def test_never_run_and_not_finished_are_told_apart():
    assert dialog(project(1))["condition"]["text"] == "读回并过渡、视觉预览还没有运行。"
    stopped = dialog(project(1, 3, 4), cancelled={5: 40})
    assert stopped["condition"]["text"] == "视觉预览还没有跑完。"
    mixed = dialog(project(1, 3), cancelled={4: 40})["condition"]["text"]
    assert mixed == "读回并过渡还没有跑完。视觉预览还没有运行。"


def test_a_step_that_did_not_finish_is_said_once(english):
    p = project(1, 3, 4, 5, 6)
    p.export.apply_deflicker = True
    p.workflow.steps[5].status = type(p.workflow.status(5)).NOT_DONE  # stopped on a rerun
    text = dialog(p, cancelled={5: 40})["condition"]["text"]
    assert text.count("Visual Preview") == 1, text


def test_the_export_says_what_it_does_before_the_first_frame():
    def text(**task) -> str:
        task = {"phase": "render", "done": 0, "total": None, "remaining": None} | task
        shown = dialog(project(1, 3, 4, 5), {7}, export_task=task | {"stopping": False})
        return shown["condition"]["text"]

    assert text() == "准备中"
    assert text(stage=("restore", 0, None)) == "读取项目"
    assert text(stage=("score", 12, 53)) == "打分 12 / 53"
    assert text(stage=("deflicker", 0, None)) == "计算去闪"
    assert text(stage=("other", 1, 2)) == "准备中"
    assert text(total=53, stage=("score", 53, 53)).startswith("0 / 53")


def test_the_session_keeps_the_stage_until_the_first_frame(rig, tmp_path, monkeypatch):  # noqa: F811
    _, session = loaded(rig, tmp_path)
    monkeypatch.setattr(session, "running", 7)
    session.export_run = {"phase": "render", "done": 0, "total": None, "remaining": None}
    session._partial(session._run_id, ("export_stage", "score", 3, 8))
    assert session.export_run["stage"] == ("score", 3, 8)
    session._partial(session._run_id, ("export", "render", 0, 53, None))
    session._partial(session._run_id, ("export_stage", "score", 8, 8))  # late: the frames count now
    assert session.export_run == {"phase": "render", "done": 0, "total": 53, "remaining": None}


def test_another_way_of_cutting_starts_from_the_middle(rig, tmp_path, monkeypatch):  # noqa: F811
    _, session = loaded(rig, tmp_path)
    monkeypatch.setattr(session, "_film_picture", lambda frame=0: (Path("x.jpg"), (3000, 2000)))
    monkeypatch.setattr(session, "export_open", True)
    assert session._crop_axis("16:9") == "y" and session._crop_axis("1:1") == "x"
    assert session._crop_axis("original") is None
    assert session.set_export_aspect("1:1") and session.set_export_crop_position(1.0)
    assert session.set_export_aspect("9:16")  # cuts left and right too: the position stays
    assert session.project.export.crop_position == 1.0
    assert session.set_export_aspect("16:9")  # cuts top and bottom
    assert (session.project.export.aspect, session.project.export.crop_position) == ("16:9", 0.5)


# --- the monitor's "not made"


def monitor(frame: int, source: str, p: Project, **kwargs) -> dict:
    from datetime import datetime

    base = TableBase(
        list(range(COUNT)),
        [f"DSC{i:04d}.ARW" for i in range(COUNT)],
        [datetime(2026, 1, 1, 17, 2, i) for i in range(COUNT)],
        [0.004] * COUNT,
        [8.0] * COUNT,
        [100.0] * COUNT,
        [None] * COUNT,
        [0.1] * COUNT,
        [False] * COUNT,
        [[] for _ in range(COUNT)],
        [True] * COUNT,
    )
    available = {"browse": True, "visual": False, "deflick": False}
    state = state_of(
        p,
        frame=frame,
        table=build_table(base),
        monitor=MonitorInput(source, available, None, None, **kwargs),
        **{k: v for k, v in (("cancelled", {5: 40}),) if p.workflow.status(5).code != "done"},
    )
    return state["project"]["monitor"]


@pytest.mark.parametrize("source", ["visual", "deflick"])
def test_a_frame_outside_the_clip_range_is_not_told_to_rerun(source):
    shown = monitor(58, source, project(1, 3, 4, 5, 6))
    assert shown["reason"] == "这一帧不在剪辑范围内，步骤 5、6 不处理它。"
    inside = monitor(30, source, project(1, 3, 4, 5, 6))
    assert "重跑" in inside["reason"]


def test_after_a_stopped_step_5_the_monitor_says_what_is_kept():
    shown = monitor(30, "visual", project(1, 3, 4), key_images=True)
    assert shown["reason"] == (
        "视觉预览上次没有跑完，这一帧还没有渲染。已渲染的都留着，重跑步骤 5 会接着做。"
    )


# --- wording


def test_zero_has_no_sign():
    assert [_text(v, "+.2f") for v in (-0.001, 0.0, 0.004, -0.004)] == ["0.00"] * 4
    assert [_text(v, "+.2f") for v in (-0.006, 0.12, -5.36)] == ["-0.01", "+0.12", "-5.36"]
    assert _text(0.0, ".4f") == "0.0000" and _text(None, "+.2f") is None


def test_the_frame_line_counts_to_the_last_frame_of_the_sequence():
    readout = state_of(project(1), frame=58)["project"]["readout"]
    assert readout["frame_value"] == "0058 / 0059"


def test_keep_all_does_not_speak_of_a_suggestion_when_there_is_none():
    p = project(1, clip=(4, 56))
    p.range_chosen = True
    every = (0, COUNT - 1)
    plain = step(state_of(p, suggested=every), 1)["display"]["choice"]["tip"]
    assert "建议" not in plain and plain.startswith("保留全部：剪辑范围用全部帧")
    offered = step(state_of(p, suggested=(2, 50)), 1)["display"]["choice"]["tip"]
    assert offered.startswith("保留全部：不用建议范围")


def test_o_before_the_in_point_names_the_out_point(rig, tmp_path):  # noqa: F811
    _, session = loaded(rig, tmp_path)
    assert session.set_clip_ends(2, 5)
    for call, text in (
        (lambda: session.set_range_from_cursor("out"), "出点不能在入点之前"),
        (lambda: session.set_range_out(1), "出点不能在入点之前"),
        (lambda: session.set_clip_ends(6, 5), "入点不能在出点之后"),
    ):
        session.set_frame(0)
        session.notice = None
        assert call() is False and session.notice["text"] == text


def test_several_stale_reasons_show_the_first_and_how_many_more():
    p = project()
    for kind in Change:
        p.workflow.set_input(kind, "a")
    for n in (1, 3, 4, 5, 6):
        p.workflow.complete(n)
    p.workflow.set_input(Change.KEYFRAMES, "b")
    one = step(state_of(p), 4)
    assert one["display"]["text"] == "过期 · 关键帧有改动"
    p.workflow.set_input(Change.CURVE, "b")
    two = step(state_of(p), 4)
    assert two["display"]["text"] == "过期 · 关键帧有改动，另 1 项"
    assert two["execute"]["sub"] == "2 个原因"
    assert "关键帧有改动" in two["tip"] and "过渡" in second(two["tip"])  # the tip lists them all


def test_a_stopped_step_says_it_once():
    stopped = step(state_of(project(1, 2, 3), cancelled={4: 40}), 4)
    assert second(stopped["tip"]) == "上次没有跑完"
    assert stopped["display"]["text"] == "未完成 40%"
    assert stopped["execute"]["sub"] == "上次没有跑完"


def test_the_adjust_tip_does_not_name_steps_any_more():
    tips = state_of(project(1))["tips"]["controls"]
    assert second(tips["decrease"]["text"]) == "这一步没有可调的参数"


# --- first start


def top(count, dim):
    return {"name": "r", "path": "r", "count": count, "lapse": False, "children": False, "dim": dim}


@pytest.mark.parametrize(
    "row, recent, empty",
    [
        (top(None, False), (), True),  # missing or unreadable
        (top(0, True), (), True),  # no photo and no folder
        (top(0, False), (), False),  # folders to open
        (top(3, False), (), False),
        (
            top(None, False),
            ({"path": "x", "count": 3, "loaded": 1, "found": True, "lapse": True},),
            False,
        ),
        (None, (), False),  # not read yet
    ],
)
def test_standby_knows_when_there_is_nothing_to_pick(row, recent, empty):
    state = build_state(None, CONFIGURED, root_row=row, folder_root="r", recent=recent)
    assert state["folders"]["empty"] is empty
    for key in ("web.standby.empty_title", "web.standby.empty_hint"):
        assert state["strings"][key]
    assert "设置" in state["strings"]["web.standby.empty_hint"]


def test_a_folder_tip_does_not_break_inside_a_name():
    row = top(3, False) | {"path": r"C:\photos\Evening 山"}
    path = _folder_tip(row, False)["tip"].split("\n")[0]
    assert " " not in path and path.replace("\u200b", "").replace("\u00a0", " ") == row["path"]
    assert "\\\u200bEvening\u00a0山" in path


def test_a_language_chosen_in_this_run_says_restart(tmp_path, monkeypatch):
    monkeypatch.delenv("LAPSE_LANG", raising=False)
    monkeypatch.setattr(i18n, "settings_file", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(i18n, "system_locale", lambda: "zh_CN")
    i18n.reset()
    assert i18n.language() == "zh" and i18n.pending_language() is None
    i18n.write_language("en")
    assert i18n.pending_language() == "en"
    i18n.write_language("zh")
    assert i18n.pending_language() is None  # back to the language of this run
    i18n.write_language("en")
    i18n.reset()  # the next start
    assert i18n.language() == "en" and i18n.pending_language() is None


def test_the_settings_page_shows_the_restart_note(tmp_path, monkeypatch):
    from lapse.ui_session import Session

    monkeypatch.delenv("LAPSE_LANG", raising=False)
    monkeypatch.setattr(i18n, "settings_file", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(i18n, "system_locale", lambda: "zh_CN")
    i18n.reset()

    session = Session()
    session.open_settings()
    shown = session.state(CONFIGURED)["settings"]["language"]
    assert (shown["restart"], shown["note"]) == (False, "下次启动时生效")
    session.set_language("en")
    shown = session.state(CONFIGURED)["settings"]["language"]
    assert (shown["restart"], shown["note"]) == (True, "语言已改为 English，重新启动 Lapse 后生效")
    session.set_language("zh")
    shown = session.state(CONFIGURED)["settings"]["language"]
    assert (shown["restart"], shown["note"]) == (False, "下次启动时生效")
