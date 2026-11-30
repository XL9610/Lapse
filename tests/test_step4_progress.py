"""#216: step 4's one forward-only percent and its phase names, from `run_headless`'s `phase`
events through `StepProgress`, `run_job`, `Session` and `build_state`, with stand-ins only."""

import copy
import shutil
import threading
import time
from types import SimpleNamespace

import pytest

from lapse import headless, lightcraft, render, ui_session
from lapse.headless import RunCancelledError, RunOptions
from lapse.lightcraft import WhiteBalance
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
    ("whitebalance", 0, 2),
    ("whitebalance", 1, 2),
    ("whitebalance", 2, 2),
    ("transition", 0, None),
]


def test_weighted_percent_follows_the_stages():
    steps = StepProgress()
    percents = [steps.feed(*event)[0] for event in EVENTS]
    assert percents == [0, 17, 35, 35, 40, 40, 67, 95, 95]
    assert all(p < 100 for p in percents) and percents == sorted(percents)


def test_an_empty_stage_collapses_and_the_percent_never_goes_back():
    steps = StepProgress()
    for event in EVENTS[:5]:
        steps.feed(*event)
    assert steps.feed("whitebalance", 0, 0)[0] == 88  # floor(100 * 40 / 45)
    assert steps.feed("transition", 0, None)[0] == 88
    cached = StepProgress()
    for event in EVENTS[:5]:
        cached.feed(*event)
    cached.feed("whitebalance", 0, 1)
    assert cached.feed("whitebalance", 1, 1)[0] == 95


def test_an_empty_stage_below_the_percent_keeps_it_where_it_was():
    steps = StepProgress()
    for event in EVENTS[:7]:
        steps.feed(*event)
    assert steps.percent == 67
    assert steps.feed("readback", 0, 0)[0] == 67  # an earlier stage: ignored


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
        ("whitebalance", 0, 2),
        ("whitebalance", 1, 2),
        ("whitebalance", 2, 2),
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
        "求白平衡 1 / 2",
        "求白平衡 2 / 2",
        "求白平衡 2 / 2",
        "计算过渡",
    ]
    assert "运行中" not in " ".join(texts)


def test_an_empty_stage_text_is_skipped_and_a_stale_restore_is_ignored():
    steps = StepProgress()
    steps.feed("restore", 4, 4)
    assert steps.feed("readback", 0, 0)[1] == "读取项目 4 / 4"
    assert steps.feed("restore", 9, 4) == (steps.percent, steps.text)


@pytest.fixture
def staged(rig, tmp_path, monkeypatch):  # noqa: F811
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
    monkeypatch.setattr(
        render,
        "resolve_white_balance",
        lambda *args: WhiteBalance("custom", 5000.0, 1.0),
    )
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
    assert kinds == sorted(kinds, key=["restore", "readback", "whitebalance", "transition"].index)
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
    assert [e for e in events if e[0] == "whitebalance"] == [
        ("whitebalance", 0, 1),
        ("whitebalance", 1, 1),
    ]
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


def test_trial_renders_give_the_same_progress_sequence_with_and_without_a_phase(
    staged, monkeypatch
):
    monkeypatch.setattr(render, "resolve_white_balance", lightcraft.resolve_white_balance)
    project_dir = staged.options.project
    cache = project_dir / "cache" / lightcraft._WB_CACHE
    run_steps(staged, 3, 4)  # solves the first "asShot" key frame and caches it
    one_cached = cache.read_bytes()
    project = open_project(project_dir).project
    as_shot = copy.deepcopy(BASE)
    as_shot["wb"]["mode"] = "asShot"
    project.keyframes[staged.names[1]] = copy.deepcopy(as_shot)
    save(project_dir, project)
    staged.rig.gradings = {10: as_shot, 11: as_shot}
    seen = []
    for phase in (None, lambda *event: None):
        cache.write_bytes(one_cached)  # the second key frame needs its trial renders each time
        got = []
        before = len(staged.rig.calls_of("render"))
        run_steps(
            staged,
            3,
            4,
            progress=lambda step, done, total, got=got: got.append((step, done, total)),
            phase=phase,
        )
        assert len(staged.rig.calls_of("render")) > before
        seen.append(got)
    assert seen[0] and seen[0] == seen[1]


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
        return SimpleNamespace(grade_changes=[])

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
    assert [p for p, _ in seen] == [0, 17, 35, 35, 40, 40, 67, 95, 95]
    assert seen[4][1] == "读回关键帧 3 / 3" and seen[6][1] == "求白平衡 2 / 2"
    assert seen[-1][1] == "计算过渡"
    rig4.script.gate.release()  # the run ends
    rig4.wait(lambda: session.running is None)
    assert session.phase is None
    assert rig4.step4()["state"] != "运行中"


def test_a_cancel_in_the_white_balance_phase_keeps_the_honest_percent(rig4):
    session = rig4.session
    rig4.script.events = list(EVENTS)
    assert session.run_step(4)
    rig4.step(6)  # up to ("whitebalance", 0, 2)
    assert session.cancel_step(4)
    rig4.wait(lambda: session.running is None)
    step = rig4.step4()
    assert step["state"] == "未完成" and step["small"] == "未完成 40%"
    assert step["display"]["text"] == "未完成 40% · 停在求白平衡 1 / 2"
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


def test_steps_5_and_6_take_no_percent_or_metering_from_the_restore(rig4):
    session = rig4.session
    for step in (5, 6):
        project = session.project
        for n in (3, 4):
            project.workflow.complete(n)
        save(session.project_dir, project)
        rig4.script.events = [
            ("restore", 0, None),
            ("restore", 2, 4),
            ("restore", 4, 4),
            ("render", 1, 10),
            ("render", 2, 10),
        ]
        assert session.run_step(step)
        seen = []
        for _ in range(5):
            rig4.step()
            now = session.state(CONFIG)["steps"][step - 1]
            assert session.metering is None
            seen.append((now["progress"], now["display"]["text"]))
        assert seen[0][1] == seen[1][1] == "读取项目" and seen[0][0] is None
        assert seen[2] == (None, "运行中")  # the restore is over
        assert [p for p, _ in seen[3:]] == [10, 20]
        assert all(text == "运行中" for _, text in seen[3:])
        rig4.script.gate.release()
        rig4.wait(lambda: session.running is None)
