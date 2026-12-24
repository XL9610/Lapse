"""The export dialog (EXP-R2, EXP-AC7, EXP-AC9): `project.export`, the setters and the open flag."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from lapse import guard, lock, ui_session
from lapse.core.project import Project
from lapse.core.workflow import Change, export_check
from lapse.export import OUTPUT_IN_PHOTO_FOLDER
from lapse.lightcraft import LightCraftConfig
from lapse.project import create, open_project
from lapse.ui_session import Session
from lapse.ui_state import apply_patch, build_state, state_json, state_payload

CONFIG = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
BANNED = ("源亮度", "视觉层", "圣杯", "未实现")


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def made(tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    project_dir = footage / ".lapse"
    guard.init([footage])
    create(project_dir, footage)
    guard.reset()
    return footage, project_dir


def fresh(*steps: int, **export) -> Project:
    p = Project(footage=Path("footage"), clip_range=(17, 1061))
    for name, value in export.items():
        setattr(p.export, name, value)
    for step in steps or (1, 2, 3, 4, 5, 6):
        p.workflow.complete(step)
    return p


def dialog(p: Project, **kwargs) -> dict:
    kwargs.setdefault("ffmpeg", True)
    state = build_state(p, CONFIG, name="Sunset", frame_count=1062, **kwargs)
    return state["project"]["export"]


def test_ready_state_and_the_execute_key_opens_the_dialog():
    p = fresh()
    state = build_state(p, CONFIG, name="a", frame_count=1062, ffmpeg=True)
    execute = state["steps"][6]["execute"]
    assert (execute["action"], execute["label"], execute["enabled"]) == (
        "open_export",
        "打开导出…",
        True,
    )
    shown = state["project"]["export"]
    assert shown["open"] is False
    assert shown["condition"]["title"] == "可以导出"
    assert shown["primary"]["label"] == "导出" and shown["primary"]["enabled"] is True
    assert shown["title"] == "a · 1,045 帧 · 0017–1061"
    assert shown["footer"] == "H.264 · yuv420p · BT.709 · 中心裁成 16:9"
    assert build_state(p, CONFIG, ffmpeg=True, export_open=True)["project"]["export"]["open"]


def test_stale_steps_name_the_reason_and_the_primary_says_which_to_rerun():
    p = fresh()
    p.workflow.set_input(Change.KEYFRAMES, ["a"])
    shown = dialog(p)
    assert shown["condition"]["title"] == "需要先重跑 2 个步骤"
    assert shown["condition"]["text"] == (
        "读回并过渡、视觉预览已过期：关键帧有改动。直接导出会用旧的每帧参数。"
    )
    assert shown["primary"] == {
        "label": "重跑步骤 4、5，然后导出",
        "enabled": True,
        "reason": "可以导出",
    }
    # 套用 off: a stale step 6 is not listed; on: it is
    p.workflow.set_input(Change.DEFLICKER_PARAMS, "b")
    assert dialog(p)["primary"]["label"] == "重跑步骤 4、5，然后导出"
    p.export.apply_deflicker = True
    shown = dialog(p)
    assert shown["condition"]["title"] == "需要先重跑 3 个步骤"
    assert shown["primary"]["label"] == "重跑步骤 4、5、6，然后导出"
    assert "视觉去闪" in shown["condition"]["text"]


def test_steps_that_never_ran_say_run_and_so_does_a_mix():
    """WF-R4 (#321): "rerun" only when every step it names was completed before."""
    p = fresh(1, 2, 3)
    shown = dialog(p)
    assert shown["condition"]["title"] == "需要先运行 2 个步骤"
    assert shown["primary"]["label"] == "运行步骤 4、5，然后导出"
    assert export_check(p.workflow, False).message.startswith("需要先运行步骤 4、5")
    state = build_state(p, CONFIG, name="a", frame_count=1062, ffmpeg=True)
    assert state["steps"][6]["rerun_text"] == "运行读回并过渡、视觉预览，然后导出"
    p.workflow.complete(4)
    p.workflow.set_input(Change.KEYFRAMES, ["a"])  # step 4 is stale, step 5 never ran
    assert dialog(p)["primary"]["label"] == "运行步骤 4、5，然后导出"
    p.workflow.complete(4)
    p.workflow.complete(5)
    p.workflow.set_input(Change.KEYFRAMES, ["b"])
    assert dialog(p)["primary"]["label"] == "重跑步骤 4、5，然后导出"


def test_a_stored_deflicker_that_went_stale_stays_on():
    p = fresh()
    p.export.apply_deflicker = True
    assert dialog(p)["deflicker"] == {"on": True, "enabled": True, "reason": ""}
    p.workflow.set_input(Change.DEFLICKER_PARAMS, "b")
    shown = dialog(p)
    assert shown["deflicker"]["on"] is True
    assert shown["primary"]["label"] == "重跑步骤 6，然后导出"


def test_deflicker_reasons_when_it_cannot_be_applied():
    p = fresh(1, 4, 5)
    assert dialog(p)["deflicker"] == {
        "on": False,
        "enabled": False,
        "reason": "步骤 6 还没有跑，没有可套用的结果",
    }
    p.workflow.mark_not_needed(6)
    assert dialog(p)["deflicker"]["reason"] == "步骤 6 当前不需要，没有可套用的结果"
    p.workflow.set_input(Change.LEVEL, "changed")
    assert dialog(p)["deflicker"]["reason"] == "步骤 6 还没有跑，没有可套用的结果"


def test_ffmpeg_missing_explains_and_disables_the_primary():
    shown = dialog(fresh(), ffmpeg=False)
    assert "ffmpeg" in shown["condition"]["title"]
    assert shown["primary"]["enabled"] is False
    assert "ffmpeg" in shown["primary"]["reason"]
    assert shown["tips"]["primary"]["alert"] is True
    assert dialog(fresh(), ffmpeg=True)["primary"]["enabled"] is True


def test_refused_output_and_a_running_step_disable_the_primary(tmp_path):
    p = fresh(output=str(Path("footage") / "x.mp4"))
    shown = dialog(p, export_dir=tmp_path)
    assert shown["primary"]["enabled"] is False
    assert shown["primary"]["reason"] == OUTPUT_IN_PHOTO_FOLDER
    state = build_state(p, CONFIG, export_dir=tmp_path, ffmpeg=True)
    assert state["project"]["export_output"]["reason"] == OUTPUT_IN_PHOTO_FOLDER
    assert dialog(fresh(), running={5})["primary"]["enabled"] is False
    assert dialog(fresh(), running=())["primary"]["enabled"] is True


def test_sizes_length_crf_and_engine_texts():
    p = fresh(fps=25)
    shown = dialog(p)
    assert shown["size"]["text"] == "1920 × 1080"
    assert [(o["label"], o["selected"]) for o in shown["size"]["options"]] == [
        ("1080p", True),
        ("4K", False),
    ]
    assert shown["fps"]["text"] == f"fps · 成片 {1045 / 25:.1f} s"
    assert [o["selected"] for o in shown["fps"]["options"]] == [False, True, False]
    crf = shown["crf"]
    assert (crf["text"], crf["low"], crf["high"]) == ("CRF 18", "低", "高")
    assert crf["values"][0] == 28 and crf["values"][-1] == 14 and crf["values"][crf["index"]] == 18
    assert [o["label"] for o in shown["engine"]["options"]] == ["LightCraft", "备用渲染（无调色）"]
    p.export.size = (3840, 2160)
    assert dialog(p)["size"]["text"] == "3840 × 2160"
    shown = dialog(p, export_frame=(2000, 3000))
    assert shown["size"]["text"] == "2160 × 3840"
    assert shown["footer"].endswith("9:16")


def test_every_key_has_a_two_line_tip_without_banned_words():
    for shown in (dialog(fresh()), dialog(fresh(), ffmpeg=False)):
        tips = shown["tips"]
        assert {
            "size_1080p",
            "size_4K",
            "fps_24",
            "fps_25",
            "fps_30",
            "crf",
            "engine_lightcraft",
        } <= (tips.keys())
        assert {"engine_fallback", "deflicker", "choose", "cancel", "primary"} <= tips.keys()
        for tip in tips.values():
            assert len(tip["text"].split("\n")) == 2 and isinstance(tip["alert"], bool)
        assert not any(word in state_json(shown) for word in BANNED)


def session_for(made, tmp_path, monkeypatch, found=True):
    monkeypatch.setattr(ui_session, "_ffmpeg_found", lambda: found)
    session = Session(tmp_path / "home" / "recent.json", export_file=tmp_path / "home" / "e.json")
    assert session.open_dir(made[1])
    return session


def steps_stale(session):
    return [session.project.workflow.is_stale(s) for s in range(1, 8)]


def test_open_and_close_need_step_one_and_reset_with_the_folder(made, tmp_path, monkeypatch):
    session = session_for(made, tmp_path, monkeypatch)
    assert session.open_export() is False and session.export_open is False
    session.project.workflow.complete(1)
    assert session.open_export() is True
    assert session.state(CONFIG)["project"]["export"]["open"] is True
    session.close_export()
    assert session.export_open is False
    assert session.open_export()
    session.close()
    assert session.export_open is False
    assert session.open_export() is False


def test_start_export_changes_nothing(made, tmp_path, monkeypatch):
    session = session_for(made, tmp_path, monkeypatch)
    session.project.workflow.complete(1)
    session.open_export()
    before = (state_json(session.state(CONFIG)), (made[1] / "project.json").read_bytes())
    assert session.start_export() is False
    assert (state_json(session.state(CONFIG)), (made[1] / "project.json").read_bytes()) == before


def test_setters_accept_legal_values_save_them_and_make_no_step_stale(made, tmp_path, monkeypatch):
    session = session_for(made, tmp_path, monkeypatch)
    for step in (1, 4, 5, 6):
        session.project.workflow.complete(step)
    before = steps_stale(session)
    assert session.set_export_size("4K")
    assert session.set_export_fps(24)
    assert session.set_export_crf(14)
    assert session.set_export_engine("fallback")
    assert session.set_export_deflicker(True)
    assert session.notice is None and steps_stale(session) == before
    settings = open_project(session.project_dir).project.export
    assert (settings.size, settings.fps, settings.crf, settings.engine) == (
        (3840, 2160),
        24,
        14,
        "fallback",
    )
    assert settings.apply_deflicker is True
    assert session.set_export_deflicker(False) and session.set_export_crf(28)
    assert session.set_export_size("1080p") and session.set_export_fps(30)


@pytest.mark.parametrize(
    ("setter", "values"),
    [
        ("set_export_size", ["8K", "4k", None, 4, ["4K"], True]),
        ("set_export_fps", [23, 60, True, "25", None, 25.0]),
        ("set_export_crf", [13, 29, True, "18", None, 18.5]),
        ("set_export_aspect", ["4:3", "Original", None, 1, ["1:1"]]),
        ("set_export_crop_position", [-0.01, 1.01, True, "0.5", None, float("nan")]),
        ("set_export_engine", ["other", "LightCraft", None, 1]),
        ("set_export_deflicker", [1, "on", None]),
    ],
)
def test_illegal_values_change_nothing_and_set_a_notice(
    made, tmp_path, monkeypatch, setter, values
):
    session = session_for(made, tmp_path, monkeypatch)
    session.project.workflow.complete(1)
    before = (made[1] / "project.json").read_bytes()
    export = session.project.export
    for value in values:
        session.notice = None
        assert getattr(session, setter)(value) is False
        assert session.notice
        assert (made[1] / "project.json").read_bytes() == before
        assert session.project.export == export


def test_deflicker_on_is_refused_unless_step_six_is_done_and_fresh(made, tmp_path, monkeypatch):
    session = session_for(made, tmp_path, monkeypatch)
    assert session.set_export_deflicker(True) is False and session.notice
    session.project.workflow.complete(6)
    assert session.set_export_deflicker(True) is True


def test_a_repeat_value_changes_nothing(made, tmp_path, monkeypatch):
    session = session_for(made, tmp_path, monkeypatch)
    calls = []
    session.on_change = lambda: calls.append(1)
    before = (made[1] / "project.json").read_bytes()
    assert session.set_export_crf(session.project.export.crf) is True
    assert (made[1] / "project.json").read_bytes() == before


def test_the_default_file_name_follows_size_and_fps(made, tmp_path, monkeypatch):
    session = session_for(made, tmp_path, monkeypatch)
    session.set_export_size("4K")
    session.set_export_fps(24)
    path = session.state(CONFIG)["project"]["export_output"]["path"]
    assert Path(path).name == "footage_2160p24.mp4"


def test_the_dialog_says_that_an_existing_film_will_be_replaced(made, tmp_path, monkeypatch):
    """The path of the first export is kept, so another format would go over that film unsaid."""
    session = session_for(made, tmp_path, monkeypatch)
    session.project.workflow.complete(1)
    session.open_export()

    def line():
        return session.state(CONFIG)["project"]["export"]["replaces"]

    assert line() is None
    film = Path(session.state(CONFIG)["project"]["export_output"]["path"])
    film.write_bytes(b"the 16:9 film")
    assert line() == "这个文件已经存在，导出会替换它。"
    session.export_result = {"kind": "done", "text": str(film)}  # this very export made it
    assert line() is None
    assert session.set_export_aspect("9:16") and line() is not None
    assert session.set_export_output(str(tmp_path / "other.mp4")) and line() is None
    inside = made[0] / "x.mp4"
    inside.write_bytes(b"x")
    assert session.set_export_output(str(inside)) and line() is None  # refused, not replaced


def test_a_lock_held_by_another_opener_refuses_the_change(made, tmp_path, monkeypatch):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        (made[1] / lock.LOCK_FILE).write_text(
            json.dumps({"pid": other.pid, "opener": "cli"}), encoding="utf-8"
        )
        session = session_for(made, tmp_path, monkeypatch)
        before = (made[1] / "project.json").read_bytes()
        assert session.set_export_crf(20) is False
        assert session.notice["title"] == "没有写入"
        assert (made[1] / "project.json").read_bytes() == before
        session.close()
    finally:
        other.kill()
        other.wait()


def test_open_close_and_each_setter_reach_the_page_as_a_patch(made, tmp_path, monkeypatch):
    session = session_for(made, tmp_path, monkeypatch)
    session.project.workflow.complete(1)
    held = session.state(CONFIG)
    for action in (
        session.open_export,
        lambda: session.set_export_size("4K"),
        lambda: session.set_export_fps(24),
        lambda: session.set_export_crf(20),
        lambda: session.set_export_aspect("1:1"),
        lambda: session.set_export_crop_position(0.25),
        lambda: session.set_export_engine("fallback"),
        lambda: session.set_export_output(str(made[0].parent / "o.mp4")),
        session.close_export,
    ):
        action()
        new = session.state(CONFIG)
        payload = json.loads(state_payload(held, new))
        assert "patch" in payload and payload["patch"] != {"d": {}}
        assert apply_patch(held, payload["patch"]) == new
        held = new
    other = tmp_path / "other"
    other.mkdir()
    changed = json.loads(state_payload(held, build_state(None, CONFIG)))
    assert "patch" not in changed


def test_the_chain_and_clean_texts_are_chinese_and_free_of_banned_words():
    import re

    chain = {"step": 5, "position": 2, "total": 3, "percent": None, "stopping": False}
    shown = [
        dialog(fresh(), export_task=chain, running=(5,)),
        dialog(
            fresh(), export_result={"kind": "failed", "text": "运行出错，可以再运行一次", "step": 5}
        ),
        dialog(fresh(), export_result={"kind": "cancelled", "text": "", "step": 4}),
        dialog(
            fresh(), export_result={"kind": "done", "text": "成片"}, export_clean={"freed": None}
        ),
        dialog(fresh(), export_result={"kind": "done", "text": "成片"}, export_clean={"freed": 0}),
    ]
    assert shown[0]["condition"]["text"] == "准备中" and shown[0]["locked"] is True
    assert shown[4]["clean"]["text"] == "没有要清理的中间帧"
    for item in shown:
        texts = [item["condition"]["title"], item["condition"]["text"], item["primary"]["label"]]
        texts += [item["cancel"]["label"]]
        texts += (
            [] if item["clean"] is None else [item["clean"]["label"], item["tips"]["clean"]["text"]]
        )
        assert not any(word in state_json(item) for word in BANNED)
        assert not any(re.search("[A-Za-z]", t) for t in texts)
