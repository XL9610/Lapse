"""SEQ-AC18: on real ARWs the whole-frame region of the grid equals the SEQ-R3 `lum`.

Run it with `uv run pytest tests/test_meter_grid_footage.py -m footage -s`; it needs the three
`LAPSE_FOOTAGE_*` folders (spec 92 §1) and is skipped without them.
"""

import csv
import os

import pytest

from lapse.core.meter import decode_frame, lum_ev, meter_grid, region_lum
from tests.test_frames import SUBSETS

pytestmark = pytest.mark.footage


@pytest.mark.parametrize("name", list(SUBSETS))
def test_seq_ac18_whole_frame_region_matches_lum(fixtures_dir, name):
    variable, lo, hi = SUBSETS[name]
    folder = os.environ[variable]
    with open(fixtures_dir / "footage" / name / "frames.csv", encoding="utf-8") as f:
        files = [row["file"] for row in csv.DictReader(f) if lo <= int(row["index"]) <= hi]
    assert len(files) == 30
    worst = 0.0
    for file in files:
        lin, _ = decode_frame(os.path.join(folder, file))
        whole = lum_ev(lin)
        from_grid = region_lum(meter_grid(lin), (0, 0, 1, 1))
        worst = max(worst, abs(from_grid - whole))
        assert from_grid == pytest.approx(whole, abs=0.002), file
    print(f"{name}: largest difference {worst:.6f} EV")
