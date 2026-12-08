"""#232: the weighted percent and phase names of steps 5 and 6, from `run_headless`'s `phase`
events through `StepProgress`, `run_job`, `Session` and `build_state`, with stand-ins only."""

import shutil

import numpy as np
import pytest

from lapse import headless, preview
from lapse.core.transition_frames import FrameResult
from lapse.headless import RunOptions
from lapse.ui_session import StepProgress, frames_rows
from tests.test_run import rig  # noqa: F401
from tests.test_step4_progress import CONFIG, rig4, run_steps, staged  # noqa: F401
from tests.test_ui_session import _photos_root, _reset_guard, made  # noqa: F401

EVENTS5 = [
    ("restore", 0, None),
    ("restore", 5, 10),
    ("restore", 10, 10),
    ("whitebalance", 0, 0),
    ("preview", 0, 100),
    ("preview", 50, 100),
    ("preview", 100, 100),
    ("score", 0, 10),
    ("score", 5, 10),
    ("score", 10, 10),
]
EVENTS6 = [
    ("restore", 10, 10),
    ("whitebalance", 0, 0),
    ("score", 0, 10),
    ("score", 5, 10),
    ("score", 10, 10),
    ("deflicker", 0, 100),
    ("deflicker", 50, 100),
    ("deflicker", 100, 100),
]


def percents(step, events):
    steps = StepProgress(step)
    return [steps.feed(*event)[0] for event in events]


def test_step_5_weighted_percent_follows_the_stages():
    got = percents(5, EVENTS5)
    assert got == [0, 8, 17, 17, 17, 52, 88, 88, 94, 99]
    assert all(p < 100 for p in got) and got == sorted(got)


def test_step_6_weighted_percent_follows_the_stages():
    assert percents(6, EVENTS6) == [35, 35, 35, 46, 57, 57, 78, 99]


def test_empty_stages_collapse_in_steps_5_and_6():
    steps = StepProgress(5)
    for event in EVENTS5[:4]:
        steps.feed(*event)
    assert steps.feed("preview", 0, 0)[0] == 60  # floor(100 * 15 / 25)
    assert steps.feed("score", 0, 10)[0] == 60
    steps = StepProgress(6)
    for event in EVENTS6[:5]:
        steps.feed(*event)
    assert steps.feed("deflicker", 0, 0)[0] == 99


@pytest.mark.parametrize("step", [5, 6])
def test_a_whitebalance_event_anywhere_changes_neither_percent_nor_text(step):
    events = EVENTS5 if step == 5 else EVENTS6
    plain = [e for e in events if e[0] != "whitebalance"]
    for position in range(len(plain) + 1):
        steps = StepProgress(step)
        for event in plain[:position]:
            steps.feed(*event)
        before = (steps.percent, steps.text)
        for done, total in ((0, 0), (0, 2), (2, 2)):
            assert steps.feed("whitebalance", done, total) == before
        rest = [steps.feed(*event) for event in plain[position:]]
        clean = StepProgress(step)
        expected = [clean.feed(*event) for event in plain][position:]
        assert rest == expected
    got = percents(step, events)
    assert got[0] == 0 or step == 6
    assert got == sorted(got) and max(got) <= 99


def test_a_name_outside_the_table_changes_nothing():
    for step, name in ((5, "transition"), (5, "deflicker"), (6, "preview"), (6, "readback")):
        steps = StepProgress(step)
        steps.feed("restore", 4, 4)
        before = (steps.percent, steps.text)
        assert steps.feed(name, 1, 2) == before


def test_phase_texts_of_steps_5_and_6():
    def texts(step, events):
        steps = StepProgress(step)
        return [steps.text] + [steps.feed(*event)[1] for event in events]

    assert texts(
        5,
        [
            ("restore", 0, None),
            ("restore", 3, 8),
            ("whitebalance", 0, 0),
            ("preview", 0, 2),
            ("preview", 1, 2),
            ("preview", 2, 2),
            ("score", 0, 2),
            ("score", 2, 2),
        ],
    ) == [
        "读取项目",
        "读取项目",
        "读取项目 3 / 8",
        "读取项目 3 / 8",
        "渲染预览 1 / 2",
        "渲染预览 2 / 2",
        "渲染预览 2 / 2",
        "打分 1 / 2",
        "打分 2 / 2",
    ]
    assert texts(
        6,
        [("score", 0, 2), ("score", 2, 2), ("deflicker", 0, 0), ("deflicker", 0, 3)],
    ) == ["读取项目", "打分 1 / 2", "打分 2 / 2", "打分 2 / 2", "计算去闪 1 / 3"]
    assert StepProgress(5).feed("preview", 0, None)[1] == "渲染预览"


def record(staged, first, last, **kwargs):  # noqa: F811
    events = []
    run_steps(staged, first, last, phase=lambda *event: events.append(event), **kwargs)
    return events


def names(events):
    return list(dict.fromkeys(e[0] for e in events))


def test_headless_reports_the_phases_of_step_5(staged):  # noqa: F811
    run_steps(staged, 3, 4)
    shutil.rmtree(staged.options.project / "preview", ignore_errors=True)
    events = record(staged, 5, 5)
    assert names(events) == ["restore", "whitebalance", "preview", "score"]
    frames = 30
    assert [e for e in events if e[0] == "preview"] == [("preview", k, frames) for k in range(31)]
    assert [e for e in events if e[0] == "score"] == [("score", k, frames) for k in range(31)]
    assert [e for e in events if e[0] == "whitebalance"] == [("whitebalance", 0, 0)]
    events = record(staged, 5, 5)  # every preview is up to date now
    assert [e for e in events if e[0] == "preview"] == [("preview", 0, 0)]


def test_headless_reports_the_phases_of_step_6(staged):  # noqa: F811
    run_steps(staged, 3, 5)
    events = record(staged, 6, 6)
    assert names(events) == ["restore", "whitebalance", "score", "deflicker"]
    assert events[-1] == ("deflicker", 0, 0)  # no frame is over the threshold
    assert len([e for e in events if e[0] == "deflicker"]) == 1
    assert [e for e in events if e[0] == "score"][-1] == ("score", 30, 30)
    staged.rig.jumps = {18: 30}
    shutil.rmtree(staged.options.project / "preview")
    run_steps(staged, 5, 5)
    events = record(staged, 6, 6)
    assert [e for e in events if e[0] == "deflicker"] == [("deflicker", k, 30) for k in range(31)]


def test_headless_deflicker_off_reports_an_empty_stage(staged):  # noqa: F811
    run_steps(staged, 3, 5)
    options = RunOptions(
        staged.options.footage,
        staged.options.project,
        staged.options.output,
        from_step=6,
        to_step=6,
        deflicker="off",
    )
    events = []
    headless.run_headless(
        options, out=lambda line: None, phase=lambda *e: events.append(e), **staged.run
    )
    assert events[-1] == ("deflicker", 0, 0)


def test_the_restore_of_step_7_reports_no_transition_and_no_deflicker(staged):  # noqa: F811
    run_steps(staged, 3, 6)
    events = record(staged, 7, 7)
    assert "transition" not in names(events) and "deflicker" not in names(events)


def test_a_three_argument_progress_is_the_same_with_and_without_a_phase(staged):  # noqa: F811
    def clear():
        for folder in ("preview", "render", "deflicker"):
            shutil.rmtree(staged.options.project / folder, ignore_errors=True)

    for first, last in ((5, 5), (6, 6), (3, 4), (4, 6), (1, 6), (1, 7)):
        if first > 3:
            run_steps(staged, 3, first - 1)
        seen = []
        for phase in (None, lambda *event: None):
            clear()
            if first == 6:
                run_steps(staged, 5, 5)
            got = []

            def progress(step, done, total):
                got.append((step, done, total))  # noqa: B023

            run_steps(staged, first, last, progress=progress, phase=phase)
            seen.append(got)
        assert seen[0] == seen[1], (first, last)


def test_the_new_progress_arguments_change_nothing_when_not_passed(staged):  # noqa: F811
    run_steps(staged, 3, 5)
    names, positions = frames_rows(staged.options.project)
    frames = [FrameResult(p, n, 0.0, 0.0, {}, False) for n, p in zip(names, positions, strict=True)]
    folder = staged.options.project / "luts"
    plain = preview.score_previews(staged.options.project, frames)
    calls = []
    counted = preview.score_previews(
        staged.options.project, frames, progress=lambda *args: calls.append(args)
    )
    assert np.array_equal(plain, counted) and calls[0] == (0, 30) and calls[-1] == (30, 30)
    fitted = preview.fit_and_recheck(staged.options.project, frames, folder)
    calls = []
    again = preview.fit_and_recheck(
        staged.options.project, frames, folder, progress=lambda *args: calls.append(args)
    )
    assert np.array_equal(fitted, again) and calls == [(k, 30) for k in range(31)]


class Marks:
    """The session's view of step 5 or 6 after each scripted event."""

    def __init__(self, rig4, step):  # noqa: F811
        self.rig4, self.step, self.session = rig4, step, rig4.session

    def now(self):
        return self.session.state(CONFIG)["steps"][self.step - 1]

    def start(self, events):
        project = self.session.project
        for n in range(3, self.step):
            project.workflow.complete(n)
        from lapse.project import save

        save(self.session.project_dir, project)
        self.rig4.script.events = events
        assert self.session.run_step(self.step)


@pytest.mark.parametrize("step, events", [(5, EVENTS5), (6, EVENTS6)])
def test_a_running_step_shows_its_phase_and_weighted_percent(rig4, step, events):  # noqa: F811
    marks = Marks(rig4, step)
    marks.start(events)
    first = marks.now()
    assert first["display"]["text"] == "读取项目" and first["small"] == "运行中 0%"
    assert first["display"]["bar"] == {"percent": 0, "text": "0%"}
    seen = []
    for _ in events:
        rig4.step()
        now = marks.now()
        assert rig4.session.metering is None and now["state"] == "运行中"
        assert now["small"] == f"运行中 {now['progress']}%"
        assert now["display"]["text"] != "运行中"
        seen.append(now["progress"])
    assert seen == percents(step, events)
    assert seen == sorted(seen) and max(seen) < 100
    rig4.script.gate.release()
    rig4.wait(lambda: rig4.session.running is None)
    assert rig4.session.phase is None and marks.now()["state"] != "运行中"


def test_a_three_argument_render_count_is_not_a_percent_for_steps_5_and_6(rig4):  # noqa: F811
    for step in (5, 6):
        marks = Marks(rig4, step)
        marks.start([("restore", 0, None), ("render", 3, 10)])
        rig4.step(2)
        assert marks.now()["progress"] == 0
        rig4.script.gate.release()
        rig4.wait(lambda: rig4.session.running is None)


def test_a_cancel_in_the_preview_phase_of_step_5(rig4):  # noqa: F811
    marks = Marks(rig4, 5)
    marks.start(EVENTS5)
    rig4.step(6)  # up to ("preview", 50, 100)
    assert rig4.session.cancel_step(5)
    rig4.wait(lambda: rig4.session.running is None)
    now = marks.now()
    assert now["state"] == "未完成" and now["small"] == "未完成 52%"
    assert now["display"]["text"] == "未完成 52% · 停在渲染预览"
    assert rig4.session.run_step(5)
    assert rig4.session.cancelled == {} and rig4.session.stopped_phase == {}


def test_a_cancel_in_the_deflicker_phase_of_step_6(rig4):  # noqa: F811
    marks = Marks(rig4, 6)
    marks.start(EVENTS6)
    rig4.step(7)  # up to ("deflicker", 50, 100)
    assert rig4.session.cancel_step(6)
    rig4.wait(lambda: rig4.session.running is None)
    now = marks.now()
    assert now["small"] == "未完成 78%"
    assert now["display"]["text"] == "未完成 78% · 停在计算去闪"


@pytest.mark.parametrize("step", [5, 6])
def test_a_cancel_before_any_event_stops_in_reading_the_project(rig4, step):  # noqa: F811
    marks = Marks(rig4, step)
    marks.start(EVENTS5 if step == 5 else EVENTS6)
    assert rig4.session.cancel_step(step)
    rig4.wait(lambda: rig4.session.running is None)
    now = marks.now()
    assert now["small"] == "未完成 0%" and now["display"]["text"] == "未完成 0% · 停在读取项目"


@pytest.mark.parametrize("step, events, fail_at", [(5, EVENTS5, 7), (6, EVENTS6, 7)])
def test_a_failure_never_published_100(rig4, step, events, fail_at):  # noqa: F811
    marks = Marks(rig4, step)
    rig4.script.fail_at = fail_at
    marks.start(events)
    seen = []
    for _ in range(fail_at):
        rig4.step()
        seen.append(marks.now()["progress"])
    rig4.script.gate.release()
    rig4.wait(lambda: rig4.session.running is None)
    assert rig4.session.notice is not None and marks.now()["state"] != "运行中"
    assert max(seen) < 100
