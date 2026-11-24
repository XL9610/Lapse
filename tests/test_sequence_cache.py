"""SEQ-AC10 (parallel, cancel, cache), SEQ-AC11 (clip range) and PRJ-AC5 (footage untouched)."""

import math
import os
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from lapse import guard
from lapse.core.clip import clip_frames, set_clip_range
from lapse.core.frames import FrameMeta, load_folder
from lapse.core.workflow import STEPS
from lapse.project import create, open_project, save
from lapse.sequence_cache import WORKERS, load_cache, meter_frames


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


class Stub:
    def __init__(self, sleep=0.0, on_call=None):
        self.lock = threading.Lock()
        self.calls = 0
        self.active = 0
        self.peak = 0
        self.sleep = sleep
        self.on_call = on_call

    def __call__(self, path):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
            n = self.calls
        if self.on_call:
            self.on_call(n)
        time.sleep(self.sleep)
        with self.lock:
            self.active -= 1
        value = 0.1 + (int(Path(path).stem[1:]) % 7) * 0.05
        return np.full((8, 8, 3), value, np.float32), [2.0, 1.0, 1.5, 1.0]


def make_frames(n):
    return [
        FrameMeta(
            Path(f"F{i:03d}.ARW"),
            datetime(2026, 1, 1, 0, 0, i % 60, 123000),
            0.5,
            8.0,
            100.0,
            "Manual",
            "ILCE",
            False,
            0.0,
        )
        for i in range(n)
    ]


@pytest.fixture
def proj(tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    project_dir = tmp_path / "project"
    project = create(project_dir, footage)
    return project_dir, project


def test_parallel_at_most_four(proj):
    stub = Stub(sleep=0.02)
    result = meter_frames(proj[0], make_frames(24), decoder=stub)
    assert 1 < stub.peak <= WORKERS == 4
    assert stub.calls == 24 == len(result.lum)
    assert result.not_processed == []


def test_cancel_stops_new_frames(proj):
    state = {"n": 0}
    stub = Stub(sleep=0.02, on_call=lambda n: state.update(n=n))
    result = meter_frames(proj[0], make_frames(40), decoder=stub, cancelled=lambda: state["n"] >= 8)
    assert 8 <= stub.calls <= 8 + 3
    assert len(result.lum) == stub.calls
    assert len(result.lum) + len(result.not_processed) == 40
    assert set(result.lum).isdisjoint(result.not_processed)
    assert set(load_cache(proj[0])) == {f"F{i:03d}.ARW" for i in result.lum}


def test_cache_file_rows(proj):
    frames = make_frames(6)
    result = meter_frames(proj[0], frames, decoder=Stub())
    lines = (proj[0] / "cache" / "frames.csv").read_text().splitlines()
    assert lines[0].startswith("index,file,capture_time")
    assert len(lines) == 7
    assert "2026-01-01T00:00:03.123" in lines[4]
    cache = load_cache(proj[0])
    for i, f in enumerate(frames):
        assert cache[f.path.name] == result.lum[i]


def test_rerun_uses_cache(proj):
    project_dir, project = proj
    frames = make_frames(10)
    first = meter_frames(project_dir, frames, decoder=Stub())
    open_project(project_dir)
    stub = Stub()
    again = meter_frames(project_dir, frames, decoder=stub)
    assert stub.calls == 0
    assert again.lum == first.lum
    (project_dir / "cache" / "browse" / "F004.jpg").unlink()
    stub = Stub()
    meter_frames(project_dir, frames, decoder=stub)
    assert stub.calls == 1


def test_decode_failure_retried(proj):
    def bad(path):
        raise RuntimeError("bad")

    frames = make_frames(3)
    result = meter_frames(proj[0], frames, decoder=bad)
    assert all(math.isnan(v) for v in result.lum.values())
    assert all(math.isnan(v) for v in load_cache(proj[0]).values())
    stub = Stub()
    meter_frames(proj[0], frames, decoder=stub)
    assert stub.calls == 3


def test_progress_callback(proj):
    seen = []
    meter_frames(proj[0], make_frames(5), decoder=Stub(), progress=lambda i, v: seen.append(i))
    assert sorted(seen) == list(range(5))


def test_write_refused_before_init(tmp_path):
    guard.reset()
    with pytest.raises(guard.GuardNotInitialisedError):
        meter_frames(tmp_path, make_frames(1), decoder=Stub())


def test_clip_frames():
    frames = list(range(20))
    assert clip_frames(frames, (3, 7)) == [3, 4, 5, 6, 7]
    assert clip_frames(frames, None) == frames
    assert clip_frames(frames, (0, 19)) == frames
    assert clip_frames(frames, (5, 5)) == [5]
    for bad in [(0, 20), (-1, 3), (6, 2)]:
        with pytest.raises(ValueError):
            clip_frames(frames, bad)


def test_set_clip_range_staleness(proj):
    _, project = proj
    wf = project.workflow
    set_clip_range(project, (0, 9), 20)
    for step in (4, 5, 6):
        wf.complete(step)
    assert wf.stale_steps() == set()
    set_clip_range(project, (2, 8), 20)
    assert wf.stale_steps() == {4, 5, 6}
    assert not wf.stale_steps() & (set(STEPS) - {4, 5, 6})
    for step in (4, 5, 6):
        wf.complete(step)
    set_clip_range(project, (2, 8), 20)
    assert wf.stale_steps() == set()


@pytest.mark.parametrize("bad", [(5, 2), (-1, 3), (0, 20)])
def test_set_clip_range_invalid(proj, bad):
    _, project = proj
    set_clip_range(project, (1, 4), 20)
    before = project.workflow.inputs.copy()
    with pytest.raises(ValueError):
        set_clip_range(project, bad, 20)
    assert project.clip_range == (1, 4)
    assert project.workflow.inputs == before


def test_clip_range_survives_save(proj):
    project_dir, project = proj
    set_clip_range(project, (3, 9), 20)
    save(project_dir, project)
    assert open_project(project_dir).project.clip_range == (3, 9)


def test_no_qt_in_clip():
    source = (Path(__file__).parent.parent / "lapse" / "core" / "clip.py").read_text()
    assert "PySide6" not in source


@pytest.mark.footage
def test_footage_untouched(tmp_path):
    footage = Path(os.environ["LAPSE_FOOTAGE_FUJI_SUNSET"])
    guard.init([footage])

    def snapshot():
        return [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in sorted(footage.iterdir())]

    before = snapshot()
    project_dir = tmp_path / "project"
    create(project_dir, footage)
    frames = load_folder(footage).frames
    result = meter_frames(project_dir, frames)
    assert len(result.lum) == len(frames) == 1045
    assert snapshot() == before
    assert (project_dir / "cache" / "frames.csv").is_file()
