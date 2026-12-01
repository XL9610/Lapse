"""Per-frame LightCraft render and the transition output (TR-R8, LC-R3, LC-R7).

`build_frames` computes the complete `develop.get` parameters of every clip-range frame. Before
that, the as-shot white balance of each in-range keyframe is resolved one keyframe at a time in
the calling thread (`resolve_white_balance` shares probe files, so it never runs in parallel).
`render_frames` writes `settings/<stem>.json` and runs `lightcraft-cli render` for each frame,
at most 4 at a time, into `render/<stem>.jpg` through a `<stem>.part.jpg` sibling. A frame is
up to date when its image exists, its settings file is byte-identical to the new parameters and
`render/<stem>.stamp` records the same size and quality. `write_frames_csv` writes `frames.csv`.
`render_preview` is the VIS-R1 preview: the same render at long edge 960, quality 90, into
`preview/`.
`render_export_frames` renders at the export width with JPEG quality 95 (EXP-R3). Before it
makes any folder it checks that the drive holding `render/` has room for the frames that are not up
to date (`lapse.export.check_render_space`, `InsufficientSpaceError`); a disk that fills while
rendering raises the same error naming the drive.
The fallback engine's frames (EXP-R8) are written by `lapse.fallback_render` with a different stamp.
Every write goes through `lapse.guard`.
"""

import errno
import json
import shutil
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from lapse import guard
from lapse.core.export_settings import validate_export_settings
from lapse.core.keyframes import resolve_keyframes
from lapse.core.project import Project
from lapse.core.transition_frames import FrameResult, frames_csv, transition_frames
from lapse.export import (
    InsufficientSpaceError,
    check_render_space,
    drive_label,
    estimate_render_bytes,
)
from lapse.guard import PathArg, delete, make_dir, replace, run, write_text
from lapse.lightcraft import (
    _DEVELOP_FIELDS,
    Grading,
    LightCraftFormatError,
    LightCraftNotConfigured,
    LightCraftRenderError,
    WhiteBalance,
    lightcraft_config,
    make_render,
    resolve_white_balance,
)
from lapse.project import read_base

FRAMES_FILE = "frames.csv"
MAX_PARALLEL = 4
PREVIEW_SIZE = 960
PREVIEW_QUALITY = 90
EXPORT_JPEG_QUALITY = 95


def _check_complete(params: Mapping, where: str) -> None:
    for name in sorted(_DEVELOP_FIELDS):
        if name not in params:
            raise LightCraftFormatError(f"develop.get: {where} 缺少字段 {name}")


def _resolved_keyframes(
    project_dir: Path,
    project: Project,
    names: Sequence[str],
    first: int,
    last: int,
    runner: Callable[..., Any],
    on_phase: Callable[[str, int, int | None], None] | None = None,
) -> dict[str, dict]:
    """The keyframes with every in-range "asShot" white balance replaced by a custom one.

    `on_phase("whitebalance", done, total)` reports before the first and after each one.
    """
    keyframes = dict(project.keyframes)
    as_shot = [
        k.name
        for k in resolve_keyframes(project.keyframes, names, first, last)
        if k.in_range and project.keyframes[k.name]["wb"]["mode"] == "asShot"
    ]
    if on_phase:
        on_phase("whitebalance", 0, len(as_shot))
    for done, name in enumerate(as_shot, start=1):
        params = project.keyframes[name]
        grading = Grading(
            0,
            name,
            params["light"]["exposure"],
            params["light"]["contrast"],
            WhiteBalance(params["wb"]["mode"], params["wb"]["temp"], params["wb"]["tint"]),
            params,
        )
        work = project_dir / "cache"
        wb = resolve_white_balance(
            project.footage / name, grading, make_render(grading, work, runner=runner), work
        )
        resolved = json.loads(json.dumps(params))
        resolved["wb"].update(mode=wb.mode, temp=wb.temp, tint=wb.tint)
        keyframes[name] = resolved
        if on_phase:
            on_phase("whitebalance", done, len(as_shot))
    return keyframes


def build_frames(
    project_dir: PathArg,
    project: Project,
    names: Sequence[str],
    lum: Sequence[float],
    exposure: Sequence[float],
    *,
    runner: Callable[..., Any] = run,
    on_phase: Callable[[str, int, int | None], None] | None = None,
) -> list[FrameResult]:
    """The per-frame results of the clip range (TR-R8); nothing is written to the project.

    `on_phase` gets the white-balance events of `_resolved_keyframes`, then ("transition", 0, None).

    Raises `LightCraftNotConfigured` before any program runs, and `LightCraftFormatError` naming
    the field when the base or an in-range keyframe lacks a known top-level `develop.get` field.
    """
    project_dir = Path(project_dir)
    config = lightcraft_config()
    if config.cli is None:
        raise LightCraftNotConfigured(config.status)
    if project.clip_range is None:
        raise ValueError("the project has no clip range")
    first, last = project.clip_range
    base = read_base(project_dir)
    _check_complete(base, "base.json")
    for k in resolve_keyframes(project.keyframes, names, first, last):
        if k.in_range:
            _check_complete(project.keyframes[k.name], f"关键帧 {k.name}")
    keyframes = _resolved_keyframes(project_dir, project, names, first, last, runner, on_phase)
    if on_phase:
        on_phase("transition", 0, None)
    return transition_frames(
        keyframes,
        names,
        lum,
        exposure,
        first,
        last,
        base,
        level_enabled=project.level.enabled,
        level_strength=project.level.strength,
        curve=project.curve,
    )


def _settings_text(params: Mapping) -> str:
    return json.dumps(params, sort_keys=True, ensure_ascii=False, indent=2)


def _up_to_date(out: Path, settings: Path, stamp: Path, text: str, stamp_text: str) -> bool:
    return (
        out.exists()
        and settings.exists()
        and settings.read_text(encoding="utf-8") == text
        and stamp.exists()
        and stamp.read_text(encoding="utf-8") == stamp_text
    )


def _pending(
    project_dir: Path, frames: Sequence[FrameResult], size: int, quality: int, folder: str
) -> list[FrameResult]:
    """The frames that `render_frames` would render: those that are not up to date."""
    stamp_text = f"size={size} quality={quality}"
    pending = []
    for frame in frames:
        stem = Path(frame.file).stem
        if not _up_to_date(
            project_dir / folder / f"{stem}.jpg",
            project_dir / "settings" / f"{stem}.json",
            project_dir / folder / f"{stem}.stamp",
            _settings_text(frame.params),
            stamp_text,
        ):
            pending.append(frame)
    return pending


def _frame_size(size: int) -> tuple[int, int]:
    """The pixel size of a 16:9 frame of long edge `size`."""
    return size, size * 9 // 16


def render_frames(
    project_dir: PathArg,
    project: Project,
    frames: Sequence[FrameResult],
    *,
    size: int,
    quality: int,
    folder: str = "render",
    cancelled: Callable[[], bool] = lambda: False,
    runner: Callable[..., Any] = run,
    disk_usage: Callable[[PathArg], Any] = shutil.disk_usage,
    progress: Callable[[int, int], None] | None = None,
) -> None:
    """Write each frame's settings and render the frames that are not up to date (LC-R7).

    `progress(done, total)` is called with 0 before the first render and after each rendered
    frame, `total` being the frames that are not up to date (from any worker thread, never two
    at once).

    Raises `LightCraftNotConfigured` before writing anything, `LightCraftRenderError` naming the
    frame and exit code for a failed render (frames not yet started are then not started), and
    `guard.RunCancelled` once `cancelled` is true, after every worker has stopped, and
    `InsufficientSpaceError` when the disk is full (ENOSPC, or a failed render with less free space
    than one frame needs). The images,
    `.part.jpg` files and stamps go into the project sub-folder `folder`; `settings/` is shared.
    """
    config = lightcraft_config()
    if config.cli is None:
        raise LightCraftNotConfigured(config.status)
    cli = config.cli
    for frame in frames:
        _check_complete(frame.params, frame.file)
    project_dir = Path(project_dir).absolute()
    settings_dir, render_dir = project_dir / "settings", project_dir / folder
    make_dir(settings_dir, parents=True, exist_ok=True)
    make_dir(render_dir, parents=True, exist_ok=True)
    stamp_text = f"size={size} quality={quality}"
    failed = threading.Event()
    counted = threading.Lock()
    done = 0
    total = 0 if progress is None else len(_pending(project_dir, frames, size, quality, folder))
    if progress is not None:
        progress(0, total)

    def render_one(frame: FrameResult) -> None:
        nonlocal done
        if cancelled():
            raise guard.RunCancelled("cancelled before starting a render")
        if failed.is_set():
            return
        stem = Path(frame.file).stem
        settings = settings_dir / f"{stem}.json"
        out = render_dir / f"{stem}.jpg"
        part = render_dir / f"{stem}.part.jpg"
        stamp = render_dir / f"{stem}.stamp"
        text = _settings_text(frame.params)
        if _up_to_date(out, settings, stamp, text, stamp_text):
            return
        for old in (out, stamp, part):
            if old.exists():
                delete(old)
        write_text(settings, text)
        args: list[PathArg] = [
            cli,
            "render",
            project.footage / frame.file,
            "-o",
            part,
            "--settings",
            settings,
            "--size",
            str(size),
            "--quality",
            str(quality),
        ]
        try:
            result = run_one(args, part)
            if result.returncode != 0:
                raise LightCraftRenderError(f"render {frame.file}: 退出码为 {result.returncode}")
            if not part.exists():
                raise LightCraftRenderError(f"render {frame.file}: 退出码为 0 但没有输出文件")
            replace(part, out)
            write_text(stamp, stamp_text)
            if progress is not None:
                with counted:
                    done += 1
                    progress(done, total)
        except BaseException:
            if part.exists():
                delete(part)
            raise

    def run_one(args: list[PathArg], part: Path):
        return runner(args, outputs=[part], cwd=project_dir, cancelled=cancelled)

    def full(needed: int) -> InsufficientSpaceError:
        drive = drive_label(project_dir)
        free = disk_usage(project_dir).free
        return InsufficientSpaceError(
            f"{drive}空间写满了，导出中断", drive, needed, max(needed - free, 0)
        )

    def job(frame: FrameResult) -> None:
        try:
            render_one(frame)
        except OSError as error:
            if error.errno != errno.ENOSPC:
                raise
            failed.set()
            raise full(estimate_render_bytes(1, _frame_size(size))) from error
        except LightCraftRenderError:
            failed.set()
            one = estimate_render_bytes(1, _frame_size(size))
            if disk_usage(project_dir).free < one:
                raise full(one) from None
            raise

    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        futures = [pool.submit(job, frame) for frame in frames]
    errors = [e for e in (f.exception() for f in futures) if e is not None]
    for error in errors:
        if not isinstance(error, guard.RunCancelled):
            raise error
    if errors:
        raise errors[0]


def render_preview(
    project_dir: PathArg,
    project: Project,
    frames: Sequence[FrameResult],
    *,
    cancelled: Callable[[], bool] = lambda: False,
    runner: Callable[..., Any] = run,
    progress: Callable[[int, int], None] | None = None,
) -> None:
    """Render every frame at long edge 960, quality 90, into `preview/` (VIS-R1).

    `progress(done, total)` is `render_frames`' (total = the frames not up to date)."""
    render_frames(
        project_dir,
        project,
        frames,
        size=PREVIEW_SIZE,
        quality=PREVIEW_QUALITY,
        folder="preview",
        cancelled=cancelled,
        runner=runner,
        progress=progress,
    )


def delete_old_key_images(
    project_dir: PathArg, frames: Sequence[FrameResult], size: int, quality: int, folder: str
) -> None:
    """Delete the image, stamp and `.part.jpg` of each key frame that is not up to date.

    Only files of key frames in `folder` go, through `guard.delete`; nothing is rendered and
    `settings/` is not touched.
    """
    project_dir = Path(project_dir).absolute()
    keys = [f for f in frames if f.is_keyframe]
    for frame in _pending(project_dir, keys, size, quality, folder):
        stem = Path(frame.file).stem
        for suffix in (".jpg", ".stamp", ".part.jpg"):
            old = project_dir / folder / f"{stem}{suffix}"
            if old.exists():
                delete(old)


def render_key_frames(
    project_dir: PathArg,
    project: Project,
    frames: Sequence[FrameResult],
    *,
    cancelled: Callable[[], bool] = lambda: False,
    runner: Callable[..., Any] = run,
    progress: Callable[[int, int], None] | None = None,
) -> None:
    """Render only the key frames of `frames` like `render_preview` (step 4 task's last stage).

    The key frame images that are not up to date are deleted first, so no old picture stays if
    the render stops early.
    """
    delete_old_key_images(project_dir, frames, PREVIEW_SIZE, PREVIEW_QUALITY, "preview")
    render_preview(
        project_dir,
        project,
        [f for f in frames if f.is_keyframe],
        cancelled=cancelled,
        runner=runner,
        progress=progress,
    )


def render_export_frames(
    project_dir: PathArg,
    project: Project,
    frames: Sequence[FrameResult],
    *,
    cancelled: Callable[[], bool] = lambda: False,
    runner: Callable[..., Any] = run,
    disk_usage: Callable[[PathArg], Any] = shutil.disk_usage,
    progress: Callable[[int, int], None] | None = None,
    extra_bytes: int = 0,
) -> None:
    """Render the frames at the export size, JPEG quality 95 (EXP-R3).

    The stored size is a landscape preset and its width is the LightCraft `--size`, which is the
    long edge whether the frames come out landscape or portrait.

    Raises `ExportSettingsError` before any write or program run when the export settings are
    invalid, and `InsufficientSpaceError` in the same way when the drive holding `render/` cannot
    take the frames that are not up to date (the estimate uses the landscape preset's pixel count,
    which portrait shares). ``extra_bytes`` are other frames the same export writes, added to that
    one check.
    """
    validate_export_settings(project.export, project.workflow)
    project_dir = Path(project_dir).absolute()
    size = project.export.size[0]
    pending = _pending(project_dir, frames, size, EXPORT_JPEG_QUALITY, "render")
    check_render_space(
        project_dir,
        estimate_render_bytes(len(pending), project.export.size) + extra_bytes,
        disk_usage=disk_usage,
    )
    render_frames(
        project_dir,
        project,
        frames,
        size=size,
        quality=EXPORT_JPEG_QUALITY,
        cancelled=cancelled,
        runner=runner,
        disk_usage=disk_usage,
        progress=progress,
    )


def write_frames_csv(project_dir: PathArg, frames: Sequence[FrameResult]) -> Path:
    """Write `frames.csv` at the project root (TR-R8)."""
    return write_text(Path(project_dir) / FRAMES_FILE, frames_csv(frames))
