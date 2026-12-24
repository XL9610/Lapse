"""EXP-R3 to R6, EXP-AC3, WF-R6: the export started from the dialog (`Session.start_export`), with
the stand-in LightCraft CLI of tests/test_run.py, the real ffmpeg (or a stand-in program), no Qt and
no display."""

import errno
import json
import re
import sys
import threading
import time
from collections import namedtuple
from dataclasses import replace
from pathlib import Path

import pytest

from lapse import export, guard, headless, render, ui_session
from lapse.core.workflow import Change, Status
from lapse.export import drive_label
from lapse.headless import RunCancelledError, RunOptions
from lapse.lightcraft import LightCraftConfig
from lapse.project import open_project
from lapse.tasks import QueueDispatcher, TaskScheduler
from lapse.ui_session import Session
from lapse.ui_state import apply_patch, state_payload
from tests.lc_info import info_reply
from tests.test_run import FOLDER_FRAMES, SUGGESTED, Rig, probe_frames, probe_size

CONFIG = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
FRAMES = SUGGESTED[1] - SUGGESTED[0] + 1
Usage = namedtuple("Usage", "total used free")


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


class Gate(Rig):
    """The run stand-in whose export renders can block (until released or cancelled) and fail."""

    def __init__(self, footage):
        super().__init__(footage)
        self.block_after: int | None = None  # export renders that finish before the next blocks
        self.enospc_after: int | None = None
        self.on_enospc = lambda: None
        self.reached = threading.Event()
        self.release = threading.Event()
        self.started = 0
        self.lock = threading.Lock()
        self.render_libraries.hold = self.gate

    def gate(self, args, cancelled, out):
        """Before each export: the frames of step 7 (`render/`) may block or run out of space."""
        if out.parent.name == "render":
            with self.lock:
                self.started += 1
                number = self.started
            if self.enospc_after is not None and number > self.enospc_after:
                self.on_enospc()
                raise OSError(errno.ENOSPC, "disk full")
            if self.block_after is not None and number > self.block_after:
                self.reached.set()
                while number > (self.block_after or number) and not self.release.is_set():
                    if cancelled is not None and cancelled():
                        raise guard.RunCancelled("cancelled")
                    time.sleep(0.005)


class World:
    """A photo folder with a project through step 5 (step 6 when a frame jumps), and a session."""

    def __init__(self, tmp_path, monkeypatch, jumps=None, config=CONFIG):
        self.tmp = tmp_path
        self.footage = tmp_path / "footage"
        self.footage.mkdir()
        for i in range(FOLDER_FRAMES):
            (self.footage / f"DSC{i:04d}.ARW").write_bytes(b"raw %d" % i)
        self.stand = Gate(self.footage)
        self.stand.jumps = jumps or {}
        self.monkeypatch = monkeypatch
        self.config = config
        monkeypatch.setenv("LAPSE_LIGHTCRAFT_CLI", str(tmp_path / "lightcraft-cli"))
        monkeypatch.delenv("LAPSE_FFMPEG", raising=False)
        self.project_dir = self.footage / ".lapse"
        guard.init([self.footage])
        self.call_headless(
            RunOptions(
                footage=self.footage.resolve(),
                project=self.project_dir,
                output=tmp_path / "unused.mp4",
                to_step=6,
            )
        )
        guard.reset()
        monkeypatch.setattr(ui_session, "run_headless", self.call_headless)
        self.out = tmp_path / "out"
        self.out.mkdir()
        self.output = self.out / "x.mp4"
        self.dispatcher = QueueDispatcher()
        self.scheduler = TaskScheduler(self.dispatcher)
        self.session = Session(
            tmp_path / "home" / "recent.json",
            self.scheduler,
            lightcraft=lambda: config,
            export_file=tmp_path / "home" / "export.json",
        )
        self.session.on_change = self.changed
        self.states: list[dict] = []
        self.patches: list[int] = []
        self.sent = None
        assert self.session.open_dir(self.project_dir)
        assert self.session.set_export_output(str(self.output))
        assert self.session.open_export()
        # the root listing lands before the run, not inside its first patch
        self.drain_until(
            lambda: (
                str(self.session.root) in self.session.folders and not self.session._folder_pending
            )
        )
        self.states.clear()

    def call_headless(self, options, **kwargs):
        return headless.run_headless(
            options,
            reader=self.stand.reader,
            decoder=self.stand.decoder,
            runner=self.stand,
            out=lambda line: None,
            **{key: value for key, value in kwargs.items() if key != "out"},
        )

    def changed(self):
        """What the window does after a change: build the state and the payload sent to the page."""
        state = self.session.state(self.config)
        self.states.append(state["project"]["export"])
        text = state_payload(self.sent, state)
        # only the ticks of a run: its start changes every key at once
        ticking = len(self.states) > 1 and self.states[-2]["run"] and self.states[-1]["run"]
        if ticking and text.startswith('{"patch"'):
            self.patches.append(len(text.encode()))
        self.sent = state

    def dialog(self):
        return self.session.state(self.config)["project"]["export"]

    def drain_until(self, condition, seconds=10):
        deadline = time.monotonic() + seconds
        while not condition() and time.monotonic() < deadline:
            self.dispatcher.drain()
            time.sleep(0.005)
        self.dispatcher.drain()
        assert condition()

    def settle(self):
        self.drain_until(lambda: self.session.running is None)

    def titles(self):
        titles = []
        for shown in self.states:
            if shown["run"] is not None and shown["condition"]["title"] not in titles:
                titles.append(shown["condition"]["title"])
        return titles

    def residue(self):
        """The temp files an export may leave: `.part`, `.staging` and `.part.jpg` entries."""
        found = []
        for root in (self.out, self.project_dir):
            for path in root.rglob("*"):
                if ".part" in path.name or ".staging" in path.name:
                    found.append(path)
        return found

    def count_renders(self):
        return len(self.stand.calls_of("render"))

    def close(self):
        self.stand.release.set()
        self.session.close()
        self.scheduler.shutdown()


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = World(tmp_path, monkeypatch)
    yield made
    made.close()


def ffmpeg_program(tmp_path, monkeypatch, code=None):
    """A stand-in ffmpeg that works on Windows too: the file exists so it is found, and the
    process the guard starts for it is this Python running ``code``, or, with no code, the start
    itself fails with an `OSError`."""
    path = tmp_path / "ffmpeg"
    path.write_bytes(b"")
    monkeypatch.setenv("LAPSE_FFMPEG", str(path))
    real_popen = guard.subprocess.Popen

    def popen(args, *rest, **kwargs):
        if str(args[0]) == str(path):
            if code is None:
                raise OSError(5, "cannot start")
            args = [sys.executable, "-c", code]
        return real_popen(args, *rest, **kwargs)

    monkeypatch.setattr(guard.subprocess, "Popen", popen)
    return path


def stalled_ffmpeg(tmp_path, monkeypatch):
    """A stand-in ffmpeg that never finishes, on Windows too: the file exists so it is found,
    and the process the guard starts for it is this Python sleeping."""
    path = tmp_path / "ffmpeg"
    path.write_bytes(b"")
    monkeypatch.setenv("LAPSE_FFMPEG", str(path))
    real_popen = guard.subprocess.Popen

    def popen(args, *rest, **kwargs):
        if str(args[0]) == str(path):
            args = [sys.executable, "-c", "import time; time.sleep(60)"]
        return real_popen(args, *rest, **kwargs)

    monkeypatch.setattr(guard.subprocess, "Popen", popen)
    return path


def test_the_export_runs_to_the_mp4(world):
    session = world.session
    assert world.dialog()["primary"] == {"label": "导出", "enabled": True, "reason": "可以导出"}
    assert session.start_export() is True
    assert session.running == 7
    world.settle()
    assert world.output.is_file() and probe_frames(world.output) == FRAMES
    assert probe_size(world.output) == (1920, 1080)
    assert open_project(world.project_dir).project.workflow.status(7) is Status.DONE
    assert len(list((world.project_dir / "render").glob("*.jpg"))) == FRAMES
    shown = world.dialog()
    assert shown["result"] == {"kind": "done"} and shown["run"] is None and shown["locked"] is False
    assert shown["condition"] == {"title": "导出完成", "text": str(world.output), "tone": "ok"}
    assert shown["cancel"] == {
        "label": "关闭",
        "enabled": True,
        "action": "close_export",
        "step": None,
    }
    assert session.running is None and world.residue() == []
    assert world.dialog()["primary"]["enabled"] is True


def test_phases_progress_and_the_patch_size(world):
    world.stand.block_after = 6
    assert world.session.start_export()
    assert world.stand.reached.wait(5)
    world.drain_until(
        lambda: (world.dialog()["run"] or {"bar": {"percent": None}})["bar"]["percent"]
    )
    shown = world.dialog()
    assert shown["condition"]["title"] == "渲染中间帧" and shown["condition"]["tone"] == "plain"
    assert re.fullmatch(
        rf"\d+ / {FRAMES} · (正在估算|剩余约 \d+ (秒|分钟))", shown["condition"]["text"]
    )
    assert isinstance(shown["run"]["bar"]["percent"], int) and shown["run"]["stopping"] is False
    assert shown["primary"] == {"label": "导出中", "enabled": False, "reason": "正在导出"}
    assert shown["cancel"] == {
        "label": "取消导出",
        "enabled": True,
        "action": "cancel_step",
        "step": 7,
    }
    state = world.session.state(world.config)
    assert state["steps"][6]["state"] == "运行中" and state["steps"][6]["progress"] is None
    assert state["status_line"] == "正在渲染导出" and "%" not in state["status_line"]
    assert world.session.percent is None
    world.stand.release.set()
    world.settle()
    assert world.titles() == ["渲染中间帧", "编码"]
    encoding = [s for s in world.states if s["run"] and s["condition"]["title"] == "编码"]
    assert encoding and all(s["run"]["bar"]["percent"] is None for s in encoding)
    assert encoding[0]["condition"]["text"] == "正在编码，请稍候"
    # the start arrives as one patch (the keys lock and their tips say why) with the stage the
    # export begins with (#323); every tick after it is small
    assert world.patches and max(world.patches) <= 2048


def test_remaining_time_waits_for_three_frames(world):
    world.stand.block_after = 2
    assert world.session.start_export()
    assert world.stand.reached.wait(5)
    world.drain_until(lambda: world.dialog()["condition"]["text"].startswith("2 / "))
    assert world.dialog()["condition"]["text"] == f"2 / {FRAMES} · 正在估算"
    world.stand.release.set()
    world.settle()
    ticks = [
        s["condition"]["text"] for s in world.states if s["condition"]["title"] == "渲染中间帧"
    ]
    assert any(re.fullmatch(rf"[3-9]\d* / {FRAMES} · 剩余约 .+", text) for text in ticks)


def test_deflicker_runs_between_render_and_encode(tmp_path, monkeypatch):
    made = World(tmp_path, monkeypatch, jumps={18: 30})
    try:
        assert made.session.set_export_deflicker(True)
        seen = []
        real = headless.encode_mp4
        monkeypatch.setattr(
            headless,
            "encode_mp4",
            lambda frames, *a, **k: (seen.append(list(frames)), real(frames, *a, **k))[1],
        )
        assert made.session.start_export()
        made.settle()
        lut = made.project_dir / "render" / "lut"
        assert seen == [[lut / f"DSC{i:04d}.jpg" for i in range(4, 34)]]
        assert made.titles() == ["渲染中间帧", "去闪", "编码"]
        corrected = [s for s in made.states if s["run"] and s["condition"]["title"] == "去闪"]
        assert corrected[-1]["condition"]["text"].startswith(f"{FRAMES} / {FRAMES}")
        assert made.dialog()["result"] == {"kind": "done"} and probe_frames(made.output) == FRAMES
    finally:
        made.close()


def test_cancel_while_rendering_keeps_the_frames_and_the_old_file(world):
    world.output.write_bytes(b"an older export")
    world.stand.block_after = 8
    assert world.session.start_export()
    assert world.stand.reached.wait(5)
    assert world.session.cancel_step(7)
    stopping = world.dialog()  # the task has not ended yet: no state of the end was drained
    assert stopping["cancel"] == {
        "label": "正在取消…",
        "enabled": False,
        "action": "cancel_step",
        "step": 7,
    }
    assert stopping["run"]["stopping"] is True
    world.settle()
    shown = world.dialog()
    assert shown["result"] == {"kind": "cancelled"} and shown["run"] is None
    assert shown["condition"] == {
        "title": "已取消导出",
        "text": "没有生成文件。已渲染的中间帧保留，下次导出不用重新渲染。",
        "tone": "amber",
    }
    assert shown["cancel"]["label"] == "关闭" and shown["locked"] is False
    assert world.output.read_bytes() == b"an older export"
    assert world.residue() == []
    assert open_project(world.project_dir).project.workflow.status(7) is not Status.DONE
    kept = len(list((world.project_dir / "render").glob("*.jpg")))
    assert 0 < kept < FRAMES
    world.stand.block_after = None
    before = world.count_renders()
    assert world.session.start_export()
    world.settle()
    assert world.count_renders() - before == FRAMES - kept
    assert probe_frames(world.output) == FRAMES


def test_cancel_while_encoding_leaves_no_file(world, tmp_path, monkeypatch):
    stalled_ffmpeg(tmp_path, monkeypatch)
    assert world.session.start_export()
    world.drain_until(lambda: world.dialog()["condition"]["title"] == "编码")
    time.sleep(0.3)  # ffmpeg has started
    assert world.session.cancel_step(7)
    world.settle()
    assert world.dialog()["result"] == {"kind": "cancelled"}
    assert not world.output.exists() and list(world.out.iterdir()) == []
    assert world.residue() == []
    assert len(list((world.project_dir / "render").glob("*.jpg"))) == FRAMES
    assert open_project(world.project_dir).project.workflow.status(7) is not Status.DONE
    assert world.session.state(world.config)["steps"][6]["state"] == "未完成"


def test_a_cancelled_reexport_is_reset_like_other_steps(world, tmp_path, monkeypatch):
    assert world.session.start_export()
    world.settle()
    assert world.session.state(world.config)["steps"][6]["state"] == "已完成"
    stalled_ffmpeg(tmp_path, monkeypatch)
    assert world.session.set_export_fps(24)
    assert world.session.start_export()
    world.drain_until(lambda: world.dialog()["condition"]["title"] == "编码")
    time.sleep(0.3)
    assert world.session.cancel_step(7)
    world.settle()
    # as every other step: reset_to_available, shown 未完成 like a cancelled step 5
    assert open_project(world.project_dir).project.workflow.status(7) is Status.NOT_DONE
    assert world.session.state(world.config)["steps"][6]["state"] == "未完成"


@pytest.mark.parametrize("how", ["inside", "refused"])
def test_a_refused_output_starts_nothing(world, how):
    refused = world.footage / "x.mp4"
    assert world.session.set_export_output(str(refused))
    shown = world.dialog()
    reason = world.session.state(world.config)["project"]["export_output"]["reason"]
    assert reason and not shown["primary"]["enabled"] and shown["primary"]["reason"] == reason
    assert shown["condition"] == {"title": "不能导出到这里", "text": reason, "tone": "amber"}
    calls = len(world.stand.calls)
    assert world.session.start_export() is False
    assert world.session.running is None and len(world.stand.calls) == calls
    assert not refused.exists() and not (world.project_dir / "render").exists()


def test_a_missing_ffmpeg_starts_nothing(world, tmp_path, monkeypatch):
    monkeypatch.setenv("LAPSE_FFMPEG", str(tmp_path / "missing-ffmpeg"))
    shown = world.dialog()
    assert shown["condition"]["title"] == "找不到 ffmpeg" and not shown["primary"]["enabled"]
    assert "ffmpeg" in shown["primary"]["reason"]
    calls = len(world.stand.calls)
    assert world.session.start_export() is False
    assert len(world.stand.calls) == calls and not world.output.exists()


def test_a_running_step_blocks_the_export(world):
    gone = threading.Event()

    def work(job, context):
        while not gone.is_set():
            if context.cancelled():
                raise RunCancelledError(job.step, "stub")
            time.sleep(0.005)

    world.session.work = work
    assert world.session.run_step(5)
    world.drain_until(lambda: world.session.running == 5)
    shown = world.dialog()
    assert shown["condition"] == {
        "title": "步骤 5 视觉预览 正在运行",
        "text": "等它完成后再导出",
        "tone": "amber",
    }
    assert shown["condition"]["title"] != "可以导出" and not shown["primary"]["enabled"]
    assert shown["primary"]["reason"] == "步骤 5 视觉预览 正在运行，等它完成后再导出"
    calls = len(world.stand.calls)
    assert world.session.start_export() is False
    assert len(world.stand.calls) == calls and world.session.running == 5
    gone.set()
    world.settle()


def test_stale_steps_keep_the_rerun_key_and_start_the_chain(world):
    world.session.project.workflow.set_input(Change.KEYFRAMES, ["other"])
    shown = world.dialog()
    assert shown["primary"]["label"].startswith("重跑步骤") and shown["primary"]["enabled"]
    assert shown["condition"]["title"].startswith("需要先重跑")
    assert world.session.start_export() is True
    assert world.session.running == 4 and world.session.cancel_step(4)
    world.settle()


def test_the_fallback_engine_is_refused_only_with_the_deflicker(world):
    assert world.session.set_export_engine("fallback")
    shown = world.dialog()
    assert shown["primary"]["enabled"] is True and shown["primary"]["label"] == "导出"
    world.session.project.export = replace(world.session.project.export, apply_deflicker=True)
    shown = world.dialog()
    assert shown["primary"]["enabled"] is False
    assert (
        shown["primary"]["reason"]
        == "备用渲染（无调色）不套用视觉去闪：请关掉套用，或改用 LightCraft"
    )
    calls = len(world.stand.calls)
    assert world.session.start_export() is False and len(world.stand.calls) == calls


def test_an_unconfigured_lightcraft_is_refused(tmp_path, monkeypatch):
    missing = LightCraftConfig(cli=None, app=None, missing=("LAPSE_LIGHTCRAFT_CLI",))
    made = World(tmp_path, monkeypatch)
    try:
        made.config = missing
        made.session.lightcraft = lambda: missing
        shown = made.dialog()
        assert shown["primary"]["enabled"] is False
        assert shown["primary"]["reason"] == "未配置：LAPSE_LIGHTCRAFT_CLI"
        calls = len(made.stand.calls)
        assert made.session.start_export() is False and len(made.stand.calls) == calls
    finally:
        made.close()


def full_disk(monkeypatch, state):
    def usage(path):
        return Usage(10**12, 0, 1 if state["full"] else 10**12)

    monkeypatch.setitem(render.render_export_frames.__kwdefaults__, "disk_usage", usage)


def test_too_little_space_stops_before_the_first_write(world, monkeypatch):
    full_disk(monkeypatch, {"full": True})
    assert world.session.start_export() is True
    world.settle()
    shown = world.dialog()
    assert shown["result"] == {"kind": "failed"}
    text = shown["condition"]["text"]
    assert shown["condition"]["title"] == "导出没有完成" and shown["condition"]["tone"] == "amber"
    assert text.startswith(f"{drive_label(world.project_dir)}空间不够：中间帧大约需要 ")
    assert "还差" in text
    assert not world.output.exists() and world.residue() == []
    assert list((world.project_dir / "render").glob("*")) == []


def test_a_disk_that_fills_during_the_render_gives_the_space_message(world, monkeypatch):
    state = {"full": False}
    full_disk(monkeypatch, state)
    world.stand.enospc_after = 5
    world.stand.on_enospc = lambda: state.update(full=True)
    assert world.session.start_export()
    world.settle()
    shown = world.dialog()
    assert shown["result"] == {"kind": "failed"}
    assert shown["condition"]["text"] == f"{drive_label(world.project_dir)}空间写满了，导出中断"
    assert not world.output.exists() and world.residue() == []


def assert_failed_in_chinese(world, text):
    shown = world.dialog()
    assert shown["result"] == {"kind": "failed"} and shown["locked"] is False
    assert shown["condition"] == {"title": "导出没有完成", "text": text, "tone": "amber"}
    assert not re.search("[A-Za-z]", shown["condition"]["text"])
    assert not world.output.exists() and world.residue() == []
    assert open_project(world.project_dir).project.workflow.status(7) is not Status.DONE
    assert world.session.set_export_fps(24) is True
    assert world.dialog()["result"] is None


def test_a_failed_render_is_a_chinese_reason(world):
    world.stand.fail_render_in = "render"
    assert world.session.start_export()
    world.settle()
    assert_failed_in_chinese(world, "渲染中间帧失败，没有生成视频")


def test_a_failed_encoder_is_a_chinese_reason(world, tmp_path, monkeypatch):
    ffmpeg_program(tmp_path, monkeypatch, "import sys; sys.stderr.write('boom'); sys.exit(1)")
    assert world.session.start_export()
    world.settle()
    assert_failed_in_chinese(world, "编码失败，没有生成视频")


def test_an_encoder_that_cannot_start_is_not_a_missing_lightcraft(world, tmp_path, monkeypatch):
    assert not (world.tmp / "lightcraft-cli").exists()
    ffmpeg_program(tmp_path, monkeypatch)
    assert world.session.start_export()
    world.settle()
    assert_failed_in_chinese(world, "编码失败，没有生成视频")


def test_nothing_is_written_or_deleted_in_the_browse_only_state(world):
    render = world.project_dir / "render"
    assert world.session.start_export()
    world.settle()
    assert world.session.export_result["kind"] == "done" and any(render.iterdir())
    before = sorted(str(p) for p in world.project_dir.rglob("*"))
    world.session.browse_only = True
    assert world.session.clean_export_frames() is False
    world.session.export_result = None
    assert world.session.start_export() is False
    assert world.session.running is None
    assert sorted(str(p) for p in world.project_dir.rglob("*")) == before


def test_the_settings_are_locked_while_it_runs(world):
    world.stand.block_after = 4
    assert world.session.start_export()
    assert world.stand.reached.wait(5)
    world.drain_until(lambda: world.session.running == 7)
    session = world.session
    before = open_project(world.project_dir).project.export
    refused = [
        session.set_export_size("4K"),
        session.set_export_fps(24),
        session.set_export_crf(20),
        session.set_export_engine("fallback"),
        session.set_export_deflicker(False),
        session.set_export_output(str(world.out / "other.mp4")),
    ]
    assert refused == [False] * 6
    assert session.project.export == before == open_project(world.project_dir).project.export
    assert world.dialog()["locked"] is True
    session.close_export()
    assert world.dialog()["open"] is True and session.export_open
    assert session.start_export() is False
    world.stand.release.set()
    world.settle()
    assert session.set_export_fps(24) is True


def test_closing_the_session_cancels_the_export_and_leaves_nothing(world):
    world.stand.block_after = 4
    assert world.session.start_export()
    assert world.stand.reached.wait(5)
    world.session.close()
    assert world.session.running is None and world.session.project is None
    assert not world.output.exists() and world.residue() == []
    assert world.session.export_run is None and world.session.export_result is None


def test_closing_while_encoding_leaves_no_file(world, tmp_path, monkeypatch):
    stalled_ffmpeg(tmp_path, monkeypatch)
    assert world.session.start_export()
    world.drain_until(lambda: world.dialog()["condition"]["title"] == "编码")
    time.sleep(0.3)
    world.session.close()
    assert not world.output.exists() and world.residue() == []


def test_the_result_is_cleared_by_a_setting_closing_a_new_start_and_the_folder(world):
    session = world.session
    assert session.start_export()
    world.settle()
    assert world.dialog()["result"] == {"kind": "done"}
    assert session.set_export_crf(20) and world.dialog()["result"] is None
    assert session.start_export()
    world.settle()
    assert world.dialog()["result"] == {"kind": "done"}
    session.close_export()
    assert session.export_result is None and session.export_open is False
    assert session.open_export() and world.dialog()["result"] is None
    assert session.start_export()
    assert session.export_result is None and world.dialog()["result"] is None
    world.settle()
    assert world.dialog()["result"] == {"kind": "done"}
    session.close()
    assert session.export_result is None


def test_a_cancel_after_the_task_finished_reports_what_happened(world):
    assert world.session.start_export()
    assert world.session._task.wait(10)  # finished; its end has not been drained yet
    assert world.session.cancel_step(7)
    world.settle()
    assert world.dialog()["result"] == {"kind": "done"}
    assert world.output.is_file()
    assert open_project(world.project_dir).project.workflow.status(7) is Status.DONE
    assert world.session.state(world.config)["steps"][6]["state"] == "已完成"


def test_a_lock_refusal_shows_in_the_dialog(world, monkeypatch):
    from lapse import lock

    lock.release(world.project_dir)
    world.session._locked = False

    def refuse(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(lock, "acquire", refuse)
    calls = len(world.stand.calls)
    assert world.session.start_export() is False
    shown = world.dialog()
    assert shown["result"] == {"kind": "failed"} and shown["condition"]["title"] == "导出没有完成"
    assert shown["condition"]["text"] == world.session.notice["text"]
    assert world.session.running is None and len(world.stand.calls) == calls


def test_a_lock_refusal_is_chinese_without_the_system_text(world, monkeypatch):
    from lapse import lock

    lock.release(world.project_dir)
    world.session._locked = False

    def refuse(*args, **kwargs):
        raise PermissionError("[Errno 13] Permission denied: 'x'")

    monkeypatch.setattr(lock, "acquire", refuse)
    assert world.session.start_export() is False
    text = f"{world.project_dir} 不能写入。请检查文件夹的权限，或关掉占用它的程序后再试"
    assert world.session.notice == {"title": "没有写入", "text": text}
    assert world.dialog()["condition"]["text"] == text
    assert "Errno" not in text and "Permission denied" not in text


def test_a_missing_lightcraft_program_has_its_own_reason(world):
    cli = str(world.tmp / "lightcraft-cli")

    def gone(args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", cli)

    world.stand.render_libraries.hold = lambda args, cancelled, out: gone(
        args
    )  # at the first export
    assert world.session.start_export()
    world.settle()
    shown = world.dialog()
    assert (
        shown["condition"]["text"] == "找不到 LightCraft 程序，请在窗口右上角的“设置”里检查它的位置"
    )
    assert world.residue() == [] and not world.output.exists()


def test_a_disk_that_fills_during_the_deflicker_names_the_drive(tmp_path, monkeypatch):
    made = World(tmp_path, monkeypatch, jumps={18: 30})
    try:
        assert made.session.set_export_deflicker(True)
        real, seen = headless.save_image, []

        def save(image, target, **kwargs):
            seen.append(target)
            if len(seen) == 4:
                Path(target).write_bytes(b"half")  # the partial file the full disk leaves
                raise OSError(errno.ENOSPC, "disk full")
            return real(image, target, **kwargs)

        monkeypatch.setattr(headless, "save_image", save)
        assert made.session.start_export()
        made.settle()
        shown = made.dialog()
        assert shown["result"] == {"kind": "failed"}
        assert shown["condition"]["text"] == f"{drive_label(made.project_dir)}空间写满了，导出中断"
        assert not made.output.exists() and made.residue() == []
        assert not seen[3].exists()
    finally:
        made.close()


def test_the_deflicker_frames_count_in_the_space_check(tmp_path, monkeypatch):
    made = World(tmp_path, monkeypatch, jumps={18: 30})
    try:
        assert made.session.set_export_deflicker(True)
        full_disk(monkeypatch, {"full": True})
        assert made.session.start_export()
        made.settle()
        text = made.dialog()["condition"]["text"]
        assert text.startswith(f"{drive_label(made.project_dir)}空间不够：")
        assert list((made.project_dir / "render").glob("*")) == []
    finally:
        made.close()


def test_the_patch_of_a_tick_applies_to_the_state(world):
    world.stand.block_after = 5
    assert world.session.start_export()
    assert world.stand.reached.wait(5)
    world.drain_until(lambda: world.session.export_run["done"] >= 5)
    first = world.session.state(world.config)
    world.stand.block_after = 12  # still rendering: a finished export sends the whole state
    world.drain_until(lambda: world.session.export_run["done"] >= 12)
    second = world.session.state(world.config)
    patch = state_payload(first, second)
    assert patch.startswith('{"patch"')
    assert apply_patch(first, json.loads(patch)["patch"]) == second
    world.stand.release.set()
    world.settle()


def test_the_summed_space_check_fails_before_any_write(tmp_path, monkeypatch):
    made = World(tmp_path, monkeypatch, jumps={18: 30})
    try:
        assert made.session.set_export_deflicker(True)
        size = made.session.project.export.size
        each = export.estimate_render_bytes(FRAMES, size)
        free = each + each // 2  # holds the frames to render, and the LUT frames, not both
        monkeypatch.setitem(
            render.render_export_frames.__kwdefaults__, "disk_usage", lambda path: Usage(1, 0, free)
        )

        def work():  # the two version questions before step 1 do not count
            return [a for a, _ in made.stand.calls if info_reply(a) is None]

        calls = len(work())
        assert made.session.start_export()
        made.settle()
        text = made.dialog()["condition"]["text"]
        assert text.startswith(f"{drive_label(made.project_dir)}空间不够：")
        assert export._size_text(2 * each) in text
        assert len(work()) == calls and not (made.project_dir / "render").exists()
    finally:
        made.close()


def test_just_enough_space_for_the_sum_passes(tmp_path, monkeypatch):
    made = World(tmp_path, monkeypatch, jumps={18: 30})
    try:
        assert made.session.set_export_deflicker(True)
        size = made.session.project.export.size
        free = 2 * export.estimate_render_bytes(FRAMES, size)
        monkeypatch.setitem(
            render.render_export_frames.__kwdefaults__, "disk_usage", lambda path: Usage(1, 0, free)
        )
        assert made.session.start_export()
        made.settle()
        assert made.dialog()["result"] == {"kind": "done"}
    finally:
        made.close()


@pytest.mark.parametrize("how", ["no filename", "os error"])
def test_a_missing_program_is_found_by_its_file_not_the_error(world, how):
    def gone(args, **kwargs):
        if how == "os error":
            raise OSError(5, "Input/output error")
        raise FileNotFoundError(2, "No such file or directory")

    world.stand.render_libraries.hold = lambda args, cancelled, out: gone(
        args
    )  # at the first export
    assert world.session.start_export()
    world.settle()
    shown = world.dialog()
    assert shown["result"] == {"kind": "failed"}
    assert (
        shown["condition"]["text"] == "找不到 LightCraft 程序，请在窗口右上角的“设置”里检查它的位置"
    )


def test_with_the_program_present_a_failure_is_the_usual_one(world):
    (world.tmp / "lightcraft-cli").write_text("x")

    def gone(args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory")

    world.stand.render_libraries.hold = lambda args, cancelled, out: gone(
        args
    )  # at the first export
    assert world.session.start_export()
    world.settle()
    assert_failed_in_chinese(world, "渲染中间帧失败，没有生成视频")


def test_a_program_that_is_not_there_is_reported_through_the_real_guard_run(world, monkeypatch):
    """No injected exception: `guard.run` starts the configured program, which is absent."""
    cli = world.tmp / "lightcraft-cli"
    assert not cli.exists()

    def call(options, **kwargs):
        return headless.run_headless(
            options,
            reader=world.stand.reader,
            decoder=world.stand.decoder,
            runner=guard.run,
            out=lambda line: None,
            **{key: value for key, value in kwargs.items() if key != "out"},
        )

    monkeypatch.setattr(ui_session, "run_headless", call)
    assert world.session.start_export()
    world.settle()
    shown = world.dialog()
    assert shown["result"] == {"kind": "failed"}
    assert (
        shown["condition"]["text"] == "找不到 LightCraft 程序，请在窗口右上角的“设置”里检查它的位置"
    )


def test_seq_r1_a_film_with_a_damaged_photo_says_so(world):
    plain = world.stand.decoder

    def decoder(path):
        if path.stem == "DSC0010":
            raise ValueError("no picture data")
        return plain(path)

    world.stand.decoder = decoder
    (world.project_dir / "cache" / "browse" / "DSC0010.jpg").unlink()  # metered again, not reused
    assert world.session.start_export()
    world.settle()
    assert world.dialog()["result"]["kind"] == "done"
    assert "第 10 帧 DSC0010.ARW" in world.session.notice["text"]
