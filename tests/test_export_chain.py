"""#186: the export started with steps to re-run (`Session.start_export` chain) and the 清理中间帧
key (EXP-R7), with a fake `Session.work`: no Qt, no display, no LightCraft."""

import re
import threading
from dataclasses import replace

import pytest

from lapse import guard, ui_session
from lapse.core.workflow import Status, StepRecord
from lapse.headless import RunCancelledError
from lapse.project import open_project, save
from lapse.tasks import TaskState
from lapse.ui_state import size_text, state_payload
from tests.test_export_run import World


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


class Chain:
    """A World whose steps in ``stale`` must be re-run, and a fake work that completes them."""

    def __init__(self, tmp_path, monkeypatch, stale, deflicker=False):
        self.world = World(tmp_path, monkeypatch, jumps={18: 30} if deflicker else None)
        self.session = self.world.session
        if deflicker:
            assert self.session.set_export_deflicker(True)
        self.log: list[int] = []
        self.gaps: list[str] = []
        self.locked: list[bool] = []
        self.fail: dict[int, Exception] = {}
        self.hold: dict[int, threading.Event] = {}
        self.reached = threading.Event()
        self.also_stale: dict[int, tuple[int, ...]] = {}
        self.inside = lambda step: None
        project = self.session.project
        for step in stale:
            project.workflow.steps[step] = StepRecord()
        save(self.session.project_dir, project)
        self.session.work = self.work
        previous = self.session.on_change

        def changed():
            previous()
            if self.session.running is None and self.session.export_result is None:
                self.gaps.append("none")
            self.locked.append(self.world.dialog()["locked"])

        self.session.on_change = changed

    def work(self, job, context):
        if self.session.running != job.step:
            self.gaps.append(f"running {self.session.running} in {job.step}")
        self.log.append(job.step)
        self.inside(job.step)
        if job.step in self.hold:
            self.reached.set()
            while not self.hold[job.step].is_set():
                if context.cancelled():
                    raise RunCancelledError("cancelled")
                threading.Event().wait(0.005)
        if job.step in self.fail:
            raise self.fail[job.step]
        if job.step != 7:
            opened = open_project(job.project_dir).project
            opened.workflow.complete(job.step)
            for later in self.also_stale.get(job.step, ()):
                opened.workflow.steps[later] = StepRecord()
            save(job.project_dir, opened)

    def run(self):
        assert self.session.start_export() is True
        self.world.settle()

    def dialog(self):
        return self.world.dialog()

    def close(self):
        for gate in self.hold.values():
            gate.set()
        self.world.close()


@pytest.fixture
def make(tmp_path, monkeypatch):
    made = []

    def build(stale, deflicker=False):
        chain = Chain(tmp_path, monkeypatch, stale, deflicker)
        made.append(chain)
        return chain

    yield build
    for chain in made:
        chain.close()


def test_a_stale_step_runs_then_the_export(make):
    chain = make([4])
    chain.run()
    assert chain.log == [4, 7] and chain.gaps == []
    assert chain.session.export_result["kind"] == "done"
    assert chain.session.running is None and chain.dialog()["result"] == {"kind": "done"}
    assert all(chain.locked[:-1]) and chain.locked[-1] is False


@pytest.mark.parametrize("stale", [[5, 6], [4, 6]])
def test_the_steps_run_in_order(make, stale):
    chain = make(stale, deflicker=True)
    chain.run()
    assert chain.log == [*stale, 7] and chain.gaps == []


def test_a_step_that_makes_another_stale_is_followed(make):
    chain = make([4])
    chain.also_stale = {4: (5,)}
    titles = []
    chain.inside = lambda step: titles.append(chain.dialog()["condition"]["title"])
    chain.run()
    assert chain.log == [4, 5, 7]
    assert titles[:2] == ["步骤 4 读回并过渡 · 1 / 1", "步骤 5 视觉预览 · 2 / 2"]


def test_the_notice_of_a_step_outlives_the_tasks_after_it(make):
    """The XMP notice is shown once per project: the chain must not drop it."""
    chain = make([4, 5])
    notice = {"title": "a", "text": "b", "tone": "plain"}

    def work(job, context):
        chain.work(job, context)
        if job.step == 4:
            context.publish(("notice", notice))

    chain.session.work = work
    chain.run()
    assert chain.log == [4, 5, 7] and chain.session.notice == notice


def test_a_failed_step_stops_the_chain(make):
    chain = make([4, 5])
    chain.fail[5] = RuntimeError("boom in english")
    chain.run()
    shown = chain.dialog()
    assert chain.log == [4, 5] and chain.gaps == []
    assert shown["result"] == {"kind": "failed"}
    assert shown["condition"]["title"] == "导出没有完成"
    assert shown["condition"]["text"] == (
        "停在步骤 5 视觉预览：运行出错，可以再运行一次。已完成的步骤保留，没有导出。"
    )
    assert shown["locked"] is False and chain.session.running is None
    assert chain.session.notice is None
    assert not re.search("[A-Za-z]", shown["condition"]["text"])
    workflow = open_project(chain.session.project_dir).project.workflow
    assert workflow.status(4) is Status.DONE


def test_a_known_reason_is_kept(make):
    chain = make([4])
    cli = chain.world.tmp / "lightcraft-cli"
    assert not cli.exists()
    chain.fail[4] = FileNotFoundError(2, "No such file")
    chain.run()
    text = chain.dialog()["condition"]["text"]
    assert text.startswith(
        "停在步骤 4 读回并过渡：找不到 LightCraft 程序，请在窗口右上角的“设置”里检查它的位置。"
    )


def test_a_damaged_preview_names_the_photo_and_the_way_out(make):
    from lapse.core.transition_frames import FrameResult
    from lapse.preview import PreviewError, score_previews

    with pytest.raises(PreviewError) as error:
        score_previews("no-such-project", [FrameResult(18, "DSC0018.ARW", 0.0, 0.0, {}, False)])
    chain = make([5])
    chain.fail[5] = error.value
    chain.run()
    text = chain.dialog()["condition"]["text"]
    assert "DSC0018.ARW 的视觉预览图缺失或打不开，需要重跑步骤 5" in text


def test_a_base_recovery_failure_shows_its_notice_text_in_the_chain(make):
    from lapse.lightcraft import BaseRecoveryError
    from lapse.ui_session import LIGHTCRAFT_NOTICES

    chain = make([4])
    chain.fail[4] = BaseRecoveryError("x")
    chain.run()
    reason = next(text for kind, _, text in LIGHTCRAFT_NOTICES if kind is BaseRecoveryError)
    assert chain.dialog()["condition"]["text"] == (
        f"停在步骤 4 读回并过渡：{reason}。已完成的步骤保留，没有导出。"
    )


def test_a_cancel_stops_the_chain(make):
    chain = make([4, 5])
    chain.hold[4] = threading.Event()
    assert chain.session.start_export()
    chain.world.drain_until(chain.reached.is_set)
    assert chain.session.cancel_step(4)
    chain.world.settle()
    shown = chain.dialog()
    assert chain.log == [4] and 4 in chain.session.cancelled
    assert shown["result"] == {"kind": "cancelled"}
    assert shown["condition"]["text"] == (
        "停在步骤 4 读回并过渡，已取消。已完成的步骤保留，没有导出。"
    )
    assert shown["condition"]["title"] == "已取消导出" and shown["locked"] is False


def test_a_step_still_listed_after_it_ran_stops_the_chain(make):
    chain = make([4])
    chain.session.work = lambda job, context: chain.log.append(job.step)
    chain.run()
    assert chain.log == [4]
    text = chain.dialog()["condition"]["text"]
    assert text.startswith("停在步骤 4 读回并过渡：运行出错，可以再运行一次。")


def test_closing_the_session_cancels_the_chain(make):
    chain = make([4, 5])
    chain.hold[4] = threading.Event()
    assert chain.session.start_export()
    chain.world.drain_until(chain.reached.is_set)
    chain.session.close()
    chain.world.dispatcher.drain()
    assert chain.log == [4] and chain.session.running is None


def test_the_dialog_stays_locked_between_steps(make):
    chain = make([4, 5])
    seen = []

    def inside(step):
        shown = chain.dialog()
        seen.append(shown["locked"])
        before = chain.session.export_open
        chain.session.close_export()
        assert chain.session.export_open is before is True
        assert chain.session.set_export_fps(24) is False
        assert chain.session.start_export() is False

    chain.inside = inside
    chain.run()
    assert seen == [True, True, True] and chain.gaps == []
    assert chain.locked[:-1] == [True] * (len(chain.locked) - 1)


def test_progress_is_a_patch_and_step_7_shows_the_export_phase(make):
    chain = make([4, 5, 6], deflicker=True)
    chain.hold[6] = threading.Event()
    seen = {}

    def inside(step):
        if step == 5:
            chain.session._partial(chain.session._run_id, 40)
            shown = chain.dialog()
            seen[5] = shown
            assert shown["condition"] == {
                "title": "步骤 5 视觉预览 · 2 / 3",
                "text": "40%",
                "tone": "plain",
            }
            assert shown["run"] == {"bar": {"percent": 40, "text": "40%"}, "stopping": False}
            assert shown["primary"] == {"label": "导出中", "enabled": False, "reason": "正在导出"}
            assert shown["cancel"] == {
                "label": "取消导出",
                "enabled": True,
                "action": "cancel_step",
                "step": 5,
            }
        if step == 7:
            chain.session._partial(chain.session._run_id, ("export", "render", 3, 10, None))
            shown = chain.dialog()
            assert shown["condition"]["title"] == "渲染中间帧" and shown["cancel"]["step"] == 7
            assert shown["run"]["bar"]["percent"] == 30

    chain.inside = inside
    chain.session.start_export()
    chain.world.drain_until(chain.reached.is_set)
    state = chain.session.state(chain.world.config)
    assert state["project"]["export"]["condition"]["text"] == "0%"
    assert state["project"]["export"]["run"]["bar"]["percent"] == 0
    chain.session._partial(chain.session._run_id, 55)
    after = chain.session.state(chain.world.config)
    assert state_payload(state, after).startswith('{"patch"')
    chain.hold[6].set()
    chain.world.settle()
    assert chain.log == [4, 5, 6, 7] and 5 in seen


def test_each_phased_step_starts_at_zero_percent_in_the_chain(make):
    chain = make([4, 5, 6], deflicker=True)
    seen = {}

    def inside(step):
        shown = chain.dialog()
        seen[step] = (shown["condition"]["text"], shown["run"]["bar"]["percent"])

    chain.inside = inside
    chain.run()
    assert seen == {4: ("0%", 0), 5: ("0%", 0), 6: ("0%", 0), 7: seen[7]}


@pytest.mark.parametrize("how", ["ffmpeg", "fallback", "output", "running"])
def test_a_blocked_key_starts_nothing(make, monkeypatch, how):
    chain = make([4, 5])
    session = chain.session
    if how == "ffmpeg":
        monkeypatch.setattr(ui_session, "_ffmpeg_found", lambda: False)
    elif how == "fallback":
        assert session.set_export_engine("fallback")
        session.project.export = replace(session.project.export, apply_deflicker=True)
    elif how == "output":
        assert session.set_export_output(str(session.project.footage / "x.mp4"))
    else:
        session.running = 5
    assert session.start_export() is False
    session.running = None
    assert chain.log == [] and session._task is None


def render_files(chain):
    folder = chain.session.project_dir / "render"
    folder.mkdir(exist_ok=True)
    (folder / "a.jpg").write_bytes(b"x" * 1500)
    (folder / "b.jpg").write_bytes(b"y" * 2000)
    for name in ("preview", "deflicker"):
        (chain.session.project_dir / name).mkdir(exist_ok=True)
        (chain.session.project_dir / name / "keep.bin").write_bytes(b"z" * 10)
    return 3500


def test_cleaning_the_frames_after_a_done_export(make):
    chain = make([])
    chain.run()
    assert chain.dialog()["clean"] is None  # no frames yet
    expected = render_files(chain)
    offer = chain.dialog()["clean"]
    assert offer["kind"] == "offer" and offer["enabled"] is True and offer["label"] == "清理中间帧"
    assert chain.dialog()["tips"]["clean"]["text"].count("\n") == 1
    assert chain.session.clean_export_frames() is True
    project_dir = chain.session.project_dir
    assert not (project_dir / "render").exists()
    for name in ("preview", "deflicker"):
        assert (project_dir / name / "keep.bin").read_bytes() == b"z" * 10
    cleaned = chain.dialog()["clean"]
    assert cleaned["kind"] == "cleaned" and cleaned["text"] == f"已释放 {size_text(expected)}"
    assert chain.session.export_cleaned == expected
    assert chain.session.clean_export_frames() is False
    assert chain.dialog()["clean"] == cleaned


def test_the_clean_key_needs_a_done_result_and_no_task(make):
    chain = make([4])
    render_files(chain)
    assert chain.session.clean_export_frames() is False and chain.dialog()["clean"] is None
    chain.hold[4] = threading.Event()
    chain.session.start_export()
    chain.world.drain_until(chain.reached.is_set)
    assert chain.session.clean_export_frames() is False
    assert (chain.session.project_dir / "render" / "a.jpg").exists()
    chain.hold[4].set()
    chain.world.settle()
    assert chain.dialog()["clean"]["enabled"] is True
    chain.session.close_export()
    chain.session.open_export()
    assert chain.dialog()["clean"] is None and chain.session.clean_export_frames() is False


def test_failed_and_cancelled_results_offer_no_clean_key(make):
    chain = make([5])
    render_files(chain)
    chain.fail[5] = RuntimeError("x")
    chain.run()
    assert chain.dialog()["clean"] is None and chain.session.clean_export_frames() is False


@pytest.mark.parametrize("how", ["close", "setting", "start"])
def test_the_clean_state_is_cleared(make, how):
    chain = make([])
    chain.run()
    render_files(chain)
    assert chain.session.clean_export_frames()
    if how == "close":
        chain.session.close_export()
        chain.session.open_export()
    elif how == "setting":
        assert chain.session.set_export_fps(24)
    else:
        assert chain.session.start_export()
        chain.world.settle()
    assert chain.session.export_cleaned is None
    assert (chain.dialog()["clean"] or {}).get("kind") != "cleaned"


def test_nothing_to_clean_when_render_is_empty(make):
    chain = make([])
    chain.run()
    render_files(chain)
    assert chain.dialog()["clean"]["kind"] == "offer"
    (chain.session.project_dir / "render" / "a.jpg").unlink()
    (chain.session.project_dir / "render" / "b.jpg").unlink()
    assert chain.dialog()["clean"] is None and chain.session.clean_export_frames() is False
    chain.session.close()
    assert chain.session.export_cleaned is None


def test_size_text():
    assert size_text(0) == "0 B" and size_text(1023) == "1023 B" and size_text(1024) == "1 KB"
    assert size_text(5 * 1024**2) == "5.0 MB"
    assert size_text(int(3.2 * 1024**3)) == "3.2 GB"
    assert ui_session  # the text for nothing freed
    from lapse.ui_state import _clean_text

    assert _clean_text(0) == "没有要清理的中间帧" and _clean_text(5 * 1024**2) == "已释放 5.0 MB"


def hold_the_lane(world):
    gate = threading.Event()
    world.scheduler.submit_heavy(lambda snapshot, context: gate.wait(10), None)
    return gate


def test_step_7_cancelled_before_it_starts(make):
    chain = make([])
    gate = hold_the_lane(chain.world)
    try:
        assert chain.session.start_export()
        task = chain.session._task
        assert task.state is TaskState.WAITING
        assert chain.dialog()["locked"] is True
        assert chain.session.cancel_step(7)
        assert task.state is TaskState.INCOMPLETE
        assert chain.session._task is None and chain.session.running is None
        shown = chain.dialog()
        assert chain.log == [] and shown["locked"] is False
        assert chain.session.export_result["kind"] == "cancelled"
        assert shown["condition"]["title"] == "已取消导出"
    finally:
        gate.set()
    assert chain.session.start_export()
    chain.world.settle()
    assert chain.log == [7] and chain.session.export_result["kind"] == "done"


def test_a_waiting_chain_step_cancelled_before_it_starts(make):
    chain = make([5])
    gate = hold_the_lane(chain.world)
    try:
        assert chain.session.start_export()
        task = chain.session._task
        assert chain.session.cancel_step(5)
        assert task.state is TaskState.INCOMPLETE
        shown = chain.dialog()
        assert chain.log == [] and chain.session.running is None and shown["locked"] is False
        assert shown["result"] == {"kind": "cancelled"}
        assert shown["condition"]["text"] == (
            "停在步骤 5 视觉预览，已取消。已完成的步骤保留，没有导出。"
        )
    finally:
        gate.set()


def test_a_cancel_naming_an_earlier_step_still_cancels_the_chain(make):
    chain = make([4, 5])
    chain.hold[5] = threading.Event()
    assert chain.session.start_export()
    chain.world.drain_until(chain.reached.is_set)
    assert chain.session.running == 5
    assert chain.session.cancel_step(4)  # the page still held step 4
    chain.world.settle()
    assert chain.log == [4, 5] and 5 in chain.session.cancelled
    assert chain.dialog()["result"] == {"kind": "cancelled"}


def test_a_clean_that_fails_says_why_and_can_be_tried_again(make, monkeypatch):
    chain = make([])
    chain.run()
    render_files(chain)

    def locked(project):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(ui_session, "clean_render", locked)
    assert chain.session.clean_export_frames() is True
    clean = chain.dialog()["clean"]
    assert clean["kind"] == "offer" and clean["enabled"] is True
    assert clean["text"] == "没有清理完，有文件被占用，关掉占用它的程序后再试"
    assert not re.search("[A-Za-z]", clean["text"]) and chain.session.export_cleaned is None
    monkeypatch.undo()
    assert chain.session.clean_export_frames() is True
    assert chain.dialog()["clean"]["kind"] == "cleaned"


def test_a_clean_does_not_hide_the_guards_own_refusal(make, monkeypatch):
    chain = make([])
    chain.run()
    render_files(chain)

    def refused(project):
        raise guard.FootageWriteError("refused")

    monkeypatch.setattr(ui_session, "clean_render", refused)
    with pytest.raises(guard.FootageWriteError):
        chain.session.clean_export_frames()
    assert chain.session.clean_error is None
