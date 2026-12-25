"""Produce the artifact for one [人工] acceptance item (spec/00-overview.md §6 rule 3).

    uv run python tools/review.py <acceptance id> [--crop x,y,w,h] [--project DIR] [--frames a,b]
        [--region x0,y0,x1,y1] [--after] [--plan]

e.g. VIS-AC7.

`--crop` is the region of the rendered frame, in pixels, that a comparison recipe also writes at
native size (TR-AC7, VIS-AC7); the recipe has a default region. `--project` is a project folder
that VIS-AC7 and VIS-AC8 reuse (cached metering, previews, renders) and write their `comparison`
folder into. VIS-AC8 writes the full-clip (positions 0 to 297) 去闪前 / 去闪后 video to
`comparison/vis-ac8/comparison.mp4`.
TR-AC13 needs `--project` (a graded project with at least three keyframes, steps 1 to 3 done) and
writes the full-clip 直线 / 平滑 side-by-side video to `comparison/tr-ac13/` in a temp folder.
SEQ-AC19 needs `--project` (a metered project with steps 1 to 3 done, from fuji sunset) and
writes the full-clip 整帧 / 参考区域 side-by-side video to `comparison/seq-ac19/` in a temp folder;
`--region x0,y0,x1,y1` is its sky box (normalised, default 0,0,1,0.5, a placeholder to override).
Close the project in the Lapse UI first: the recipe runs steps 4 and 5 on it.
VIS-AC14 reads a finished project (`--project` required) and writes `comparison/vis-ac14.csv`;
`--frames first,last` is its inclusive position range (default 225,297).
LC-AC37, LC-AC38 and LC-AC39 (Windows, LAPSE_LIGHTCRAFT_CLI and the three footage variables of
spec 92) measure the fixed camera profile on the 30 frame subsets (LC-AC37: rendering from the
library equals `render`; LC-AC38: the profile is applied, sources, times, library sizes; LC-AC39:
the numbers of the problem frames, with the profile on and off). `--plan` prints what each would do
and writes nothing. They write their JSON into a temp folder, never into a footage folder.
LC-AC42 prepares the check that LightCraft does not scan the photo folder's `.lapse` (Windows,
LAPSE_FOOTAGE_SKYTREE_SUNRISE): it lists the footage folder into `before.txt`, creates `.lapse` with
a few JPEGs and three keyframes inside the clip range, and prints the steps (first
`lapse run ... --to 2`, then LightCraft); `--after` writes `after.txt` and
prints the differences outside `.lapse`. It starts no LightCraft.
LC-AC6 (LAPSE_FOOTAGE_FUJI_SUNSET) and LC-AC9 (LAPSE_FOOTAGE_SKYTREE_SUNRISE) work like LC-AC42:
without `--after` they list the footage folder into `before.txt`, make `.lapse` with three
keyframes and print the steps (steps 3 and 4 in the window, LightCraft by hand); `--after` writes
`after.txt` and prints the differences outside `.lapse` and every `.xmp` there that is new or
changed. They start no LightCraft. LC-AC6 also checks the recovery of an already affected project:
when `.lapse` already holds `lightcraft-library` and no `base.json` (the first frame was imported
by an older step 3), it keeps that project, lists the footage and prints the recovery steps (record
`develop.get` of the keyframes, press step 4, expect `base.json` and no `lightcraft-base-tmp`).
LC-AC15 (Windows, LAPSE_LIGHTCRAFT_CLI, LAPSE_FOOTAGE_SKYTREE_SUNRISE) copies two ARW files into a
temp photo folder, imports them into a temp library, rates them 4 and then 0 with
`lightcraft.rate_keyframes`, prints the `catalog.query` ratings each time and whether the photo
folder (file list, sizes, mtimes, XMP) changed; it starts no LightCraft window and exits 1 on any
mismatch.
LC-AC5 (Windows, LAPSE_LIGHTCRAFT_CLI, LAPSE_FOOTAGE_SKYTREE_SUNRISE, LAPSE_FOOTAGE_FUJI_SUNSET,
LAPSE_FOOTAGE_FUJI_MOONSET) takes the first and last suggested key frame of each set, reads back
its white balance, renders it at 480 px as "asShot" and as "custom" with the read-back temp and
tint, and prints and writes (a CSV in a temp folder) log2(R/G) and log2(B/G) of the mean linear
channels, overexposed pixels left out; PASS when both differences are under 0.01. It writes nothing
into a footage folder.
LC-AC18 (Windows, LAPSE_LIGHTCRAFT_CLI, LAPSE_FOOTAGE_FUJI_MOONSET) runs steps 1 to 4 on the Fuji
moonset in a temp project and prints the text output and the summary's `wb_jumps`; PASS when the
suggested range is 244-521 and there are 2 jumps, at frames 261 and 480, with `delta` about -0.137
and -0.049. It writes `lc-ac18.json` in the temp folder and nothing into a footage folder.
LC-AC21 (Windows, LAPSE_LIGHTCRAFT_CLI, LAPSE_FOOTAGE_FUJI_MOONSET) runs steps 1 to 4 with
`wb_compensate` on the Fuji moonset in a temp project, runs step 5 on its own (it writes the
per-frame settings), then renders frames f-1, f and f+1 of each place at 960 px with the settings
files of the project and prints the step at the place and the following one; PASS when
`wb_compensation` has 3 items at frames 261, 458 and 480, all applied, the step at each place
exceeds the following step by at most 0.015 on rg and bg, the key frames' temperature and tint in
`frames.csv` equal those of step 4 re-run without the option, and the footage folder is
unchanged. It writes `lc-ac21.json` in the temp folder and nothing into a footage folder.
KF-AC4 opens the panel on the Fuji sunset footage (LAPSE_FOOTAGE_FUJI_SUNSET, step 1 done) and
writes PNGs before, after adding and after removing a key frame on one frame.
EXP-AC6 (Windows, LightCraft, LAPSE_FOOTAGE_FUJI_SUNSET) runs steps 1 to 6 on the Fuji sunset in a
temp project, then exports step 7 at 4K through `run_headless` (the export sequence of the dialog)
and prints the render time of step 7, the size of `render/` and the MP4 path; a person plays the
MP4 in Windows Media Player and on an iPhone and compares the colours with the Lapse monitor.
EXP-AC5 (Windows, LAPSE_FOOTAGE_FUJI_SUNSET, no LightCraft) runs step 1 with the clip range 0 to 29
on the Fuji sunset in a temp project, then exports step 7 with the fallback engine at 1080p and
prints the MP4 path, the size of `render/`, the pixel size of the first and last frame, the frame
count, a border check per side (each outermost 8 px strip against the 8 px strip just inside it;
FAIL when a strip is much darker than its neighbour, a black border; a dark picture edge with no
such jump passes) and the largest brightness step in EV between neighbouring frames (PASS when
at most 0.02).
UI-AC20 builds a temp photo root of empty `.ARW` folders and opens the window on it (the load part
uses the owner's own footage); first it writes PNGs of the mid-import monitor and of the finished
import (detection text, status line, range choice) at 1600x1000 and 1440x900 into a temp folder.
UI-AC28 (Windows, LightCraft installed) writes PNGs of the settings page (everything found, nothing
found, wrong version, a file that is not LightCraft, the page later) in both languages at 1600x1000
and 1440x900 into a temp folder, then starts the window as on a computer without `.env.local`: no
variable set and an empty temp home folder, so the owner's own settings are not used or changed.
UI-AC11, UI-AC16, UI-AC15, UI-AC2 and UI-R13 open the control panel and write PNGs of it into a
temp folder; UI-AC11 also writes the export dialog (stale steps, ready, output refused, and
exporting, done, failed and cancelled at both window sizes, a chain running and stopped at a step,
and the 清理中间帧 key offered and cleaned).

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

# the repository's own `lapse`, not one installed elsewhere that another interpreter would find
ROOT = str(Path(__file__).resolve().parent.parent)
if sys.path[:1] != [ROOT]:
    sys.path.insert(0, ROOT)

RECIPES: dict[str, Callable[..., Path]] = {}


def _run_in_project(options, **kwargs):
    """`run_headless` with the project folder made first: the run asks LightCraft for its version
    with the folder as working directory, which fails while it does not exist (a version recorded
    as unknown, and a later step 5 refused for the change). `lapse run`, the window and MCP take
    the project lock first, which creates it. The guard is set to the footage folder first, as the
    run does itself a moment later, so a recipe that had not set it up (TR-AC7) can write."""
    from lapse import guard
    from lapse.headless import run_headless

    guard.init([options.footage])  # as the run does first (`project.create`/`open_project`)
    guard.make_dir(options.project, parents=True, exist_ok=True)
    return run_headless(options, **kwargs)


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
    from lapse.headless import RunOptions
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
        _run_in_project(options)
        fps = open_project(project_dir).project.export.fps
        frames = sorted(
            p for p in (project_dir / "preview").glob("*.jpg") if not p.name.endswith(".part.jpg")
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


def tr_ac13(crop: CropRegion | None = None, project: Path | None = None) -> Path:
    """Render a graded project with the linear and the smooth curve and compare them (TR-AC13).

    Steps 4 and 5 run once per curve; the compared frames are the long-edge-960 `preview/` frames
    each run rendered, copied out before the next run. Step 7 and `render/` are not touched.
    """
    from PIL import Image

    from lapse import guard
    from lapse import project as project_store
    from lapse.core.workflow import Change, Status
    from lapse.env import load_env_local
    from lapse.export import encode_comparison
    from lapse.headless import RunOptions

    load_env_local()
    footage = os.environ.get("LAPSE_FOOTAGE_FUJI_SUNSET")
    if not footage:
        raise SystemExit("TR-AC13 needs LAPSE_FOOTAGE_FUJI_SUNSET (set it in .env.local)")
    if project is None:
        raise SystemExit("TR-AC13 needs --project (a graded project with 3 or more keyframes)")
    project_dir = Path(project).resolve()
    if not (project_dir / "project.json").is_file():
        raise SystemExit(f"TR-AC13: {project_dir} has no project.json")
    stored = project_store.open_project(project_dir).project
    kept = (stored.curve, stored.export.output, stored.export.apply_deflicker)
    work = Path(tempfile.mkdtemp(prefix="lapse-tr-ac13-"))
    versions = {}
    fps = 0
    # the other curve first, the stored one last: on success the project's files, setting and
    # recorded inputs agree
    order = sorted(("linear", "smooth"), key=lambda curve: curve == kept[0])
    try:
        for curve in order:
            name = "直线" if curve == "linear" else "平滑"
            # a preview frame is skipped as unchanged when its settings and stamp match; clear
            # them so every frame compared was rendered by this run
            for old in (project_dir / "preview").glob("*"):
                if old.is_file():
                    guard.delete(old)
            _run_in_project(
                RunOptions(
                    footage=Path(footage).resolve(),
                    project=project_dir,
                    output=work / f"{curve}.mp4",
                    curve=curve,
                    deflicker="off",
                    from_step=4,
                    to_step=5,
                )
            )
            fps = project_store.open_project(project_dir).project.export.fps
            copies = []
            folder = work / curve
            guard.make_dir(folder, parents=True, exist_ok=True)
            for frame in sorted(
                p
                for p in (project_dir / "preview").glob("*.jpg")
                if not p.name.endswith(".part.jpg")
            ):
                guard.write_bytes(folder / frame.name, frame.read_bytes())
                copies.append(folder / frame.name)
            if len(copies) < 2:
                raise SystemExit(f"TR-AC13: the {curve} run rendered {len(copies)} frames")
            versions[curve] = (name, copies)
    finally:
        in_flight = sys.exc_info()[0]
        try:
            opened = project_store.open_project(project_dir).project
            opened.curve, opened.export.output, opened.export.apply_deflicker = kept
            # a failed or cancelled run leaves files of the other curve: the recorded input
            # then shows steps 4 to 6 stale
            opened.workflow.set_input(Change.CURVE, kept[0])
            if in_flight is not None:
                # the previews may be of the other curve: step 5 goes back to 可用
                opened.workflow.reset_to_available(5)
            elif opened.workflow.steps[6].status is Status.DONE:
                # the deflicker was fitted before these runs rebuilt the previews
                opened.workflow.steps[6].upstream = (5,)
            project_store.save(project_dir, opened)
        except Exception as error:
            # a failed restore must not hide the error from the run
            if in_flight is None:
                raise
            print(f"TR-AC13 could not put back the project's curve: {error}")
    versions = [versions["linear"], versions["smooth"]]
    if crop is None:
        with Image.open(fp=versions[0][1][0]) as first:
            crop = _default_crop(first.size)
    out_dir = work / "comparison" / "tr-ac13"
    guard.make_dir(out_dir, parents=True, exist_ok=True)
    try:
        files = encode_comparison(versions, fps=fps, out_dir=out_dir, crop=crop)
    except ValueError as error:
        raise SystemExit(f"TR-AC13: cannot encode the comparison: {error}") from None
    for key, path in files.items():
        print(f"TR-AC13 {key}: {path}")
    return out_dir


RECIPES["TR-AC13"] = tr_ac13


SEQ_AC19_SKY = (0.0, 0.0, 1.0, 0.5)
SEQ_AC19_FRAMES = range(1040, 1045)


def _seq_ac19_levels(project_dir: Path, strength: float, enabled: bool) -> str:
    """The applied level correction (corr x strength / 100) of the project's `frames.csv`:
    its min and max, and the value at frames 1040 to 1044."""
    import csv

    with (project_dir / "frames.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    scale = strength / 100 if enabled else 0.0
    applied = {int(row["position"]): float(row["corr"]) * scale for row in rows}
    if not applied:
        return "no frames"
    text = f"level 修正 {min(applied.values()):.3f} 到 {max(applied.values()):.3f}"
    shown = ", ".join(
        f"{n}: {applied[n]:.3f}" if n in applied else f"{n}: 不在范围内" for n in SEQ_AC19_FRAMES
    )
    return f"{text}; 帧 {shown}"


def seq_ac19(
    crop: CropRegion | None = None,
    project: Path | None = None,
    region: tuple[float, float, float, float] | None = None,
) -> Path:
    """Render a project with the whole frame and with a sky box as the metering region (SEQ-AC19).

    Steps 4 and 5 run once per setting with level on; the compared frames are the long-edge-960
    `preview/` frames each run rendered, copied out before the next run. The project's stored
    region comes last and is put back at the end. Step 7 and `render/` are not touched.
    """
    from PIL import Image

    from lapse import guard
    from lapse import project as project_store
    from lapse.core.workflow import Change, Status
    from lapse.env import load_env_local
    from lapse.export import encode_comparison
    from lapse.headless import RunOptions

    load_env_local()
    footage = os.environ.get("LAPSE_FOOTAGE_FUJI_SUNSET")
    if not footage:
        raise SystemExit("SEQ-AC19 needs LAPSE_FOOTAGE_FUJI_SUNSET (set it in .env.local)")
    if project is None:
        raise SystemExit("SEQ-AC19 needs --project (a project with steps 1 to 3 done)")
    project_dir = Path(project).resolve()
    if not (project_dir / "project.json").is_file():
        raise SystemExit(f"SEQ-AC19: {project_dir} has no project.json")
    sky = region or SEQ_AC19_SKY
    stored = project_store.open_project(project_dir).project
    kept = (stored.region, stored.level, stored.export.output, stored.export.apply_deflicker)
    work = Path(tempfile.mkdtemp(prefix="lapse-seq-ac19-"))
    versions = {}
    fps = 0
    # the other setting first, the stored one last: on success the project's files, setting and
    # recorded inputs agree
    order = ["region", "whole"] if kept[0] is None else ["whole", "region"]
    try:
        for setting in order:
            name = "整帧" if setting == "whole" else "参考区域"
            # a preview frame is skipped as unchanged when its settings and stamp match; clear
            # them so every frame compared was rendered by this run
            for old in (project_dir / "preview").glob("*"):
                if old.is_file():
                    guard.delete(old)
            _run_in_project(
                RunOptions(
                    footage=Path(footage).resolve(),
                    project=project_dir,
                    output=work / f"{setting}.mp4",
                    level=None if kept[1].enabled else 100,
                    region="none" if setting == "whole" else sky,
                    remeter=True,
                    deflicker="off",
                    from_step=4,
                    to_step=5,
                )
            )
            opened = project_store.open_project(project_dir).project
            fps = opened.export.fps
            levels = _seq_ac19_levels(project_dir, opened.level.strength, opened.level.enabled)
            print(f"SEQ-AC19 {name}: {levels}")
            copies = []
            folder = work / setting
            guard.make_dir(folder, parents=True, exist_ok=True)
            for frame in sorted(
                p
                for p in (project_dir / "preview").glob("*.jpg")
                if not p.name.endswith(".part.jpg")
            ):
                guard.write_bytes(folder / frame.name, frame.read_bytes())
                copies.append(folder / frame.name)
            if len(copies) < 2:
                raise SystemExit(f"SEQ-AC19: the {setting} run rendered {len(copies)} frames")
            versions[setting] = (name, copies)
    finally:
        in_flight = sys.exc_info()[0]
        try:
            opened = project_store.open_project(project_dir).project
            opened.region, opened.level, opened.export.output, opened.export.apply_deflicker = kept
            # a failed or cancelled run leaves files of the other setting: the recorded inputs
            # then show steps 4 to 6 stale
            opened.workflow.set_input(Change.REGION, kept[0])
            opened.workflow.set_input(Change.LEVEL, (kept[1].enabled, kept[1].strength))
            if in_flight is not None:
                # the previews may be of the other setting: step 5 goes back to 可用
                opened.workflow.reset_to_available(5)
            elif opened.workflow.steps[6].status is Status.DONE:
                # the deflicker was fitted before these runs rebuilt the previews
                opened.workflow.steps[6].upstream = (5,)
            project_store.save(project_dir, opened)
        except Exception as error:
            # a failed restore must not hide the error from the run
            if in_flight is None:
                raise
            print(f"SEQ-AC19 could not put back the project's region: {error}")
    versions = [versions["whole"], versions["region"]]
    if crop is None:
        with Image.open(fp=versions[0][1][0]) as first:
            crop = _default_crop(first.size)
    out_dir = work / "comparison" / "seq-ac19"
    guard.make_dir(out_dir, parents=True, exist_ok=True)
    try:
        files = encode_comparison(versions, fps=fps, out_dir=out_dir, crop=crop)
    except ValueError as error:
        raise SystemExit(f"SEQ-AC19: cannot encode the comparison: {error}") from None
    for key, path in files.items():
        print(f"SEQ-AC19 {key}: {path}")
    return out_dir


RECIPES["SEQ-AC19"] = seq_ac19


def _vis_ac7_default_crop(size: tuple[int, int]) -> CropRegion:
    """Full width, bottom third of a rendered frame of `size` (the dark city area)."""
    third = size[1] // 3
    return 0, size[1] - third, size[0], third


CANDIDATES: dict[str, Callable[[Path, list[str]], list[Path]]] = {}
VIS_AC7_RANGE = (225, 297)
FIT_LONG_EDGE = 960
FIT_QUALITY = 95


def _vis_ac7_frames(
    project_dir: Path, name: str = "VIS-AC7", span: tuple[int, int] = VIS_AC7_RANGE
) -> list[str]:
    """The render names of the positions `span` (inclusive), in `frames.csv` order."""
    first, last = span
    rows = {
        position: stem
        for position, stem in _positions(project_dir, name).items()
        if first <= position <= last
    }
    if sorted(rows) != list(range(first, last + 1)):
        raise SystemExit(f"{name}: frames.csv lacks positions {first} to {last}")
    return [rows[position] for position in range(first, last + 1)]


def _positions(project_dir: Path, name: str) -> dict[int, str]:
    """Position to frame stem of every row of `frames.csv`."""
    import csv

    path = project_dir / "frames.csv"
    if not path.is_file():
        raise SystemExit(f"{name}: {path} is missing (the run did not reach step 4)")
    rows = csv.DictReader(path.read_text(encoding="utf-8").splitlines())
    return {int(row["position"]): Path(row["file"]).stem for row in rows}


def export_fit_candidate(project_dir: Path, stems: list[str]) -> list[Path]:
    """The 导出帧拟合 column: LUTs fitted on export frames shrunk to long edge 960 (KI-8).

    Fits every clip frame's LUT over its VIS-R6 window of the shrunk frames, applies it to the
    full-size export frame and saves `render/lut-export-fit/<stem>.jpg` for the asked stems only.
    """
    import numpy as np
    from PIL import Image

    from lapse import guard
    from lapse.core.visual import RADIUS, apply_lut, fit_lut, window_bounds

    by_position = _positions(project_dir, "VIS-AC7")
    order = [by_position[position] for position in sorted(by_position)]
    wanted = set(stems)
    out_dir = project_dir / "render" / "lut-export-fit"
    guard.make_dir(out_dir, parents=True, exist_ok=True)

    def shrunk(stem: str) -> np.ndarray:
        path = project_dir / "render" / f"{stem}.jpg"
        if not path.is_file():
            raise SystemExit(f"VIS-AC7: {path} is missing")
        with Image.open(fp=path) as im:
            im = im.convert("RGB")
            im.thumbnail((FIT_LONG_EDGE, FIT_LONG_EDGE))
            return np.asarray(im, np.uint8)

    n = len(order)
    window: dict[int, np.ndarray] = {}
    for i, stem in enumerate(order):
        lo, hi = window_bounds(i, n, RADIUS)
        for j in [j for j in window if j < lo]:
            del window[j]
        if stem not in wanted:
            continue
        for j in range(lo, hi):
            if j not in window:
                window[j] = shrunk(order[j])
        lut = fit_lut([window[j] for j in range(lo, hi)], i - lo)
        with Image.open(fp=project_dir / "render" / f"{stem}.jpg") as im:
            full = np.asarray(im.convert("RGB"), np.uint8)
        guard.save_image(
            Image.fromarray(apply_lut(full, lut), "RGB"),
            out_dir / f"{stem}.jpg",
            quality=FIT_QUALITY,
        )
    return [out_dir / f"{stem}.jpg" for stem in stems]


CANDIDATES["导出帧拟合"] = export_fit_candidate


def vis_ac7_compare(
    project_dir: Path,
    crop: CropRegion | None,
    candidates: dict[str, Callable[[Path, list[str]], list[Path]]],
    out_dir: Path,
) -> Path:
    """Encode the 去闪前 / 去闪后 (and candidate) videos of frames 225-297 of a finished project."""
    from PIL import Image

    from lapse.export import ExportError, encode_comparison
    from lapse.guard import make_dir

    stems = _vis_ac7_frames(project_dir)
    before = [project_dir / "render" / f"{stem}.jpg" for stem in stems]
    after = [project_dir / "render" / "lut" / f"{stem}.jpg" for stem in stems]
    for frame in before + after:
        if not frame.is_file():
            raise SystemExit(f"VIS-AC7: {frame} is missing (was the deflicker step run?)")
    versions = [("去闪前", before), ("去闪后", after)]
    versions += [(name, list(find(project_dir, stems))) for name, find in candidates.items()]
    if crop is None:
        with Image.open(fp=before[0]) as first:
            crop = _vis_ac7_default_crop(first.size)
    make_dir(out_dir, exist_ok=True)
    try:
        files = encode_comparison(versions, fps=25, out_dir=out_dir, crop=crop, slow_factor=None)
    except ValueError as error:
        raise SystemExit(f"VIS-AC7: cannot encode the comparison: {error}") from None
    for key, path in files.items():
        print(f"VIS-AC7 {key}: {path}")
    slow_dir = out_dir / "slow"
    try:
        make_dir(slow_dir, exist_ok=True)
        slow = encode_comparison(versions, fps=25, out_dir=slow_dir, slow_factor=5)
        print(f"VIS-AC7 slow: {slow['slow']}")
    except (ExportError, ValueError) as error:
        print(f"VIS-AC7 slow version failed, full and crop are kept: {error}")
    return out_dir


def _deflicker_run(name: str, project: Path | None) -> tuple[Path, Path]:
    """Run the pipeline once with deflicker on for recipe `name`; return (project, comparison)."""
    from lapse import guard
    from lapse import project as project_store
    from lapse.env import load_env_local
    from lapse.headless import RunOptions

    load_env_local()
    footage = os.environ.get("LAPSE_FOOTAGE_SKYTREE_SUNRISE")
    if not footage:
        raise SystemExit(f"{name} needs LAPSE_FOOTAGE_SKYTREE_SUNRISE (set it in .env.local)")
    kept = None
    if project is None:
        work = Path(tempfile.mkdtemp(prefix=f"lapse-{name.lower()}-"))
        project_dir = work / "project"
        out_dir = work / "comparison"
    else:
        work = project_dir = Path(project).resolve()
        out_dir = project_dir / "comparison"
        if (project_dir / "project.json").is_file():
            export = project_store.open_project(project_dir).project.export
            kept = (export.output, export.apply_deflicker)
    guard.init([Path(footage).resolve()])
    guard.make_dir(out_dir, parents=True, exist_ok=True)
    try:
        _run_in_project(
            RunOptions(
                footage=Path(footage).resolve(),
                project=project_dir,
                output=out_dir / f"{name.lower()}.mp4",
                clip_range=(0, 297),
                deflicker="on",
            )
        )
    finally:
        in_flight = sys.exc_info()[0]
        if kept is not None:
            try:
                opened = project_store.open_project(project_dir).project
                opened.export.output, opened.export.apply_deflicker = kept
                project_store.save(project_dir, opened)
            except Exception as error:
                # a failed restore must not hide the error from the run
                if in_flight is None:
                    raise
                print(f"{name} could not put back the project's export settings: {error}")
    return project_dir, out_dir


def vis_ac7(crop: CropRegion | None = None, project: Path | None = None) -> Path:
    """Run the pipeline once with deflicker on and compare render/ with render/lut/ (VIS-AC7)."""
    project_dir, out_dir = _deflicker_run("VIS-AC7", project)
    return vis_ac7_compare(project_dir, crop, CANDIDATES, out_dir)


RECIPES["VIS-AC7"] = vis_ac7


VIS_AC8_RANGE = (0, 297)


def vis_ac8(project: Path | None = None) -> Path:
    """Run the pipeline with deflicker on and write the full-clip comparison video (VIS-AC8)."""
    from lapse.export import encode_comparison
    from lapse.guard import make_dir

    project_dir, comparison_dir = _deflicker_run("VIS-AC8", project)
    stems = _vis_ac7_frames(project_dir, "VIS-AC8", VIS_AC8_RANGE)
    before = [project_dir / "render" / f"{stem}.jpg" for stem in stems]
    after = [project_dir / "render" / "lut" / f"{stem}.jpg" for stem in stems]
    for frame in before + after:
        if not frame.is_file():
            raise SystemExit(f"VIS-AC8: {frame} is missing (was the deflicker step run?)")
    out_dir = comparison_dir / "vis-ac8"
    make_dir(out_dir, exist_ok=True)
    try:
        files = encode_comparison(
            [("去闪前", before), ("去闪后", after)],
            fps=25,
            out_dir=out_dir,
            crop=None,
            slow_factor=None,
        )
    except ValueError as error:
        raise SystemExit(f"VIS-AC8: cannot encode the comparison: {error}") from None
    print(f"VIS-AC8 full: {files['full']}")
    return out_dir


RECIPES["VIS-AC8"] = vis_ac8


VIS_AC14_SOURCES = (
    ("preview", "preview"),
    ("export", "render"),
    ("export_lut", "render/lut"),
)


def vis_ac14(project: Path | None = None, frames: tuple[int, int] = VIS_AC7_RANGE) -> Path:
    """Per-frame, per-band mean log luminance of previews, export frames and LUT frames (KI-8)."""
    import numpy as np
    from PIL import Image

    from lapse import guard
    from lapse.core.visual import (
        BAND_WIDTH,
        BANDS,
        MIN_SHARE,
        RADIUS,
        luma,
        window_bounds,
    )
    from lapse.env import load_env_local

    if project is None:
        raise SystemExit("VIS-AC14 needs --project (a finished skytree project folder)")
    load_env_local()
    footage = os.environ.get("LAPSE_FOOTAGE_SKYTREE_SUNRISE")
    if not footage:
        raise SystemExit("VIS-AC14 needs LAPSE_FOOTAGE_SKYTREE_SUNRISE (set it in .env.local)")
    project_dir = Path(project).resolve()
    by_position = _positions(project_dir, "VIS-AC14")
    first, last = frames
    positions = [p for p in sorted(by_position) if first <= p <= last]
    if not positions:
        raise SystemExit(f"VIS-AC14: frames.csv has no position in {first} to {last}")
    n = len(positions)
    lumas: dict[str, list[np.ndarray]] = {name: [] for name, _ in VIS_AC14_SOURCES}
    for position in positions:
        for name, folder in VIS_AC14_SOURCES:
            path = project_dir / folder / f"{by_position[position]}.jpg"
            if not path.is_file():
                raise SystemExit(f"VIS-AC14: {path} is missing")
            with Image.open(fp=path) as im:
                lumas[name].append(luma(np.asarray(im.convert("RGB"), np.uint8)))
    export = lumas["export"]
    for name in lumas:
        for position, y, ref in zip(positions, lumas[name], export, strict=True):
            if y.shape != ref.shape:
                raise SystemExit(
                    f"VIS-AC14: {name} frame of position {position} is {y.shape[::-1]} after "
                    f"reduction, the export frame is {ref.shape[::-1]}"
                )
    values = {name: np.full((n, BANDS - 1), np.nan) for name in lumas}
    for i in range(n):
        lo, hi = window_bounds(i, n, RADIUS)
        ref = np.median(np.stack(export[lo:hi]), axis=0)
        band = np.minimum((ref // BAND_WIDTH).astype(int), BANDS - 1)
        for b in range(1, BANDS):
            mask = band == b
            if mask.mean() >= MIN_SHARE:
                for name in lumas:
                    values[name][i, b - 1] = np.log2(lumas[name][i][mask].mean() + 1)
    deviations = {}
    for name, v in values.items():
        dev = np.full_like(v, np.nan)
        if n > 2:
            dev[1:-1] = v[1:-1] - (v[:-2] + v[2:]) / 2
        deviations[name] = dev
    rows = ["position,file,source,band,value,deviation"]
    for i, position in enumerate(positions):
        for name in lumas:
            for b in range(1, BANDS):
                value, dev = values[name][i, b - 1], deviations[name][i, b - 1]
                rows.append(
                    f"{position},{by_position[position]}.jpg,{name},{b},"
                    f"{'' if np.isnan(value) else f'{value:.6f}'},"
                    f"{'' if np.isnan(dev) else f'{dev:.6f}'}"
                )
    guard.init([Path(footage).resolve()])
    out_dir = project_dir / "comparison"
    guard.make_dir(out_dir, parents=True, exist_ok=True)
    out = out_dir / "vis-ac14.csv"
    guard.write_text(out, "\n".join(rows) + "\n", encoding="utf-8")
    for name in lumas:
        for b in range(1, BANDS):
            dev = deviations[name][:, b - 1]
            have = np.flatnonzero(~np.isnan(dev))
            if not len(have):
                continue
            top = have[np.argsort(-np.abs(dev[have]), kind="stable")[:5]]
            listing = ", ".join(f"{positions[i]}: {dev[i]:+.4f}" for i in top)
            print(f"VIS-AC14 {name} band {b} largest deviations (EV): {listing}")
    print(f"VIS-AC14 table: {out}")
    return out


RECIPES["VIS-AC14"] = vis_ac14


def _frames(text: str) -> tuple[int, int]:
    try:
        first, last = (int(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not first,last") from None
    if first > last:
        raise argparse.ArgumentTypeError(f"{text!r}: first is after last")
    return first, last


def _region(text: str) -> tuple[float, float, float, float]:
    try:
        x0, y0, x1, y1 = (float(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not x0,y0,x1,y1") from None
    return x0, y0, x1, y1


def _crop(text: str) -> CropRegion:
    try:
        x, y, w, h = (int(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not x,y,w,h") from None
    return x, y, w, h


def _shell_states(notice: str | None = None) -> dict:
    """Sample UI states: the standby screen and a project whose steps 4 and 5 are stale."""
    from lapse.core.project import Project
    from lapse.core.workflow import Change
    from lapse.lightcraft import LightCraftConfig
    from lapse.ui_state import build_state

    config = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
    project = Project(footage=Path("sample"), clip_range=(17, 1061))
    for step in (1, 2, 3, 4, 5):
        project.workflow.complete(step)
    project.workflow.set_input(Change.KEYFRAMES, ["sample.ARW"])
    tools = {"lightcraft_version": "0.21.1", "ffmpeg": True}
    return {
        "work": build_state(
            project, config, name="sample", frame_count=1062, notice=notice, frame=531, **tools
        ),
        "standby": build_state(None, config, notice=notice, **tools),
    }


def _grab_shell(prefix: str, jobs: list[tuple[str, tuple[int, int], dict]]) -> Path:
    """Show each state in the window at its size, 1.5 s apart, and save a PNG named by label."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    out = Path(tempfile.mkdtemp(prefix=prefix))
    window = MainWindow()

    def show(index: int) -> None:
        if index == len(jobs):
            window.close()
            return
        label, (width, height), state = jobs[index]
        window.resize(width, height)
        window.state_changed.emit(state)
        QTimer.singleShot(1500, lambda: save(index, label))

    def save(index: int, label: str) -> None:
        window.grab().save(str(out / f"{label}.png"))
        show(index + 1)

    window.show()
    window.view.loadFinished.connect(lambda ok: show(0))
    app.exec()
    return out


def _export_states() -> dict:
    """Sample states with the export dialog open: steps 4 and 5 stale, everything ready, and an
    output inside the photo folder."""
    from lapse.core.project import Project
    from lapse.core.workflow import Change
    from lapse.lightcraft import LightCraftConfig
    from lapse.ui_state import build_state

    config = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
    videos = Path(tempfile.gettempdir()) / "Videos"

    def made(
        *, stale: bool, refused: bool, running=(), task=None, result=None, output=None, clean=None
    ) -> dict:
        project = Project(footage=Path("sample"), clip_range=(17, 1061))
        project.export.fps = 25
        for step in (1, 2, 3, 4, 5):
            project.workflow.complete(step)
        if stale:
            project.workflow.set_input(Change.KEYFRAMES, ["sample.ARW"])
        if refused:
            project.export.output = str(Path("sample") / "out.mp4")
        if output is not None:
            project.export.output = output
        return build_state(
            project,
            config,
            running,
            name="sample",
            frame_count=1062,
            frame=531,
            lightcraft_version="0.21.1",
            ffmpeg=True,
            export_dir=videos,
            export_open=True,
            export_task=task,
            export_result=result,
            export_clean=clean,
        )

    long_path = str(
        videos / "a-long-folder-name" / "another-long-folder" / ("film-" * 20 + "x.mp4")
    )
    task = {"phase": "render", "done": 412, "total": 1045, "remaining": 340.0, "stopping": False}
    chain = {"step": 5, "position": 2, "total": 3, "percent": 40, "stopping": False}
    quiet = {"stale": False, "refused": False}
    done = {"kind": "done", "text": long_path}
    return {
        "export-stale": made(stale=True, refused=False),
        "export-ready": made(stale=False, refused=False),
        "export-refused": made(stale=False, refused=True),
        "export-exporting": made(**quiet, running=(7,), task=task, output=long_path),
        "export-done": made(**quiet, result={"kind": "done", "text": long_path}, output=long_path),
        "export-failed": made(
            **quiet, result={"kind": "failed", "text": "编码失败，没有生成视频"}, output=long_path
        ),
        "export-cancelled": made(**quiet, result={"kind": "cancelled", "text": ""}),
        "export-chain": made(**quiet, running=(5,), task=chain, output=long_path),
        "export-chain-failed": made(
            **quiet, result={"kind": "failed", "text": "运行出错，可以再运行一次", "step": 5}
        ),
        "export-chain-cancelled": made(
            **quiet, result={"kind": "cancelled", "text": "", "step": 4}
        ),
        "export-clean-offer": made(**quiet, result=done, output=long_path, clean={"freed": None}),
        "export-clean-cleaned": made(
            **quiet, result=done, output=long_path, clean={"freed": int(3.2 * 1024**3)}
        ),
    }


TWO_SIZES = (
    "export-exporting",
    "export-done",
    "export-failed",
    "export-cancelled",
    "export-chain",
    "export-chain-failed",
    "export-chain-cancelled",
    "export-clean-offer",
    "export-clean-cleaned",
)


def _folder_size(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def exp_ac6() -> Path:
    """Export the Fuji sunset at 4K in a temp project and print the render time, the size of
    `render/` and the MP4 path (EXP-AC6)."""
    from lapse import guard
    from lapse.env import load_env_local
    from lapse.headless import RunOptions

    load_env_local()
    footage_text = os.environ.get("LAPSE_FOOTAGE_FUJI_SUNSET")
    if not footage_text:
        raise SystemExit("EXP-AC6 needs LAPSE_FOOTAGE_FUJI_SUNSET (set it in .env.local)")
    footage = Path(footage_text).resolve()
    work = Path(tempfile.mkdtemp(prefix="lapse-exp-ac6-"))
    project_dir, output = work / "project", work / "fuji-sunset-4k.mp4"
    guard.init([footage])

    def options(first: int, last: int, **more) -> RunOptions:
        return RunOptions(
            footage=footage,
            project=project_dir,
            output=output,
            from_step=first,
            to_step=last,
            **more,
        )

    _run_in_project(options(1, 6), out=lambda line: None)
    start = time.perf_counter()
    _run_in_project(options(7, 7, resolution="4k"), out=print)
    elapsed = time.perf_counter() - start
    size = _folder_size(project_dir / "render") / 1024**3
    print(f"EXP-AC6 render time of step 7: {elapsed:.0f} s ({elapsed / 60:.1f} min)")
    print(f"EXP-AC6 size of render/: {size:.2f} GB")
    print(f"EXP-AC6 MP4: {output}")
    print("Next: play it in Windows Media Player and on an iPhone, compare the colours with the")
    print("Lapse monitor, and note the render time and the size of render/ in build.md.")
    return output


RECIPES["EXP-AC6"] = exp_ac6


BORDER_DARK = 12.0  # an outer strip this much darker (0-255) than the one inside it is a border
BORDER_RATIO = 0.5


def black_border_sides(rgb) -> list[tuple[str, float, float]]:
    """The sides of ``rgb`` (floats 0-1, height x width x 3) with a black border (EXP-AC5).

    Each outermost 8 px strip is compared with the 8 px strip just inside it. A side counts when
    the outer mean (0-255) is more than `BORDER_DARK` below the inner one and under
    `BORDER_RATIO` of it, so a picture that is simply dark at an edge is not taken for a border.
    Returns (side, outer mean, inner mean) for each such side.
    """
    strips = {
        "top": (rgb[:8], rgb[8:16]),
        "bottom": (rgb[-8:], rgb[-16:-8]),
        "left": (rgb[:, :8], rgb[:, 8:16]),
        "right": (rgb[:, -8:], rgb[:, -16:-8]),
    }
    found = []
    for side, (outer, inner) in strips.items():
        outer_mean, inner_mean = float(outer.mean()) * 255, float(inner.mean()) * 255
        if inner_mean - outer_mean > BORDER_DARK and outer_mean < BORDER_RATIO * inner_mean:
            found.append((side, outer_mean, inner_mean))
    return found


def exp_ac5() -> Path:
    """Fallback export of 30 Fuji sunset frames at 1080p in a temp project: print the MP4 path,
    the size of `render/`, the frame sizes, a PASS or FAIL for a black border on each side and for
    the largest brightness step (EXP-AC5)."""
    import numpy as np
    from PIL import Image

    from lapse import guard
    from lapse.env import load_env_local
    from lapse.export import SIZES
    from lapse.headless import RunOptions

    load_env_local()
    footage_text = os.environ.get("LAPSE_FOOTAGE_FUJI_SUNSET")
    if not footage_text:
        raise SystemExit("EXP-AC5 needs LAPSE_FOOTAGE_FUJI_SUNSET (set it in .env.local)")
    footage = Path(footage_text).resolve()
    work = Path(tempfile.mkdtemp(prefix="lapse-exp-ac5-"))
    project_dir, output = work / "project", work / "fuji-sunset-fallback.mp4"
    guard.init([footage])

    def options(first: int, last: int, **more) -> RunOptions:
        return RunOptions(
            footage=footage,
            project=project_dir,
            output=output,
            from_step=first,
            to_step=last,
            **more,
        )

    _run_in_project(options(1, 1, clip_range=(0, 29)), out=lambda line: None)
    _run_in_project(options(7, 7, engine="fallback", resolution="1080p"), out=print)
    files = sorted((project_dir / "render").glob("*.jpg"))
    sizes, borders, evs = [], {}, []
    for file in files:
        with Image.open(file) as image:
            rgb = np.asarray(image.convert("RGB"), np.float64) / 255
        sizes.append((rgb.shape[1], rgb.shape[0]))
        for side, outer, inner in black_border_sides(rgb):
            borders.setdefault(side, (file.name, outer, inner))
        lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
        evs.append(math.log2(float((lin @ np.array([0.2126, 0.7152, 0.0722])).mean())))
    step = max((abs(b - a) for a, b in zip(evs, evs[1:], strict=False)), default=0.0)
    print(f"EXP-AC5 MP4: {output}")
    print(f"EXP-AC5 size of render/: {_folder_size(project_dir / 'render') / 1024**2:.1f} MB")
    print(f"EXP-AC5 frames: {len(files)}")
    print(f"EXP-AC5 rendered frame size (long edge 1920, 3:2): first {sizes[0]}, last {sizes[-1]}")
    print(f"EXP-AC5 film size (1080p): {SIZES[0][0]} x {SIZES[0][1]}")
    for side in ("top", "bottom", "left", "right"):
        if side in borders:
            name, outer, inner = borders[side]
            print(
                f"EXP-AC5 border {side} FAIL: {name} outer 8 px strip {outer:.1f}, "
                f"strip inside it {inner:.1f} (0-255)"
            )
        else:
            print(f"EXP-AC5 border {side} PASS: no frame has a dark outer strip")
    print(f"EXP-AC5 largest brightness step between neighbours: {step:.4f} EV")
    print(f"EXP-AC5 step {'PASS' if step <= 0.02 else 'FAIL'} (limit 0.02 EV)")
    print("Next: open the MP4 and check by eye that no black edge shows at the picture border.")
    return output


RECIPES["EXP-AC5"] = exp_ac5


def ui_ac11() -> Path:
    """Open the working shell and the standby screen at 1600x1000 and save a PNG of each, then
    the export dialog open in three states (stale steps, ready, output refused) and, at 1600x1000
    and 1440x900, exporting, done, failed and cancelled, a chain running step 5 of 3, a chain
    stopped (failed at step 5, cancelled at step 4) and the 清理中间帧 key offered and cleaned."""
    states = _shell_states()
    jobs = [("work", (1600, 1000), states["work"]), ("standby", (1600, 1000), states["standby"])]
    for label, state in _export_states().items():
        sizes = ((1600, 1000), (1440, 900)) if label in TWO_SIZES else ((1600, 1000),)
        jobs += [
            (label if len(sizes) == 1 else f"{label}-{w}x{h}", (w, h), state) for w, h in sizes
        ]
    return _grab_shell("lapse-ui-ac11-", jobs)


RECIPES["UI-AC11"] = ui_ac11


def ui_ac16() -> Path:
    """Open the working shell at 1440x900 and 2560x1440, without a notice and with a long one,
    and save a PNG of each."""
    long_notice = "步骤 3 失败：" + "读回的关键帧调色和项目里的记录对不上，" * 12
    jobs = [
        (f"{width}x{height}-{label}", (width, height), _shell_states(notice)["work"])
        for width, height in ((1440, 900), (2560, 1440))
        for label, notice in (("plain", None), ("notice", long_notice))
    ]
    return _grab_shell("lapse-ui-ac16-", jobs)


RECIPES["UI-AC16"] = ui_ac16


def _sample_photo(folder: Path, name: str, size: tuple[int, int], shade: int) -> Path:
    """A sample picture (a gradient of a given brightness) for the monitor."""
    from PIL import Image

    width, height = size
    image = Image.new("RGB", size)
    image.putdata(
        [
            (min(255, shade + 60 * x // width), shade // 2 + 80 * y // height, 90)
            for y in range(height)
            for x in range(width)
        ]
    )
    path = folder / f"{name}.jpg"
    image.save(str(path), quality=92)
    return path


def _sample_state(
    frame: int,
    *,
    image: Path | None,
    size: tuple[int, int] | None = None,
    source: str = "browse",
    available: dict[str, bool] | None = None,
    playing: bool = False,
    stale: bool = False,
) -> dict:
    """The working shell over 400 sample frames, with the monitor showing `image`."""
    from datetime import datetime, timedelta

    from lapse.core.project import Project
    from lapse.core.workflow import Change
    from lapse.lightcraft import LightCraftConfig
    from lapse.ui_state import MonitorInput, TableBase, build_scope, build_state, build_table

    count = 400
    base = TableBase(
        list(range(count)),
        [f"DSC{i:05d}" for i in range(count)],
        [datetime(2026, 1, 1, 10, 0, 0) + timedelta(seconds=15 * i) for i in range(count)],
        [0.01] * count,
        [8.0] * count,
        [100.0] * count,
        [6 + 3 * math.sin(i / 40) + (0.4 if i % 7 == 0 else 0) for i in range(count)],
        [0.1] * count,
        [i in (0, 150, 399) for i in range(count)],
        [["乱帧?"] if 220 <= i < 235 else [] for i in range(count)],
        [20 <= i <= 379 for i in range(count)],
    )
    project = Project(footage=Path("sample"), clip_range=(20, 379))
    for step in (1, 4, 5):
        project.workflow.complete(step)
    if stale:
        project.workflow.set_input(Change.KEYFRAMES, ["sample.ARW"])
    rendered = {i: base.lum[i] + 0.1 for i in range(count)}
    colors = [(60 + i % 190, 90, 120 + i % 100) for i in range(count)]
    table = build_table(base, rendered, [0.01] * count, list(range(count)), 0.005)
    config = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
    shown = {"browse": True, "visual": True, "deflick": False} if available is None else available
    monitor = MonitorInput(
        source, shown, None if image is None else image.as_uri(), size, playing=playing
    )
    return build_state(
        project,
        config,
        name="sample",
        frame_count=count,
        frame=frame,
        keyframe_frames=[0, 150, 399],
        table=table,
        scope=build_scope(project, base, [], rendered, None, colors),
        lightcraft_version="0.21.1",
        ffmpeg=True,
        monitor=monitor,
    )


def ui_ac15() -> Path:
    """Open the working shell with a sample curve screen and a monitor showing a sample photo, its
    source keys and the frame readout (UI-AC15), and save a PNG.

    Dragging and hovering the scope is done by hand: `uv run lapse ui <project folder>`."""
    folder = Path(tempfile.mkdtemp(prefix="lapse-ui-ac15-photos-"))
    size = (1500, 1000)
    photo = _sample_photo(folder, "sample", size, 120)
    state = _sample_state(200, image=photo, size=size)
    return _grab_shell("lapse-ui-ac15-", [("scope", (1600, 1000), state)])


RECIPES["UI-AC15"] = ui_ac15


def ui_ac2() -> Path:
    """Show the shell at three cursor frames, a landscape and a portrait photo and a stale source,
    and save a PNG of each. Monitor, log row, curve playhead, frame readout and status line must
    all show the same frame in every PNG (UI-AC2). Playing and stepping by hand:
    `uv run lapse ui <project folder>`, then Space and the arrow keys."""
    folder = Path(tempfile.mkdtemp(prefix="lapse-ui-ac2-photos-"))
    landscape, portrait = (1500, 1000), (1000, 1500)
    jobs = []
    for frame, size, source, stale in (
        (40, landscape, "browse", False),
        (200, portrait, "visual", False),
        (360, landscape, "visual", True),
    ):
        photo = _sample_photo(folder, f"frame-{frame}", size, 40 + frame // 2)
        state = _sample_state(frame, image=photo, size=size, source=source, stale=stale)
        jobs.append((f"frame-{frame}-{source}", (1600, 1000), state))
    return _grab_shell("lapse-ui-ac2-", jobs)


RECIPES["UI-AC2"] = ui_ac2


def ui_r13() -> Path:
    """Open the shell with no project (the standby screen) and save a PNG of the window."""
    return _grab_shell("lapse-ui-r13-", [("standby", (1600, 1000), _shell_states()["standby"])])


RECIPES["UI-R13"] = ui_r13


def ui_ac20() -> Path:
    """Build a temp photo root (a leaf photo folder, a folder with photos and sub-folders, a folder
    with only sub-folders, an empty dim folder and one with `.lapse`, all with empty `.ARW` files),
    print the steps and open the window on it (`LAPSE_PHOTOS_DIR` set to it) until it is closed.
    Look at the folder screen against ui/previews/01-work.jpg and 08-details.jpg: row height,
    indent,
    triangle, green dot, count chip, dim rows, the current row, long names elided. The empty files
    cannot be metered: the load part of UI-AC20 (a click fills the log within two seconds, metering,
    stop and resume, the green dot after step 1, back and forth, Explorer shows only `.lapse`
    added) uses the owner's own footage under their `LAPSE_PHOTOS_DIR`: run `uv run lapse ui` and
    click it. Before the window opens it saves PNGs of the import at both sizes into a temp folder
    (printed): `mid-*` is the monitor during step 1 (the 浏览图 key with 快速预览, 未生成 on the
    other two keys, the label 快速预览 and the amber note) for 04-import-mid.jpg, `done-*` the
    finished import with the range choice pending (detection text, status line 已读取 …, orange
    采用建议范围) for 05-import-done.jpg."""
    from lapse.app import run_ui

    shots = _grab_shell(
        "lapse-ui-ac20-shots-",
        [
            (f"{label}-{w}x{h}", (w, h), state)
            for label, state in (
                ("mid", _import_state((87, 285, 120.0), frame=92, photo=True)),
                (
                    "done",
                    _import_state(
                        done=True, frame=12, suggested=(12, 284), detection=(1, 12), photo=True
                    ),
                ),
            )
            for w, h in ((1600, 1000), (1440, 900))
        ],
    )
    print(f"Mid-import and finished PNGs: {shots}")
    root = Path(tempfile.mkdtemp(prefix="lapse-ui-ac20-"))

    def photos(path: str, count: int = 0, lapse: bool = False) -> None:
        folder = root / path
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(count):
            (folder / f"DSC{i:05d}.ARW").write_bytes(b"")
        if lapse:
            (folder / ".lapse").mkdir()

    photos("20260126 Sunrise", 285, lapse=True)
    photos("20260214 City Night", 6)
    photos("20260503 Moonset with a very long folder name that has to be cut", 4, lapse=True)
    photos("客户素材/2025 样片", 3)
    photos("试拍/备份")
    photos("说明文档")
    print(f"Temp photo root: {root}")
    print("Check: the folder screen lists these folders with the right counts, a dot on the ones")
    print("with .lapse, triangles on the ones with sub-folders, dim rows for 说明文档 and 备份,")
    print("long names cut with an ellipsis, nothing outside the screen at 1600x1000 and 1440x900.")
    print("A click on a folder with photos loads it with no dialog; a click on a dim row does")
    print("nothing; the open folder stays highlighted in the tree and in 最近.")
    os.environ["LAPSE_PHOTOS_DIR"] = str(root)
    run_ui()
    return root


RECIPES["UI-AC20"] = ui_ac20


def _import_state(
    metering: tuple[int, int, float | None] | None = None,
    cancelled: dict | None = None,
    done: bool = False,
    frame: int = 0,
    suggested: tuple[int, int] | None = None,
    detection: tuple[int, int] | None = None,
    photo: bool = False,
) -> dict:
    """The working shell over a 285-photo folder: step 1 running with ``metering``, stopped with
    ``cancelled``, or finished (with the ``detection`` counts and ``suggested`` range, the status
    line 已读取 …). ``photo`` puts a grey gradient on the monitor in place of a frame."""
    import numpy as np

    from lapse.core.project import Project
    from lapse.lightcraft import LightCraftConfig
    from lapse.ui_session import _data_url
    from lapse.ui_state import MonitorInput, build_state

    project = Project(footage=Path("20260126 sample"), clip_range=(0, 284))
    if done:
        project.workflow.complete(1)
    config = LightCraftConfig(cli=Path("cli"), app=Path("app"), missing=())
    monitor = MonitorInput()
    if photo:
        ramp = np.linspace(40, 200, 480, dtype=np.uint8)
        url, size = _data_url(np.tile(ramp, (320, 1))[:, :, None].repeat(3, axis=2))
        monitor = MonitorInput(image=url, size=size)
    return build_state(
        project,
        config,
        () if done or cancelled else (1,),
        name="20260126 sample",
        frame_count=285,
        metering=metering,
        cancelled=cancelled,
        frame=frame,
        monitor=monitor,
        suggested=suggested,
        detection=detection,
        imported=done,
        lightcraft_version="0.21.1",
        ffmpeg=True,
    )


def ui_ac18() -> Path:
    """Save PNGs of the workbench over a 285-photo folder at 1600x1000 and 1440x900: import start
    (0 / 285, 正在估算), mid (87 / 285, 约 2 分钟), stopped (已完成 87 / 285 帧, orange 运行步骤 1),
    resumed (88 / 285 counted from the measured frames) and the folder loaded again finished. The
    states are built in memory (no photos, nothing under the home folder); the stub-driven
    run is covered by tests/test_load_folder.py. Compare start and mid with
    ui/previews/03-import-start.jpg and 04-import-mid.jpg: flow key small line, log label
    (已测光 N / M), step display (title, text, bar, figure), status line and path screen caption."""
    states = {
        "1-start": _import_state((0, 285, None)),
        "2-mid": _import_state((87, 285, 120.0)),
        "3-stopped": _import_state(cancelled={1: (87, 285)}),
        "4-resumed": _import_state((88, 285, None)),
        "5-finished": _import_state(done=True),
    }
    jobs = [
        (f"{label}-{w}x{h}", (w, h), state)
        for label, state in states.items()
        for w, h in ((1600, 1000), (1440, 900))
    ]
    return _grab_shell("lapse-ui-ac18-", jobs)


RECIPES["UI-AC18"] = ui_ac18


def ui_ac28() -> Path:
    """Save PNGs of the settings page (UI-R26) in its five looks, both languages and both sizes,
    print the steps, then start the window without any variable and with an empty temp home folder:
    the first-start guide opens with the LightCraft and ffmpeg of this computer. Everything it
    stores goes into that temp home."""
    from types import SimpleNamespace

    from lapse import env, i18n, settings
    from lapse.app import run_ui
    from lapse.lightcraft import (
        APP_VAR,
        CLI_VAR,
        EXPECTED_VERSION,
        PROGRAM_NAMES,
        LightCraftConfig,
        check_version,
    )
    from lapse.ui_state import build_state, photos_root

    home = Path(tempfile.mkdtemp(prefix="lapse-ui-ac28-home-"))
    os.environ["HOME"] = os.environ["USERPROFILE"] = str(home)
    env.ENV_LOCAL = home / "no.env.local"
    for name in (*env.SETTINGS, i18n.ENV_VAR):
        os.environ.pop(name, None)
    folder = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "ArtCraft" / "LightCraft"
    cli, app = (folder / name for name in PROGRAM_NAMES)

    def programs(version: str, **more) -> settings.Programs:
        answer = SimpleNamespace(stdout=f"lightcraft-cli {version}\n".encode(), returncode=0)
        check = check_version(home, runner=lambda *args, **kwargs: answer, cli=cli)
        return settings.Programs(
            cli=str(cli),
            app=str(app),
            check=check,
            lenses=1568,
            ffmpeg=str(folder.parent / "ffmpeg.exe"),
            ffmpeg_version="7.1",
            **more,
        )

    jobs = []
    for code in i18n.LANGUAGES:
        i18n.set_language(code)
        wrong = i18n.t("settings.lightcraft.wrong_text", file="notepad.exe")
        for label, found in {
            "1-found": programs(EXPECTED_VERSION),
            "2-nothing": settings.Programs(),
            "3-wrong-version": programs("0.19.2"),
            "4-not-lightcraft": settings.Programs(
                refused=(i18n.t("settings.lightcraft.wrong"), wrong)
            ),
            "5-later": programs(EXPECTED_VERSION, confirmed=True),
        }.items():
            config = LightCraftConfig(cli, app, () if found.confirmed else (CLI_VAR, APP_VAR))
            state = build_state(
                None,
                config,
                lightcraft_version=found.version if found.confirmed else None,
                ffmpeg=bool(found.ffmpeg),
            )
            state["settings"] = settings.settings_state(found, False, photos_root())
            jobs += [
                (f"{label}-{code}-{w}x{h}", (w, h), state) for w, h in ((1600, 1000), (1440, 900))
            ]
    shots = _grab_shell("lapse-ui-ac28-", jobs)
    i18n.reset()
    print(f"Settings page PNGs: {shots}")
    print("Now the window starts as on a computer without .env.local. Check:")
    print("1. The page 第一次使用 (First start) is open and shows this computer's LightCraft and")
    print("   ffmpeg with their versions. Press 选择文件夹… and take the folder that holds photos.")
    print("2. Press 使用这个 LightCraft. The page closes, LIGHTCRAFT lights up in the top bar and")
    print("   the folder screen lists the chosen folder.")
    print("3. Load a photo folder, run steps 1 to 3: LightCraft opens with the key frames.")
    print("4. The photo folder has only .lapse in addition. Close the window.")
    run_ui()
    print(f"What it stored: {i18n.settings_file()}")
    return shots


RECIPES["UI-AC28"] = ui_ac28


LC_AC42_FRAMES = 5
LC_AC42_FOLDER = "lapse-lc-ac42"


def _lc_ac42_listing(footage: Path) -> list[str]:
    """`path<TAB>size<TAB>mtime_ns` of every file under ``footage`` outside its `.lapse`."""
    lines = []
    for root, folders, files in os.walk(footage):
        if Path(root) == footage and ".lapse" in folders:
            folders.remove(".lapse")
        for name in files:
            path = Path(root) / name
            info = path.stat()
            lines.append(
                f"{path.relative_to(footage).as_posix()}\t{info.st_size}\t{info.st_mtime_ns}"
            )
    return sorted(lines)


def lc_ac42(after: bool = False) -> Path:
    """Prepare (and with ``after`` check) the LightCraft scan of `.lapse` on the sunrise footage.

    Without ``after``: write `before.txt`, make `<footage>/.lapse` with a few browse, preview and
    render JPEGs and three keyframes, and print the steps to run in LightCraft. With ``after``:
    write `after.txt` and print the differences outside `.lapse` (or "no difference").
    """
    import difflib

    from lapse import guard, project
    from lapse.core.frames import load_folder
    from lapse.env import load_env_local
    from lapse.sequence_cache import browse_path, meter_frames

    load_env_local()
    footage_text = os.environ.get("LAPSE_FOOTAGE_SKYTREE_SUNRISE")
    if not footage_text:
        raise SystemExit("LC-AC42 needs LAPSE_FOOTAGE_SKYTREE_SUNRISE (set it in .env.local)")
    footage = Path(footage_text).resolve()
    if not footage.is_dir():
        raise SystemExit(f"LC-AC42: {footage} is not a folder")
    work = Path(tempfile.gettempdir()) / LC_AC42_FOLDER
    before_file, after_file = work / "before.txt", work / "after.txt"
    guard.init([footage])
    guard.make_dir(work, parents=True, exist_ok=True)
    if after:
        if not before_file.is_file():
            raise SystemExit(f"LC-AC42: {before_file} is missing; run without --after first")
        old = before_file.read_text(encoding="utf-8").splitlines()
        new = _lc_ac42_listing(footage)
        guard.write_text(after_file, "\n".join(new) + "\n", encoding="utf-8")
        diff = [
            line
            for line in difflib.unified_diff(old, new, "before", "after", lineterm="", n=0)
            if not line.startswith(("---", "+++", "@@"))
        ]
        print("LC-AC42 outside .lapse: " + ("\n".join(diff) if diff else "no difference"))
        return after_file
    data_dir = project.default_dir(footage)
    if data_dir.exists():
        raise SystemExit(f"LC-AC42: {data_dir} already exists; remove it by hand and run again")
    listing = _lc_ac42_listing(footage)
    guard.write_text(before_file, "\n".join(listing) + "\n", encoding="utf-8")
    frames = load_folder(footage).frames
    if len(frames) < 3:
        raise SystemExit(f"LC-AC42: {footage} has fewer than 3 ARW files")
    opened = project.create(data_dir, footage)
    meter_frames(data_dir, frames[:LC_AC42_FRAMES])
    for frame in frames[:LC_AC42_FRAMES]:
        jpeg = browse_path(data_dir, frame).read_bytes()
        for folder in ("preview", "render"):
            guard.make_dir(data_dir / folder, parents=True, exist_ok=True)
            guard.write_bytes(data_dir / folder / f"{frame.path.stem}.jpg", jpeg)
    # Among the frames made above: the sunrise clip range starts at 0, the stray frames are at
    # the end, so these stay inside the range and LC-R4 imports all three.
    picked = (frames[0], frames[LC_AC42_FRAMES // 2], frames[LC_AC42_FRAMES - 1])
    opened.keyframes = {frame.path.name: {} for frame in picked}
    project.save(data_dir, opened)
    print(f"LC-AC42: wrote {data_dir} with browse, preview and render JPEGs and 3 keyframes.")
    print(f"LC-AC42: file list of the footage folder before: {before_file}")
    print("LC-AC42: steps 3 and 4 stay locked until steps 1 and 2 are done. Run first:")
    print(f"  uv run lapse run {footage} -o {work / 'out'} --to 2")
    print("  then open the folder in Lapse (uv run lapse ui <footage folder>), click")
    print("  步骤 3 在 LightCraft 中打开 (the 3 keyframes lie inside the clip range, so LightCraft")
    print("  imports 3), look at the LightCraft library, close LightCraft, then run")
    print("  uv run python tools/review.py LC-AC42 --after")
    return before_file


RECIPES["LC-AC42"] = lc_ac42


def _lc_catalog(library: Path, cwd: Path, runner=None) -> list[dict]:
    """Every photo of ``library`` as `lightcraft.query_catalog` lists them: all of them, or a clear
    error when LightCraft says there are more (a bare `catalog.query` returns 200)."""
    from lapse import guard, lightcraft

    cli = lightcraft.lightcraft_config().cli
    return lightcraft.query_catalog(runner or guard.run, cli, library, cwd)


def _lc_ac15_ratings(library: Path, cwd: Path) -> dict[int, object]:
    """The `rating` of every photo of the library, by id, from the catalog."""
    return {photo["id"]: photo.get("rating") for photo in _lc_catalog(library, cwd)}


def lc_ac15() -> Path:
    """Check that `rate_keyframes` rates in the library only (LC-R13, LC-AC15).

    Copies two ARW files (and one XMP when present) of the sunrise footage into a temp photo
    folder, imports them into a temp library, rates them 4 then 0, prints the ratings from
    `catalog.query` and any change of the photo folder. Returns the temp work folder.
    """
    from lapse import guard, lightcraft
    from lapse.env import load_env_local

    load_env_local()
    footage_text = os.environ.get("LAPSE_FOOTAGE_SKYTREE_SUNRISE")
    if not footage_text:
        raise SystemExit("LC-AC15 needs LAPSE_FOOTAGE_SKYTREE_SUNRISE (set it in .env.local)")
    if not lightcraft.lightcraft_config().cli:
        raise SystemExit("LC-AC15 needs LAPSE_LIGHTCRAFT_CLI (set it in .env.local)")
    footage = Path(footage_text).resolve()
    arws = sorted(footage.glob("*.ARW"))[:2]
    if len(arws) < 2:
        raise SystemExit(f"LC-AC15: {footage} has fewer than 2 ARW files")
    work = Path(tempfile.mkdtemp(prefix="lapse-lc-ac15-"))
    photos, library = work / "photos", work / "library"
    guard.init([footage])
    guard.make_dir(photos)
    files = []
    for arw in arws:
        guard.write_bytes(photos / arw.name, arw.read_bytes())
        files.append(photos / arw.name)
        xmp = arw.with_suffix(".xmp")
        if xmp.is_file() and len(files) == 1:
            guard.write_bytes(photos / xmp.name, xmp.read_bytes())

    def snapshot() -> dict[str, tuple[int, int, bytes | None]]:
        return {
            p.name: (
                p.stat().st_size,
                p.stat().st_mtime_ns,
                p.read_bytes() if p.suffix.lower() == ".xmp" else None,
            )
            for p in sorted(photos.iterdir())
        }

    before = snapshot()
    problems = []
    lightcraft.set_autowrite_off(library, work)
    imported = lightcraft.import_frames(library, files, work)
    ids = [*imported.imported, *imported.duplicates]
    if len(ids) != 2:
        problems.append(f"imported {len(ids)} photos, expected 2")
    lightcraft.rate_keyframes(library, ids, work)
    rated = _lc_ac15_ratings(library, work)
    print(f"LC-AC15: ratings after rating 4: {rated} (expect 4)")
    if set(rated.values()) != {4}:
        problems.append("ratings are not all 4")
    lightcraft.rate_keyframes(library, [], work)
    cleared = _lc_ac15_ratings(library, work)
    print(f"LC-AC15: ratings after rating 0: {cleared} (expect 0)")
    if set(cleared.values()) != {0}:
        problems.append("ratings are not all 0")
    after = snapshot()
    changed = sorted(
        name for name in before.keys() | after.keys() if before.get(name) != after.get(name)
    )
    print("LC-AC15: photo folder: " + (", ".join(changed) if changed else "no change (no new XMP)"))
    if changed:
        problems.append("the photo folder changed")
    print(f"LC-AC15: work folder {work}")
    if problems:
        raise SystemExit("LC-AC15 FAILED: " + "; ".join(problems))
    print("LC-AC15: OK")
    return work


RECIPES["LC-AC15"] = lc_ac15


def _lc_read_back_check(ac: str, env_name: str, after: bool) -> Path:
    """The shared recipe of LC-AC6 and LC-AC9: prepare, or with ``after`` check, a LightCraft
    round trip on the footage in ``env_name`` (listing before and after, outside `.lapse`)."""
    import difflib

    from lapse import guard, project
    from lapse.core.frames import load_folder
    from lapse.env import load_env_local
    from lapse.sequence_cache import browse_path, meter_frames

    load_env_local()
    footage_text = os.environ.get(env_name)
    if not footage_text:
        raise SystemExit(f"{ac} needs {env_name} (set it in .env.local)")
    footage = Path(footage_text).resolve()
    if not footage.is_dir():
        raise SystemExit(f"{ac}: {footage} is not a folder")
    work = Path(tempfile.gettempdir()) / f"lapse-{ac.lower()}"
    before_file, after_file = work / "before.txt", work / "after.txt"
    guard.init([footage])
    guard.make_dir(work, parents=True, exist_ok=True)
    if after:
        if not before_file.is_file():
            raise SystemExit(f"{ac}: {before_file} is missing; run without --after first")
        old = before_file.read_text(encoding="utf-8").splitlines()
        new = _lc_ac42_listing(footage)
        guard.write_text(after_file, "\n".join(new) + "\n", encoding="utf-8")
        diff = [
            line
            for line in difflib.unified_diff(old, new, "before", "after", lineterm="", n=0)
            if not line.startswith(("---", "+++", "@@"))
        ]
        print(f"{ac} outside .lapse: " + ("\n".join(diff) if diff else "no difference"))
        xmp = [line for line in diff if line[1:].split("\t")[0].lower().endswith(".xmp")]
        print(f"{ac} .xmp new or changed: " + ("\n".join(xmp) if xmp else "none"))
        return after_file
    data_dir = project.default_dir(footage)
    affected = (
        ac == "LC-AC6"
        and (data_dir / "project.json").is_file()
        and (data_dir / "lightcraft-library").is_dir()
        and not (data_dir / "base.json").exists()
    )
    if data_dir.exists() and not affected:
        raise SystemExit(f"{ac}: {data_dir} already exists; remove it by hand and run again")
    listing = _lc_ac42_listing(footage)
    guard.write_text(before_file, "\n".join(listing) + "\n", encoding="utf-8")
    if affected:
        print(f"{ac}: {data_dir} holds lightcraft-library and no base.json (the recovery case).")
        print(f"{ac}: File list before: {before_file}. Before step 4, record develop.get of each")
        print("  keyframe (lightcraft-cli run --library <data>/lightcraft-library develop.get")
        print('  {"id":N}) outside the footage folder. Then in the window press step 4 (opened')
        print("  with: uv run lapse ui <footage folder>): it must succeed, base.json must exist,")
        print("  lightcraft-base-tmp must be gone and the develop.get outputs identical. Then")
        print(f"  uv run python tools/review.py {ac} --after")
        return before_file
    frames = load_folder(footage).frames
    if len(frames) < 3:
        raise SystemExit(f"{ac}: {footage} has fewer than 3 ARW files")
    opened = project.create(data_dir, footage)
    meter_frames(data_dir, frames[:LC_AC42_FRAMES])
    for frame in frames[:LC_AC42_FRAMES]:
        jpeg = browse_path(data_dir, frame).read_bytes()
        for folder in ("preview", "render"):
            guard.make_dir(data_dir / folder, parents=True, exist_ok=True)
            guard.write_bytes(data_dir / folder / f"{frame.path.stem}.jpg", jpeg)
    picked = (frames[0], frames[LC_AC42_FRAMES // 2], frames[LC_AC42_FRAMES - 1])
    opened.keyframes = {frame.path.name: {} for frame in picked}
    project.save(data_dir, opened)
    print(f"{ac}: wrote {data_dir} with 3 keyframes. File list before: {before_file}")
    print(f"{ac}: first run  uv run lapse run {footage} -o {work / 'out'} --to 2")
    print("  then open the folder (uv run lapse ui <footage folder>), run step 3, edit the key")
    print("  frames in LightCraft, close it, run step 4, then")
    print(f"  uv run python tools/review.py {ac} --after")
    if ac == "LC-AC6":
        print("  Step 3 now writes .lapse/base.json first; after step 4 check that base.json")
        print("  exists and .lapse/lightcraft-base-tmp does not.")
    return before_file


def lc_ac6(after: bool = False) -> Path:
    """LC-AC6 on the Fuji sunset footage: steps 3 and 4 leave the footage folder untouched."""
    return _lc_read_back_check("LC-AC6", "LAPSE_FOOTAGE_FUJI_SUNSET", after)


def lc_ac9(after: bool = False) -> Path:
    """LC-AC9 on the Skytree sunrise footage: key frames show the camera default in LightCraft."""
    return _lc_read_back_check("LC-AC9", "LAPSE_FOOTAGE_SKYTREE_SUNRISE", after)


RECIPES["LC-AC6"] = lc_ac6
RECIPES["LC-AC9"] = lc_ac9


def kf_ac4() -> Path:
    """Open the panel on the Fuji sunset footage and save PNGs before and after adding and
    removing a key frame on one frame (KF-AC4); the key frame is removed again at the end.

    The folder needs `<footage>/.lapse` with step 1 done (`uv run lapse run <footage> --to 1`).
    The keys `1` and `0` by hand: `uv run lapse ui <footage>`."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from lapse.app import MainWindow
    from lapse.env import load_env_local
    from lapse.project import default_dir

    load_env_local()
    footage_text = os.environ.get("LAPSE_FOOTAGE_FUJI_SUNSET")
    if not footage_text:
        raise SystemExit("KF-AC4 needs LAPSE_FOOTAGE_FUJI_SUNSET (set it in .env.local)")
    footage = Path(footage_text).resolve()
    data_dir = default_dir(footage)
    if not (data_dir / "cache" / "frames.csv").is_file():
        raise SystemExit(f"KF-AC4: step 1 is not done; run: uv run lapse run {footage} --to 1")
    app = QApplication.instance() or QApplication(sys.argv[:1])
    out = Path(tempfile.mkdtemp(prefix="lapse-kf-ac4-"))
    window = MainWindow()
    if not window.session.open_dir(data_dir):
        raise SystemExit(f"KF-AC4: {data_dir} did not open: {window.session.notice}")
    session = window.session
    # the first frame inside the clip that is not a key frame yet
    frames = [f for f, key in zip(session._base.frames, session._base.key, strict=True) if not key]
    first, last = session.project.clip_range or (frames[0], frames[-1])
    session.set_frame(next(f for f in frames if first <= f <= last))
    steps = [
        ("1-before", lambda: None),
        ("2-after-add", window.add_key),
        ("3-after-remove", window.remove_key),
    ]

    def run(index: int) -> None:
        if index == len(steps):
            window.close()
            return
        label, action = steps[index]
        action()
        window.refresh()
        QTimer.singleShot(1500, lambda: save(index, label))

    def save(index: int, label: str) -> None:
        window.grab().save(str(out / f"{label}-frame-{session.frame:04d}.png"))
        run(index + 1)

    window.resize(1600, 1000)
    window.show()
    window.view.loadFinished.connect(lambda ok: run(0))
    app.exec()
    return out


RECIPES["KF-AC4"] = kf_ac4


LC_AC5_LIMIT = 0.01
LC_AC5_SETS = (
    ("skytree_sunrise", "LAPSE_FOOTAGE_SKYTREE_SUNRISE"),
    ("fuji_sunset", "LAPSE_FOOTAGE_FUJI_SUNSET"),
    ("fuji_moonset", "LAPSE_FOOTAGE_FUJI_MOONSET"),
)
LC_AC5_SIZE = 480
LC_AC5_OVEREXPOSED = 250


def lc_ac5_differences(as_shot, custom) -> tuple[float, float]:
    """(log2 R/G, log2 B/G) of the mean linear channels of `custom` minus those of `as_shot`.

    Both are RGB arrays of 0 to 255 of one size; a pixel with a channel at or above
    `LC_AC5_OVEREXPOSED` in either one is left out of both means.
    """
    import numpy as np

    a, b = np.asarray(as_shot, dtype=float), np.asarray(custom, dtype=float)
    keep = ~((a >= LC_AC5_OVEREXPOSED).any(-1) | (b >= LC_AC5_OVEREXPOSED).any(-1))
    if not keep.any():
        raise SystemExit("LC-AC5: every pixel is overexposed")

    def ratios(image) -> tuple[float, float]:
        mean = ((image[keep] / 255) ** 2.2).mean(0)
        return math.log2(mean[0] / mean[1]), math.log2(mean[2] / mean[1])

    (r0, b0), (r1, b1) = ratios(a), ratios(b)
    return r1 - r0, b1 - b0


def _lc_ac5_render(
    cli: Path, source: Path, settings: dict, out: Path, work: Path, size: int = LC_AC5_SIZE
):
    """Render `source` at `size` px with `settings` as `--settings` through the guard."""
    import json

    import numpy as np
    from PIL import Image

    from lapse import guard

    settings_file = work / "settings.json"
    guard.write_text(settings_file, json.dumps(settings))
    args = [cli, "render", source, "-o", out, "--size", str(size)]
    result = guard.run([*args, "--settings", settings_file], outputs=[out], cwd=work)
    if result.returncode != 0:
        raise SystemExit(f"LC-AC5: render of {source.name} exited with {result.returncode}")
    with Image.open(out) as image:
        return np.asarray(image.convert("RGB"), dtype=float)


def lc_ac5() -> Path:
    """The read-back temp and tint render like "asShot" (LC-R6, LC-AC5).

    For the first and last suggested key frame of three sets, in a temp work folder (copies of the
    two ARW files, a temp library, a temp project): renders the read-back settings as they are
    ("asShot") and with `wb.mode` "custom" at the read-back `wb.temp` and `wb.tint`, prints the
    log2(R/G) and log2(B/G) differences and writes them to `lc-ac5.csv`; PASS when both are under
    `LC_AC5_LIMIT`. Returns the CSV path.
    """
    import copy
    import csv
    import io

    from lapse import guard, lightcraft
    from lapse.env import load_env_local
    from lapse.headless import RunOptions
    from lapse.project import open_project

    load_env_local()
    config = lightcraft.lightcraft_config()
    if not config.cli:
        raise SystemExit("LC-AC5 needs LAPSE_LIGHTCRAFT_CLI (set it in .env.local)")
    footages = []
    for label, env_name in LC_AC5_SETS:
        text = os.environ.get(env_name)
        if not text:
            raise SystemExit(f"LC-AC5 needs {env_name} (set it in .env.local)")
        footages.append((label, Path(text).resolve()))
    work = Path(tempfile.mkdtemp(prefix="lapse-lc-ac5-"))
    guard.init([footage for _, footage in footages])
    rows = []
    for label, footage in footages:
        folder = work / label
        guard.make_dir(folder / "photos", parents=True)
        options = RunOptions(
            footage, folder / "project", folder / "out.mp4", from_step=1, to_step=2
        )
        _run_in_project(options, out=lambda line: None)
        names = sorted(open_project(folder / "project").project.keyframes)
        if len(names) < 2:
            raise SystemExit(f"LC-AC5: {label} has fewer than 2 suggested key frames")
        picked = [names[0], names[-1]]
        files = []
        for name in picked:
            guard.write_bytes(folder / "photos" / name, (footage / name).read_bytes())
            files.append(folder / "photos" / name)
        library = folder / "library"
        lightcraft.set_autowrite_off(library, folder)
        lightcraft.import_frames(library, files, folder)
        grading = lightcraft.read_back(library, picked, folder).gradings
        for name, file in zip(picked, files, strict=True):
            wb = grading[name].wb
            as_shot = copy.deepcopy(grading[name].result)
            custom = copy.deepcopy(as_shot)
            custom["wb"].update(mode="custom", temp=wb.temp, tint=wb.tint)
            image_as_shot = _lc_ac5_render(
                config.cli, file, as_shot, folder / "as-shot.jpg", folder
            )
            image_custom = _lc_ac5_render(config.cli, file, custom, folder / "custom.jpg", folder)
            d_rg, d_bg = lc_ac5_differences(image_as_shot, image_custom)
            ok = abs(d_rg) < LC_AC5_LIMIT and abs(d_bg) < LC_AC5_LIMIT
            rows.append(
                (label, name, wb.mode, wb.temp, wb.tint, d_rg, d_bg, "PASS" if ok else "FAIL")
            )
            print(
                f"LC-AC5 {label} {name}: read-back {wb.mode} {wb.temp:g} / {wb.tint:g}, "
                f"log2(R/G) diff {d_rg:+.4f}, log2(B/G) diff {d_bg:+.4f}, {rows[-1][-1]}"
            )
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(
        ["set", "file", "mode", "temp", "tint", "log2_rg_diff", "log2_bg_diff", "result"]
    )
    writer.writerows(rows)
    csv_path = work / "lc-ac5.csv"
    guard.write_text(csv_path, text.getvalue())
    failed = [row for row in rows if row[-1] == "FAIL"]
    print(f"LC-AC5 {'FAIL' if failed else 'PASS'} (limit {LC_AC5_LIMIT}): {csv_path}")
    return csv_path


RECIPES["LC-AC5"] = lc_ac5


LC_AC18_RANGE = (244, 521)
LC_AC18_JUMPS = ((261, -0.137), (480, -0.049))
LC_AC18_TOLERANCE = 0.005


def lc_ac18() -> Path:
    """Camera white balance jumps of the Moonset clip range (LC-R14, LC-AC18).

    Runs steps 1 to 4 on the Moonset in a temp project (`--project` folder outside the footage),
    prints the text output, then the `wb_jumps` of the summary, and writes them with the verdict to
    `lc-ac18.json`. PASS when the suggested range is 244-521 and the jumps are at frames 261 and
    480 with a `delta` within `LC_AC18_TOLERANCE` of -0.137 and -0.049. Returns the JSON path.
    """
    import json

    from lapse import guard, lightcraft
    from lapse.env import load_env_local
    from lapse.headless import RunOptions

    load_env_local()
    if not lightcraft.lightcraft_config().cli:
        raise SystemExit("LC-AC18 needs LAPSE_LIGHTCRAFT_CLI (set it in .env.local)")
    text = os.environ.get("LAPSE_FOOTAGE_FUJI_MOONSET")
    if not text:
        raise SystemExit("LC-AC18 needs LAPSE_FOOTAGE_FUJI_MOONSET (set it in .env.local)")
    footage = Path(text).resolve()
    work = Path(tempfile.mkdtemp(prefix="lapse-lc-ac18-"))
    guard.init([footage])
    options = RunOptions(footage, work / "project", work / "out.mp4", from_step=1, to_step=4)
    result = _run_in_project(options, out=print)
    jumps = result.wb_jumps
    ok = (
        result.suggested_range == LC_AC18_RANGE
        and jumps is not None
        and [j["frame"] for j in jumps] == [frame for frame, _ in LC_AC18_JUMPS]
        and all(
            abs(j["delta"] - delta) <= LC_AC18_TOLERANCE
            for j, (_, delta) in zip(jumps, LC_AC18_JUMPS, strict=True)
        )
    )
    report = {
        "suggested_range": list(result.suggested_range),
        "wb_jumps": jumps,
        "result": "PASS" if ok else "FAIL",
    }
    path = work / "lc-ac18.json"
    guard.write_text(path, json.dumps(report, ensure_ascii=False, indent=2))
    print(f"LC-AC18 {report['result']}: range {result.suggested_range}, wb_jumps {jumps}: {path}")
    return path


RECIPES["LC-AC18"] = lc_ac18


LC_AC21_PLACES = (261, 458, 480)
LC_AC21_LIMIT = 0.015
LC_AC21_SIZE = 960


def _lc_ac21_key_rows(csv_path: Path) -> dict[str, list[str]]:
    """File name -> [temperature, tint] of the key frames in a `frames.csv`."""
    import csv

    with open(csv_path, encoding="utf-8", newline="") as stream:
        return {
            row["file"]: [row["temperature"], row["tint"]]
            for row in csv.DictReader(stream)
            if row["is_keyframe"] == "true"
        }


def lc_ac21() -> Path:
    """Compensation of the camera white balance changes of the Moonset clip range (LC-R15, LC-AC21).

    Runs steps 1 to 4 with `wb_compensate` on the Moonset in a temp project (`--project` folder
    outside the footage) and prints the text output, then runs step 5 on its own (no option), which
    writes `settings/<stem>.json`. Renders frames f-1, f and f+1 of each place (260/261/262,
    457/458/459, 479/480/481) at 960 px with those per-frame settings read back from the project,
    measures the two steps as LC-R15 item 4 does and prints both with the verdict. Then runs step 4
    again without the option and compares the temperature and tint of every key frame in
    `frames.csv` with those of the compensated run. PASS when `wb_compensation` has items at frames
    261, 458 and 480, all `applied`, with `|residual|` at most 0.01 on both components (printed),
    at every place `|Δrg|` and `|Δbg|` of the step at the place
    are at most those of the following step plus `LC_AC21_LIMIT`, the key frames are equal and the
    footage folder's files (sizes, mtimes) are the same before and after. Writes `lc-ac21.json` in
    the temp folder, nothing into the footage folder.
    Returns the JSON path; the last printed line is PASS or FAIL.
    """
    import csv
    import json
    from dataclasses import replace

    import numpy as np

    from lapse import guard, lightcraft
    from lapse.core.wb_compensation import chroma_difference
    from lapse.env import load_env_local
    from lapse.headless import RunOptions
    from lapse.project import open_project

    load_env_local()
    config = lightcraft.lightcraft_config()
    if not config.cli:
        raise SystemExit("LC-AC21 needs LAPSE_LIGHTCRAFT_CLI (set it in .env.local)")
    text = os.environ.get("LAPSE_FOOTAGE_FUJI_MOONSET")
    if not text:
        raise SystemExit("LC-AC21 needs LAPSE_FOOTAGE_FUJI_MOONSET (set it in .env.local)")
    footage = Path(text).resolve()
    work = Path(tempfile.mkdtemp(prefix="lapse-lc-ac21-"))
    guard.init([footage])
    before = _lc_ac42_listing(footage)
    options = RunOptions(
        footage, work / "project", work / "out.mp4", from_step=1, to_step=4, wb_compensate=True
    )
    result = _run_in_project(options, out=print)
    places = result.wb_compensation

    def residual_ok(place):
        return place["residual"] is not None and max(map(abs, place["residual"])) <= 0.01

    for place in places or []:
        print(
            f"LC-AC21 frame {place['frame']} residual {place['residual']}: "
            f"{'PASS' if residual_ok(place) else 'FAIL'}"
        )
    # step 5 on its own, without the option, writes `settings/<stem>.json` (and the previews)
    _run_in_project(replace(options, from_step=5, to_step=5, wb_compensate=False), out=print)
    project = open_project(work / "project").project
    with open(work / "project" / "frames.csv", encoding="utf-8", newline="") as stream:
        file_at = {int(row["position"]): row["file"] for row in csv.DictReader(stream)}
    csv_path = work / "project" / "frames.csv"
    compensated = _lc_ac21_key_rows(csv_path)
    steps = []
    for place in LC_AC21_PLACES:
        images = {}
        for position in (place - 1, place, place + 1):
            name = file_at[position]
            out = work / f"frame-{position}.jpg"
            settings = json.loads(
                (work / "project" / "settings" / f"{Path(name).stem}.json").read_text("utf-8")
            )
            image = _lc_ac5_render(
                config.cli,
                project.footage / name,
                settings,
                out,
                work,
                size=LC_AC21_SIZE,
            )
            images[position] = np.clip(image, 0, 255).astype(np.uint8)
        at = chroma_difference(images[place - 1], images[place])
        after = chroma_difference(images[place], images[place + 1])
        ok_place = (
            at is not None
            and after is not None
            and abs(at[0]) <= abs(after[0]) + LC_AC21_LIMIT
            and abs(at[1]) <= abs(after[1]) + LC_AC21_LIMIT
        )
        steps.append(
            {
                "frame": place,
                "step_at": None if at is None else [at[0], at[1]],
                "step_after": None if after is None else [after[0], after[1]],
                "ok": ok_place,
            }
        )
        print(
            f"LC-AC21 frame {place}: step at {steps[-1]['step_at']}, "
            f"following step {steps[-1]['step_after']}: {'PASS' if ok_place else 'FAIL'}"
        )
    # the same project without the option: step 4 again rewrites frames.csv without the compensation
    _run_in_project(replace(options, from_step=4, to_step=4, wb_compensate=False), out=print)
    plain = _lc_ac21_key_rows(csv_path)
    keys_equal = bool(compensated) and compensated == plain
    print(f"LC-AC21 key frames in frames.csv: {len(compensated)} compared, equal {keys_equal}")
    for name in sorted(set(compensated) | set(plain)):
        print(f"LC-AC21 key frame {name}: {compensated.get(name)} / {plain.get(name)}")
    unchanged = _lc_ac42_listing(footage) == before
    ok = (
        places is not None
        and [p["frame"] for p in places] == list(LC_AC21_PLACES)
        and all(p["applied"] for p in places)
        and all(residual_ok(p) for p in places)
        and all(step["ok"] for step in steps)
        and keys_equal
        and unchanged
    )
    report = {
        "wb_compensation": places,
        "steps": steps,
        "key_frames": {"with": compensated, "without": plain, "equal": keys_equal},
        "footage_unchanged": unchanged,
        "result": "PASS" if ok else "FAIL",
    }
    path = work / "lc-ac21.json"
    guard.write_text(path, json.dumps(report, ensure_ascii=False, indent=2))
    print(f"LC-AC21 {report['result']}: {path}")
    return path


RECIPES["LC-AC21"] = lc_ac21


# --- the fixed camera profile (LC-R17 to LC-R20): LC-AC37, LC-AC38, LC-AC39 ---------------------
# All three need LightCraft and the footage folders (Windows); with `--plan` they print what they
# would do and what they measure, and write nothing. Frames are always addressed by their position
# in the sequence (the number the acceptance items use, the `position` column of `frames.csv`) and
# photos by the exact file name of that row, never by digits or a glob.

LC_FIXED_SETS = {
    "sunset": ("LAPSE_FOOTAGE_FUJI_SUNSET", (500, 529)),
    "dawn": ("LAPSE_FOOTAGE_SKYTREE_SUNRISE", (268, 297)),
    "moonset": ("LAPSE_FOOTAGE_FUJI_MOONSET", (230, 259)),
}  # the 30 frame subsets of spec 92 §3
LC_AC38_SOURCES = {"dawn": "builtin", "sunset": "calibrated", "moonset": "single"}
# moonset: 30 very dark night frames, no complete fit anywhere and `calibrate` has too few usable
# photos, so the colours come from one photo's partial fit and the DCP has no hue/sat map
LC_AC37_LIMIT = 1  # 8 bit
LC_AC37_SIZE = 512
LC_AC39_RUNS = {  # clip range (None: the whole sequence) and output size, as FT-AC1 (spec 92)
    "sunset": (None, "4k"),
    "dawn": ((0, 297), "1080p"),
    "moonset": ((244, 521), "1080p"),
}
LC_AC39_NEIGHBOURS = 3  # "前后几帧": this many frames each side
LC_AC39_PROBLEMS = {"dawn": (233, 234, 292, 293), "sunset": (605,), "moonset": (261,)}
LC_AC39_HARD_JUMPS = {"sunset": ((348, 377), (551, 580))}
LC_AC39_EV = 0.01
LC_AC39_RAW_MARGIN = 0.005
LC_AC39_UV = 0.0005
LC_AC39_NEW_EV = 0.002
LC_AC39_NEW_UV = 0.0002
LC_AC39_HARD_JUMP = 3.0  # CIE76 between neighbours: the largest §1.3 found with the profile on
LC_AC39_BANDS = 10
LC_AC39_SHRINK = 480  # every picture is averaged down to about this long edge before measuring
LC_AC39_FLOOR = 0.0005  # pixels at or below this (median) luminance are in no band


def _lc_fixed_setup(key: str, plan: bool) -> dict[str, Path]:
    """The footage folders of the three sets, the CLI check, or the plan text (and no folders)."""
    from lapse import lightcraft
    from lapse.env import load_env_local

    load_env_local()
    for name, (variable, frames) in LC_FIXED_SETS.items():
        print(f"{key} {name}: {variable}, test subset frames {frames[0]}-{frames[1]}")
    if plan:
        return {}
    if not lightcraft.lightcraft_config().cli:
        raise SystemExit(f"{key} needs LAPSE_LIGHTCRAFT_CLI (set it in .env.local)")
    folders = {}
    for name, (variable, _) in LC_FIXED_SETS.items():
        text = os.environ.get(variable)
        if not text:
            raise SystemExit(f"{key} needs {variable} (set it in .env.local)")
        folders[name] = Path(text).resolve()
    return folders


def _lc_fixed_run(
    footage: Path,
    project: Path,
    frames: tuple[int, int] | None,
    to_step: int,
    fixed_look: bool,
    phase=None,
    from_step: int = 1,
    wb_compensate: bool = False,
    resolution: str | None = None,
):
    """Steps ``from_step`` to ``to_step`` of the clip range ``frames`` in a temp project."""
    from lapse.headless import RunOptions

    options = RunOptions(
        footage,
        project,
        project.parent / "out.mp4",
        clip_range=frames if from_step == 1 else None,
        from_step=from_step,
        to_step=to_step,
        fixed_look=fixed_look,
        wb_compensate=wb_compensate,
        resolution=resolution,
    )
    return _run_in_project(options, out=print, phase=phase)


def _lc_sequence(project: Path) -> dict[int, str]:
    """`frames.csv` of a project: sequence position -> the exact file name of that frame."""
    import csv

    with open(project / "frames.csv", encoding="utf-8", newline="") as stream:
        return {int(row["position"]): row["file"] for row in csv.DictReader(stream)}


def _lc_photo(footage: Path, rows: dict[int, str], position: int, key: str) -> Path:
    """The photo of sequence position ``position``: the exact name of its row, which must exist."""
    name = rows.get(position)
    if name is None:
        raise SystemExit(f"{key}: frame {position} is not in the sequence of this run")
    photo = footage / name
    if not photo.is_file():
        raise SystemExit(f"{key}: frame {position}: the photo {photo} does not exist")
    return photo


def lc_ac37(plan: bool = False) -> Path:
    """Rendering from the library is the same as `render` (LC-R19, LC-AC37).

    For each set: steps 1 to 5 of its 30 frame subset with the profile off (this writes every
    frame's `settings/<stem>.json`), then those frames rendered at long edge 512, quality 90, from
    the render libraries (`render_frames`) and again with `render --settings`; the photo of each
    frame is the file named in the sequence's `frames.csv`, so a sidecar `.xmp` next to it cannot
    be taken for it. Prints the largest 8 bit pixel difference of each frame and of each set;
    PASS when every set's largest is at most `LC_AC37_LIMIT` and all 30 frames of each were
    compared. Writes `lc-ac37.json` in a temp folder, nothing into a footage folder.
    """
    import json

    from lapse import guard, lightcraft
    from lapse.core.transition_frames import FrameResult
    from lapse.project import open_project
    from lapse.render import render_frames

    folders = _lc_fixed_setup("LC-AC37", plan)
    if plan:
        print(
            "LC-AC37 plan: per set steps 1-5 with the profile off, then the 30 frames at "
            f"{LC_AC37_SIZE} px from the render libraries and with `render --settings`, "
            "the largest 8 bit difference per set must be at most 1"
        )
        return Path("<temp>") / "lc-ac37.json"
    work = Path(tempfile.mkdtemp(prefix="lapse-lc-ac37-"))
    cli = lightcraft.lightcraft_config().cli
    report: dict = {}
    for name, footage in folders.items():
        guard.init([footage])
        before = _lc_ac42_listing(footage)
        project = work / name / "project"
        _lc_fixed_run(footage, project, LC_FIXED_SETS[name][1], 5, False)
        rows = _lc_sequence(project)
        first, last = LC_FIXED_SETS[name][1]
        wanted = list(range(first, last + 1))
        photos = {p: _lc_photo(footage, rows, p, "LC-AC37") for p in wanted}
        frames = []
        for position in wanted:
            stem = Path(rows[position]).stem
            params = json.loads((project / "settings" / f"{stem}.json").read_text("utf-8"))
            frames.append(FrameResult(position, rows[position], 0.0, 0.0, params, False))
        render_frames(
            project,
            open_project(project).project,
            frames,
            size=LC_AC37_SIZE,
            quality=90,
            folder="ac37",
            runner=guard.run,
        )
        worst, differences = 0, {}
        for position in wanted:
            stem = Path(rows[position]).stem
            out = work / name / f"{stem}-render.jpg"
            result = guard.run(
                [
                    cli, "render", photos[position], "-o", out,
                    "--settings", project / "settings" / f"{stem}.json",
                    "--size", str(LC_AC37_SIZE), "--quality", "90",
                ],
                outputs=[out],
                cwd=work,
            )  # fmt: skip
            if result.returncode != 0:
                raise SystemExit(f"LC-AC37: render of frame {position} exited {result.returncode}")
            differences[position] = _lc_largest_difference(out, project / "ac37" / f"{stem}.jpg")
            worst = max(worst, differences[position])
            print(f"LC-AC37 {name} frame {position}: largest difference {differences[position]}")
        unchanged = _lc_ac42_listing(footage) == before
        report[name] = {
            "frames": len(differences),
            "largest_difference": worst,
            "footage_unchanged": unchanged,
            "ok": len(differences) == len(wanted) and worst <= LC_AC37_LIMIT and unchanged,
        }
        print(f"LC-AC37 {name}: largest difference {worst} over {len(differences)} frames")
    report["result"] = "PASS" if all(v["ok"] for v in report.values()) else "FAIL"
    path = work / "lc-ac37.json"
    guard.write_text(path, json.dumps(report, indent=2))
    print(f"LC-AC37 {report['result']}: {path}")
    return path


def _lc_largest_difference(first: Path, second: Path) -> int:
    """The largest 8 bit difference of two pictures; they must have the same size."""
    import numpy as np
    from PIL import Image

    with Image.open(first) as a, Image.open(second) as b:
        left, right = np.asarray(a.convert("RGB"), int), np.asarray(b.convert("RGB"), int)
    if left.shape != right.shape:
        raise SystemExit(f"LC-AC37: {first.name} and {second.name} differ in size")
    return int(np.abs(left - right).max())


RECIPES["LC-AC37"] = lc_ac37


def lc_ac38(plan: bool = False) -> Path:
    """The fixed profile is really applied (LC-R17, LC-R18, LC-R20, LC-AC38).

    For each set: steps 1 to 4 of its 30 frame subset with the defaults, then step 5 alone; prints
    `look.json` (source and reference frame of each model: Dawn is expected `builtin`, Sunset
    `calibrated`, Moonset, a very dark range, `single`), the time steps 1 to 4 took (the profile is
    made in step 3), the time of step 5 per frame, and the size of the two render libraries; reads
    every frame of the render
    libraries back (`develop.get`) and checks that its `profile.id` is one `profiles.camera` lists
    for the project's profile file and that the white balance is `custom` and `kelvin`; the run
    itself fails when an export prints a `camera look:` line (LC-R20 item 3). Also re-renders each
    set's reference frame with the fit printed, under the colours the generation used (built in:
    none; calibrated: `calibrate` on the profile's samples; single: none), and checks its fit is
    complete (single: has a fit line); for single the DCP has none of the three hue/sat tags when
    that fit is partial, all three when complete. Every condition is its own line of the report.
    PASS when all that holds and the footage folders are unchanged. Writes `lc-ac38.json` in a
    temp folder.
    """
    import json

    from lapse import guard, lightcraft
    from lapse.dng import HUE_SAT_TAGS, profile_name, read_tags
    from lapse.fixed_look import read_look
    from lapse.look_stderr import parse_profile_stderr

    folders = _lc_fixed_setup("LC-AC38", plan)
    if plan:
        print(
            "LC-AC38 plan: steps 1-4, step 5 alone (timed), then read the render libraries back; "
            f"expected sources {LC_AC38_SOURCES}; the reference frame's fit is checked under the "
            "colours used at generation; for source single the DCP must have none of the hue/sat "
            "tags when the reference's fit is partial (all three when it is complete); one report "
            "line per condition"
        )
        return Path("<temp>") / "lc-ac38.json"
    work = Path(tempfile.mkdtemp(prefix="lapse-lc-ac38-"))
    cli = lightcraft.lightcraft_config().cli
    expected = LC_AC38_SOURCES
    report: dict = {}
    for name, footage in folders.items():
        guard.init([footage])
        before = _lc_ac42_listing(footage)
        project = work / name / "project"
        subset = LC_FIXED_SETS[name][1]
        started = time.monotonic()
        _lc_fixed_run(footage, project, subset, 4, True)
        preparation = time.monotonic() - started
        started = time.monotonic()
        _lc_fixed_run(footage, project, None, 5, True, from_step=5)
        export = time.monotonic() - started
        frames = subset[1] - subset[0] + 1
        record = read_look(project)
        sources = {p.model: p.source for p in record.profiles}
        checks = {"source is " + expected[name]: list(sources.values()) == [expected[name]]}
        checked, profile_ok, wb_ok = 0, True, True
        for library in sorted((project / "cache").glob("render-library-*")):
            photos = _lc_catalog(library, work)
            listed = _lc_library_query(cli, library, work, "profiles.camera")["profiles"]
            # LightCraft renames the file on import: the profile is found by its name
            names = {profile_name(p.model, p.file.removeprefix("lapse-")) for p in record.profiles}
            wanted = {p["id"] for p in listed if p.get("name") in names}
            for photo in photos:
                settings = _lc_library_query(cli, library, work, "develop.get", {"id": photo["id"]})
                profile_ok = profile_ok and settings["profile"]["id"] in wanted
                wb_ok = wb_ok and (settings["wb"]["mode"], settings["wb"]["scale"]) == (
                    "custom",
                    "kelvin",
                )
                checked += 1
        checks["every frame has the profile"] = profile_ok
        checks["every frame has custom kelvin white balance"] = wb_ok
        checks[f"all {frames} frames read back"] = checked == frames
        profile = record.profiles[0]
        if profile.source == "calibrated":
            # the colours of the generation: `calibrate` on the profile's own samples
            colours = work / name / "calibrated"
            guard.make_dir(colours, parents=True, exist_ok=True)
            guard.run(
                [cli, "calibrate", "--out", colours, *[footage / n for n in profile.samples]],
                outputs=[colours],
                cwd=work,
            )  # fmt: skip
        else:
            colours = work / "no-profiles"  # built in, or the photo's own fit (single)
        probe = work / f"reference-probe-{name}.jpg"
        result = guard.run(
            [cli, "render", footage / profile.reference, "-o", probe, "--size", "960"],
            outputs=[probe],
            cwd=work,
            env={"LIGHTCRAFT_PROFILE": "1", "LIGHTCRAFT_CAMERA_PROFILES": str(colours)},
        )  # fmt: skip
        fit = parse_profile_stderr(result.stderr.decode("utf-8", errors="replace"))
        if profile.source == "single":  # too dark for a complete fit: the reference has a fit line
            checks["reference has a fit line (single: it may be partial)"] = bool(fit)
        else:
            checks["reference fit is complete under the colours used"] = (
                bool(fit) and fit[0].complete
            )
        if profile.source == "single":
            # a partial fit gives a DNG without the hue/sat map, so the DCP has none of the three
            # tags; the ordinary single photo (complete fit) has all three
            with open(project / "look" / profile.file, "rb") as handle:
                present = [tag in read_tags(handle) for tag in HUE_SAT_TAGS]
            if fit and fit[0].complete:
                checks["DCP has the three hue/sat tags (the reference's fit is complete)"] = all(
                    present
                )
            else:
                checks[
                    "DCP has none of the hue/sat tags (the reference's fit is partial)"
                ] = not any(present)
        size = sum(
            f.stat().st_size
            for f in (project / "cache").glob("render-library-*/**/*")
            if f.is_file()
        )
        checks["footage unchanged"] = _lc_ac42_listing(footage) == before
        report[name] = {
            "sources": sources,
            "reference": profile.reference,
            "seconds_steps_1_to_4": preparation,
            "seconds_per_frame_step_5": export / frames,
            "libraries_bytes": size,
            "frames_checked": checked,
            "checks": checks,
            "ok": all(checks.values()),
        }
        for check, passed in checks.items():
            print(f"LC-AC38 {name}: {'ok  ' if passed else 'FAIL'} {check}")
        print(f"LC-AC38 {name}: {report[name]}")
    report["result"] = "PASS" if all(v["ok"] for v in report.values()) else "FAIL"
    path = work / "lc-ac38.json"
    guard.write_text(path, json.dumps(report, indent=2))
    print(f"LC-AC38 {report['result']}: {path}")
    return path


def _lc_library_query(cli: Path, library: Path, work: Path, command: str, params=None):
    """The `result` of one `run --library` command."""
    import json

    from lapse import guard

    args = [cli, "run", "--library", library, command]
    if params is not None:
        args.append(json.dumps(params))
    done = guard.run(args, outputs=[], cwd=work)
    if done.returncode != 0:
        raise SystemExit(f"LC-AC38: {command} on {library.name} exited {done.returncode}")
    return json.loads(done.stdout.decode("utf-8").splitlines()[-1])["result"]


RECIPES["LC-AC38"] = lc_ac38


# The measures of LC-AC39 (§1.3's table: "每帧减去前后两帧的平均，亮度取十个亮度段里最差的一段"):
# `lc_ac39_series` makes them from pictures shrunk to about `LC_AC39_SHRINK` pixels, with the bands
# taken from the median picture of the window p-3..p+3 and the comparison with the frames p-1 and
# p+1 only; the rest is arithmetic on numbers so that it can be tried on synthetic frames.


def _lc_linear(rgb):
    """sRGB (0-1) to linear light."""
    import numpy as np

    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def _lc_luma(linear):
    return linear[..., 0] * 0.2126 + linear[..., 1] * 0.7152 + linear[..., 2] * 0.0722


def _lc_uv(rgb) -> tuple[float, float]:
    """u', v' of a mean linear colour."""
    r, g, b = rgb
    x = 0.4124 * r + 0.3576 * g + 0.1805 * b
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = 0.0193 * r + 0.1192 * g + 0.9505 * b
    denominator = x + 15 * y + 3 * z
    return 4 * x / denominator, 9 * y / denominator


def _lc_lab(rgb) -> tuple[float, float, float]:
    """CIE L*a*b* of a mean linear colour (D65), for the CIE76 distance."""
    r, g, b = rgb
    xyz = (
        (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047,
        0.2126 * r + 0.7152 * g + 0.0722 * b,
        (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883,
    )
    f = [v ** (1 / 3) if v > 0.008856 else 7.787 * v + 16 / 116 for v in xyz]
    return 116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])


def _lc_shrink(linear):
    """``linear`` (height, width, 3) averaged in linear light by blocks of the integer factor
    that brings its long edge to about `LC_AC39_SHRINK` (at least 1; the remainder is cropped)."""
    import numpy as np

    height, width = linear.shape[:2]
    factor = max(1, round(max(height, width) / LC_AC39_SHRINK))
    if factor == 1:
        return np.asarray(linear, np.float32)
    height, width = height // factor * factor, width // factor * factor
    blocks = np.asarray(linear[:height, :width], np.float32).reshape(
        height // factor, factor, width // factor, factor, 3
    )
    return blocks.mean(axis=(1, 3))


def _lc_flicker_ev(window) -> float:
    """The worst of the ten luminance bands of how far the EV of the middle picture of ``window``
    (luminance pictures p-n..p+n, shrunk) is from the mean of the EV of the pictures before and
    after it. The bands are the deciles of the median picture of the window, over the pixels whose
    median is above `LC_AC39_FLOOR`; the same pixels are looked at in all three pictures."""
    import numpy as np

    middle = len(window) // 2
    median = np.median(np.stack(window), axis=0)
    inside = median > LC_AC39_FLOOR
    if not inside.any():
        return 0.0
    edges = np.quantile(median[inside], np.linspace(0, 1, LC_AC39_BANDS + 1)[1:-1])
    labels = np.digitize(median, edges)
    worst = 0.0
    for band in range(LC_AC39_BANDS):
        pixels = inside & (labels == band)
        if not pixels.any():
            continue
        ev = [
            float(np.log2(max(window[q][pixels].mean(), 1e-9)))
            for q in (middle - 1, middle, middle + 1)
        ]
        worst = max(worst, abs(ev[1] - (ev[0] + ev[2]) / 2))
    return worst


def _lc_measures(linear) -> tuple:
    """What is kept of a picture for the neighbours' comparison: its luminance (float32) and the
    mean linear colour."""
    import numpy as np

    return (
        _lc_luma(linear).astype(np.float32),
        np.asarray(linear.reshape(-1, 3).mean(axis=0), float),
    )


def _lc_loaded(load, position: int, where: str):
    """`load(position)`; a frame that cannot be loaded is an error naming it."""
    try:
        return load(position)
    except (KeyError, FileNotFoundError, OSError) as error:
        raise SystemExit(
            f"LC-AC39: frame {position} of {where} could not be read ({error})"
        ) from error


def lc_ac39_series(
    source, positions=None, where: str = "the run"
) -> dict[int, tuple[float, float]]:
    """For each of ``positions``: (EV deviation, u'v' deviation), measured as the table of spec 12
    §1.3 does, on pictures averaged down to a long edge of about `LC_AC39_SHRINK` pixels in linear
    light. EV: the median picture (per pixel, of luminance) of the frames p-3..p+3
    (`LC_AC39_NEIGHBOURS`) gives the bands, the deciles of its luminance over the pixels above
    `LC_AC39_FLOOR`; per band the EV of frame p is compared with the mean of the EV of frames p-1
    and p+1 on the same pixels, and the worst band is the frame's value. u'v': that of the mean
    colour of frame p against the mean of the u'v' of frames p-1 and p+1.

    ``source`` is a function position -> linear picture, or a dict of them (then ``positions``
    defaults to those that have all of p-3..p+3 in it). A frame of the window that cannot be loaded
    is an error naming it, never skipped; only the shrunk pictures of one window are kept."""
    import math

    import numpy as np

    n = LC_AC39_NEIGHBOURS
    if isinstance(source, dict):
        have = source
        if positions is None:
            positions = [p for p in sorted(have) if all(q in have for q in range(p - n, p + n + 1))]
        source = have.__getitem__
    kept: dict[int, tuple] = {}

    def get(position: int) -> tuple:
        if position not in kept:
            small = _lc_shrink(_lc_loaded(source, position, where))
            kept[position] = (
                _lc_luma(small).astype(np.float32),
                np.asarray(small.reshape(-1, 3).mean(axis=0), float),
            )
        return kept[position]

    results = {}
    for position in sorted(positions):
        for old in [q for q in kept if q < position - n]:
            del kept[old]
        window = [get(q) for q in range(position - n, position + n + 1)]
        ev = _lc_flicker_ev([luma for luma, _ in window])
        u, v = _lc_uv(window[n][1])
        (u0, v0), (u1, v1) = _lc_uv(window[n - 1][1]), _lc_uv(window[n + 1][1])
        results[position] = (ev, math.hypot(u - (u0 + u1) / 2, v - (v0 + v1) / 2))
    return results


def lc_ac39_require(series: dict, positions, where: str) -> None:
    """Every position in ``positions`` must have been measured: a frame the recipe cannot find or
    measure is an error naming it, never skipped."""
    for position in positions:
        if position not in series:
            raise SystemExit(f"LC-AC39: frame {position} of {where} could not be measured")


def lc_ac39_verdicts(name: str, on: dict, off: dict, raw: dict) -> dict:
    """The numbers and the verdicts of one set from the measured series (with the profile on, off,
    and of the RAW's own pictures at the same positions)."""
    problems = LC_AC39_PROBLEMS[name]
    lc_ac39_require(on, problems, f"{name} (profile on)")
    out: dict = {"frames": {}}
    for frame in problems:
        ev, duv = on[frame]
        raw_ev = raw.get(frame, (None, None))[0]
        ev_ok = ev <= LC_AC39_EV or (raw_ev is not None and ev <= raw_ev + LC_AC39_RAW_MARGIN)
        ok = ev_ok if name != "moonset" else duv <= LC_AC39_UV
        out["frames"][frame] = {"ev": ev, "duv": duv, "raw_ev": raw_ev, "ok": ok}
    lc_ac39_require(off, sorted(on), f"{name} (profile off)")
    # the rest of the clip: the whole run of FT-AC1 without the problem frames, the same positions
    # for the profile on and off
    inside = [p for p in sorted(on) if p not in problems]
    out["jitter_on"] = (max(on[p][0] for p in inside), max(on[p][1] for p in inside))
    out["jitter_off"] = (max(off[p][0] for p in inside), max(off[p][1] for p in inside))
    out["no_new_flicker"] = (
        out["jitter_on"][0] <= out["jitter_off"][0] + LC_AC39_NEW_EV
        and out["jitter_on"][1] <= out["jitter_off"][1] + LC_AC39_NEW_UV
    )
    out["ok"] = all(f["ok"] for f in out["frames"].values()) and out["no_new_flicker"]
    return out


def lc_ac39_hard_jump(source, first: int, last: int) -> float:
    """The largest CIE76 distance between neighbouring frames of ``first``..``last`` (a function
    position -> linear picture, or a dict); a frame that is not there is an error naming it."""
    if isinstance(source, dict):
        lc_ac39_require(source, range(first, last + 1), "a stretch checked for hard jumps")
        source = source.__getitem__
    labs = []
    for p in range(first, last + 1):
        labs.append(
            _lc_lab(_lc_measures(_lc_loaded(source, p, "a stretch checked for hard jumps"))[1])
        )
    return max(
        sum((x - y) ** 2 for x, y in zip(a, b, strict=True)) ** 0.5
        for a, b in zip(labs, labs[1:], strict=False)
    )


def _lc_rendered(project: Path, rows: dict[int, str]):
    """position -> the linear picture of the project's step 7 frame `render/<stem>.jpg`, at the
    output size of the export; a missing file is an error naming the frame."""
    import numpy as np
    from PIL import Image

    def load(position: int):
        if position not in rows:
            raise KeyError("not in the sequence")
        path = project / "render" / f"{Path(rows[position]).stem}.jpg"
        with Image.open(path) as image:
            return _lc_linear(np.asarray(image.convert("RGB"), np.float32) / 255)

    return load


def _lc_raw_loader(footage: Path, rows: dict[int, str]):
    """position -> the RAW's own decoded picture (linear, the metering decode)."""
    from lapse.core.meter import decode_frame

    def load(position: int):
        return decode_frame(_lc_photo(footage, rows, position, "LC-AC39"))[0]

    return load


def lc_ac39(plan: bool = False) -> Path:
    """The numbers of the problem frames (LC-AC39; the measure of §1.3's table).

    Range and size as FT-AC1: Sunset the whole sequence at 4K, Dawn 0-297 and Moonset 244-521 at
    1080p, steps 1 to 7 with default grading, with the profile on and with `--no-fixed-look`;
    everything is measured on step 7's `render/` frames (the output size), frames being sequence
    positions. Every picture is first averaged in linear light down to a long edge of about
    `LC_AC39_SHRINK` pixels. Per frame p: the bands are the deciles of the median picture of the
    frames p-3..p+3 (`LC_AC39_NEIGHBOURS`; only pixels whose median is above `LC_AC39_FLOOR`); per
    band the EV of frame p minus the mean of the EV of frames p-1 and p+1 on the same pixels, the
    worst band being the frame's value; the u'v' of its mean colour against the mean of the u'v' of
    frames p-1 and p+1; the RAW's own value the same way on the decoded RAW at the same
    positions. PASS
    needs: each problem frame's EV deviation at most `LC_AC39_EV` or the RAW's plus
    `LC_AC39_RAW_MARGIN` (Dawn 233, 234, 292, 293; Sunset 605), Moonset 261's u'v' at most
    `LC_AC39_UV`; Moonset is run with `--wb-compensate` off and on and both numbers are printed
    (the verdict is on the run without it); the largest EV and u'v' jitter of the rest of the run
    (every measured frame except the problem frames, the same positions with the profile on and
    off) with the profile on at most the off value plus `LC_AC39_NEW_EV` and `LC_AC39_NEW_UV`;
    and no hard jump
    in Sunset 348-377 and 551-580 (neighbouring frames at most `LC_AC39_HARD_JUMP` apart in
    CIE76). A frame that cannot be loaded is an error naming it. Not measured: a separate
    cloud-edge strip of Sunset 605 (its worst luminance band, of the shrunk picture, is what is
    looked at). Prints whether
    the lens database was there. Writes `lc-ac39.json`.
    """
    import json

    from lapse import guard, lightcraft

    folders = _lc_fixed_setup("LC-AC39", plan)
    if plan:
        for name, (clip, size) in LC_AC39_RUNS.items():
            print(
                f"LC-AC39 plan {name}: clip {clip or 'whole sequence'} at {size}, steps 1-7, "
                f"profile on and off; problem frames {LC_AC39_PROBLEMS[name]}; hard jumps "
                f"{LC_AC39_HARD_JUMPS.get(name, 'none')}"
            )
        print(
            "LC-AC39 plan: measured on step 7's frames averaged in linear light down to a long "
            f"edge of about {LC_AC39_SHRINK} px; EV = the worst of ten luminance bands (deciles of "
            f"the median picture of frames p-{LC_AC39_NEIGHBOURS}..p+{LC_AC39_NEIGHBOURS}, pixels "
            f"above {LC_AC39_FLOOR} only) of frame p against the mean of frames p-1 and p+1, "
            "u'v' of the mean colour likewise, the RAW measured the same way; the rest-of-clip "
            "jitter leaves out the problem frames; Moonset 261 with --wb-compensate off and on; "
            "not measured: a separate cloud-edge strip of Sunset 605"
        )
        return Path("<temp>") / "lc-ac39.json"
    work = Path(tempfile.mkdtemp(prefix="lapse-lc-ac39-"))
    guard.init(list(folders.values()))  # the lens database check runs the CLI through the guard
    status = lightcraft.lens_database_status(work)
    lenses = None if status is None else status.lenses
    print(f"LC-AC39 lens database: {lenses} lenses ({'present' if lenses else 'not there'})")
    report: dict = {"lenses": lenses}
    n = LC_AC39_NEIGHBOURS
    for name, footage in folders.items():
        guard.init([footage])
        clip, size = LC_AC39_RUNS[name]
        loaders, rows_of = {}, {}
        for label, fixed, compensate in (
            ("on", True, False),
            ("off", False, False),
            ("compensated", True, True),
        ):
            if label == "compensated" and name != "moonset":
                continue
            project = work / name / label / "project"
            _lc_fixed_run(
                footage, project, clip, 7, fixed, wb_compensate=compensate, resolution=size
            )
            rows_of[label] = _lc_sequence(project)
            loaders[label] = _lc_rendered(project, rows_of[label])
        rows = rows_of["on"]
        measured = sorted(rows)[n : len(rows) - n]
        series = {
            label: lc_ac39_series(loaders[label], measured, f"{name} ({label})")
            for label in ("on", "off")
        }
        problems = LC_AC39_PROBLEMS[name]
        raw = lc_ac39_series(_lc_raw_loader(footage, rows), problems, f"{name} (the RAW)")
        result = lc_ac39_verdicts(name, series["on"], series["off"], raw)
        for frame, numbers in result["frames"].items():
            print(f"LC-AC39 {name} frame {frame}: {numbers}")
        print(f"LC-AC39 {name} jitter on {result['jitter_on']} off {result['jitter_off']}")
        for first, last in LC_AC39_HARD_JUMPS.get(name, ()):
            jump = lc_ac39_hard_jump(loaders["on"], first, last)
            off_jump = lc_ac39_hard_jump(loaders["off"], first, last)
            result.setdefault("hard_jumps", {})[f"{first}-{last}"] = {"on": jump, "off": off_jump}
            result["ok"] = result["ok"] and jump <= LC_AC39_HARD_JUMP
            print(f"LC-AC39 {name} {first}-{last}: largest step on {jump:.2f}, off {off_jump:.2f}")
        if name == "moonset":
            compensated = lc_ac39_series(loaders["compensated"], problems, "moonset (compensated)")
            result["frame_261"] = {
                "wb_compensate_off": series["on"][261][1],
                "wb_compensate_on": compensated[261][1],
            }
            print(f"LC-AC39 moonset frame 261 u'v': {result['frame_261']}")
        report[name] = result
        print(f"LC-AC39 {name}: {'PASS' if result['ok'] else 'FAIL'}")
    report["result"] = "PASS" if all(report[n_]["ok"] for n_ in LC_AC39_RUNS) else "FAIL"
    path = work / "lc-ac39.json"
    guard.write_text(path, json.dumps(report, indent=2, default=str))
    print(f"LC-AC39 {report['result']}: {path}")
    return path


RECIPES["LC-AC39"] = lc_ac39


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="review.py", add_help=False)
    parser.add_argument("key")
    parser.add_argument("--crop", type=_crop)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--frames", type=_frames)
    parser.add_argument("--region", type=_region)
    parser.add_argument("--after", action="store_true")
    parser.add_argument("--plan", action="store_true")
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
    if args.project is not None:
        if "project" not in inspect.signature(recipe).parameters:
            print(f"{key} takes no --project.")
            return 2
        kwargs["project"] = args.project
    if args.frames is not None:
        if "frames" not in inspect.signature(recipe).parameters:
            print(f"{key} takes no --frames.")
            return 2
        kwargs["frames"] = args.frames
    if args.region is not None:
        if "region" not in inspect.signature(recipe).parameters:
            print(f"{key} takes no --region.")
            return 2
        kwargs["region"] = args.region
    if args.after:
        if "after" not in inspect.signature(recipe).parameters:
            print(f"{key} takes no --after.")
            return 2
        kwargs["after"] = True
    if args.plan:
        if "plan" not in inspect.signature(recipe).parameters:
            print(f"{key} takes no --plan.")
            return 2
        kwargs["plan"] = True
    print(f"{key}: {recipe(**kwargs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
