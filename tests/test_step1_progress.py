"""SEQ-AC20: step 1 in three phases with progress and a remaining-time estimate."""

import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from lapse import guard
from lapse.project import create
from lapse.sequence_cache import MeterProgress, load_cache, meter_frames
from lapse.step1 import run_step1
from tests.test_sequence_cache import Stub, make_frames


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def proj(tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    project_dir = tmp_path / "project"
    create(project_dir, footage)
    return footage, project_dir


def make_footage(footage, n):
    for i in range(n):
        (footage / f"F{i:03d}.ARW").write_bytes(b"")


def reader(path):
    i = int(Path(path).stem[1:])
    when = datetime(2026, 1, 1) + timedelta(seconds=5 * i)
    return {
        "EXIF DateTimeOriginal": when.strftime("%Y:%m:%d %H:%M:%S"),
        "EXIF ExposureTime": "1/2",
        "EXIF FNumber": "8",
        "EXIF ISOSpeedRatings": "100",
        "EXIF ExposureProgram": "Manual",
        "Image Model": "ILCE",
    }


def test_info_before_first_decode(proj):
    footage, project_dir = proj
    make_footage(footage, 12)
    events = []
    stub = Stub(on_call=lambda n: events.append("decode"))
    result = run_step1(
        footage,
        project_dir,
        reader=reader,
        decoder=stub,
        on_info=lambda loaded: events.append(("info", len(loaded.frames))),
    )
    assert events[0] == ("info", 12)
    assert events.count("decode") == 12
    assert len(result.loaded.frames) == 12


def test_progress_once_per_frame_monotonic(proj):
    calls = []
    meter_frames(proj[1], make_frames(40), decoder=Stub(sleep=0.002), on_progress=calls.append)
    assert [c.done for c in calls] == list(range(1, 41))
    assert {c.total for c in calls} == {40}


def test_progress_starts_from_cached(proj):
    project_dir = proj[1]
    frames = make_frames(20)
    meter_frames(project_dir, frames[:7], decoder=Stub())
    stub = Stub()
    calls = []
    meter_frames(project_dir, frames, decoder=stub, on_progress=calls.append)
    assert [c.done for c in calls][:7] == list(range(1, 8))
    assert stub.calls == 13
    assert calls[-1].done == 20
    assert all(c.remaining_s is None for c in calls[:7])


def test_remaining_none_until_ten_decoded(proj, monkeypatch):
    clock = {"t": 100.0}
    monkeypatch.setattr("lapse.sequence_cache.time.monotonic", lambda: clock["t"])
    calls = []

    def decoder(path):
        clock["t"] += 2.0
        return Stub()(path)

    meter_frames(proj[1], make_frames(30), decoder=decoder, on_progress=calls.append)
    assert len(calls) == 30
    assert all(c.remaining_s is None for c in calls[:9])
    assert all(isinstance(c.remaining_s, float) and c.remaining_s >= 0 for c in calls[9:])
    assert calls[9].remaining_s > 0
    assert calls[-1].remaining_s == 0.0


def test_nine_decoded_never_estimates(proj):
    calls = []
    meter_frames(proj[1], make_frames(9), decoder=Stub(sleep=0.002), on_progress=calls.append)
    assert [c.remaining_s for c in calls] == [None] * 9


def test_cached_frames_do_not_count_toward_ten(proj):
    project_dir = proj[1]
    frames = make_frames(25)
    meter_frames(project_dir, frames[:20], decoder=Stub())
    calls = []
    meter_frames(project_dir, frames, decoder=Stub(sleep=0.002), on_progress=calls.append)
    assert len(calls) == 25
    assert all(c.remaining_s is None for c in calls)


def test_remaining_never_negative(proj):
    calls = []
    meter_frames(proj[1], make_frames(30), decoder=Stub(sleep=0.003), on_progress=calls.append)
    assert calls[-1].remaining_s == 0.0
    assert all(c.remaining_s is None or c.remaining_s >= 0 for c in calls)


def test_cancel_then_rerun_starts_from_cache(proj):
    project_dir = proj[1]
    frames = make_frames(40)
    state = {"n": 0}
    first = Stub(sleep=0.01, on_call=lambda n: state.update(n=n))
    meter_frames(project_dir, frames, decoder=first, cancelled=lambda: state["n"] >= 8)
    cached = len(load_cache(project_dir))
    assert 8 <= cached < 40
    stub = Stub()
    calls = []
    meter_frames(project_dir, frames, decoder=stub, on_progress=calls.append)
    assert calls[0].done == 1
    assert [c.done for c in calls][:cached] == list(range(1, cached + 1))
    assert stub.calls == 40 - cached
    assert calls[-1].done == 40


def test_cancelled_frames_not_reported(proj):
    state = {"n": 0}
    stub = Stub(sleep=0.01, on_call=lambda n: state.update(n=n))
    calls = []
    result = meter_frames(
        proj[1],
        make_frames(40),
        decoder=stub,
        cancelled=lambda: state["n"] >= 8,
        on_progress=calls.append,
    )
    assert len(calls) == len(result.lum)
    assert [c.done for c in calls] == list(range(1, len(calls) + 1))


def test_progress_and_on_progress_both_given(proj):
    old, new = [], []
    meter_frames(
        proj[1],
        make_frames(6),
        decoder=Stub(),
        progress=lambda i, v: old.append(i),
        on_progress=new.append,
    )
    assert sorted(old) == list(range(6))
    assert len(new) == 6


def test_failed_decode_counts_as_done(proj):
    def bad(path):
        raise RuntimeError("broken")

    calls = []
    meter_frames(proj[1], make_frames(5), decoder=bad, on_progress=calls.append)
    assert [c.done for c in calls] == [1, 2, 3, 4, 5]


def test_stages_in_order_and_detection_runs(proj):
    footage, project_dir = proj
    make_footage(footage, 6)
    stages = []
    result = run_step1(footage, project_dir, reader=reader, decoder=Stub(), on_stage=stages.append)
    assert stages == ["info", "meter", "gaps"]
    assert not result.cancelled
    assert result.complete_data
    assert result.suggested == (0, 5)
    assert result.gaps == [] and result.stray == []
    assert len(result.metered.lum) == 6


def test_gaps_not_reported_when_cancelled(proj):
    footage, project_dir = proj
    make_footage(footage, 20)
    stages = []
    state = {"n": 0}
    result = run_step1(
        footage,
        project_dir,
        reader=reader,
        decoder=Stub(sleep=0.01, on_call=lambda n: state.update(n=n)),
        cancelled=lambda: state["n"] >= 3,
        on_stage=stages.append,
    )
    assert stages == ["info", "meter"]
    assert result.cancelled
    assert result.suggested is None


def test_step1_progress_reports_through_runner(proj):
    footage, project_dir = proj
    make_footage(footage, 40)
    calls: list[MeterProgress] = []
    lock = threading.Lock()

    def collect(p):
        with lock:
            calls.append(p)

    run_step1(footage, project_dir, reader=reader, decoder=Stub(), on_progress=collect)
    assert [c.done for c in calls] == list(range(1, 41))


def test_step1_imports_no_qt():
    import subprocess
    import sys

    code = "import sys, lapse.step1, lapse.quick_preview; assert 'PySide6' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_remeter_reports_each_decoded_frame_and_estimates_from_them(proj):
    from tests.test_meter_grid_cache import GRID_FILE, old_project

    _, project_dir = proj
    frames, _ = old_project(project_dir, 12)
    events = []
    meter_frames(project_dir, frames, on_progress=events.append, remeter=True)
    assert [e.done for e in events] == list(range(1, 13))
    assert all(e.total == 12 for e in events)
    assert all(e.remaining_s is None for e in events[:9])
    assert all(e.remaining_s is not None for e in events[9:])
    assert (project_dir / GRID_FILE).is_file()


def run_step_1(proj, progress):
    from lapse.headless import RunOptions, run_headless

    footage, project_dir = proj
    options = RunOptions(footage, project_dir, project_dir / "x.mp4", from_step=1, to_step=1)
    return run_headless(
        options, reader=reader, decoder=Stub(), out=lambda line: None, progress=progress
    )


def test_run_headless_gives_step_1_progress_to_a_callback_with_a_fourth_argument(proj):
    make_footage(proj[0], 4)
    got = []
    run_step_1(proj, lambda step, done, total, remaining=None: got.append((step, done, total)))
    assert got == [(1, n, 4) for n in (1, 2, 3, 4)]


def test_run_headless_keeps_a_three_argument_callback_working(proj):
    make_footage(proj[0], 4)
    got = []
    run_step_1(proj, lambda step, done, total: got.append((step, done, total)))
    assert got == []  # step 1 does not render: only steps 4 to 6 call it
