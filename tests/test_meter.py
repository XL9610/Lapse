"""SEQ-R3 metering: synthetic images (SEQ-AC5) and real ARWs against the fixture (SEQ-AC6)."""

import csv
import math
import os
from pathlib import Path

import numpy as np
import pytest

from lapse.core.meter import lum_ev, meter_frame


@pytest.mark.parametrize("shape", [(100, 150, 3), (1500, 2000, 3)])
def test_seq_ac5_constant_grey_is_minus_two(shape):
    assert lum_ev(np.full(shape, 0.25, np.float32)) == pytest.approx(-2.0, abs=1e-4)


@pytest.mark.parametrize("other", [1.0, 0.99, 0.0, 1e-6])
def test_seq_ac5_clipped_and_black_pixels_excluded(other):
    lin = np.full((100, 150, 3), 0.25, np.float32)
    lin[:, 75:] = other
    assert lum_ev(lin) == pytest.approx(-2.0, abs=1e-4)


@pytest.mark.parametrize("value", [0.0, 1.0])
def test_seq_ac5_no_kept_pixels_is_nan(value):
    assert math.isnan(lum_ev(np.full((100, 150, 3), value, np.float32)))


def test_seq_ac5_missing_file_is_nan(tmp_path):
    assert math.isnan(meter_frame(tmp_path / "missing.ARW"))


def test_seq_ac5_garbage_file_is_nan(tmp_path):
    path = tmp_path / "bad.ARW"
    path.write_bytes(os.urandom(4096))
    assert math.isnan(meter_frame(path))


@pytest.mark.footage
def test_seq_ac6_real_arw_matches_fixture(fixtures_dir):
    """SEQ-AC6: lum of the Fuji sunset subset (spec 92 §3) is within 0.005 EV of frames.csv."""
    folder = Path(os.environ["LAPSE_FOOTAGE_FUJI_SUNSET"])
    with open(fixtures_dir / "footage" / "fuji_sunset" / "frames.csv", encoding="utf-8") as f:
        rows = [row for row in csv.DictReader(f) if 500 <= int(row["index"]) <= 529]
    assert len(rows) == 30
    for row in rows:
        result = meter_frame(folder / row["file"])
        assert abs(result - float(row["lum_ev"])) <= 0.005, row["file"]
