"""#216: step 4's one forward-only percent and its phase names, from `run_headless`'s `phase`
events through `StepProgress`, `run_job`, `Session` and `build_state`, with stand-ins only."""

import copy
import shutil
import threading
import time
from types import SimpleNamespace

import pytest

from lapse import headless, ui_session
from lapse.headless import RunCancelledError, RunOptions
from lapse.project import open_project, save
from lapse.tasks import QueueDispatcher, TaskScheduler
from lapse.ui_session import StepProgress
from tests.test_run import BASE, FOLDER_FRAMES, rig  # noqa: F401
from tests.test_ui_session import CONFIG, _photos_root, _reset_guard, made  # noqa: F401

EVENTS = [
    ("restore", 0, None),
    ("restore", 5, 10),
    ("restore", 10, 10),
    ("readback", 0, 3),
    ("readback", 3, 3),
    ("whitebalance", 0, 0),
    ("transition", 0, None),
]


def test_weighted_percent_follows_the_stages():
    steps = StepProgress()
    percents = [steps.feed(*event)[0] for event in EVENTS]
    assert percents == [0, 25, 50, 50, 58, 58, 58]
    assert all(p < 100 for p in percents) and percents == sorted(percents)


def test_a_whitebalance_event_changes_neither_percent_nor_text():
    steps = StepProgress()
    for event in EVENTS[:5]:
        steps.feed(*event)
    before = (steps.percent, steps.text)
    assert before == (58, "读回关键帧 3 / 3")
    for done, total in ((0, 0), (0, 2), (2, 2)):
        assert steps.feed("whitebalance", done, total) == before
    assert steps.feed("transition", 0, None) == (58, "计算过渡")
    got = [steps.feed("keyframes", k, 4)[0] for k in range(5)]
    assert got == sorted(got) and got[0] >= 58 and got[-1] == 99


def test_an_empty_stage_collapses_and_the_percent_never_goes_back():
    steps = StepProgress()
    for event in EVENTS[:5]:
        steps.feed(*event)
    assert steps.feed("transition", 0, 0)[0] == 63  # floor(100 * 35 / 55)
    assert steps.feed("keyframes", 0, 4)[0] == 63
    assert steps.feed("keyframes", 2, 4)[0] == 81  # floor(100 * 45 / 55)


def test_an_empty_stage_below_the_percent_keeps_it_where_it_was():
    steps = StepProgress()
    for event in EVENTS[:5]:
        steps.feed(*event)
    assert steps.percent == 58
    assert steps.feed("readback", 0, 0)[0] == 58  # an earlier stage: ignored


def test_phase_texts():
    steps = StepProgress()
    texts = [steps.text]
    for event in [
        ("restore", 0, None),
        ("restore", 3, 8),
        ("restore", 8, 8),
        ("readback", 0, None),
        ("readback", 0, 3),
        ("readback", 1, 3),
        ("readback", 2, 3),
        ("readback", 3, 3),
        ("whitebalance", 0, 0),
        ("transition", 0, None),
    ]:
        texts.append(steps.feed(*event)[1])
    assert texts == [
        "读取项目",
        "读取项目",
        "读取项目 3 / 8",
        "读取项目 8 / 8",
        "读回关键帧",
        "读回关键帧 1 / 3",
        "读回关键帧 2 / 3",
        "读回关键帧 3 / 3",
        "读回关键帧 3 / 3",
        "读回关键帧 3 / 3",
        "计算过渡",
    ]
    assert "运行中" not in " ".join(texts)


def test_an_empty_stage_text_is_skipped_and_a_stale_restore_is_ignored():
    steps = StepProgress()
    steps.feed("restore", 4, 4)
    assert steps.feed("readback", 0, 0)[1] == "读取项目 4 / 4"
    assert steps.feed("restore", 9, 4) == (steps.percent, steps.text)


@pytest.fixture
def staged(rig, tmp_path):  # noqa: F811
    """A project of step 1 and 2 with two key frames, one of them "asShot", in the stand-in rig."""
    project_dir = tmp_path / "proj"
    options = RunOptions(rig.footage, project_dir, tmp_path / "x.mp4", from_step=1, to_step=2)
    run = {"reader": rig.reader, "decoder": rig.decoder, "runner": rig}
    headless.run_headless(options, out=lambda line: None, **run)
    project = open_project(project_dir).project
    names = sorted(project.keyframes)
    for name in names:
        project.keyframes[name] = copy.deepcopy(BASE)
    project.keyframes[names[0]]["wb"]["mode"] = "asShot"
    save(project_dir, project)
    rig.catalog = {name: 10 + i for i, name in enumerate(names)}
    as_shot = copy.deepcopy(BASE)
    as_shot["wb"]["mode"] = "asShot"
    rig.gradings = {10: as_shot}  # read back as "asShot"; the other key frame stays as it was
    return SimpleNamespace(options=options, run=run, names=names, rig=rig)


def run_steps(staged, first, last, **kwargs):
    options = RunOptions(
        staged.options.footage,
        staged.options.project,
        staged.options.output,
        from_step=first,
        to_step=last,
    )
    return headless.run_headless(options, out=lambda line: None, **staged.run, **kwargs)


def test_headless_reports_the_phases_of_steps_3_and_4_in_order(staged):
    events = []
    run_steps(staged, 3, 4, phase=lambda *event: events.append(event))
    kinds = [e[0] for e in events]
    assert kinds == sorted(
        kinds, key=["restore", "look", "readback", "whitebalance", "transition"].index
    )
    assert events[0] == ("restore", 0, None)
    restore = [e for e in events if e[0] == "restore"]
    assert restore[-1][1] == restore[-1][2] == FOLDER_FRAMES
    assert [e for e in events if e[0] == "readback"] == [
        ("readback", 0, None),
        ("readback", 0, 2),
        ("readback", 1, 2),
        ("readback", 2, 2),
    ]
    assert len(staged.rig.calls_of("develop.get")) == 3  # the base once and two read back
    assert [e for e in events if e[0] == "whitebalance"] == [("whitebalance", 0, 0)]
    assert events[-1] == ("transition", 0, None)


def test_headless_with_no_graded_or_as_shot_key_frame_reports_empty_stages(staged):
    project = open_project(staged.options.project).project
    project.keyframes[staged.names[0]]["wb"]["mode"] = "custom"
    save(staged.options.project, project)
    staged.rig.catalog = {}
    events = []
    run_steps(staged, 3, 4, phase=lambda *event: events.append(event))
    assert ("readback", 0, 0) in events and ("whitebalance", 0, 0) in events


def test_progress_sequences_are_the_same_with_and_without_a_phase(staged):
    for first, last in ((3, 4), (5, 5)):
        seen = []
        for phase in (None, lambda *event: None):
            shutil.rmtree(staged.options.project / "preview", ignore_errors=True)
            got = []
            run_steps(
                staged,
                first,
                last,
                progress=lambda step, done, total, got=got: got.append((step, done, total)),
                phase=phase,
            )
            seen.append(got)
        assert seen[0] == seen[1]
        assert (seen[0] == []) == (first == 3)  # step 5 renders the 30 previews, 3 and 4 none
    assert seen[0] == [(5, n, 30) for n in range(1, 31)]


def test_as_shot_key_frames_give_the_same_progress_sequence_with_and_without_a_phase(staged):
    project_dir = staged.options.project
    project = open_project(project_dir).project
    as_shot = copy.deepcopy(BASE)
    as_shot["wb"]["mode"] = "asShot"
    project.keyframes[staged.names[1]] = copy.deepcopy(as_shot)
    save(project_dir, project)
    staged.rig.gradings = {10: as_shot, 11: as_shot}
    seen = []
    for phase in (None, lambda *event: None):
        got = []
        run_steps(
            staged,
            3,
            4,
            progress=lambda step, done, total, got=got: got.append((step, done, total)),
            phase=phase,
        )
        seen.append(got)
    assert seen[0] == seen[1]
    assert not staged.rig.calls_of("render")  # nothing is rendered for an as-shot key frame
    assert not list(project_dir.rglob("wb_cache.json"))


def test_the_white_balance_stage_has_no_share_of_the_step_4_percent(staged):
    events = []
    run_steps(staged, 3, 4, phase=lambda *event: events.append(event))
    assert ("whitebalance", 0, 0) in events
    steps = StepProgress(4)
    got = [steps.feed(*event)[0] for event in events]
    assert got == sorted(got) and got[-1] < 100
    assert got[0] == 0 and max(got) <= 99
    index = events.index(("whitebalance", 0, 0))
    assert got[index] == got[index - 1] == got[index + 1]  # the event moves nothing


def test_a_four_argument_progress_gets_step_1_only_from_step_1(staged):
    for first, last in ((1, 1), (3, 3), (5, 5), (6, 6)):
        got = []
        run_steps(
            staged,
            first,
            last,
            progress=lambda *args, got=got: got.append(args),
            phase=lambda *e: None,
        )
        assert (first == 1) == any(args[0] == 1 for args in got)
    got = []
    run_steps(staged, 5, 5, progress=lambda *args, got=got: got.append(args))
    assert not any(args[0] == 1 for args in got)


class Script:
    """The stand-in `run_headless` of the session tests: it sends one event whenever the test
    lets it, and raises on a cancel or when told to fail."""

    def __init__(self):
        self.events: list = []
        self.gate = threading.Semaphore(0)
        self.fail_at: int | None = None
        self.sent = 0

    def __call__(self, options, *, cancelled, phase=None, progress=None, **kwargs):
        for index, event in enumerate(self.events):
            self.wait(cancelled, options.from_step)
            if index == self.fail_at:
                raise RuntimeError("boom")
            if event[0] == "meter":  # a restore that reports step 1 metering (old behaviour)
                progress(1, event[1], event[2], None)
            elif event[0] == "render":
                progress(options.from_step, event[1], event[2])
            else:
                phase(*event)
            self.sent += 1
        self.wait(cancelled, options.from_step)
        return SimpleNamespace(grade_changes=[], key_frame_failure=None)

    def wait(self, cancelled, step):
        while not self.gate.acquire(timeout=0.01):
            if cancelled():
                raise RunCancelledError(step, "stub")


class Rig4:
    def __init__(self, folders, tmp_path, monkeypatch):
        self.script = Script()
        monkeypatch.setattr(ui_session, "run_headless", self.script)
        monkeypatch.setattr(ui_session, "check_options", lambda options: None)
        monkeypatch.setattr(ui_session, "check_ready", lambda options: None)
        self.dispatcher = QueueDispatcher()
        self.scheduler = TaskScheduler(self.dispatcher)
        self.session = Session = ui_session.Session(
            tmp_path / "recent.json", self.scheduler, ui_session.run_job, lambda: CONFIG
        )
        assert Session.open_dir(folders[1])
        project = Session.project
        project.keyframes = {"DSC0001.ARW": {}}
        project.workflow.complete(1)
        project.workflow.complete(2)
        save(Session.project_dir, project)
        self.states: list[dict] = []

    def step(self, count=1):
        """Let the script send ``count`` events and show them in the session."""
        target = self.script.sent + count
        self.script.gate.release(count)
        self.wait(lambda: self.script.sent >= target)

    def wait(self, condition):
        deadline = time.monotonic() + 5
        while not condition() and time.monotonic() < deadline:
            self.dispatcher.drain()
            time.sleep(0.01)
        self.dispatcher.drain()

    def step4(self):
        return self.session.state(CONFIG)["steps"][3]

    def close(self):
        self.script.gate.release(100)
        self.wait(lambda: self.session.running is None)
        self.session.close()
        self.scheduler.shutdown()


@pytest.fixture
def rig4(made, tmp_path, monkeypatch):  # noqa: F811
    harness = Rig4(made, tmp_path, monkeypatch)
    yield harness
    harness.close()


def test_step_4_shows_the_phase_and_the_weighted_percent(rig4):
    session = rig4.session
    rig4.script.events = list(EVENTS)
    assert session.run_step(4)
    step = rig4.step4()
    assert (step["state"], step["display"]["text"]) == ("运行中", "读取项目")
    assert step["display"]["bar"] == {"percent": 0, "text": "0%"} and step["small"] == "运行中 0%"
    seen = []
    for _ in EVENTS:
        rig4.step()
        step = rig4.step4()
        assert session.metering is None and step["state"] == "运行中"
        assert step["small"] == f"运行中 {step['progress']}%"
        assert step["display"]["bar"]["text"] == f"{step['progress']}%"
        seen.append((step["progress"], step["display"]["text"]))
    assert [p for p, _ in seen] == [0, 25, 50, 50, 58, 58, 58]
    assert seen[4][1] == "读回关键帧 3 / 3" and seen[5][1] == "读回关键帧 3 / 3"
    assert seen[-1][1] == "计算过渡"
    rig4.script.gate.release()  # the run ends
    rig4.wait(lambda: session.running is None)
    assert session.phase is None
    assert rig4.step4()["state"] != "运行中"


def test_a_cancel_after_the_whitebalance_event_stops_in_the_last_real_stage(rig4):
    session = rig4.session
    rig4.script.events = list(EVENTS)
    assert session.run_step(4)
    rig4.step(6)  # up to ("whitebalance", 0, 0)
    assert session.cancel_step(4)
    rig4.wait(lambda: session.running is None)
    step = rig4.step4()
    assert step["state"] == "未完成" and step["small"] == "未完成 58%"
    assert step["display"]["text"] == "未完成 58% · 停在读回关键帧"
    assert session.run_step(4)
    assert session.cancelled == {} and session.stopped_phase == {}


def test_a_cancel_before_any_event_stops_in_reading_the_project(rig4):
    session = rig4.session
    rig4.script.events = list(EVENTS)
    assert session.run_step(4)
    assert session.cancel_step(4)
    rig4.wait(lambda: session.running is None)
    step = rig4.step4()
    assert step["small"] == "未完成 0%" and step["display"]["text"] == "未完成 0% · 停在读取项目"


def test_a_failure_in_the_white_balance_phase_never_published_100(rig4):
    session = rig4.session
    rig4.script.events = list(EVENTS)
    rig4.script.fail_at = 6
    seen = []
    assert session.run_step(4)
    for _ in range(6):
        rig4.step()
        seen.append(rig4.step4()["progress"])
    rig4.script.gate.release()  # the seventh event fails
    rig4.wait(lambda: session.running is None)
    assert session.notice is not None and rig4.step4()["state"] != "运行中"
    assert max(seen) < 100
