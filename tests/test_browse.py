"""SEQ-AC9 browse image: one decode, 1600 px, quality 88, written through the guard."""

import math

import numpy as np
import pytest
from PIL import Image

from lapse import guard
from lapse.browse import make_browse
from lapse.core.meter import lum_ev

WB = [2.0, 1.0, 1.5, 1.0]


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


class Stub:
    def __init__(self, shape):
        rng = np.random.default_rng(1)
        self.lin = rng.uniform(0.05, 0.6, shape).astype(np.float32)
        self.calls = 0

    def __call__(self, path):
        self.calls += 1
        return self.lin, WB


@pytest.fixture
def dirs(tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    guard.init([footage])
    return footage, tmp_path / "project" / "cache" / "browse"


def test_seq_ac9_size_quality_single_decode(dirs, tmp_path):
    _, folder = dirs
    stub = Stub((1600, 2400, 3))
    lum = make_browse("a.ARW", folder / "a.jpg", WB, stub)
    assert stub.calls == 1
    assert lum == lum_ev(stub.lin)
    with Image.open(folder / "a.jpg") as im:
        assert im.size == (1600, 1067)
        ref = tmp_path / "ref.jpg"
        Image.new("RGB", (8, 8)).save(ref, quality=88)
        with Image.open(ref) as r:
            assert im.quantization == r.quantization


def test_seq_ac9_small_frame_not_upscaled(dirs):
    _, folder = dirs
    make_browse("a.ARW", folder / "a.jpg", WB, Stub((300, 400, 3)))
    with Image.open(folder / "a.jpg") as im:
        assert im.size == (400, 300)


def test_seq_ac9_decode_failure_is_nan_and_writes_nothing(dirs):
    _, folder = dirs

    def failing(path):
        raise RuntimeError("bad")

    assert math.isnan(make_browse("a.ARW", folder / "a.jpg", WB, failing))
    assert not (folder / "a.jpg").exists()


def test_seq_ac9_guard_not_initialised_does_not_write(tmp_path):
    target = tmp_path / "browse" / "a.jpg"
    with pytest.raises(PermissionError):
        make_browse("a.ARW", target, WB, Stub((100, 100, 3)))
    assert not target.exists()


def test_seq_ac9_footage_target_refused(dirs):
    footage, _ = dirs
    with pytest.raises(guard.FootageWriteError):
        make_browse("a.ARW", footage / "a.jpg", WB, Stub((100, 100, 3)))
    assert not (footage / "a.jpg").exists()
