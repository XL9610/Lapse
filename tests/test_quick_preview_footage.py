"""SEQ-AC22: the embedded preview of real ARWs is found and upright (footage, Windows)."""

import os
import time
from pathlib import Path

import pytest

from lapse.quick_preview import read_quick_preview
from tests.test_frames import SUBSETS

ROTATED_90 = (5, 6)  # LibRaw flip: 5 = 90 CCW, 6 = 90 CW


def _flip(path: Path) -> int:
    """The photo's own orientation as LibRaw reports it (not the code under test)."""
    import rawpy

    with rawpy.imread(str(path)) as raw:
        return int(raw.sizes.flip)


def _portrait_frame(folder: Path) -> Path:
    """First ARW in the subset whose own orientation says rotated 90 (portrait)."""
    lo, hi = SUBSETS["skytree_sunrise"][1:]
    for path in sorted(folder.glob("*.ARW"))[lo : hi + 1]:
        if _flip(path) in ROTATED_90:
            return path
    pytest.fail("no frame in the tree-sunrise subset is rotated 90")


@pytest.mark.footage
@pytest.mark.parametrize("name", list(SUBSETS))
def test_seq_ac22_real_arw_preview_upright(name):
    var, lo, _ = SUBSETS[name]
    folder = Path(os.environ[var])
    if name == "skytree_sunrise":
        path = _portrait_frame(folder)
    else:
        path = sorted(folder.glob("*.ARW"))[lo]
    flip = _flip(path)
    start = time.perf_counter()
    pic = read_quick_preview(path)
    print(f"{name} {path.name} flip {flip}: {time.perf_counter() - start:.3f} s")
    assert pic is not None, path
    h, w = pic.shape[:2]
    assert max(h, w) <= 1600
    if flip in ROTATED_90:
        assert h > w, (path, flip)
    else:
        assert w > h, (path, flip)
