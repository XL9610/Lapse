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
`render_export_frames` renders at the export width with JPEG quality 95 (EXP-R3).
Every write goes through `lapse.guard`.
"""

import json
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from lapse import guard
from lapse.core.export_settings import validate_export_settings
from lapse.core.project import Project
from lapse.core.transition_frames import FrameResult, frames_csv, transition_frames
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
) -> dict[str, dict]:
    """The keyframes with every in-range "asShot" white balance replaced by a custom one."""
    index = {name: i for i, name in enumerate(names)}
    in_range = sorted(
        (index[n], n) for n in project.keyframes if n in index and first <= index[n] <= last
    )
    keyframes = dict(project.keyframes)
    for _, name in in_range:
        params = project.keyframes[name]
        if params["wb"]["mode"] != "asShot":
            continue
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
    return keyframes


def build_frames(
    project_dir: PathArg,
    project: Project,
    names: Sequence[str],
    lum: Sequence[float],
    exposure: Sequence[float],
    *,
    runner: Callable[..., Any] = run,
) -> list[FrameResult]:
    """The per-frame results of the clip range (TR-R8); nothing is written to the project.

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
    index = {name: i for i, name in enumerate(names)}
    for name, params in project.keyframes.items():
        if name in index and first <= index[name] <= last:
            _check_complete(params, f"关键帧 {name}")
    keyframes = _resolved_keyframes(project_dir, project, names, first, last, runner)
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
) -> None:
    """Write each frame's settings and render the frames that are not up to date (LC-R7).

    Raises `LightCraftNotConfigured` before writing anything, `LightCraftRenderError` naming the
    frame and exit code for a failed render (frames not yet started are then not started), and
    `guard.RunCancelled` once `cancelled` is true, after every worker has stopped. The images,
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

    def render_one(frame: FrameResult) -> None:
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
        if (
            out.exists()
            and settings.exists()
            and settings.read_text(encoding="utf-8") == text
            and stamp.exists()
            and stamp.read_text(encoding="utf-8") == stamp_text
        ):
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
        except BaseException:
            if part.exists():
                delete(part)
            raise

    def run_one(args: list[PathArg], part: Path):
        return runner(args, outputs=[part], cwd=project_dir, cancelled=cancelled)

    def job(frame: FrameResult) -> None:
        try:
            render_one(frame)
        except LightCraftRenderError:
            failed.set()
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
) -> None:
    """Render every frame at long edge 960, quality 90, into `preview/` (VIS-R1)."""
    render_frames(
        project_dir,
        project,
        frames,
        size=PREVIEW_SIZE,
        quality=PREVIEW_QUALITY,
        folder="preview",
        cancelled=cancelled,
        runner=runner,
    )


def render_export_frames(
    project_dir: PathArg,
    project: Project,
    frames: Sequence[FrameResult],
    *,
    cancelled: Callable[[], bool] = lambda: False,
    runner: Callable[..., Any] = run,
) -> None:
    """Render the frames at the export size, JPEG quality 95 (EXP-R3).

    The stored size is a landscape preset and its width is the LightCraft `--size`, which is the
    long edge whether the frames come out landscape or portrait.

    Raises `ExportSettingsError` before any write or program run when the export settings are
    invalid.
    """
    validate_export_settings(project.export, project.workflow)
    render_frames(
        project_dir,
        project,
        frames,
        size=project.export.size[0],
        quality=EXPORT_JPEG_QUALITY,
        cancelled=cancelled,
        runner=runner,
    )


def write_frames_csv(project_dir: PathArg, frames: Sequence[FrameResult]) -> Path:
    """Write `frames.csv` at the project root (TR-R8)."""
    return write_text(Path(project_dir) / FRAMES_FILE, frames_csv(frames))
