"""#317: the window on LightCraft 0.23 (#283, #284). Step 3 says what its preparation is doing,
a step that is out of date by LightCraft itself says which of the three changed, the lamp in the
top bar is off for a LightCraft that cannot be used, and what the window renders carries the
version."""

# ruff: noqa: F811  (the fixtures are imported and then named as arguments)

from pathlib import Path

import pytest

from lapse import headless, settings, ui_session
from lapse.core.project import Project
from lapse.lightcraft import VersionCheck
from lapse.project import save
from lapse.ui_session import StepJob, StepProgress, run_job
from lapse.ui_state import LIGHTCRAFT_CHANGES, build_state
from tests.test_lc_version import CUSTOM, NEW, OLD, graded, old_library  # noqa: F401
from tests.test_range_choice import loaded, mark_done
from tests.test_range_choice import rig as window  # noqa: F401
from tests.test_run import SUGGESTED, go, rig  # noqa: F401
from tests.test_step3 import window_step3
from tests.test_ui_details import CONFIGURED

TOOLS = {"lightcraft_version": "0.23.0", "ffmpeg": True}
ZH = {"version": "LightCraft 版本变了", "lenses": "镜头数据库变了", "look": "固定相机配置变了"}


# --- step 3 says what it is preparing


def phases_of(events):
    return [e for e in events if isinstance(e, tuple) and e[0] == "phase"]


def test_step_3_names_the_migration_then_nothing(old_library, tmp_path, monkeypatch):
    events = []
    window_step3(old_library, tmp_path, monkeypatch, (OLD, CUSTOM, NEW), publish=events.append)
    phases = phases_of(events)
    assert phases[0] == ("phase", "备份并迁移关键帧资料库", None, "migrate")
    assert phases[-1] == ("phase", None, None, None)  # nothing is named once LightCraft opens


def test_step_3_counts_the_making_of_the_profile(rig, tmp_path, monkeypatch):
    assert go(rig, tmp_path, "--to", "2") == 0
    events = []
    window_step3(rig, tmp_path, monkeypatch, ("DSC0004.ARW", "DSC0033.ARW"), publish=events.append)
    phases = phases_of(events)
    look = [e[1] for e in phases if e[3] == "look"]
    assert look and all(text.startswith("生成固定相机配置") for text in look)
    assert any(" / " in text for text in look)
    assert all(e[2] is None for e in phases)  # no percent: the bar stays empty
    assert phases[-1] == ("phase", None, None, None)


def test_the_stage_of_the_preparation_shows_on_the_display_of_step_3():
    p = Project(footage=Path("footage"), clip_range=(0, 9))
    p.workflow.complete(1)
    p.workflow.complete(2)
    state = build_state(
        p, CONFIGURED, (3,), name="p", frame_count=10, phase="生成固定相机配置 3 / 12", **TOOLS
    )
    step = state["steps"][2]
    assert step["display"]["text"] == "生成固定相机配置 3 / 12"
    assert step["execute"]["action"] == "cancel"  # the two minutes can be stopped
    assert state["status_line"] == "生成固定相机配置 3 / 12"  # not "editing in LightCraft" yet
    open_now = build_state(p, CONFIGURED, (3,), name="p", frame_count=10, **TOOLS)
    assert open_now["status_line"] == "正在 LightCraft 中编辑"


@pytest.mark.parametrize("step", (4, 5, 6))
def test_a_step_that_has_to_prepare_first_names_it_and_keeps_its_percent(step):
    progress = StepProgress(step)
    progress.feed("restore", 5, 10)
    before = progress.percent
    assert progress.feed("migrate", 0, None) == (before, "备份并迁移关键帧资料库")
    assert progress.feed("look", 3, 12) == (before, "生成固定相机配置 3 / 12")
    assert progress.stage == "look"


def test_the_preparation_has_its_names_in_english(english):
    progress = StepProgress(4)
    assert progress.feed("migrate", 0, None)[1] == "Backing up and migrating the keyframe library"
    assert progress.feed("look", 0, 12)[1] == "Making the fixed camera profile 0 / 12"
    assert set(ui_session.STAGE_TEXTS) >= {"migrate", "look"}


def test_the_export_names_the_preparation_before_its_first_frame():
    p = Project(footage=Path("footage"), clip_range=(0, 9))
    for step in (1, 2, 4, 5):
        p.workflow.complete(step)
    task = {"phase": "render", "done": 0, "total": None, "remaining": None, "stopping": False}
    state = build_state(
        p,
        CONFIGURED,
        (7,),
        name="p",
        frame_count=10,
        export_open=True,
        export_task=task | {"stage": ("look", 3, 12)},
        **TOOLS,
    )
    assert state["project"]["export"]["condition"]["text"] == "生成固定相机配置 3 / 12"


# --- a step out of date by LightCraft says what changed


def marked(*done: int) -> Project:
    p = Project(footage=Path("footage"), clip_range=(0, 9))
    for step in done:
        p.workflow.complete(step)
    p.workflow.mark_stale_from(4)
    return p


def detail(p: Project, step: int, **kwargs) -> str:
    state = build_state(p, CONFIGURED, name="p", frame_count=10, **TOOLS, **kwargs)
    return state["steps"][step - 1]["display"]["text"]


@pytest.mark.parametrize("code", LIGHTCRAFT_CHANGES)
def test_each_change_has_its_own_sentence_on_step_4_and_the_later_steps(code):
    p = marked(1, 2, 4, 5)
    for step in (4, 5):
        text = detail(p, step, lightcraft_changes=(code,))
        assert text == f"过期 · {ZH[code]}"
        assert "没有跑完" not in text


def test_two_changes_show_the_first_and_count_the_other():
    text = detail(marked(1, 2, 4), 4, lightcraft_changes=("version", "look"))
    assert text == "过期 · LightCraft 版本变了，另 1 项"


def test_the_sentences_are_three_in_english_too(english):
    p = marked(1, 2, 4)
    texts = {detail(p, 4, lightcraft_changes=(code,)) for code in LIGHTCRAFT_CHANGES}
    assert len(texts) == 3 and not any("did not finish" in text.lower() for text in texts)


def test_a_step_4_that_was_stopped_still_reads_not_finished():
    p = Project(footage=Path("footage"), clip_range=(0, 9))
    for step in (1, 2, 4, 5):
        p.workflow.complete(step)
    p.workflow.reset_to_available(4)  # a re-run that was cancelled
    assert "没有跑完" in detail(p, 5, lightcraft_changes=("version",))


def test_the_export_dialog_gives_the_same_reason():
    p = marked(1, 2, 4, 5)
    state = build_state(
        p,
        CONFIGURED,
        name="p",
        frame_count=10,
        export_open=True,
        lightcraft_changes=("lenses",),
        **TOOLS,
    )
    assert "镜头数据库变了" in state["project"]["export"]["condition"]["text"]


def programs(kind="ok", version="0.23.0", state=None, message="", lenses=1568):
    state = state or {"ok": "ok", "unsupported": "unsupported"}.get(kind, "warning")
    check = VersionCheck(state, version, message, kind)
    return settings.Programs(cli="cli", app="app", confirmed=True, check=check, lenses=lenses)


def test_the_window_finds_the_change_when_it_shows_a_project(window, tmp_path):
    _, session = loaded(window, tmp_path)
    mark_done(session, 1, 2, 4, 5)
    save(session.project_dir, session.project)  # as a run left it: no version, no profile
    session.programs = programs(version="0.24.0")
    state = session.state(CONFIGURED)
    assert session.lightcraft_changes(session.programs) == ("version", "look")
    assert state["steps"][3]["state_code"] == "stale"
    assert state["steps"][4]["state_code"] == "stale"
    assert state["steps"][3]["display"]["text"] == "过期 · LightCraft 版本变了，另 1 项"


def test_the_check_is_made_once_and_not_for_a_lightcraft_that_cannot_run(
    window, tmp_path, monkeypatch
):
    _, session = loaded(window, tmp_path)
    mark_done(session, 1, 2, 4)
    calls = []

    real = ui_session.lightcraft_staleness
    monkeypatch.setattr(
        ui_session, "lightcraft_staleness", lambda *a: (calls.append(a), real(*a))[1]
    )
    old = programs("unsupported", "0.21.1", message="too old")
    assert session.lightcraft_changes(old) == () and calls == []
    assert session.lightcraft_changes(None) == () and calls == []
    found = programs(version="0.24.0")
    session.lightcraft_changes(found)
    session.lightcraft_changes(found)
    assert len(calls) == 1
    assert session.project.workflow.is_stale(4) is False  # nothing on disk says step 4 is done


# --- the lamp in the top bar


def lamp(session, found):
    session.programs = found
    return session.state(CONFIGURED)["tools"]["lightcraft"]


def test_the_lamp_and_its_tip_for_each_answer_of_lightcraft(window, tmp_path):
    session = window.session
    ok = lamp(session, programs())
    assert ok["on"] and not ok["tip_alert"] and ok["label"] == "LIGHTCRAFT 0.23.0"
    newer = lamp(session, programs("newer", "0.24.0", message="newer sentence"))
    assert newer["on"] and newer["tip_alert"] and newer["tip"].endswith("newer sentence")
    unreadable = lamp(session, programs("unreadable", None, message="x"))
    assert not unreadable["on"] and unreadable["tip_alert"]
    assert unreadable["label"] == "LIGHTCRAFT"
    old = lamp(session, programs("unsupported", "0.21.1", message="old sentence"))
    assert not old["on"]  # it cannot be used: not green
    assert old["tip_alert"] and old["tip"].endswith("old sentence")
    assert old["label"] == "LIGHTCRAFT 0.21.1"  # the version that was found is still shown


# --- what the window renders carries the version


def test_previews_the_window_rendered_are_not_rendered_again_by_a_later_run(
    rig, tmp_path, monkeypatch
):
    assert go(rig, tmp_path, "--to", "4") == 0
    real = headless.run_headless

    def run(options, **kwargs):
        return real(options, reader=rig.reader, decoder=rig.decoder, runner=rig, **kwargs)

    monkeypatch.setattr(ui_session, "run_headless", run)
    events = []
    context = type("Context", (), {"cancelled": lambda self: False, "publish": events.append})()
    run_job(StepJob(5, rig.footage, tmp_path / "proj", SUGGESTED, ()), context)
    made = len(rig.render_names("preview"))
    assert made == SUGGESTED[1] - SUGGESTED[0] + 1
    assert go(rig, tmp_path, "--from", "5", "--to", "5") == 0
    assert len(rig.render_names("preview")) == made


# --- a LightCraft that is too old: its steps are as when it is not set up (LC-R1 case 3)

OLD_ZH = "检测到 LightCraft 0.21.1。Lapse 需要 0.23.0 或更新的版本，请升级 LightCraft。"


def unusable(*done: int, **kwargs) -> dict:
    p = Project(footage=Path("footage"), clip_range=(0, 9))
    for step in done:
        p.workflow.complete(step)
    tools = {"lightcraft_version": "0.21.1", "ffmpeg": True, "lightcraft_works": False}
    return build_state(
        p, CONFIGURED, name="p", frame_count=10, lightcraft_unusable=OLD_ZH, **tools, **kwargs
    )


@pytest.mark.parametrize("step", (3, 4, 5))
def test_a_step_of_a_lightcraft_unusable_reads_not_set_up_and_says_to_upgrade(step):
    entry = unusable(1, 2, 3, 4)["steps"][step - 1]
    assert entry["state_code"] == "not_configured" and entry["small"] == "未配置"
    assert entry["display"]["text"] == OLD_ZH and entry["display"]["tone"] == "amber"
    assert "设置" not in entry["display"]["text"]  # it is set up: nothing to choose there
    assert entry["tip"].endswith(OLD_ZH) and entry["tip_alert"]
    assert entry["execute"]["enabled"] is False and entry["execute"]["action"] is None
    assert entry["display"]["parameters"] == []


def test_the_other_steps_and_the_lamp_with_a_lightcraft_unusable():
    state = unusable(1, 2)
    assert [s["state_code"] for s in state["steps"]][:2] == ["done", "done"]
    assert state["steps"][5]["state_code"] != "not_configured"
    assert state["tools"]["lightcraft"]["on"] is False


def test_an_export_that_needs_lightcraft_waits_and_says_to_upgrade():
    primary = unusable(1, 2, 3, 4, 5, export_open=True)["project"]["export"]["primary"]
    assert primary["enabled"] is False and primary["reason"] == OLD_ZH


def test_the_session_starts_no_lightcraft_step_with_a_lightcraft_unusable(window, tmp_path):
    _, session = loaded(window, tmp_path)
    mark_done(session, 1, 2)
    session.programs = programs("unsupported", "0.21.1", message=OLD_ZH)
    assert session.unusable() == OLD_ZH
    state = session.state(CONFIGURED)
    assert [state["steps"][n]["state_code"] for n in (2, 3, 4)] == ["not_configured"] * 3
    assert session.run_step(3) is False and session.running is None
    session.programs = programs()
    assert session.unusable() == ""
    assert session.state(CONFIGURED)["steps"][2]["state_code"] != "not_configured"


def test_too_old_reads_in_english(english):
    text = "LightCraft 0.21.1 was found. Please upgrade LightCraft."
    p = Project(footage=Path("footage"), clip_range=(0, 9))
    p.workflow.complete(1)
    p.workflow.complete(2)
    state = build_state(p, CONFIGURED, name="p", frame_count=10, lightcraft_unusable=text, **TOOLS)
    assert state["steps"][2]["display"]["text"] == text
    assert state["steps"][2]["small"] == "Not set up"


# --- a LightCraft file that is not there: the same road as too old

GONE = (("lightcraft.exe", "LAPSE_LIGHTCRAFT_APP"),)


def test_a_missing_window_program_stops_the_steps_before_anything_is_prepared(window, tmp_path):
    _, session = loaded(window, tmp_path)
    mark_done(session, 1, 2)
    found = programs()
    session.programs = settings.Programs(**{**found.__dict__, "gone": GONE})
    sentence = session.unusable()
    assert "lightcraft.exe" in sentence and "LAPSE_LIGHTCRAFT_APP" in sentence
    state = session.state(CONFIGURED)
    assert state["tools"]["lightcraft"]["on"] is False
    assert state["tools"]["lightcraft"]["tip"].endswith(sentence)
    for n in (2, 3, 4):
        entry = state["steps"][n]
        assert entry["state_code"] == "not_configured"
        assert entry["display"]["text"] == sentence and entry["tip"].endswith(sentence)
        assert entry["execute"]["enabled"] is False
    assert session.run_step(3) is False and session.running is None


# --- one full stop where a sentence is put before another


def test_a_reason_that_ends_its_sentence_gets_no_second_full_stop():
    error = OSError("[WinError 2] 系统找不到指定的文件。")
    text = ui_session.failure_notice(error, 3, None)["text"]
    assert "。。" not in text and "系统找不到指定的文件。可以再运行一次" in text
    plain = ui_session.failure_notice(OSError("磁盘不见了"), 3, None)["text"]
    assert "磁盘不见了。可以再运行一次" in plain


def test_one_full_stop_in_english_and_an_ellipsis_stays(english):
    from lapse.i18n import t

    text = ui_session.failure_notice(OSError("The file was not found."), 3, None)["text"]
    assert "found.. " not in text and "was not found. You can run it again" in text
    assert t("notice.step_failed.retry", name="x", cause="waiting...").count("....") == 1
