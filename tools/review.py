"""Produce the artifact for one [人工] acceptance item (spec/00-overview.md §6 rule 3).

    uv run python tools/review.py <acceptance id>     e.g. VIS-AC7

Run on Windows after `gh pr checkout <PR>`. Each ticket that owns a [人工]
item registers a function in RECIPES that writes its video or screenshot and
returns the output path.
"""

import math
import os
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

RECIPES: dict[str, Callable[[], Path]] = {}


def seq_ac7() -> Path:
    """Meter and render browse images of the Fuji sunset footage with 4 workers; print the time."""
    from lapse import project
    from lapse.core.frames import load_folder
    from lapse.env import load_env_local
    from lapse.sequence_cache import meter_frames

    load_env_local()
    footage = os.environ.get("LAPSE_FOOTAGE_FUJI_SUNSET")
    if not footage:
        raise SystemExit("SEQ-AC7 needs LAPSE_FOOTAGE_FUJI_SUNSET (set it in .env.local)")
    project_dir = Path(tempfile.mkdtemp(prefix="lapse-seq-ac7-")) / "project"
    project.create(project_dir, Path(footage))
    start = time.perf_counter()
    frames = load_folder(footage).frames
    result = meter_frames(project_dir, frames)
    elapsed = time.perf_counter() - start
    failed = sum(1 for v in result.lum.values() if math.isnan(v))
    print(f"SEQ-AC7 elapsed: {elapsed:.1f} s, {len(frames)} frames, {failed} decode failures")
    return project_dir


RECIPES["SEQ-AC7"] = seq_ac7


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    key = argv[0].upper()
    recipe = RECIPES.get(key)
    if recipe is None:
        known = ", ".join(sorted(RECIPES)) or "none yet"
        print(f"No review recipe for {key}. Registered: {known}.")
        return 1
    print(f"{key}: {recipe()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
