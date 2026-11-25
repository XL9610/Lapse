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


def ui_ac11() -> Path:
    """Open the shell with a sample state of all six step states and save a PNG of the window."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow
    from lapse.ui_state import STEP_NAMES

    words = ("可用", "运行中", "已完成", "过期", "不需要", "未配置", "可用")
    steps = [
        {
            "step": n,
            "name": STEP_NAMES[n - 1],
            "state": word,
            "detail": "未配置：LAPSE_LIGHTCRAFT_CLI、LAPSE_LIGHTCRAFT_APP"
            if word == "未配置"
            else "",
        }
        for n, word in enumerate(words, start=1)
    ]
    app = QApplication.instance() or QApplication(sys.argv[:1])
    window = MainWindow()
    window.state_changed.emit({"project": None, "steps": steps})
    window.show()
    out = Path(tempfile.mkdtemp(prefix="lapse-ui-ac11-")) / "shell.png"

    def grab() -> None:
        window.grab().save(str(out))
        window.close()

    window.view.loadFinished.connect(lambda ok: QTimer.singleShot(1500, grab))
    app.exec()
    return out


RECIPES["UI-AC11"] = ui_ac11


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
