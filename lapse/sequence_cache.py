"""Parallel metering and browse images with the project cache (SEQ-R5, PRJ-R5).

Frames are metered on WORKERS threads, one decode each (through `make_browse`). Results are kept
in ``cache/frames.csv``; a frame with a finite ``lum_ev`` and its browse JPEG on disk is not
decoded again. Every write goes through `lapse.guard`.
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

from lapse.browse import make_browse
from lapse.core.frames import FrameMeta
from lapse.core.meter import decode_frame
from lapse.guard import replace, write_text

WORKERS = 4
MIN_DECODED_FOR_ESTIMATE = 10
CACHE_FILE = "cache/frames.csv"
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


@dataclass(frozen=True)
class MeterProgress:
    """Frames done of ``total``; ``remaining_s`` is None until 10 frames were decoded this run."""

    done: int
    total: int
    remaining_s: float | None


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


def meter_frames(
    project_dir: Path,
    frames: Sequence[FrameMeta],
    locked_wb=None,
    decoder=decode_frame,
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int, float], None] | None = None,
    on_progress: Callable[[MeterProgress], None] | None = None,
) -> MeterResult:
    """Meter and browse-render ``frames``; return ``lum`` by frame index and the skipped indices.

    ``cancelled`` is checked right before each decode; once true no new frame starts and frames
    in flight finish. ``progress(index, lum)`` is called from a worker thread for each frame done,
    cached or not. The cache is rewritten at the end, also after a cancel. ``on_progress`` gets
    one `MeterProgress` per frame, serialised: cached frames first (``done`` counts up from 1),
    then decoded ones; the estimate comes from the frames decoded in this run (SEQ-R5).
    """
    project_dir = Path(project_dir)
    cache = load_cache(project_dir)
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

    for i, frame in enumerate(frames):
        cached = cache.get(frame.path.name)
        if (
            cached is not None
            and math.isfinite(cached)
            and browse_path(project_dir, frame).is_file()
        ):
            result.lum[i] = cached
            if progress:
                progress(i, cached)
            report(False)
        else:
            todo.append(i)

    def work(i: int) -> float | None:
        if cancelled():
            return None
        with lock:
            if state["start"] is None:
                state["start"] = time.monotonic()
        lum = make_browse(frames[i].path, browse_path(project_dir, frames[i]), locked_wb, decoder)
        if progress:
            progress(i, lum)
        report(True)
        return lum

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for i, lum in zip(todo, pool.map(work, todo), strict=True):
            if lum is None:
                result.not_processed.append(i)
            else:
                result.lum[i] = lum
    _write_cache(project_dir, frames, result.lum)
    return result
