# ruff: noqa: F401, F811
"""#217: the window's step 4 task also renders the key frames into `preview/` (`run_headless`'s
`render_key_frames`), the 视觉预览 source and monitor while step 5 is not done, and the cursor and
source after the task. Stand-in LightCraft only."""

import copy
import csv
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from lapse import guard, headless, lightcraft, render, ui_session
from lapse.core.workflow import Change, Status
from lapse.headless import NotReady, RunOptions
from lapse.project import open_project, save
from lapse.tasks import QueueDispatcher, TaskScheduler
from tests.test_run import BASE, listing, rig
from tests.test_step4_progress import run_steps, staged
from tests.test_ui_session import (
    CONFIG,
    Session,
    _photos_root,
    _reset_guard,
    done_project,
    made,
    monitor_of,
    monitor_session,
    sources_of,
    write_cache,
    write_preview,
)

STAMP = "size=960 quality=90 version=0.23.0 lenses=0"  # the stand-in CLI answers 0.23.0, 0 lenses
NO_IMAGE = "这一帧还没有预览图。执行“视觉预览”会渲染整段画面。"


def key_stems(staged):
    rows = csv.DictReader((staged.options.project / "frames.csv").open(encoding="utf-8"))
    return sorted(Path(r["file"]).stem for r in rows if r["is_keyframe"] == "true")


def preview_files(staged):
    return sorted(p.name for p in (staged.options.project / "preview").glob("*"))


def stage(staged, **kwargs):
    return run_steps(staged, 3, 4, render_key_frames=True, **kwargs)


def change_grade(staged, index=1):
    """A grade change of one key frame: LightCraft now reads a different exposure back."""
    graded = copy.deepcopy(BASE)
    graded["light"]["exposure"] += 0.5
    staged.rig.gradings[10 + index] = graded


def test_the_stage_renders_exactly_the_key_frames(staged):
    stage(staged)
    stems = key_stems(staged)
    assert len(stems) == 2
    renders = staged.rig.calls_of("render")
    assert sorted(Path(a[2]).stem for a in renders) == stems
    for args in renders:
        assert args[args.index("--size") + 1] == "960" and args[args.index("--quality") + 1] == "90"
    project = staged.options.project
    assert preview_files(staged) == sorted(f"{s}{x}" for s in stems for x in (".jpg", ".stamp"))
    for stem in stems:
        stamp = (project / "preview" / f"{stem}.stamp").read_text(encoding="utf-8")
        assert stamp.startswith(STAMP + " profile=")  # and the SHA-256 of the profile file
        assert " settings=" in stamp and " photo=" in stamp  # and what it was made from
        assert (project / "settings" / f"{stem}.json").is_file()
    assert sorted(p.stem for p in (project / "settings").glob("*.json")) == stems


def test_without_the_argument_nothing_is_rendered_and_no_folder_is_made(staged):
    run_steps(staged, 3, 4)
    assert staged.rig.calls_of("render") == []
    assert not (staged.options.project / "preview").exists()


def test_the_stage_does_not_run_when_a_later_step_follows(staged):
    run_steps(staged, 3, 5, render_key_frames=True)
    assert len(staged.rig.calls_of("render")) == 30  # step 5 renders every frame, once


def test_a_second_stage_reuses_images_and_a_grade_change_renders_only_that_frame(staged):
    stage(staged)
    stems = key_stems(staged)
    seen = []
    before = len(staged.rig.calls_of("render"))
    stage(staged, phase=lambda *event: seen.append(event))
    assert len(staged.rig.calls_of("render")) == before
    assert [e for e in seen if e[0] == "keyframes"] == [("keyframes", 0, 0)]
    change_grade(staged)
    seen.clear()
    stage(staged, phase=lambda *event: seen.append(event))
    assert [e for e in seen if e[0] == "keyframes"] == [("keyframes", 0, 1), ("keyframes", 1, 1)]
    assert [Path(a[2]).stem for a in staged.rig.calls_of("render")[before:]] == [stems[1]]


def test_the_stage_reports_the_keyframes_phase_last(staged):
    seen = []
    stage(staged, phase=lambda *event: seen.append(event))
    assert seen[-3:] == [("keyframes", 0, 2), ("keyframes", 1, 2), ("keyframes", 2, 2)]


def test_step_5_after_the_stage_renders_the_rest_and_a_changed_key_frame(staged):
    stage(staged)
    stems = key_stems(staged)
    stale = staged.options.project / "preview" / f"{stems[1]}.stamp"
    stale.write_text("size=960 quality=80", encoding="utf-8")  # made with other settings
    before = len(staged.rig.calls_of("render"))
    run_steps(staged, 5, 5)
    rendered = [Path(a[2]).stem for a in staged.rig.calls_of("render")[before:]]
    assert len(rendered) == 29 and stems[1] in rendered and stems[0] not in rendered
    assert len(list((staged.options.project / "preview").glob("*.jpg"))) == 30


def test_step_5_after_a_grade_change_renders_the_deleted_key_frame_again(staged):
    stage(staged)
    stems = key_stems(staged)
    change_grade(staged)
    run_steps(staged, 3, 4)  # step 5 is not done: the changed key frame's image goes
    before = len(staged.rig.calls_of("render"))
    run_steps(staged, 5, 5)
    rendered = [Path(a[2]).stem for a in staged.rig.calls_of("render")[before:]]
    assert stems[1] in rendered and stems[0] not in rendered
    assert len(list((staged.options.project / "preview").glob("*.jpg"))) == 30


def test_a_failed_render_returns_and_leaves_step_4_done(staged):
    staged.rig.fail_render_in = "preview"
    result = stage(staged)
    assert isinstance(result.key_frame_failure, Exception)
    project = open_project(staged.options.project).project
    assert project.workflow.status(4) is Status.DONE
    assert (staged.options.project / "frames.csv").is_file()
    assert result.frame_count is not None


def test_a_cancel_in_the_stage_returns_and_leaves_step_4_done_and_no_part_file(staged):
    rig_ = staged.rig
    result = stage(staged, cancelled=lambda: len(rig_.calls_of("render")) >= 1)
    assert result.key_frame_failure is None
    assert open_project(staged.options.project).project.workflow.status(4) is Status.DONE
    assert not list((staged.options.project / "preview").glob("*.part.jpg"))


def trees(staged):
    footage = staged.options.footage
    project = staged.options.project
    return {
        name: listing(folder)
        for name, folder in (
            ("render", project / "render"),
            ("settings", project / "settings"),
            ("cache", project / "cache"),
        )
    } | {"footage": {p.name: p.stat().st_size for p in footage.iterdir() if p.is_file()}}


def test_step_4_without_the_stage_deletes_only_out_of_date_key_images(staged, monkeypatch):
    stage(staged)
    stems = key_stems(staged)
    seen = []
    real = render.delete
    monkeypatch.setattr(
        render, "delete", lambda path, *a, **k: seen.append(Path(path)) or real(path)
    )
    other = staged.options.project / "preview" / "DSC0009.jpg"  # a non-key frame's file stays
    other.write_bytes(b"x")
    before, kept = trees(staged), len(staged.rig.calls_of("render"))
    change_grade(staged)
    run_steps(staged, 3, 4)
    assert len(staged.rig.calls_of("render")) == kept
    after = preview_files(staged)
    assert f"{stems[1]}.jpg" not in after and f"{stems[1]}.stamp" not in after
    assert f"{stems[0]}.jpg" in after and "DSC0009.jpg" in after
    preview = staged.options.project / "preview"
    assert sorted(p.name for p in seen) == sorted([f"{stems[1]}.jpg", f"{stems[1]}.stamp"])
    assert {p.parent for p in seen} == {preview}  # every deletion went through guard's delete
    assert trees(staged) == before  # render/, settings/, cache/ and the footage are untouched


def test_a_stale_done_step_5_leaves_preview_alone(staged):
    run_steps(staged, 3, 5)
    before = listing(staged.options.project / "preview")
    change_grade(staged)
    result = run_steps(staged, 3, 4)
    project = open_project(staged.options.project).project
    assert project.workflow.status(5) is Status.DONE and project.workflow.is_stale(5)
    assert listing(staged.options.project / "preview") == before
    assert result.key_frame_failure is None


def test_the_deleting_helper_uses_the_guard_delete(staged, monkeypatch):
    stage(staged)
    names = []
    monkeypatch.setattr(guard, "delete", lambda path: names.append(Path(path).name))
    monkeypatch.setattr(render, "delete", guard.delete)
    change_grade(staged)
    run_steps(staged, 3, 4)
    assert names and all(n.startswith(key_stems(staged)[1]) for n in names)


def test_step_6_and_check_ready_refuse_a_project_with_only_key_frame_images(staged):
    stage(staged)
    options = RunOptions(
        staged.options.footage, staged.options.project, staged.options.output, from_step=6
    )
    before = listing(staged.options.project)
    with pytest.raises(NotReady) as raised:
        headless.check_ready(options)
    assert raised.value.step == 5
    assert listing(staged.options.project) == before


# The window: sources, monitor, scores.
def keyed_session(made, tmp_path, keys=("F1.ARW", "F3.ARW")):
    session = monitor_session(made, tmp_path)
    session.project.keyframes = {k: {} for k in keys}
    session.project.workflow.set_input(Change.KEYFRAMES, session.project.keyframes)
    done_project(session, (4,))
    session._reload_table()
    return session


def test_only_key_frame_images_show_while_step_5_is_not_done(made, tmp_path):
    session = keyed_session(made, tmp_path)
    write_preview(made[1], "F1")
    write_preview(made[1], "F2")  # left from a cancelled step 5: never shown
    assert session.set_source("visual") and session.set_frame(1)
    assert sources_of(session)["visual"]["state"] == "只有关键帧"
    assert monitor_of(session)["image"] is not None and monitor_of(session)["stale"] is False
    for frame in (2, 0):
        session.set_frame(frame)
        shown = monitor_of(session)
        assert sources_of(session)["visual"]["state"] == "只有关键帧"
        assert shown["image"] is None and shown["missing"] == "未生成"
        assert shown["reason"] == NO_IMAGE and shown["source"] == "视觉预览"
    states = [s["state"] for s in session.state(CONFIG)["steps"]]
    assert states[4] != "已完成"  # step 5 reads from the workflow only
    assert session.project.workflow.status(5) is not Status.DONE
    session.project.workflow.set_input(Change.KEYFRAMES, ["a"])
    session.set_frame(1)
    assert sources_of(session)["visual"]["state"] == "过期"
    assert monitor_of(session)["image"] is not None and monitor_of(session)["stale"] is True
    session.set_frame(0)
    assert monitor_of(session)["reason"] == NO_IMAGE
    session.close()


def test_no_key_frame_image_reads_unmade_and_step_5_done_keeps_the_old_rules(made, tmp_path):
    session = keyed_session(made, tmp_path)
    write_preview(made[1], "F2")
    session.set_source("visual")
    session.set_frame(1)
    assert sources_of(session)["visual"]["state"] == "未生成"
    assert monitor_of(session)["reason"].startswith("视觉预览还没有生成")
    done_project(session, (5,))
    session.set_frame(2)
    assert sources_of(session)["visual"]["state"] == "正常"
    assert monitor_of(session)["image"] is not None
    session.close()


def test_scores_need_step_5_done_even_when_every_frame_has_an_image(made, tmp_path):
    session = keyed_session(made, tmp_path)
    for n in range(6):
        write_preview(made[1], f"F{n}")
    session._refresh_scores()
    assert session.scores is None and session.rendered is None
    session.close()


class KeyRig:
    """A session with a scheduler over six cached frames and a stand-in `run_headless` that saves
    step 4 as done, writes the images in ``write`` and returns ``failure`` as the stage's."""

    def __init__(self, made, tmp_path, monkeypatch, write=("F1",), failure=None):
        footage, self.project_dir = made
        for n in range(6):
            (footage / f"F{n}.ARW").write_bytes(b"")
        write_cache(self.project_dir, count=6)
        self.write, self.failure, self.options = write, failure, []
        self.wb_jumps, self.xmp_ignored = None, 0
        self.dispatcher = QueueDispatcher()
        self.scheduler = TaskScheduler(self.dispatcher)
        self.session = Session(
            tmp_path / "recent.json", self.scheduler, ui_session.run_job, lambda: CONFIG
        )
        assert self.session.open_dir(self.project_dir)
        project = self.session.project
        project.keyframes = {"F1.ARW": {}, "F3.ARW": {}}
        project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
        project.workflow.complete(1)
        project.workflow.complete(2)
        save(self.project_dir, project)
        monkeypatch.setattr(ui_session, "run_headless", self.headless)
        monkeypatch.setattr(ui_session, "check_options", lambda options: None)
        monkeypatch.setattr(ui_session, "check_ready", lambda options: None)
        self.session._reload_table()

    def headless(self, options, *, cancelled, phase=None, render_key_frames=False, **kwargs):
        self.options.append(render_key_frames)
        project = open_project(self.project_dir).project
        project.workflow.set_input(Change.LEVEL, (True, 100.0))
        project.workflow.complete(4)
        save(self.project_dir, project)
        for name in self.write:
            write_preview(self.project_dir, name)
        return SimpleNamespace(
            grade_changes=[],
            keyframes_note=None,
            key_frame_failure=self.failure,
            wb_jumps=self.wb_jumps,
            xmp_ignored=self.xmp_ignored,
        )

    def run(self, step=4):
        assert self.session.run_step(step)
        for _ in range(500):
            self.dispatcher.drain()
            if self.session.running is None:
                return
            import time

            time.sleep(0.01)
        raise AssertionError("the task did not end")

    def close(self):
        self.session.close()
        self.scheduler.shutdown()


@pytest.fixture
def key_rig(made, tmp_path, monkeypatch):
    harness = KeyRig(made, tmp_path, monkeypatch)
    yield harness
    harness.close()


def test_after_step_4_the_source_and_cursor_show_the_first_key_frame_image(key_rig):
    session = key_rig.session
    session.set_frame(4)
    session._cursor_moved = True
    key_rig.run()
    assert key_rig.options == [True]
    assert session.source == "visual" and session.frame == 1
    assert sources_of(session)["visual"]["state"] == "只有关键帧"
    assert monitor_of(session)["image"] is not None
    assert session.notice is None
    session.set_frame(0)
    assert monitor_of(session)["reason"] == NO_IMAGE


def test_the_cursor_stays_on_a_key_frame_and_nothing_moves_without_an_image(key_rig):
    session = key_rig.session
    session.set_frame(3)
    key_rig.run()
    assert session.source == "visual" and session.frame == 3
    session.source, key_rig.write = "browse", ()
    shutil.rmtree(key_rig.project_dir / "preview")
    session.set_frame(4)
    key_rig.run()
    assert session.source == "browse" and session.frame == 4


def test_a_chain_step_4_renders_no_key_frames_and_moves_nothing(key_rig):
    session = key_rig.session
    job = session._step_job(4)
    assert job.key_frames is False
    session.set_frame(4)
    session._launch(job)
    for _ in range(500):
        key_rig.dispatcher.drain()
        if session.running is None:
            break
        import time

        time.sleep(0.01)
    assert key_rig.options == [False]
    assert session.source == "browse" and session.frame == 4


def test_a_failed_stage_gives_one_notice_and_step_4_stays_done(key_rig):
    key_rig.failure = subprocess.SubprocessError("boom")
    key_rig.run()
    session = key_rig.session
    notice = session.notice
    assert notice["title"] == "关键帧图片没有生成"
    assert notice["text"] == (
        "读回和过渡已经保存。关键帧的调色图片没有渲染：LightCraft 渲染出错。"
        "运行“视觉预览”会渲染整段画面。"
    )
    for word in ("步骤 4", "步骤 5", "run", "render", "headless"):
        assert word not in notice["text"]
    assert session.state(CONFIG)["steps"][3]["state"] == "已完成"


def test_the_notice_names_the_known_reasons():
    missing = ui_session.key_frames_notice(FileNotFoundError("x"), Path("/no/such/cli"))
    assert ui_session.LIGHTCRAFT_MISSING in missing["text"]
    format_error = ui_session.key_frames_notice(lightcraft.LightCraftFormatError("x"), None)
    assert (
        "LightCraft 的内容不对" not in format_error["text"]
        and lightcraft.EXPECTED_VERSION in format_error["text"]
    )


def test_a_cancel_in_the_stage_keeps_step_4_done_and_records_nothing(key_rig):
    session = key_rig.session
    original = key_rig.headless

    def cancelled_late(options, *, cancelled, **kwargs):
        result = original(options, cancelled=cancelled, **kwargs)
        session.cancel_step(4)  # the stage was cancelled after step 4 was saved
        return result

    key_rig.headless = cancelled_late
    ui_session.run_headless = cancelled_late
    key_rig.run()
    assert session.cancelled == {} and session.stopped_phase == {}
    assert session.state(CONFIG)["steps"][3]["state"] == "已完成"
    workflow = session.project.workflow
    assert workflow.upstream_causes(5) == [] and workflow.upstream_causes(6) == []


def test_the_new_texts_have_no_internal_terms():
    notice = ui_session.key_frames_notice(RuntimeError("x"), None)
    texts = [notice["title"], notice["text"], NO_IMAGE, ui_session.STAGE_TEXTS["keyframes"]]
    for text in texts:
        for word in ("LightCraft CLI", "render", "stamp", "headless", "phase", "源亮度", "视觉层"):
            assert word not in text
        assert "步骤 4" not in text and "步骤 5" not in text and "步骤 6" not in text


def test_progress_text_and_percent_of_the_stage():
    steps = ui_session.StepProgress(4)
    for event in (("restore", 10, 10), ("readback", 3, 3), ("whitebalance", 2, 2)):
        steps.feed(*event)
    steps.feed("transition", 0, None)
    low = steps.percent
    assert low == 58
    assert steps.feed("keyframes", 0, 3) == (66, "渲染关键帧 1 / 3")
    percent, text = steps.feed("keyframes", 2, 3)
    assert text == "渲染关键帧 3 / 3" and low < percent < 100
    empty = ui_session.StepProgress(4)
    for event in (("restore", 10, 10), ("readback", 3, 3), ("whitebalance", 2, 2)):
        empty.feed(*event)
    before = empty.feed("transition", 0, None)
    after = empty.feed("keyframes", 0, 0)
    assert after[1] == "计算过渡" and after[0] >= before[0]
    chain = ui_session.StepProgress(4, key_frames=False)
    for event in (("restore", 10, 10), ("readback", 3, 3), ("whitebalance", 2, 2)):
        chain.feed(*event)
    assert chain.feed("transition", 0, None)[0] == 87  # 35 of 40, no key frame stage
    assert [w for _, w in ui_session.STEP4_STAGES] == [30, 5, 5, 20]


@pytest.mark.gui
def test_the_window_shows_the_key_frame_picture_and_the_no_preview_text(key_rig):
    from tests.test_ui_shell import js_json, open_window, push, release_windows

    session = key_rig.session
    key_rig.run()
    try:
        app, window = open_window(session.state(CONFIG))
        window.session.on_change = None  # the window's own empty session must not push standby
        push(app, window, session.state(CONFIG))
        shown = js_json(
            app,
            window,
            "(() => { const k = document.querySelector('[data-source=visual]');"
            " return {text: k.textContent, disabled: k.getAttribute('aria-disabled') === 'true',"
            " image: document.querySelector('[data-missing]') === null}; })()",
        )
        assert "只有关键帧" in shown["text"] and not shown["disabled"] and shown["image"]
        session.set_frame(0)
        push(app, window, session.state(CONFIG))
        reason = js_json(app, window, "document.querySelector('[data-reason]').textContent")
        assert reason == NO_IMAGE
    finally:
        release_windows()


def test_a_cancelled_step_5_leaves_no_old_key_frame_picture(staged, monkeypatch):
    stage(staged)
    run_steps(staged, 5, 5)
    stems = key_stems(staged)
    change_grade(staged)
    run_steps(staged, 3, 4)  # step 5 is DONE: 4a deletes nothing
    preview = staged.options.project / "preview"
    assert (preview / f"{stems[1]}.jpg").exists()
    kept = (preview / f"{stems[0]}.jpg").read_bytes()
    deleted, real = [], render.delete
    monkeypatch.setattr(render, "delete", lambda path: deleted.append(path) or real(path))
    before = len(staged.rig.calls_of("render"))
    with pytest.raises(headless.RunCancelledError):  # cancelled once the old pictures went
        run_steps(staged, 5, 5, cancelled=lambda: bool(deleted))
    assert len(staged.rig.calls_of("render")) == before
    assert not (preview / f"{stems[1]}.jpg").exists()
    assert not (preview / f"{stems[1]}.stamp").exists()
    assert (preview / f"{stems[0]}.jpg").read_bytes() == kept
    assert len(list(preview.glob("*.jpg"))) == 29


def test_an_oserror_of_the_deletion_after_step_4_does_not_escape(staged, monkeypatch):
    stage(staged)
    change_grade(staged)

    def locked(path):
        raise PermissionError("in use")

    monkeypatch.setattr(render, "delete", locked)
    result = run_steps(staged, 3, 4)
    assert result.key_frame_failure is None
    assert open_project(staged.options.project).project.workflow.status(4) is Status.DONE


def jump(frame, file="DSC06090.ARW"):
    return {"frame": frame, "file": file, "delta": 0.1}


WB_TAIL = (
    "，成片在这些位置可能跳色。LightCraft 对这台相机用的是相对白平衡；拍摄时把白平衡固定可以避免。"
)


def test_wb_jumps_give_one_notice_with_four_digit_frames(key_rig):
    key_rig.wb_jumps = [jump(261), jump(480, "DSC06309.ARW")]
    key_rig.run()
    notice = key_rig.session.notice
    assert notice["title"] == "白平衡跳变"
    assert notice["text"] == (
        "相机白平衡在剪辑范围内变了 2 处（第 0261 帧 DSC06090.ARW、第 0480 帧 DSC06309.ARW）"
        + WB_TAIL
    )


def test_more_than_five_jumps_list_the_first_five_and_the_total(key_rig):
    key_rig.wb_jumps = [jump(n, f"F{n}.ARW") for n in (7, 20, 30, 40, 1234, 5000, 6000)]
    key_rig.run()
    text = key_rig.session.notice["text"]
    assert (
        "变了 7 处" in text and "第 0007 帧 F7.ARW" in text and "第 1234 帧 F1234.ARW等）" in text
    )
    assert "5000" not in text and "6000" not in text


@pytest.mark.parametrize("jumps", [[], None])
def test_no_jumps_show_nothing(key_rig, jumps):
    key_rig.wb_jumps = jumps
    key_rig.run()
    assert key_rig.session.notice is None


def keys_of(session):
    state = session.state(CONFIG)
    return state["steps"], session.project.workflow.upstream_causes(5)


def test_jumps_change_no_state(key_rig):
    key_rig.run()  # the first run saves step 4; compare two runs from the same done state
    seen = []
    for jumps in (None, [jump(261)]):
        key_rig.wb_jumps = jumps
        before = dict(key_rig.session.project.workflow.runs)
        key_rig.run()
        workflow = key_rig.session.project.workflow
        steps, causes = keys_of(key_rig.session)
        assert steps[3]["state"] == "已完成"
        assert workflow.runs[4] == before[4] + 1  # the run key moves as for any run
        state = {k: v for k, v in vars(workflow).items() if k != "runs"}
        seen.append((steps, causes, copy.deepcopy(state)))
    assert seen[0] == seen[1]


def test_a_key_frame_failure_and_jumps_give_one_notice(key_rig):
    key_rig.failure = subprocess.SubprocessError("boom")
    key_rig.run()
    only_failure = key_rig.session.notice["text"]
    key_rig.session.notice = None
    key_rig.wb_jumps = [jump(261)]
    key_rig.run()
    notice = key_rig.session.notice
    assert notice["title"] == "关键帧图片没有生成"
    assert (
        notice["text"]
        == only_failure + "\n相机白平衡在剪辑范围内变了 1 处（第 0261 帧 DSC06090.ARW）" + WB_TAIL
    )


def test_a_read_back_that_is_the_first_step_3_says_the_xmp_are_ignored(key_rig):
    """LC-R11: step 4 of the window runs the headless step 3; a user may skip the window's."""
    key_rig.wb_jumps, key_rig.xmp_ignored = [jump(261)], 2
    key_rig.run()
    notice = key_rig.session.notice
    lines = notice["text"].splitlines()
    assert notice["title"] == "白平衡跳变" and len(lines) == 2
    assert lines[1].startswith("素材文件夹里有 2 个 XMP，已忽略。")
    key_rig.wb_jumps = None
    key_rig.run()
    assert key_rig.session.notice == {"title": "XMP 已忽略", "text": lines[1]}
