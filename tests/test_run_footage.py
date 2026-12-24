"""WF-AC7: the headless `run` on the skytree sunrise clip with the real decoder and LightCraft.

Run it with `uv run pytest tests/test_run_footage.py -s`; it needs `LAPSE_FOOTAGE_SKYTREE_SUNRISE`
and `LAPSE_LIGHTCRAFT_CLI` (spec 92 §1) and is skipped without them.
"""

import os
from pathlib import Path

import pytest

from lapse.core.visual import DEFAULT_THRESHOLD
from lapse.core.workflow import Status
from lapse.headless import RunOptions, run_headless
from lapse.project import open_project
from tests.footage_rules import deflicker_problems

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
    # by the rule, not by a number: with the fixed profile this clip's top score can be under the
    # threshold (0.0375 against 0.04) and step 6 is then correctly "not needed"
    status = open_project(options.project).project.workflow.status(6)
    assert (
        deflicker_problems(
            before.score,
            after.score,
            result.deflicker_ran,
            status is Status.NOT_NEEDED,
            DEFAULT_THRESHOLD,
        )
        == []
    )
