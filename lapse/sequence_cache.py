"""Parallel metering and browse images with the project cache (SEQ-R5, PRJ-R5).

Frames are metered on WORKERS threads, one decode each (through `make_browse`). Results are kept
in ``cache/frames.csv``; a frame with a finite ``lum_ev`` and its browse JPEG on disk is not
decoded again, unless its photo changed. ``frames.csv`` ends with the photo's ``size`` and
``mtime_ns`` (its `stat`, read once when the run is planned); a frame whose cached stamp exists and
differs from the photo's now is decoded again, one with no stamp (a cache written before the
columns) matches by name alone and gets its stamp when the cache is next written. `cache_stamps`
and `same_stamp` are the one matching rule, shared with `compare_cache`, which reads only the
cache and the photos' `stat`: equal size and modification times at most 2 s apart (SEQ-R12
item 5). On Windows names are matched case-insensitively (`name_key`, the one key of every lookup
of a cached or stored name); elsewhere exactly. Every write goes through `lapse.guard`.

``cache/meter_grid.npy`` (SEQ-R9) holds, row for row as in ``frames.csv``, each frame's 48 x 32
metering grid from the same decode: shape ``(rows, 2, grid_rows, grid_cols)``. `effective_lum` is
the only place that applies a reference region to it. A frame cached before the grid existed is
not decoded again on a normal run; the grid is then left out, and only ``remeter`` decodes those
frames again. A ``remeter`` that is cancelled keeps the grids it already has in
``cache/meter_grid_part.npy`` (file names and their grids); the full file only exists when every
row in ``frames.csv`` has a grid.

``cache/camera_wb.npy`` (SEQ-R14) holds, row for row as in ``frames.csv``, each frame's camera
white balance (the R, G, B multipliers of the RAW file) from the same decode: a float64 array of
shape ``(rows, 3)``, a NaN row for a frame whose decoder gave none. Frames reused from the cache
keep their stored row. A file that is missing or does not match ``frames.csv`` (an older project)
is not filled by a normal run, and a run that cannot give every row a value deletes it rather
than leave rows that do not match; ``remeter`` decodes again the cached frames that lack it, in
the same decode as the missing grids. Nothing computed from it reaches ``lum`` or a render.
"""

import csv
import io
import math
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

from lapse import guard
from lapse.browse import make_browse_grid
from lapse.core.frames import FrameMeta
from lapse.core.meter import GRID_LONG, GRID_SHORT, align_region, decode_frame, region_lum
from lapse.guard import (
    FootageWriteError,
    GuardNotInitialisedError,
    delete,
    make_dir,
    make_project_dir,
    replace,
    save_npy,
    write_text,
)
from lapse.i18n import t

WORKERS = 4
MIN_DECODED_FOR_ESTIMATE = 10
CACHE_FILE = "cache/frames.csv"
GRID_FILE = "cache/meter_grid.npy"
PART_FILE = "cache/meter_grid_part.npy"
WB_FILE = "cache/camera_wb.npy"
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
    "size",
    "mtime_ns",
)

Stamp = tuple[int, int]  # a photo's st_size and st_mtime_ns
STAMP_WINDOW_NS = 2_000_000_000  # the modification times of one photo may differ by this much


def name_key(name: str) -> str:
    """The key that matches a cached or stored file name to a photo: the name itself, folded to
    one case on Windows, whose file system does not tell ``F1.ARW`` from ``F1.arw``."""
    return name.casefold() if guard.WINDOWS else name


@dataclass(frozen=True)
class MeterProgress:
    """Frames done of ``total``; ``remaining_s`` is None until 10 frames were decoded this run."""

    done: int
    total: int
    remaining_s: float | None


class NeedsRemeter(ValueError):
    """A reference region needs the metering grid and the cache has none that matches."""

    def __init__(self, reason: str):
        super().__init__(t("cache.needs_remeter", reason=reason, hint=t("cache.remeter_hint")))


@dataclass
class MeterResult:
    lum: dict[int, float] = field(default_factory=dict)
    not_processed: list[int] = field(default_factory=list)
    grids: dict[int, np.ndarray] = field(
        default_factory=dict
    )  # metering grid of each frame with one


def browse_path(project_dir: Path, frame: FrameMeta) -> Path:
    return Path(project_dir) / BROWSE_DIR / f"{frame.path.stem}.jpg"


def load_cache(project_dir: Path) -> dict[str, float]:
    """File name to ``lum_ev`` from ``cache/frames.csv``; empty when there is none."""
    file = Path(project_dir) / CACHE_FILE
    if not file.is_file():
        return {}
    with file.open(encoding="utf-8", newline="") as f:
        return {row["file"]: float(row["lum_ev"]) for row in csv.DictReader(f)}


def file_stamp(path: Path) -> Stamp | None:
    """The photo's size and modification time in ns; None when it cannot be read."""
    try:
        info = Path(path).stat()
    except OSError:
        return None
    return info.st_size, info.st_mtime_ns


def _read_rows(project_dir: Path) -> list[dict[str, str]]:
    file = Path(project_dir) / CACHE_FILE
    try:
        with file.open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except (OSError, ValueError):
        return []


def read_metas(project_dir: Path) -> list[FrameMeta]:
    """The shooting info of every row of ``cache/frames.csv`` as `FrameMeta` (path is the file
    name; what the cache does not hold stays empty), for the SEQ-R7 detection without the photos."""

    def number(text: str) -> float | None:
        return float(text) if text else None

    return [
        FrameMeta(
            path=Path(row["file"]),
            capture_time=datetime.fromisoformat(row["capture_time"])
            if row["capture_time"]
            else None,
            shutter_s=number(row["shutter_s"]),
            aperture=number(row["aperture"]),
            iso=number(row["iso"]),
            exposure_mode=row["program"] or None,
            camera_model=row["model"] or None,
            metadata_missing=False,
            camera_ev=0.0,
        )
        for row in _read_rows(project_dir)
    ]


def cache_stamps(project_dir: Path) -> dict[str, Stamp | None]:
    """File name to the stamp cached in ``cache/frames.csv``; None for a row without one."""
    stamps: dict[str, Stamp | None] = {}
    for row in _read_rows(project_dir):
        if "file" not in row:
            continue
        try:
            stamps[row["file"]] = (int(row["size"]), int(row["mtime_ns"]))
        except (KeyError, TypeError, ValueError):
            stamps[row["file"]] = None
    return stamps


def same_stamp(cached: Stamp | None, current: Stamp | None) -> bool:
    """Whether a cached frame still matches its photo: no stamp on either side matches, else the
    sizes are equal and the modification times at most 2 s apart (SEQ-R12 item 5)."""
    if cached is None or current is None:
        return True
    return cached[0] == current[0] and abs(cached[1] - current[1]) <= STAMP_WINDOW_NS


@dataclass
class CacheDiff:
    """The cache against the photos present: the old order and the names that differ."""

    order: dict[int, str] = field(default_factory=dict)  # old frame index to file name
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)

    @property
    def baseline(self) -> bool:
        return bool(self.order)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.removed or self.replaced)


def compare_cache(project_dir: Path, paths: Sequence[Path]) -> CacheDiff:
    """Compare ``cache/frames.csv`` with the photos ``paths``; reads the csv and `stat` only."""
    diff = CacheDiff()
    for row in _read_rows(project_dir):
        try:
            diff.order[int(row["index"])] = row["file"]
        except (KeyError, ValueError):
            continue
    stamps = cache_stamps(project_dir)
    now = {name_key(Path(p).name): Path(p) for p in paths}
    cached = {name_key(name): stamp for name, stamp in stamps.items()}
    diff.added = [path.name for key, path in now.items() if key not in cached]
    diff.removed = [name for name in stamps if name_key(name) not in now]
    diff.replaced = [
        path.name
        for key, path in now.items()
        if key in cached and not same_stamp(cached[key], file_stamp(path))
    ]
    return diff


def _cell(value) -> str:
    return "" if value is None else str(value)


def _make_cache_dir(project_dir: Path) -> None:
    """Make the project folder (hidden when it is a photo folder's `.lapse`) and `cache/`."""
    make_project_dir(project_dir)
    make_dir(Path(project_dir) / CACHE_FILE.rpartition("/")[0], exist_ok=True)


def _write_cache(
    project_dir: Path,
    frames: Sequence[FrameMeta],
    lum: dict[int, float],
    stamps: dict[int, Stamp | None],
) -> None:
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
            + list(stamps[i] or ("", ""))
        )
    target = Path(project_dir) / CACHE_FILE
    temp = write_text(target.with_name(target.name + ".tmp"), out.getvalue(), encoding="utf-8")
    replace(temp, target)


def cache_names(project_dir: Path) -> list[str]:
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
    except (OSError, ValueError, EOFError):
        return None
    if grid.dtype != np.float32 or grid.ndim != 4 or grid.shape[0] != len(names):
        return None
    return grid if grid.shape[1] == 2 else None


def _load_part(project_dir: Path) -> dict[str, np.ndarray]:
    """File name to grid from the partial file; empty when it is missing or unusable."""
    try:
        part = np.load(Path(project_dir) / PART_FILE, allow_pickle=False)
        if part.ndim != 1 or part.dtype.names != ("name", "grid"):
            return {}
        if part.dtype["grid"].base != np.float32 or part.dtype["grid"].shape[0] != 2:
            return {}
        return {str(row["name"]): row["grid"] for row in part}
    except (OSError, ValueError, TypeError, EOFError):
        return {}


def _need_grid(project_dir: Path, names: list[str]) -> np.ndarray:
    grid = _load_grid(project_dir, names)
    if grid is None:
        raise NeedsRemeter(t("cache.grid_missing"))
    return grid


def set_region(project_dir: Path, region: Sequence[float]) -> tuple[float, float, float, float]:
    """The ``region`` aligned to the cached grid; nothing is read from footage or written.

    Raises `NeedsRemeter` when there is no grid that matches ``cache/frames.csv``, and
    `ValueError` for a region `align_region` refuses.
    """
    grid = _need_grid(project_dir, cache_names(project_dir))
    return align_region(tuple(region), grid.shape[2], grid.shape[3])


def check_region(project_dir: Path, region: Sequence[float]) -> None:
    """Raise `ValueError` when ``region`` is too small for the cached grid; no grid, no check."""
    grid = _load_grid(project_dir, cache_names(project_dir))
    if grid is not None:
        align_region(tuple(region), grid.shape[2], grid.shape[3])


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
    names = cache_names(project_dir)
    grid = _need_grid(project_dir, names)
    row = {name_key(name): i for i, name in enumerate(names)}
    return grids_lum(
        [grid[row[k]] if (k := name_key(f.path.name)) in row else None for f in frames],
        grid.shape[2:],
        region,
    )


def grids_lum(
    grids: Sequence[np.ndarray | None], shape: tuple[int, int], region: Sequence[float]
) -> list[float]:
    """The brightness of each metering grid (``(2, rows, cols)``, None for a frame with none)
    inside ``region``, NaN where there is no grid or its shape is not ``shape``; the one place that
    checks a region against the grid. Raises `NeedsRemeter` when the region cannot be aligned to a
    grid of ``shape`` (too small, or not on the grid's cells)."""
    region = tuple(region)
    try:
        aligned = align_region(region, *shape)
    except ValueError:
        raise NeedsRemeter(t("cache.grid_too_small")) from None
    if not all(math.isclose(a, b, abs_tol=1e-9) for a, b in zip(aligned, region, strict=True)):
        raise NeedsRemeter(t("cache.grid_misaligned"))
    return [
        region_lum(g, aligned) if g is not None and g.shape[1:] == tuple(shape) else math.nan
        for g in grids
    ]


def _write_grid(project_dir: Path, array: np.ndarray) -> None:
    target = Path(project_dir) / GRID_FILE
    temp = target.with_name(target.name + ".tmp")
    save_npy(temp, array)
    replace(temp, target)


def _load_wb(project_dir: Path, names: list[str]) -> np.ndarray | None:
    """The camera white balance file when it is a usable ``(len(names), 3)`` array, else None."""
    try:
        wb = np.load(Path(project_dir) / WB_FILE, allow_pickle=False)
    except (OSError, ValueError):
        return None
    if wb.dtype != np.float64 or wb.ndim != 2 or wb.shape != (len(names), 3):
        return None
    return wb


def camera_wb_rows(
    project_dir: Path, frames: Sequence[FrameMeta]
) -> list[np.ndarray | None] | None:
    """The stored camera white balance (SEQ-R14) of each frame, None for a frame with no
    ``frames.csv`` row or no value; None for the whole list when there is no file that matches
    ``frames.csv`` (an older project). Reads only."""
    names = cache_names(project_dir)
    wb = _load_wb(project_dir, names)
    if wb is None:
        return None
    row = {name_key(name): i for i, name in enumerate(names)}
    found = [wb[row[k]] if (k := name_key(f.path.name)) in row else None for f in frames]
    return [None if w is None or np.isnan(w).any() else w for w in found]


def _wb_row(wb: Sequence[float] | None) -> np.ndarray:
    """The R, G, B multipliers of a decoder's answer; NaN where it gave none."""
    if wb is None or len(wb) < 3:
        return np.full(3, math.nan)
    return np.asarray(wb[:3], np.float64)


def _write_wb(project_dir: Path, array: np.ndarray) -> None:
    target = Path(project_dir) / WB_FILE
    temp = target.with_name(target.name + ".tmp")
    save_npy(temp, array)
    replace(temp, target)


def _write_part(project_dir: Path, known: dict[str, np.ndarray]) -> None:
    """Keep ``known`` (file name to grid) for the next run; with none, delete the partial file."""
    target = Path(project_dir) / PART_FILE
    if not known:
        if target.exists():
            delete(target)
        return
    width = max(len(name) for name in known)
    kind = np.dtype([("name", f"U{width}"), ("grid", np.float32, next(iter(known.values())).shape)])
    part = np.empty(len(known), kind)
    for i, (name, grid) in enumerate(known.items()):
        part[i] = (name, grid)
    temp = target.with_name(target.name + ".tmp")
    save_npy(temp, part)
    replace(temp, target)


def cached_lums(project_dir: Path, frames: Sequence[FrameMeta]) -> dict[int, float]:
    """The cached whole-frame brightness `meter_frames` would reuse, by frame index: finite,
    same size and modification time, browse JPEG present. Reads only; used to show a restored
    folder's values at once."""
    cache = {name_key(n): v for n, v in load_cache(project_dir).items()}
    stamps = {name_key(n): v for n, v in cache_stamps(project_dir).items()}
    found = {}
    for i, frame in enumerate(frames):
        key = name_key(frame.path.name)
        if _is_cached(project_dir, frame, cache.get(key), stamps.get(key), file_stamp(frame.path)):
            found[i] = cache[key]
    return found


def _refuse_cut(path) -> None:
    """The decoder of a photo that is cut short: LibRaw may open it, with a wrong brightness."""
    raise ValueError("the file ends before its picture data does")


def _is_cached(project_dir: Path, frame: FrameMeta, cached, cached_stamp, stamp) -> bool:
    return (
        cached is not None
        and math.isfinite(cached)
        and not frame.cut_short
        and same_stamp(cached_stamp, stamp)
        and browse_path(project_dir, frame).is_file()
    )


def meter_frames(
    project_dir: Path,
    frames: Sequence[FrameMeta],
    locked_wb=None,
    decoder=decode_frame,
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int, float], None] | None = None,
    on_progress: Callable[[MeterProgress], None] | None = None,
    remeter: bool = False,
    store: bool = True,
) -> MeterResult:
    """Meter and browse-render ``frames``; return ``lum`` by frame index and the skipped indices.
    A frame that is cut short is not decoded: its ``lum`` is NaN, like one that cannot be decoded.

    ``cancelled`` is checked right before each decode; once true no new frame starts and frames
    in flight finish. ``progress(index, lum)`` is called from a worker thread for each frame done,
    cached or not. The cache is rewritten at the end, also after a cancel. ``remeter`` decodes
    again the cached frames that have no grid row or no camera white balance record (their browse
    JPEG is kept) so both files are complete; without it such frames are not decoded and no grid
    or record is written for them. ``on_progress`` gets
    one `MeterProgress` per frame, serialised: cached frames first (``done`` counts up from 1),
    then decoded ones; the estimate comes from the frames decoded in this run (SEQ-R5).
    With ``store`` false nothing is written or deleted (no folder, cache file, grid or browse JPEG);
    an existing cache is still read to skip decoding. An `OSError` of a write carries ``metered``,
    the result when the decoding was done (the writes at the end failed), else None.
    """
    project_dir = Path(project_dir)
    cache = {name_key(n): v for n, v in load_cache(project_dir).items()}
    cached_stamps = {name_key(n): v for n, v in cache_stamps(project_dir).items()}
    old_names = cache_names(project_dir)
    old_grid = _load_grid(project_dir, old_names)
    if old_grid is not None:
        known = {name_key(name): old_grid[i] for i, name in enumerate(old_names)}
    else:
        known = {name_key(n): g for n, g in _load_part(project_dir).items()}
    old_wb = _load_wb(project_dir, old_names)
    known_wb = (
        {name_key(name): old_wb[i] for i, name in enumerate(old_names)}
        if old_wb is not None
        else {}
    )
    result = MeterResult()
    todo: list[int] = []
    lock = threading.Lock()
    state: dict = {"done": 0, "decoded": 0, "start": None}
    total = len(frames)

    def report(decoded: bool) -> None:
        if not on_progress:
            return
        with lock:
            state["done"] += 1
            remaining = None
            if decoded:
                state["decoded"] += 1
            if state["decoded"] >= MIN_DECODED_FOR_ESTIMATE:
                per_frame = (time.monotonic() - state["start"]) / state["decoded"]
                remaining = max(0.0, (total - state["done"]) * per_frame)
            on_progress(MeterProgress(state["done"], total, remaining))

    regrid: set[int] = set()
    carried: dict[int, np.ndarray] = {}
    carried_wb: dict[int, np.ndarray] = {}
    gridless = False
    wbless = False
    stamps = {i: file_stamp(frame.path) for i, frame in enumerate(frames)}
    for i, frame in enumerate(frames):
        key = name_key(frame.path.name)
        cached = cache.get(key)
        if _is_cached(project_dir, frame, cached, cached_stamps.get(key), stamps[i]):
            result.lum[i] = cached
            if key in known:
                carried[i] = known[key]
            if key in known_wb:
                carried_wb[i] = known_wb[key]
            if remeter and (key not in known or key not in known_wb):
                todo.append(i)
                regrid.add(i)
                continue
            gridless = gridless or key not in known
            wbless = wbless or key not in known_wb
            if progress:
                progress(i, cached)
            report(False)
        else:
            todo.append(i)

    failed: list[OSError] = []

    def work(i: int) -> tuple[float, np.ndarray | None, list[float] | None] | None:
        if cancelled():
            return None
        with lock:
            if state["start"] is None:
                state["start"] = time.monotonic()
        try:
            lum, grid, wb = make_browse_grid(
                frames[i].path,
                browse_path(project_dir, frames[i]),
                locked_wb,
                _refuse_cut if frames[i].cut_short else decoder,
                write_image=store and not failed and i not in regrid,
            )
        except OSError as error:
            if isinstance(error, FootageWriteError | GuardNotInitialisedError):
                raise
            failed.append(error)  # keep the decoded frame; later frames are only metered
            lum, grid, wb = error.metering
        if progress:
            progress(i, lum)
        report(True)
        return lum, grid, wb

    decoded: dict[int, np.ndarray | None] = {}
    decoded_wb: dict[int, list[float] | None] = {}
    try:
        if todo and store:
            _make_cache_dir(project_dir)
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for i, done in zip(todo, pool.map(work, todo), strict=True):
                if done is None:
                    if i in regrid:  # cancelled before its rows were made: keep the cached ones
                        gridless = gridless or i not in carried
                        wbless = wbless or i not in carried_wb
                    else:
                        result.not_processed.append(i)
                else:
                    result.lum[i], decoded[i], decoded_wb[i] = done
    except OSError as error:
        error.metered = None  # a write before any decode (the folders)
        raise
    result.grids = {
        i: g
        for i in result.lum
        if (g := carried[i] if i in carried else decoded.get(i)) is not None
    }
    if failed:  # a browse JPEG could not be written: the frames decoded in this run are kept
        failed[0].metered = result
        raise failed[0]
    if not store:
        return result
    try:
        order = sorted(result.lum)
        have = {
            i: g for i in order if (g := carried[i] if i in carried else decoded.get(i)) is not None
        }
        shape = next((g.shape[1:] for g in have.values()), (GRID_SHORT, GRID_LONG))
        have = {i: g for i, g in have.items() if g.shape[1:] == shape}
        # a frame that failed to decode has a zero row (no valid pixel); one never decoded has none
        complete = not gridless and all(i in carried or i in decoded for i in order)
        unchanged = (
            complete
            and not decoded
            and old_grid is not None
            and [frames[i].path.name for i in order] == old_names
        )
        target = project_dir / GRID_FILE
        if not unchanged and target.exists():
            delete(target)  # never leave rows that no longer match frames.csv
        wb_complete = not wbless and all(i in carried_wb or i in decoded_wb for i in order)
        wb_unchanged = (
            wb_complete
            and not decoded_wb
            and old_wb is not None
            and [frames[i].path.name for i in order] == old_names
        )
        wb_target = project_dir / WB_FILE
        if not wb_unchanged and wb_target.exists():
            delete(wb_target)
        _make_cache_dir(project_dir)
        _write_cache(project_dir, frames, result.lum, stamps)
        if wb_complete and not wb_unchanged:
            rows = [carried_wb[i] if i in carried_wb else _wb_row(decoded_wb[i]) for i in order]
            _write_wb(project_dir, np.stack(rows) if rows else np.zeros((0, 3), np.float64))
        if complete:
            if not unchanged:
                zero = np.zeros((2, *shape), np.float32)
                rows = [have.get(i, zero) for i in order]
                _write_grid(
                    project_dir, np.stack(rows) if rows else np.zeros((0, 2, *shape), np.float32)
                )
            _write_part(project_dir, {})
        else:  # no full grid: keep what was decoded, by file name, for the next remeter
            _write_part(project_dir, {frames[i].path.name: g for i, g in have.items()})
    except OSError as error:
        error.metered = result
        raise
    return result
