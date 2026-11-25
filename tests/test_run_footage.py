"""WF-AC7: the headless `run` on the skytree sunrise clip with the real decoder and LightCraft.

Run it with `uv run pytest tests/test_run_footage.py -s`; it needs `LAPSE_FOOTAGE_SKYTREE_SUNRISE`
and `LAPSE_LIGHTCRAFT_CLI` (spec 92 §1) and is skipped without them.
"""

import os
from pathlib import Path

import pytest

from lapse.headless import RunOptions, run_headless

pytestmark = [pytest.mark.footage, pytest.mark.lightcraft]


def test_skytree_sunrise_full_run(tmp_path):
    options = RunOptions(
        footage=Path(os.environ["LAPSE_FOOTAGE_SKYTREE_SUNRISE"]).resolve(),
        project=tmp_path / "project",
        output=tmp_path / "skytree.mp4",
    )
    result = run_headless(options)
    before, after = result.top_before, result.top_after
    print(f"suggested clip range: {result.suggested_range}")
    print(f"top score before deflicker: {before.score:.4f} at frame {before.frame}")
    print(f"top score after deflicker: {after.score:.4f} at frame {after.frame}")
    assert options.output.is_file()
    assert result.suggested_range == (0, 297)
    assert result.deflicker_ran
    assert after.score <= before.score / 2
