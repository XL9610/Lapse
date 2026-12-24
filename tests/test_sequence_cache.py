"""SEQ-AC10 (parallel, cancel, cache), SEQ-AC11 (clip range) and PRJ-AC5 (footage untouched)."""

import csv
import math
import os
import threading
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from lapse import guard
from lapse.core.clip import clip_frames, set_clip_range
from lapse.core.frames import FrameMeta, load_folder
from lapse.core.workflow import STEPS
from lapse.project import create, open_project, save
from lapse.sequence_cache import WORKERS, compare_cache, load_cache, meter_frames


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


def test_store_off_meters_the_same_and_writes_nothing(proj):
    project_dir, _ = proj
    before = sorted(project_dir.rglob("*"))
    ticks = []
    off = meter_frames(
        project_dir,
        make_frames(6),
        decoder=Stub(),
        on_progress=ticks.append,
        store=False,
    )
    assert sorted(project_dir.rglob("*")) == before  # no cache folder, file or JPEG
    assert [t.done for t in ticks] == [1, 2, 3, 4, 5, 6]
    on = meter_frames(project_dir, make_frames(6), decoder=Stub())
    assert off.lum == on.lum and off.not_processed == on.not_processed == []
    assert (project_dir / "cache" / "frames.csv").is_file()


def test_store_off_still_cancels_and_reads_an_existing_cache(proj):
    project_dir, _ = proj
    meter_frames(project_dir, make_frames(4), decoder=Stub())
    stub = Stub()
    again = meter_frames(project_dir, make_frames(4), decoder=stub, store=False)
    assert stub.calls == 0 and len(again.lum) == 4
    stub = Stub()
    result = meter_frames(
        proj[0] / "x", make_frames(10), decoder=stub, cancelled=lambda: True, store=False
    )
    assert stub.calls == 0 and result.lum == {} and len(result.not_processed) == 10


def test_a_failing_write_carries_the_metering(proj, monkeypatch):
    def refused(*args, **kwargs):
        raise PermissionError(13, "read-only")

    monkeypatch.setattr("lapse.sequence_cache.write_text", refused)
    stub = Stub()
    with pytest.raises(PermissionError) as raised:
        meter_frames(proj[0], make_frames(3), decoder=stub)
    assert stub.calls == 3 and sorted(raised.value.metered.lum) == [0, 1, 2]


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


def test_seq_r1_a_photo_cut_short_is_not_decoded_and_its_cached_value_not_used(proj):
    """LibRaw opens some cut files: the value it gives is wrong, so it counts as missing."""
    frames = make_frames(3)
    meter_frames(proj[0], frames, decoder=Stub())  # as an older version cached it
    frames[1] = replace(frames[1], cut_short=True)
    stub = Stub()
    result = meter_frames(proj[0], frames, decoder=stub)
    assert stub.calls == 0
    assert math.isnan(result.lum[1]) and math.isfinite(result.lum[0])
    assert math.isnan(load_cache(proj[0])["F001.ARW"])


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


def photo_frames(folder, n):
    """`make_frames` over real files in ``folder`` (size i + 1, a fixed modification time)."""
    folder.mkdir(exist_ok=True)
    frames = [replace(f, path=folder / f.path.name) for f in make_frames(n)]
    for i, f in enumerate(frames):
        f.path.write_bytes(b"x" * (i + 1))
        os.utime(f.path, ns=(10**18 + i * 10**9, 10**18 + i * 10**9))
    return frames


def csv_rows(project_dir):
    with (project_dir / "cache" / "frames.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_cache_has_the_photo_stamp_and_a_changed_photo_is_decoded_again(proj, tmp_path):
    project_dir, _ = proj
    frames = photo_frames(tmp_path / "photos", 5)
    meter_frames(project_dir, frames, decoder=Stub())
    for row, f in zip(csv_rows(project_dir), frames, strict=True):
        info = f.path.stat()
        assert (int(row["size"]), int(row["mtime_ns"])) == (info.st_size, info.st_mtime_ns)
    old_grid = np.load(project_dir / "cache" / "meter_grid.npy")
    stub = Stub()
    meter_frames(project_dir, frames, decoder=stub)
    assert stub.calls == 0
    later = 10**18 + 99 * 10**9
    os.utime(frames[2].path, ns=(later, later))  # only the mtime differs
    frames[3].path.write_bytes(b"changed!!")  # only the size differs
    stub = Stub()

    def louder(path):
        stub(path)
        return np.full((8, 8, 3), 0.9, np.float32), [2.0, 1.0, 1.5, 1.0]

    meter_frames(project_dir, frames, decoder=louder)
    assert stub.calls == 2
    grid = np.load(project_dir / "cache" / "meter_grid.npy")
    for i in range(5):
        same = np.array_equal(grid[i], old_grid[i])
        assert same is (i not in (2, 3))


def test_a_cache_without_stamps_matches_by_name_and_gets_them_next_write(proj, tmp_path):
    project_dir, _ = proj
    frames = photo_frames(tmp_path / "photos", 4)
    meter_frames(project_dir, frames, decoder=Stub())
    file = project_dir / "cache" / "frames.csv"
    old = [",".join(line.split(",")[:9]) for line in file.read_text().splitlines()]
    file.write_text("\n".join(old) + "\n", encoding="utf-8")
    assert "size" not in file.read_text()
    assert len(load_cache(project_dir)) == 4
    assert not compare_cache(project_dir, [f.path for f in frames]).changed
    stub = Stub()
    meter_frames(project_dir, frames, decoder=stub)
    assert stub.calls == 0
    assert [int(r["size"]) for r in csv_rows(project_dir)] == [1, 2, 3, 4]


def test_compare_cache_names_and_old_order(proj, tmp_path):
    project_dir, _ = proj
    folder = tmp_path / "photos"
    frames = photo_frames(folder, 5)
    assert not compare_cache(project_dir, [f.path for f in frames]).baseline
    meter_frames(project_dir, frames, decoder=Stub())
    (folder / "F001.ARW").unlink()
    (folder / "F004.ARW").write_bytes(b"new size")
    (folder / "F009.ARW").write_bytes(b"")
    (folder / "F010.ARW").write_bytes(b"")
    diff = compare_cache(project_dir, sorted(folder.glob("*.ARW")))
    assert diff.order == {i: f"F{i:03d}.ARW" for i in range(5)}
    assert diff.baseline and diff.changed
    assert sorted(diff.added) == ["F009.ARW", "F010.ARW"]
    assert diff.removed == ["F001.ARW"]
    assert diff.replaced == ["F004.ARW"]
    (project_dir / "cache" / "frames.csv").write_text("not,a,cache\n1,2\n")
    assert not compare_cache(project_dir, sorted(folder.glob("*.ARW"))).baseline


def test_same_stamp_window():
    from lapse.sequence_cache import same_stamp

    t = 10**18
    assert same_stamp((10, t), (10, t + 2_000_000_000))
    assert same_stamp((10, t + 2_000_000_000), (10, t))
    assert not same_stamp((10, t), (10, t + 2_000_000_001))
    assert not same_stamp((10, t), (11, t))
    assert same_stamp(None, (10, t)) and same_stamp((10, t), None) and same_stamp(None, None)
