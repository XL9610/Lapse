"""SEQ-AC17: the metering grid cache, `effective_lum` and `set_region` (SEQ-R9)."""

import math
import threading
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from lapse import guard
from lapse.core.frames import FrameMeta
from lapse.core.meter import meter_grid, region_lum
from lapse.project import create
from lapse.sequence_cache import (
    CACHE_FILE,
    GRID_FILE,
    PART_FILE,
    NeedsRemeter,
    effective_lum,
    load_cache,
    meter_frames,
    set_region,
)

TOP = (0.0, 0.0, 1.0, 0.5)


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


class Decoder:
    """Top half bright, bottom half dark; the level depends on the frame."""

    def __init__(self, portrait=False, odd_portrait=False):
        self.lock = threading.Lock()
        self.calls = 0
        self.portrait = portrait
        self.odd_portrait = odd_portrait

    def __call__(self, path):
        with self.lock:
            self.calls += 1
        n = int(Path(path).stem[1:])
        lin = np.full((96, 128, 3), 0.02 + 0.001 * n, np.float32)
        lin[:48] = 0.3 + 0.01 * (n % 5)
        if self.portrait or (self.odd_portrait and n == 3):
            lin = lin.transpose(1, 0, 2)
        return np.ascontiguousarray(lin), [2.0, 1.0, 1.5, 1.0]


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
    create(project_dir, footage)
    return project_dir


def whole(result, n):
    return [result.lum.get(i, math.nan) for i in range(n)]


def cache_bytes(project_dir):
    return (project_dir / CACHE_FILE).read_bytes()


def test_grid_is_written_through_the_guard_and_aligned_with_frames_csv(proj):
    frames = make_frames(10)
    decoder = Decoder()
    meter_frames(proj, frames, decoder=decoder)
    grid = np.load(proj / GRID_FILE)
    rows = cache_bytes(proj).decode().splitlines()[1:]
    assert decoder.calls == 10
    assert grid.shape == (10, 2, 32, 48) == (len(rows), 2, 32, 48)
    assert not (proj / "cache" / "meter_grid.npy.tmp").exists()
    guard.reset()
    with pytest.raises(PermissionError):
        meter_frames(proj, frames, decoder=decoder)


def test_set_replace_clear_never_decodes_and_restores_lum_bit_for_bit(proj):
    frames = make_frames(8)
    decoder = Decoder()
    result = meter_frames(proj, frames, decoder=decoder)
    base = whole(result, 8)
    csv_before = cache_bytes(proj)
    grid_before = (proj / GRID_FILE).read_bytes()
    first = set_region(proj, (0.0, 0.0, 1.0, 0.5))
    assert first == TOP
    on = effective_lum(proj, frames, base, first)
    second = set_region(proj, (0.0, 0.5, 1.0, 1.0))
    below = effective_lum(proj, frames, base, second)
    cleared = effective_lum(proj, frames, base, None)
    assert decoder.calls == 8
    assert cleared == base
    assert all(a > b + 1 for a, b in zip(on, below, strict=True))
    assert all(a != b for a, b in zip(on, base, strict=True))
    assert cache_bytes(proj) == csv_before and (proj / GRID_FILE).read_bytes() == grid_before
    # a second run with the grid complete decodes nothing and rewrites the same bytes
    again = meter_frames(proj, frames, decoder=decoder)
    assert decoder.calls == 8 and whole(again, 8) == base
    assert cache_bytes(proj) == csv_before and (proj / GRID_FILE).read_bytes() == grid_before


def test_effective_lum_is_region_lum_and_csv_keeps_whole_frame_values(proj):
    frames = make_frames(6)
    result = meter_frames(proj, frames, decoder=Decoder())
    base = whole(result, 6)
    grid = np.load(proj / GRID_FILE)
    got = effective_lum(proj, frames, base, TOP)
    assert got == [region_lum(grid[i], TOP) for i in range(6)]
    assert [load_cache(proj)[f.path.name] for f in frames] == base
    assert effective_lum(proj, frames, base, None) is not base
    # a frame with no csv row has NaN
    assert math.isnan(effective_lum(proj, make_frames(7), base + [math.nan], TOP)[6])


def old_project(proj, n=6):
    """Frames cached before the grid existed: csv and browse images, no grid file."""
    frames = make_frames(n)
    base = whole(meter_frames(proj, frames, decoder=Decoder()), n)
    guard.delete(proj / GRID_FILE)
    return frames, base


def test_old_project_is_not_decoded_on_reopen_and_cannot_set_a_region(proj):
    frames, base = old_project(proj)
    before = cache_bytes(proj)
    decoder = Decoder()
    again = meter_frames(proj, frames, decoder=decoder)
    assert decoder.calls == 0 and not (proj / GRID_FILE).exists()
    assert whole(again, 6) == base and cache_bytes(proj) == before
    with pytest.raises(NeedsRemeter, match="需要先重新测光") as stop:
        set_region(proj, TOP)
    assert "--remeter" in str(stop.value) and isinstance(stop.value, ValueError)
    with pytest.raises(NeedsRemeter, match="需要先重新测光"):
        effective_lum(proj, frames, base, TOP)
    assert cache_bytes(proj) == before and not (proj / GRID_FILE).exists()


def test_misaligned_grid_is_refused(proj):
    frames = make_frames(6)
    base = whole(meter_frames(proj, frames, decoder=Decoder()), 6)
    grid = np.load(proj / GRID_FILE)
    guard.save_npy(proj / GRID_FILE, grid[:5])
    with pytest.raises(NeedsRemeter, match="需要先重新测光"):
        effective_lum(proj, frames, base, TOP)
    guard.save_npy(proj / GRID_FILE, np.zeros((6, 2, 48, 32), np.float32))
    with pytest.raises(NeedsRemeter):  # a stored 48-column line does not exist in 32 columns
        effective_lum(proj, frames, base, (0.0, 0.0, 1 / 48 * 40, 0.5))
    (proj / GRID_FILE).write_bytes(b"not a grid")
    with pytest.raises(NeedsRemeter):
        set_region(proj, TOP)


def test_remeter_decodes_only_frames_without_a_grid_row_and_keeps_lum(proj):
    frames, base = old_project(proj)
    browse = {p.name: p.read_bytes() for p in (proj / "cache" / "browse").glob("*.jpg")}
    decoder = Decoder()
    result = meter_frames(proj, frames, decoder=decoder, remeter=True)
    assert decoder.calls == 6
    assert whole(result, 6) == base
    assert np.load(proj / GRID_FILE).shape == (6, 2, 32, 48)
    assert {p.name: p.read_bytes() for p in (proj / "cache" / "browse").glob("*.jpg")} == browse
    grid_bytes = (proj / GRID_FILE).read_bytes()
    decoder = Decoder()
    meter_frames(proj, frames, decoder=decoder, remeter=True)
    assert decoder.calls == 0 and (proj / GRID_FILE).read_bytes() == grid_bytes


def test_resumed_run_keeps_one_grid_row_per_csv_row(proj):
    frames = make_frames(12)
    state = {"n": 0}

    class Counting(Decoder):
        def __call__(self, path):
            state["n"] += 1
            return super().__call__(path)

    first = meter_frames(proj, frames, decoder=Counting(), cancelled=lambda: state["n"] >= 5)
    done = len(first.lum)
    assert 5 <= done < 12
    assert np.load(proj / GRID_FILE).shape[0] == done
    decoder = Decoder()
    second = meter_frames(proj, frames, decoder=decoder)
    assert len(second.lum) == 12 and decoder.calls == 12 - done
    grid = np.load(proj / GRID_FILE)
    assert grid.shape[0] == 12 == len(cache_bytes(proj).decode().splitlines()) - 1
    fresh = meter_grid(Decoder()("F007.ARW")[0])
    assert np.array_equal(grid[7], fresh)


def test_cache_hit_without_an_old_grid_row_leaves_no_grid(proj):
    frames = make_frames(8)
    meter_frames(proj, frames[:5], decoder=Decoder())
    csv_text = cache_bytes(proj)
    guard.delete(proj / GRID_FILE)
    decoder = Decoder()
    meter_frames(proj, frames, decoder=decoder)
    assert decoder.calls == 3  # only the new frames; the cached five are not decoded
    assert not (proj / GRID_FILE).exists()
    # a grid whose row count differs from frames.csv is not trusted either
    guard.save_npy(proj / GRID_FILE, np.zeros((3, 2, 32, 48), np.float32))
    guard.write_text(proj / CACHE_FILE, csv_text.decode())
    meter_frames(proj, frames[:5], decoder=Decoder())
    assert not (proj / GRID_FILE).exists()


def test_mixed_orientation_gets_a_zero_row_and_nan_region_lum(proj):
    frames = make_frames(6)
    result = meter_frames(proj, frames, decoder=Decoder(odd_portrait=True))
    grid = np.load(proj / GRID_FILE)
    assert grid.shape == (6, 2, 32, 48)
    assert not grid[3].any()
    got = effective_lum(proj, frames, whole(result, 6), TOP)
    assert math.isnan(got[3]) and not any(math.isnan(v) for v in got[:3])


def test_portrait_sequence_has_a_48_by_32_grid(proj):
    frames = make_frames(4)
    meter_frames(proj, frames, decoder=Decoder(portrait=True))
    assert np.load(proj / GRID_FILE).shape == (4, 2, 48, 32)


def test_failed_decode_has_a_zero_row(proj):
    def bad(path):
        raise RuntimeError("bad")

    meter_frames(proj, make_frames(3), decoder=bad)
    grid = np.load(proj / GRID_FILE)
    assert grid.shape == (3, 2, 32, 48) and not grid.any()


def test_reopening_a_complete_project_does_not_rewrite_the_grid(proj, monkeypatch):
    frames = make_frames(6)
    meter_frames(proj, frames, decoder=Decoder())
    before = (proj / GRID_FILE).stat().st_mtime_ns
    saved = []
    real = guard.save_npy
    monkeypatch.setattr(
        "lapse.sequence_cache.save_npy", lambda *a, **k: saved.append(a) or real(*a, **k)
    )
    decoder = Decoder()
    meter_frames(proj, frames, decoder=decoder)
    assert decoder.calls == 0 and not saved
    assert (proj / GRID_FILE).stat().st_mtime_ns == before
    meter_frames(proj, make_frames(7), decoder=decoder)  # a new frame is a change
    # the grid and the camera white balance record (SEQ-R14) are each written once
    assert sorted(Path(a[0]).name for a in saved) == ["camera_wb.npy.tmp", "meter_grid.npy.tmp"]
    assert decoder.calls == 1


def test_grid_is_float32_and_a_float64_file_needs_a_remeter(proj):
    frames = make_frames(4)
    base = whole(meter_frames(proj, frames, decoder=Decoder()), 4)
    grid = np.load(proj / GRID_FILE)
    assert grid.dtype == np.float32
    guard.save_npy(proj / GRID_FILE, grid.astype(np.float64))
    with pytest.raises(NeedsRemeter, match="需要先重新测光"):
        set_region(proj, TOP)
    with pytest.raises(NeedsRemeter, match="需要先重新测光"):
        effective_lum(proj, frames, base, TOP)
    decoder = Decoder()  # a normal run does not trust it either, and --remeter makes it again
    meter_frames(proj, frames, decoder=decoder, remeter=True)
    assert decoder.calls == 4 and np.load(proj / GRID_FILE).dtype == np.float32


def test_cancelled_remeter_keeps_the_decoded_grids_and_the_next_one_resumes(proj):
    frames, base = old_project(proj, 12)
    state = {"n": 0}

    class Counting(Decoder):
        def __call__(self, path):
            state["n"] += 1
            return super().__call__(path)

    meter_frames(proj, frames, decoder=Counting(), cancelled=lambda: state["n"] >= 5, remeter=True)
    done = state["n"]
    assert 5 <= done < 12
    # no file claims the frames that were not decoded
    assert not (proj / GRID_FILE).exists()
    with pytest.raises(NeedsRemeter):
        set_region(proj, TOP)
    assert len(load_cache(proj)) == 12 and not (proj / "cache" / "meter_grid_part.npy.tmp").exists()
    decoder = Decoder()
    result = meter_frames(proj, frames, decoder=decoder, remeter=True)
    assert decoder.calls == 12 - done and whole(result, 12) == base
    grid = np.load(proj / GRID_FILE)
    assert grid.shape == (12, 2, 32, 48)
    assert all(
        np.array_equal(grid[i], meter_grid(Decoder()(f.path)[0])) for i, f in enumerate(frames)
    )
    assert not (proj / "cache" / "meter_grid_part.npy").exists()
    guard.reset()  # partial progress is written through the guard
    with pytest.raises(PermissionError):
        meter_frames(proj, frames, decoder=Decoder(), remeter=True, cancelled=lambda: True)


def test_failed_remeter_leaves_no_grid_with_rows_for_undecoded_frames(proj):
    frames, _ = old_project(proj, 6)
    state = {"n": 0}

    class Boom(Decoder):
        def __call__(self, path):
            state["n"] += 1
            if state["n"] > 3:
                raise MemoryError("boom")
            return super().__call__(path)

    meter_frames(proj, frames, decoder=Boom(), remeter=True)  # decode errors become NaN rows
    # a failed decode is a zero row, so the grid is complete and has a row for every cached frame
    rows = np.load(proj / GRID_FILE)
    assert rows.shape[0] == len(cache_bytes(proj).decode().splitlines()) - 1 == 6
    assert not rows[3:].any() and rows[:3].any()


def test_empty_grid_files_mean_needs_remeter_and_no_partial_grid(proj):
    frames, base = old_project(proj)
    meter_frames(proj, frames, decoder=Decoder(), remeter=True)
    for name in (GRID_FILE, PART_FILE):
        (proj / name).write_bytes(b"")
    with pytest.raises(NeedsRemeter, match="需要先重新测光"):
        set_region(proj, TOP)
    again = meter_frames(proj, frames, decoder=Decoder())
    assert whole(again, 6) == base and not (proj / GRID_FILE).exists()
