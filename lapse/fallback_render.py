"""The fallback render of step 7 (EXP-R8): no LightCraft, no grading, no deflicker LUT.

Each clip-range frame is decoded once (`FallbackDecoder.decode`: black border cropped, orientation
applied, long edge exactly the export width), given the fixed default look with the white balance
of the clip range's first frame locked, plus the level correction (TR-R4), and written as JPEG
quality 95 to `render/<stem>.jpg` through a `<stem>.part.jpg` sibling, with the same naming and
folder as the LightCraft frames. `render/<stem>.stamp` records the engine and every input of the
frame (`engine=fallback size=.. quality=.. corr=.. wb=.. src=<ARW size>:<mtime_ns>`), so a frame
left by the other engine, or by other inputs, is rendered again and a matching one is kept.
`fallback_frames` is the clip range's frame list without LightCraft (no keyframe, no base).
`RAW_DECODER` is the rawpy implementation; tests pass a stand-in. No Qt; every write goes through
`lapse.guard`.
"""

import errno
import shutil
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import rawpy
from PIL import Image

from lapse import guard
from lapse.core.export_settings import validate_export_settings
from lapse.core.level import level
from lapse.core.look import render_frame
from lapse.core.meter import decode_linear, resize_to_long_edge
from lapse.core.project import Project
from lapse.core.transition_frames import FrameResult
from lapse.export import (
    InsufficientSpaceError,
    check_render_space,
    drive_label,
    estimate_render_bytes,
)
from lapse.guard import PathArg, delete, make_dir, replace, save_image, write_text
from lapse.i18n import t
from lapse.render import EXPORT_JPEG_QUALITY, _frame_size, export_long_edge

FALLBACK_MAX_PARALLEL = 2


class FallbackRenderError(RuntimeError):
    """A frame could not be decoded; the message names the file."""


class FallbackDecoder(NamedTuple):
    """`camera_wb(path)`: the file's camera white balance multipliers, None when unreadable or
    not above 0.00001. `decode(path, long_edge)`: float32 linear sRGB in [0, 1], H x W x 3, black
    border cropped, orientation applied, long edge exactly `long_edge`, aspect kept."""

    camera_wb: Callable[[PathArg], tuple[float, ...] | None]
    decode: Callable[[PathArg, int], np.ndarray]


def _camera_wb(path: PathArg) -> tuple[float, ...] | None:
    try:
        with rawpy.imread(str(path)) as raw:
            wb = tuple(float(v) for v in raw.camera_whitebalance)
    except Exception:
        return None
    return wb if wb and wb[0] > 0.00001 else None


def _decode(path: PathArg, long_edge: int) -> np.ndarray:
    """Half size when the active area is at least twice the long edge, else full size; then one
    Lanczos resize in linear light to the exact long edge."""
    with rawpy.imread(str(path)) as raw:
        sizes = raw.sizes
        active = max(int(sizes.crop_width), int(sizes.crop_height)) or max(
            int(sizes.width), int(sizes.height)
        )
        lin = decode_linear(raw, half_size=active >= 2 * long_edge)
    return resize_to_long_edge(lin, long_edge)


RAW_DECODER = FallbackDecoder(_camera_wb, _decode)


def applied_corr(project: Project, frame: FrameResult) -> float:
    """The level correction in EV the frame gets: `corr x strength / 100`, 0 when level is off."""
    settings = project.level
    if not settings.enabled or not np.isfinite(frame.corr):
        return 0.0
    return float(frame.corr * settings.strength / 100)


def fallback_frames(
    project: Project, names: Sequence[str], lum: Sequence[float], exposure: Sequence[float]
) -> list[FrameResult]:
    """The clip-range frames without LightCraft: position, file, `lum` and the level `corr`
    (TR-R5); no parameters and no keyframe."""
    if project.clip_range is None:
        raise ValueError("the project has no clip range")
    first, last = project.clip_range
    lum_range = np.asarray(lum, dtype=float)[first : last + 1]
    exposure_range = np.asarray(exposure, dtype=float)[first : last + 1]
    corr = level(lum_range, exposure_range).corr
    return [
        FrameResult(position, names[position], float(lum_range[i]), float(corr[i]), {}, False)
        for i, position in enumerate(range(first, last + 1))
    ]


def _stamp_text(
    project: Project, frame: FrameResult, size: int, quality: int, locked_wb: Any
) -> str:
    stat = (project.footage / frame.file).stat()
    return (
        f"engine=fallback size={size} quality={quality} corr={applied_corr(project, frame)!r} "
        f"wb={locked_wb!r} src={stat.st_size}:{stat.st_mtime_ns}"
    )


def _is_current(render_dir: Path, stem: str, text: str) -> bool:
    stamp = render_dir / f"{stem}.stamp"
    return (
        (render_dir / f"{stem}.jpg").exists()
        and stamp.exists()
        and stamp.read_text(encoding="utf-8") == text
    )


def _pending(
    project_dir: Path,
    project: Project,
    frames: Sequence[FrameResult],
    size: int,
    quality: int,
    locked_wb: Any,
) -> list[FrameResult]:
    return [
        frame
        for frame in frames
        if not _is_current(
            project_dir / "render",
            Path(frame.file).stem,
            _stamp_text(project, frame, size, quality, locked_wb),
        )
    ]


def _locked_wb(frames: Sequence[FrameResult], project: Project, decoder: FallbackDecoder):
    return decoder.camera_wb(project.footage / frames[0].file) if frames else None


def render_fallback_frames(
    project_dir: PathArg,
    project: Project,
    frames: Sequence[FrameResult],
    *,
    size: int,
    quality: int,
    decoder: FallbackDecoder = RAW_DECODER,
    cancelled: Callable[[], bool] = lambda: False,
    disk_usage: Callable[[PathArg], Any] = shutil.disk_usage,
    progress: Callable[[int, int], None] | None = None,
) -> None:
    """Render the frames that are not up to date into `render/` (EXP-R8, EXP-R3).

    `progress(done, total)` is called with 0 before the first frame and after each frame written
    now (from a worker thread, never two at once), `total` being the frames not up to date.
    The white balance of `frames[0]` is read once, before any frame.

    Raises `FallbackRenderError` naming the file for a frame that cannot be decoded,
    `guard.RunCancelled` once `cancelled` is true (after every worker has stopped), and
    `InsufficientSpaceError` when the disk is full (ENOSPC). Frames not yet started are not started
    after a failure; no `.part.jpg` stays.
    """
    locked_wb = _locked_wb(frames, project, decoder)
    _render(
        Path(project_dir).absolute(),
        project,
        frames,
        size,
        quality,
        decoder,
        cancelled,
        disk_usage,
        progress,
        locked_wb,
    )


def _render(
    project_dir: Path,
    project: Project,
    frames: Sequence[FrameResult],
    size: int,
    quality: int,
    decoder: FallbackDecoder,
    cancelled: Callable[[], bool],
    disk_usage: Callable[[PathArg], Any],
    progress: Callable[[int, int], None] | None,
    locked_wb: Any,
) -> None:
    render_dir = project_dir / "render"
    make_dir(render_dir, parents=True, exist_ok=True)
    failed = threading.Event()
    counted = threading.Lock()
    done = 0
    total = (
        0
        if progress is None
        else len(_pending(project_dir, project, frames, size, quality, locked_wb))
    )
    if progress is not None:
        progress(0, total)
    first_file = frames[0].file if frames else None

    def render_one(frame: FrameResult) -> None:
        nonlocal done
        if cancelled():
            raise guard.RunCancelled("cancelled before starting a render")
        if failed.is_set():
            return
        stem = Path(frame.file).stem
        out = render_dir / f"{stem}.jpg"
        part = render_dir / f"{stem}.part.jpg"
        stamp = render_dir / f"{stem}.stamp"
        text = _stamp_text(project, frame, size, quality, locked_wb)
        if _is_current(render_dir, stem, text):
            return
        for old in (out, stamp, part):
            if old.exists():
                delete(old)
        source = project.footage / frame.file
        try:
            lin = decoder.decode(source, size)
        except Exception as error:
            raise FallbackRenderError(f"decode {frame.file}: {error}") from error
        if cancelled():
            raise guard.RunCancelled("cancelled after a decode")
        frame_wb = locked_wb if frame.file == first_file else decoder.camera_wb(source)
        rgb = render_frame(lin, locked_wb, frame_wb, applied_corr(project, frame))
        del lin
        try:
            save_image(Image.fromarray(rgb, "RGB"), part, quality=quality)
            replace(part, out)
            write_text(stamp, text)
        except BaseException:
            if part.exists():
                delete(part)
            raise
        if progress is not None:
            with counted:
                done += 1
                progress(done, total)

    def job(frame: FrameResult) -> None:
        try:
            render_one(frame)
        except guard.RunCancelled:
            raise
        except OSError as error:
            failed.set()
            if error.errno != errno.ENOSPC:
                raise
            needed = estimate_render_bytes(1, _frame_size(size))
            drive = drive_label(project_dir)
            free = disk_usage(project_dir).free
            raise InsufficientSpaceError(
                t("export.disk_full", drive=drive), drive, needed, max(needed - free, 0)
            ) from error
        except BaseException:
            failed.set()
            raise

    with ThreadPoolExecutor(max_workers=FALLBACK_MAX_PARALLEL) as pool:
        futures = [pool.submit(job, frame) for frame in frames]
    errors = [e for e in (f.exception() for f in futures) if e is not None]
    for error in errors:
        if not isinstance(error, guard.RunCancelled):
            raise error
    if errors:
        raise errors[0]


def render_fallback_export_frames(
    project_dir: PathArg,
    project: Project,
    frames: Sequence[FrameResult],
    *,
    decoder: FallbackDecoder = RAW_DECODER,
    cancelled: Callable[[], bool] = lambda: False,
    disk_usage: Callable[[PathArg], Any] = shutil.disk_usage,
    progress: Callable[[int, int], None] | None = None,
    extra_bytes: int = 0,
) -> None:
    """Render the frames at the export size, JPEG quality 95 (EXP-R3, EXP-R8).

    The long edge is `export_long_edge`, as for the LightCraft frames.
    Raises `ExportSettingsError` before any write when the export settings are invalid, and
    `InsufficientSpaceError` in the same way (before any folder or decode) when the drive holding
    `render/` cannot take the frames that are not up to date plus ``extra_bytes``.
    """
    validate_export_settings(project.export, project.workflow)
    project_dir = Path(project_dir).absolute()
    size = export_long_edge(project_dir, project, frames)
    locked_wb = _locked_wb(frames, project, decoder)
    pending = _pending(project_dir, project, frames, size, EXPORT_JPEG_QUALITY, locked_wb)
    check_render_space(
        project_dir,
        estimate_render_bytes(len(pending), _frame_size(size)) + extra_bytes,
        disk_usage=disk_usage,
    )
    _render(
        project_dir,
        project,
        frames,
        size,
        EXPORT_JPEG_QUALITY,
        decoder,
        cancelled,
        disk_usage,
        progress,
        locked_wb,
    )
