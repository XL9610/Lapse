"""Parallel metering and browse images with the project cache (SEQ-R5, PRJ-R5).

Frames are metered on WORKERS threads, one decode each (through `make_browse`). Results are kept
in ``cache/frames.csv``; a frame with a finite ``lum_ev`` and its browse JPEG on disk is not
decoded again. Every write goes through `lapse.guard`.

``cache/meter_grid.npy`` (SEQ-R9) holds, row for row as in ``frames.csv``, each frame's 48 x 32
metering grid from the same decode: shape ``(rows, 2, grid_rows, grid_cols)``. `effective_lum` is
the only place that applies a reference region to it. A frame cached before the grid existed is
not decoded again on a normal run; the grid is then left out, and only ``remeter`` decodes those
frames again.
"""

import csv
import io
import math
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

from lapse.browse import make_browse_grid
from lapse.core.frames import FrameMeta
from lapse.core.meter import GRID_LONG, GRID_SHORT, align_region, decode_frame, region_lum
from lapse.guard import delete, replace, save_npy, write_text

WORKERS = 4
CACHE_FILE = "cache/frames.csv"
GRID_FILE = "cache/meter_grid.npy"
BROWSE_DIR = "cache/browse"
COLUMNS = (
    "index",
    "file",
    "capture_time",
    "shutter_s",
    "aperture",
    "iso",
    "program",
    "model",
    "lum_ev",
)


class NeedsRemeter(ValueError):
    """A reference region needs the metering grid and the cache has none that matches."""

    def __init__(self, reason: str):
        super().__init__(
            f"需要先重新测光: {reason}。参考区域要用每帧的测光网格;"
            "请用 run --remeter 重新测光一次(只重读文件,不会改动其他设置)"
        )


@dataclass
class MeterResult:
    lum: dict[int, float] = field(default_factory=dict)
    not_processed: list[int] = field(default_factory=list)


def browse_path(project_dir: Path, frame: FrameMeta) -> Path:
    return Path(project_dir) / BROWSE_DIR / f"{frame.path.stem}.jpg"


def load_cache(project_dir: Path) -> dict[str, float]:
    """File name to ``lum_ev`` from ``cache/frames.csv``; empty when there is none."""
    file = Path(project_dir) / CACHE_FILE
    if not file.is_file():
        return {}
    with file.open(encoding="utf-8", newline="") as f:
        return {row["file"]: float(row["lum_ev"]) for row in csv.DictReader(f)}


def _cell(value) -> str:
    return "" if value is None else str(value)


def _write_cache(project_dir: Path, frames: Sequence[FrameMeta], lum: dict[int, float]) -> None:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for i in sorted(lum):
        f = frames[i]
        when = f.capture_time
        stamp = when.isoformat(timespec="milliseconds") if isinstance(when, datetime) else ""
        writer.writerow(
            [i, f.path.name, stamp, _cell(f.shutter_s), _cell(f.aperture), _cell(f.iso)]
            + [_cell(f.exposure_mode), _cell(f.camera_model), repr(lum[i])]
        )
    target = Path(project_dir) / CACHE_FILE
    temp = write_text(target.with_name(target.name + ".tmp"), out.getvalue(), encoding="utf-8")
    replace(temp, target)


def _cache_names(project_dir: Path) -> list[str]:
    file = Path(project_dir) / CACHE_FILE
    if not file.is_file():
        return []
    with file.open(encoding="utf-8", newline="") as f:
        return [row["file"] for row in csv.DictReader(f)]


def _load_grid(project_dir: Path, names: list[str]) -> np.ndarray | None:
    """The grid file when it is a usable ``(len(names), 2, rows, cols)`` array, else None."""
    file = Path(project_dir) / GRID_FILE
    try:
        grid = np.load(file, allow_pickle=False)
    except (OSError, ValueError):
        return None
    if grid.ndim != 4 or grid.shape[0] != len(names) or grid.shape[1] != 2:
        return None
    return grid


def _need_grid(project_dir: Path, names: list[str]) -> np.ndarray:
    grid = _load_grid(project_dir, names)
    if grid is None:
        raise NeedsRemeter("没有与 cache/frames.csv 对齐的 cache/meter_grid.npy")
    return grid


def set_region(project_dir: Path, region: Sequence[float]) -> tuple[float, float, float, float]:
    """The ``region`` aligned to the cached grid; nothing is read from footage or written.

    Raises `NeedsRemeter` when there is no grid that matches ``cache/frames.csv``, and
    `ValueError` for a region `align_region` refuses.
    """
    grid = _need_grid(project_dir, _cache_names(project_dir))
    return align_region(tuple(region), grid.shape[2], grid.shape[3])


def effective_lum(
    project_dir: Path,
    frames: Sequence[FrameMeta],
    whole_lum: Sequence[float],
    region: Sequence[float] | None,
) -> list[float]:
    """The ``lum`` of every frame that the rest of Lapse uses; the only place a region applies.

    Without a region ``whole_lum`` comes back unchanged. With one each frame's value is
    recomputed from its cached grid (NaN for a frame with no ``frames.csv`` row). Raises
    `NeedsRemeter`, never falls back to the whole-frame values, when the grid is missing,
    misaligned with ``frames.csv`` or cannot hold the region.
    """
    if region is None:
        return list(whole_lum)
    names = _cache_names(project_dir)
    grid = _need_grid(project_dir, names)
    region = tuple(region)
    try:
        aligned = align_region(region, grid.shape[2], grid.shape[3])
    except ValueError:
        raise NeedsRemeter("缓存的测光网格放不下参考区域") from None
    if not all(math.isclose(a, b, abs_tol=1e-9) for a, b in zip(aligned, region, strict=True)):
        raise NeedsRemeter("参考区域与缓存的测光网格不对齐")
    row = {name: i for i, name in enumerate(names)}
    return [
        region_lum(grid[row[f.path.name]], aligned) if f.path.name in row else math.nan
        for f in frames
    ]


def _write_grid(project_dir: Path, rows: list[np.ndarray] | None, shape: tuple[int, int]) -> None:
    """Write ``cache/meter_grid.npy`` from ``rows``; with None delete the file (no aligned grid)."""
    target = Path(project_dir) / GRID_FILE
    if rows is None:
        if target.exists():
            delete(target)
        return
    array = np.stack(rows) if rows else np.zeros((0, 2, *shape))
    temp = target.with_name(target.name + ".tmp")
    save_npy(temp, array)
    replace(temp, target)


def meter_frames(
    project_dir: Path,
    frames: Sequence[FrameMeta],
    locked_wb=None,
    decoder=decode_frame,
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int, float], None] | None = None,
    remeter: bool = False,
) -> MeterResult:
    """Meter and browse-render ``frames``; return ``lum`` by frame index and the skipped indices.

    ``cancelled`` is checked right before each decode; once true no new frame starts and frames
    in flight finish. ``progress(index, lum)`` is called from a worker thread for each frame done,
    cached or not. The cache is rewritten at the end, also after a cancel. ``remeter`` decodes
    again the cached frames that have no grid row (their browse JPEG is kept) so the grid is
    complete; without it such frames are not decoded and no grid is written.
    """
    project_dir = Path(project_dir)
    cache = load_cache(project_dir)
    old_names = _cache_names(project_dir)
    old_grid = _load_grid(project_dir, old_names)
    old_row = {name: i for i, name in enumerate(old_names)} if old_grid is not None else {}
    result = MeterResult()
    todo: list[int] = []
    regrid: set[int] = set()
    carried: dict[int, np.ndarray] = {}
    gridless = False
    for i, frame in enumerate(frames):
        cached = cache.get(frame.path.name)
        if (
            cached is not None
            and math.isfinite(cached)
            and browse_path(project_dir, frame).is_file()
        ):
            result.lum[i] = cached
            if frame.path.name in old_row:
                carried[i] = old_grid[old_row[frame.path.name]]
            elif remeter:
                todo.append(i)
                regrid.add(i)
                continue
            else:
                gridless = True
            if progress:
                progress(i, cached)
        else:
            todo.append(i)

    def work(i: int) -> tuple[float, np.ndarray | None] | None:
        if cancelled():
            return None
        lum, grid = make_browse_grid(
            frames[i].path,
            browse_path(project_dir, frames[i]),
            locked_wb,
            decoder,
            write_image=i not in regrid,
        )
        if progress:
            progress(i, lum)
        return lum, grid

    decoded: dict[int, np.ndarray | None] = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for i, done in zip(todo, pool.map(work, todo), strict=True):
            if done is None:
                if i in regrid:  # cancelled before its grid row was made: keep the cached row
                    gridless = True
                else:
                    result.not_processed.append(i)
            else:
                result.lum[i], decoded[i] = done
    order = sorted(result.lum)
    rows: list[np.ndarray] | None = None
    shape = (GRID_SHORT, GRID_LONG)
    if not gridless:
        first = next((decoded[i] for i in order if decoded.get(i) is not None), None)
        keep = next((carried[i] for i in order if i in carried), None)
        reference = keep if keep is not None else first
        if reference is not None:
            shape = reference.shape[1:]
        zero = np.zeros((2, *shape))

        def row(i: int) -> np.ndarray:
            grid = carried[i] if i in carried else decoded.get(i)
            return zero if grid is None or grid.shape[1:] != shape else grid

        rows = [row(i) for i in order]
    _write_grid(project_dir, rows, shape)
    _write_cache(project_dir, frames, result.lum)
    return result
