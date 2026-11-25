"""Produce the artifact for one [人工] acceptance item (spec/00-overview.md §6 rule 3).

    uv run python tools/review.py <acceptance id> [--crop x,y,w,h]     e.g. VIS-AC7

`--crop` is the region of the rendered frame, in pixels, that a comparison recipe also writes at
native size (TR-AC7); the recipe has a default centre region.

Run on Windows after `gh pr checkout <PR>`. Each ticket that owns a [人工]
item registers a function in RECIPES that writes its video or screenshot and
returns the output path.
"""

import argparse
import inspect
import math
import os
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

RECIPES: dict[str, Callable[..., Path]] = {}

CropRegion = tuple[int, int, int, int]
DEFAULT_CROP_SIZE = (960, 540)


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


def _default_crop(size: tuple[int, int]) -> CropRegion:
    """The centre region of a frame of `size`, at most `DEFAULT_CROP_SIZE`."""
    w, h = min(DEFAULT_CROP_SIZE[0], size[0]), min(DEFAULT_CROP_SIZE[1], size[1])
    return (size[0] - w) // 2, (size[1] - h) // 2, w, h


def tr_ac7(crop: CropRegion | None = None) -> Path:
    """Render the Fuji sunset footage with level off and on (100%) and compare them (TR-AC7)."""
    from PIL import Image

    from lapse.env import load_env_local
    from lapse.export import encode_comparison
    from lapse.guard import make_dir
    from lapse.headless import RunOptions, run_headless
    from lapse.project import open_project

    load_env_local()
    footage = os.environ.get("LAPSE_FOOTAGE_FUJI_SUNSET")
    if not footage:
        raise SystemExit("TR-AC7 needs LAPSE_FOOTAGE_FUJI_SUNSET (set it in .env.local)")
    work = Path(tempfile.mkdtemp(prefix="lapse-tr-ac7-"))
    versions = []
    fps = 0
    for name, level in (("修正前", 0), ("修正后", 100)):
        project_dir = work / f"level-{level}"
        options = RunOptions(
            footage=Path(footage).resolve(),
            project=project_dir,
            output=work / f"level-{level}.mp4",
            level=level,
            deflicker="off",
        )
        run_headless(options)
        fps = open_project(project_dir).project.export.fps
        frames = sorted(
            p for p in (project_dir / "render").glob("*.jpg") if not p.name.endswith(".part.jpg")
        )
        versions.append((name, frames))
    if crop is None:
        with Image.open(fp=versions[0][1][0]) as first:
            crop = _default_crop(first.size)
    out_dir = work / "comparison"
    make_dir(out_dir)
    for key, path in encode_comparison(versions, fps=fps, out_dir=out_dir, crop=crop).items():
        print(f"TR-AC7 {key}: {path}")
    return out_dir


RECIPES["TR-AC7"] = tr_ac7


def _crop(text: str) -> CropRegion:
    try:
        x, y, w, h = (int(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not x,y,w,h") from None
    return x, y, w, h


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
            "detail": "LAPSE_LIGHTCRAFT_CLI、LAPSE_LIGHTCRAFT_APP" if word == "未配置" else "",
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
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="review.py", add_help=False)
    parser.add_argument("key")
    parser.add_argument("--crop", type=_crop)
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        print(__doc__)
        return 2
    key = args.key.upper()
    recipe = RECIPES.get(key)
    if recipe is None:
        known = ", ".join(sorted(RECIPES)) or "none yet"
        print(f"No review recipe for {key}. Registered: {known}.")
        return 1
    kwargs = {}
    if args.crop is not None:
        if "crop" not in inspect.signature(recipe).parameters:
            print(f"{key} takes no --crop.")
            return 2
        kwargs["crop"] = args.crop
    print(f"{key}: {recipe(**kwargs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
