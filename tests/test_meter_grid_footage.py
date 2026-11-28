"""SEQ-AC18: on real ARWs the whole-frame region of the grid equals the SEQ-R3 `lum`.

Run it with `uv run pytest tests/test_meter_grid_footage.py -m footage -s`; it needs the three
`LAPSE_FOOTAGE_*` folders (spec 92 §1) and is skipped without them.
"""

import os

import pytest

from lapse.core.meter import decode_frame, lum_ev, meter_grid, region_lum

pytestmark = pytest.mark.footage

SETS = ("LAPSE_FOOTAGE_FUJI_SUNSET", "LAPSE_FOOTAGE_SKYTREE_SUNRISE", "LAPSE_FOOTAGE_FUJI_MOONSET")


@pytest.mark.parametrize("variable", SETS)
def test_seq_ac18_whole_frame_region_matches_lum(variable):
    folder = os.environ[variable]
    names = sorted(n for n in os.listdir(folder) if n.upper().endswith(".ARW"))
    assert len(names) >= 30
    worst = 0.0
    for name in names[:30]:
        lin, _ = decode_frame(os.path.join(folder, name))
        whole = lum_ev(lin)
        from_grid = region_lum(meter_grid(lin), (0, 0, 1, 1))
        worst = max(worst, abs(from_grid - whole))
        assert from_grid == pytest.approx(whole, abs=0.002), name
    print(f"{variable}: largest difference {worst:.6f} EV")
