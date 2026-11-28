"""SEQ-AC22: the embedded preview of real ARWs is found and upright (footage, Windows)."""

import os
import time
from pathlib import Path

import pytest

from lapse.core.frames import read_tags
from lapse.quick_preview import read_quick_preview
from tests.test_frames import SUBSETS


def _portrait_frame(folder: Path) -> Path:
    """First ARW in the subset whose own Orientation tag says rotated (portrait)."""
    lo, hi = SUBSETS["skytree_sunrise"][1:]
    files = sorted(folder.glob("*.ARW"))[lo : hi + 1]
    for path in files:
        if "Rotated" in read_tags(path).get("Image Orientation", ""):
            return path
    pytest.fail("no frame in the tree-sunrise subset has a rotated Orientation")


@pytest.mark.footage
@pytest.mark.parametrize("name", list(SUBSETS))
def test_seq_ac22_real_arw_preview_upright(name):
    var, lo, _ = SUBSETS[name]
    folder = Path(os.environ[var])
    if name == "skytree_sunrise":
        path = _portrait_frame(folder)
    else:
        path = sorted(folder.glob("*.ARW"))[lo]
    start = time.perf_counter()
    pic = read_quick_preview(path)
    print(f"{name} {path.name}: {time.perf_counter() - start:.3f} s")
    assert pic is not None, path
    h, w = pic.shape[:2]
    assert max(h, w) <= 1600
    if name == "skytree_sunrise":
        assert h > w, path
    else:
        assert w > h, path
