"""Per-frame LightCraft render and the transition output (TR-R8, LC-R3, LC-R7).

`build_frames` computes the complete `develop.get` parameters of every clip-range frame. Before
that, each in-range "asShot" keyframe becomes a custom white balance with the temp and tint of its
own read-back (LC-R6); nothing is rendered or cached for it.
`render_frames` writes `settings/<stem>.json` and runs `lightcraft-cli render` for each frame,
at most 4 at a time, into `render/<stem>.jpg` through a `<stem>.part.jpg` sibling. A frame is
up to date when its image is whole and its own `render/<stem>.stamp` records the same size,
quality, parameters and photo (`made_from`, `is_current`); `settings/` is shared by `preview/` and
`render/`, so it does not tell what either image was made from. `write_frames_csv` writes
`frames.csv`.
`render_preview` is the VIS-R1 preview: the same render at long edge 960, quality 90, into
`preview/`.
`render_export_frames` renders at the export width with JPEG quality 95 (EXP-R3), larger for a film
that stands across the photos (`export_long_edge`). Before it
makes any folder it checks that the drive holding `render/` has room for the frames that are not up
to date (`lapse.export.check_render_space`, `InsufficientSpaceError`); a disk that fills while
rendering raises the same error naming the drive.
The fallback engine's frames (EXP-R8) are written by `lapse.fallback_render` with a different stamp.
Every write goes through `lapse.guard`.
"""

import errno
import hashlib
import json
import os
import shutil
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import Image

from lapse import guard
from lapse.core.crop import render_long_edge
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
from lapse.i18n import t
from lapse.lightcraft import (
    _DEVELOP_FIELDS,
    LightCraftFormatError,
    LightCraftNotConfigured,
    LightCraftRenderError,
    lightcraft_config,
)
from lapse.project import ensure_base
from lapse.sequence_cache import BROWSE_DIR, file_stamp

FRAMES_FILE = "frames.csv"
MAX_PARALLEL = 4
PREVIEW_SIZE = 960
PREVIEW_QUALITY = 90
EXPORT_JPEG_QUALITY = 95


def _check_complete(params: Mapping, where: str) -> None:
    for name in sorted(_DEVELOP_FIELDS):
        if name not in params:
            raise LightCraftFormatError(t("render.missing_field", where=where, name=name))


def _resolved_keyframes(
    project: Project,
    names: Sequence[str],
    first: int,
    last: int,
    on_phase: Callable[[str, int, int | None], None] | None = None,
) -> dict[str, dict]:
    """The keyframes with every in-range "asShot" white balance replaced by a custom one (LC-R6).

    The read-back's `wb.temp` and `wb.tint` are the effective values; every other field,
    `scale` included, is carried unchanged. Nothing is solved, so `on_phase` gets one
    ("whitebalance", 0, 0).
    """
    keyframes = dict(project.keyframes)
    for k in resolve_keyframes(project.keyframes, names, first, last):
        params = project.keyframes[k.name]
        if k.in_range and params and params["wb"]["mode"] == "asShot":
            resolved = json.loads(json.dumps(project.keyframes[k.name]))
            resolved["wb"]["mode"] = "custom"
            keyframes[k.name] = resolved
    if on_phase:
        on_phase("whitebalance", 0, 0)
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
    base = ensure_base(project_dir, project.footage / names[0], runner=runner)
    _check_complete(base, "base.json")
    for k in resolve_keyframes(project.keyframes, names, first, last):
        if k.in_range and project.keyframes[k.name]:  # an empty one takes no part (KF-R6)
            _check_complete(project.keyframes[k.name], t("render.keyframe_of", name=k.name))
    keyframes = _resolved_keyframes(project, names, first, last, on_phase)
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


def settings_text(params: Mapping) -> str:
    return json.dumps(params, sort_keys=True, ensure_ascii=False, indent=2)


def made_from(photo: Path, settings: str) -> str:
    """The part of a stamp that says what the image was made from: the settings text and the
    photo's size and modification time."""
    digest = hashlib.sha256(settings.encode("utf-8")).hexdigest()
    return f"settings={digest} photo={file_stamp(photo)}"


def is_current(image: Path, stamp_text: str) -> bool:
    """Whether ``image`` was made from what ``stamp_text`` says and is a whole JPEG. One cut short
    or with zeros for a tail (a power cut) does not end with the JPEG end marker."""
    try:
        if image.with_suffix(".stamp").read_bytes() != stamp_text.encode("utf-8"):
            return False
        with image.open("rb") as file:
            file.seek(-2, os.SEEK_END)
            return file.read() == b"\xff\xd9"
    except OSError:
        return False


def _stamp_text(project: Project, frame: FrameResult, size: int, quality: int) -> str:
    source = made_from(project.footage / frame.file, settings_text(frame.params))
    return f"size={size} quality={quality} {source}"


def _pending(
    project_dir: Path,
    project: Project,
    frames: Sequence[FrameResult],
    size: int,
    quality: int,
    folder: str,
) -> list[FrameResult]:
    """The frames that `render_frames` would render: those that are not up to date."""
    return [
        frame
        for frame in frames
        if not is_current(
            project_dir / folder / f"{Path(frame.file).stem}.jpg",
            _stamp_text(project, frame, size, quality),
        )
    ]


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
    failed = threading.Event()
    counted = threading.Lock()
    done = 0
    total = (
        0
        if progress is None
        else len(_pending(project_dir, project, frames, size, quality, folder))
    )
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
        # before the render: a photo that changes meanwhile leaves an image that is not current
        stamp_text = _stamp_text(project, frame, size, quality)
        if is_current(out, stamp_text):
            return
        for old in (out, stamp, part):
            if old.exists():
                delete(old)
        write_text(settings, settings_text(frame.params))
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
                raise LightCraftRenderError(
                    t("render.exit_code", file=frame.file, code=result.returncode)
                )
            if not part.exists():
                raise LightCraftRenderError(t("render.no_output", file=frame.file))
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
            t("export.disk_full", drive=drive), drive, needed, max(needed - free, 0)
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
    project_dir: PathArg,
    project: Project,
    frames: Sequence[FrameResult],
    size: int,
    quality: int,
    folder: str,
) -> None:
    """Delete the image, stamp and `.part.jpg` of each key frame that is not up to date.

    Only files of key frames in `folder` go, through `guard.delete`; nothing is rendered and
    `settings/` is not touched.
    """
    project_dir = Path(project_dir).absolute()
    keys = [f for f in frames if f.is_keyframe]
    for frame in _pending(project_dir, project, keys, size, quality, folder):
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
    delete_old_key_images(project_dir, project, frames, PREVIEW_SIZE, PREVIEW_QUALITY, "preview")
    render_preview(
        project_dir,
        project,
        [f for f in frames if f.is_keyframe],
        cancelled=cancelled,
        runner=runner,
        progress=progress,
    )


def film_picture(
    project_dir: PathArg, project: Project, file: str
) -> tuple[Path, tuple[int, int]] | None:
    """The picture that shows ``file`` as the export will render it, as far as it is known before
    that, and its (width, height): its LightCraft preview, else (always for the fallback engine) its
    browse image, which does not show a crop made in LightCraft."""
    folders = (BROWSE_DIR,) if project.export.engine == "fallback" else ("preview", BROWSE_DIR)
    for folder in folders:
        path = Path(project_dir) / folder / f"{Path(file).stem}.jpg"
        try:
            with Image.open(fp=path) as image:
                return path, image.size
        except (OSError, ValueError):
            continue
    return None


def export_long_edge(project_dir: PathArg, project: Project, frames: Sequence[FrameResult]) -> int:
    """The long edge the export renders at (`crop.render_long_edge`), the preset's when the
    pictures' shape is not known."""
    size, aspect = project.export.size, project.export.aspect
    picture = film_picture(project_dir, project, frames[0].file) if frames else None
    return size[0] if picture is None else render_long_edge(picture[1], size, aspect)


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

    The LightCraft `--size` is `export_long_edge`, the long edge whether the frames come out
    landscape or portrait.

    Raises `ExportSettingsError` before any write or program run when the export settings are
    invalid, and `InsufficientSpaceError` in the same way when the drive holding `render/` cannot
    take the frames that are not up to date (the estimate uses the pixel count of a 16:9 frame of
    that long edge, which portrait shares). ``extra_bytes`` are other frames the same export writes,
    added to that one check.
    """
    validate_export_settings(project.export, project.workflow)
    project_dir = Path(project_dir).absolute()
    size = export_long_edge(project_dir, project, frames)
    pending = _pending(project_dir, project, frames, size, EXPORT_JPEG_QUALITY, "render")
    check_render_space(
        project_dir,
        estimate_render_bytes(len(pending), _frame_size(size)) + extra_bytes,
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
