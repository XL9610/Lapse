"""SEQ-AC26: the camera white balance record `cache/camera_wb.npy` (SEQ-R14); LC-AC16: the pure
jump detection of LC-R14."""

import math
import threading
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from lapse import guard
from lapse.core.frames import FrameMeta
from lapse.core.wb_jumps import WB_JUMP_THRESHOLD, WbJump, find_wb_jumps
from lapse.project import create
from lapse.sequence_cache import (
    BROWSE_DIR,
    WB_FILE,
    camera_wb_rows,
    load_cache,
    meter_frames,
)

NONE_FRAME = 3


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


def wb_of(i):
    return [2.0 + 0.01 * i, 1.0, 1.5 + 0.02 * i, 1.0]


class Decoder:
    """Every frame has its own white balance, the frame `NONE_FRAME` has none."""

    def __init__(self):
        self.lock = threading.Lock()
        self.paths = []

    def __call__(self, path):
        with self.lock:
            self.paths.append(Path(path).name)
        n = int(Path(path).stem[1:])
        wb = None if n == NONE_FRAME else wb_of(n)
        return np.full((8, 8, 3), 0.1 + 0.01 * (n % 5), np.float32), wb


def make_frames(numbers):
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
        for i in numbers
    ]


@pytest.fixture
def project_dir(tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    folder = tmp_path / "project"
    create(folder, footage)
    return folder


def stored(folder):
    return np.load(folder / WB_FILE)


def csv_names(folder):
    return list(load_cache(folder))


def test_rows_follow_the_decoder_one_decode_each(project_dir):
    decoder = Decoder()
    frames = make_frames(range(12))
    meter_frames(project_dir, frames, decoder=decoder)
    assert sorted(decoder.paths) == [f.path.name for f in frames]
    wb = stored(project_dir)
    assert wb.dtype == np.float64 and wb.shape == (12, 3)
    assert len(csv_names(project_dir)) == len(wb)
    for i in range(12):
        if i == NONE_FRAME:
            assert np.isnan(wb[i]).all()
        else:
            assert wb[i].tolist() == wb_of(i)[:3]


def test_a_second_run_decodes_nothing_and_keeps_the_file(project_dir):
    frames = make_frames(range(12))
    meter_frames(project_dir, frames, decoder=Decoder())
    before = (project_dir / WB_FILE).read_bytes()
    again = Decoder()
    meter_frames(project_dir, frames, decoder=again)
    # a frame with no white balance still has its lum, so it is cached too
    assert again.paths == []
    assert (project_dir / WB_FILE).read_bytes() == before


def test_added_and_removed_photos_update_the_rows(project_dir):
    first = make_frames(range(12))
    meter_frames(project_dir, first, decoder=Decoder())
    later = make_frames([n for n in range(14) if n != 5])
    decoder = Decoder()
    meter_frames(project_dir, later, decoder=decoder)
    assert sorted(decoder.paths) == ["F012.ARW", "F013.ARW"]
    wb = stored(project_dir)
    names = csv_names(project_dir)
    assert names == [f.path.name for f in later]
    for name, row in zip(names, wb, strict=True):
        n = int(name[1:4])
        if n == NONE_FRAME:
            assert np.isnan(row).all()
        else:
            assert row.tolist() == wb_of(n)[:3]


def test_a_deleted_file_is_not_made_again_but_remeter_fills_it(project_dir):
    frames = make_frames(range(12))
    meter_frames(project_dir, frames, decoder=Decoder())
    expected = (project_dir / WB_FILE).read_bytes()
    browse = {
        p: (p.stat().st_mtime_ns, p.read_bytes()) for p in (project_dir / BROWSE_DIR).glob("*")
    }
    assert len(browse) == 12
    (project_dir / WB_FILE).unlink()

    plain = Decoder()
    meter_frames(project_dir, frames, decoder=plain)
    assert plain.paths == [] and not (project_dir / WB_FILE).exists()
    assert camera_wb_rows(project_dir, frames) is None

    remeter = Decoder()
    meter_frames(project_dir, frames, decoder=remeter, remeter=True)
    assert sorted(remeter.paths) == [f.path.name for f in frames]  # one decode: grid and record
    assert (project_dir / WB_FILE).read_bytes() == expected
    assert {
        p: (p.stat().st_mtime_ns, p.read_bytes()) for p in (project_dir / BROWSE_DIR).glob("*")
    } == browse
    rows = camera_wb_rows(project_dir, frames)
    assert rows is not None and rows[NONE_FRAME] is None and rows[4].tolist() == wb_of(4)[:3]


def test_a_cancelled_run_never_leaves_rows_that_do_not_match(project_dir):
    first = make_frames(range(6))
    meter_frames(project_dir, first, decoder=Decoder())
    (project_dir / WB_FILE).unlink()  # an older project: rows missing for the cached frames
    seen = []

    def cancelled():
        seen.append(1)
        return len(seen) > 4

    meter_frames(project_dir, make_frames(range(30)), decoder=Decoder(), cancelled=cancelled)
    names = csv_names(project_dir)
    if (project_dir / WB_FILE).exists():
        assert len(stored(project_dir)) == len(names)
    else:
        assert camera_wb_rows(project_dir, make_frames(range(30))) is None


def test_a_misaligned_file_is_replaced_not_kept(project_dir):
    frames = make_frames(range(12))
    meter_frames(project_dir, frames, decoder=Decoder())
    np.save(project_dir / WB_FILE, np.zeros((5, 3)))
    assert camera_wb_rows(project_dir, frames) is None
    meter_frames(project_dir, frames, decoder=Decoder())
    assert not (project_dir / WB_FILE).exists()  # a normal run does not decode for it


def test_the_record_does_not_change_lum(project_dir, tmp_path):
    frames = make_frames(range(12))
    result = meter_frames(project_dir, frames, decoder=Decoder())
    other = tmp_path / "other"
    create(other, tmp_path / "footage")
    plain = meter_frames(other, frames, decoder=lambda p: (Decoder()(p)[0], None))
    assert result.lum == plain.lum


def c_to_wb(c):
    return [2.0**c, 1.0, 1.0, 1.0]


def sequence(changes, count, jitter=0.0):
    c, out = 0.5, []
    for i in range(count):
        c += changes.get(i, 0.0)
        out.append(c_to_wb(c + (jitter if i % 2 else -jitter)))
    return out


def test_constant_sequence_has_no_jump():
    wbs = sequence({}, 50)
    assert find_wb_jumps(range(50), wbs) == []


def test_small_adjacent_differences_are_no_jump():
    wbs = [c_to_wb(0.0014 * (i % 2)) for i in range(40)]
    assert find_wb_jumps(range(40), wbs) == []


def test_three_changes_two_jumps():
    changes = {17: -0.1368, 214: 0.0199, 236: -0.0489}
    wbs = sequence(changes, 278, jitter=0.0008)
    jumps = find_wb_jumps(range(278), wbs)
    assert [j.frame for j in jumps] == [17, 236]
    assert jumps[0].delta == pytest.approx(-0.1368, abs=0.002)
    assert jumps[1].delta == pytest.approx(-0.0489, abs=0.002)


def test_a_missing_frame_before_a_jump_compares_with_the_earlier_one():
    wbs = sequence({5: -0.1}, 10)
    wbs[4] = None
    wbs[3] = [math.nan] * 3
    jumps = find_wb_jumps(range(10), wbs)
    assert jumps == [WbJump(5, pytest.approx(-0.1))]


def test_fewer_than_two_recorded_frames_give_none():
    assert find_wb_jumps([0, 1, 2], [None, c_to_wb(0.0), None]) == []
    assert find_wb_jumps([], []) == []
    assert WB_JUMP_THRESHOLD == 0.03


def test_zero_multipliers_count_as_missing():
    wbs = [c_to_wb(0.0), [0.0, 1.0, 0.0], c_to_wb(0.0)]
    assert find_wb_jumps(range(3), wbs) == []


def test_lc_ac18_is_registered_and_names_a_missing_variable(monkeypatch):
    import importlib.util

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("review_lc_ac18", root / "tools" / "review.py")
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    assert review.RECIPES["LC-AC18"] is review.lc_ac18
    monkeypatch.delenv("LAPSE_LIGHTCRAFT_CLI", raising=False)
    monkeypatch.setattr("lapse.env.load_env_local", lambda *a, **k: None)
    with pytest.raises(SystemExit, match="LAPSE_LIGHTCRAFT_CLI"):
        review.lc_ac18()
