"""The headless `run` command: the seven WF-R7 steps without a UI.

`run_headless` calls the same core, render, preview, deflicker and export functions the UI will
call, one step after another, and prints one start line and one end line per step through `out`.
A step that raises any exception stops the run with `StepFailed`; no later step starts. The
project is saved after every state change. The only files this module writes itself are the
LUT-corrected frames in `render/lut/` (VIS-R7), through `lapse.guard`; `render/<stem>.jpg` is
never changed in place, because a re-run would apply the LUT twice. The stored export size is the
landscape preset; the MP4 is portrait (width and height swapped) when the first rendered frame is
taller than wide (EXP-R4), and the LUT frames keep the rendered frames' pixel size.

On an existing project the stored clip range, level and export settings are kept; only the options
given on the command line change them, and they are saved back. A new project gets the `Project`
defaults (level 100, 1080p, 30 fps, CRF 18, lightcraft). `__main__` prints every line as UTF-8.
"""

import copy
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from lapse.core.clip import set_clip_range
from lapse.core.export_settings import update_export_settings
from lapse.core.frames import FrameMeta, load_folder, read_tags
from lapse.core.keyframes import resolve_keyframes, suggest_keyframes
from lapse.core.meter import decode_frame
from lapse.core.project import LevelSettings, Project
from lapse.core.sequence import FrameExposure, detect_gaps
from lapse.core.transition_frames import FrameResult
from lapse.core.visual import apply_lut, flagged
from lapse.core.workflow import Change
from lapse.deflicker import load_lut
from lapse.export import encode_mp4, output_size
from lapse.guard import make_dir, run, save_image
from lapse.lightcraft import catalog_names, read_back
from lapse.preview import fit_and_recheck, score_previews
from lapse.project import PROJECT_FILE, create, ensure_base, open_project, save
from lapse.render import build_frames, render_export_frames, render_preview, write_frames_csv
from lapse.sequence_cache import meter_frames

STEP_NAMES = ("打开文件夹", "关键帧", "读回", "过渡", "视觉预览", "视觉去闪", "导出")
SIZES = {"1080p": (1920, 1080), "4k": (3840, 2160)}


@dataclass(frozen=True)
class RunOptions:
    """The parsed arguments of `run`; the three paths are already absolute.

    `None` in `clip_range`, `level`, `resolution`, `fps`, `crf` or `engine` keeps the stored value.
    """

    footage: Path
    project: Path
    output: Path
    clip_range: tuple[int, int] | None = None
    level: int | None = None
    deflicker: str = "auto"
    resolution: str | None = None
    fps: int | None = None
    crf: int | None = None
    engine: str | None = None


@dataclass(frozen=True)
class Top:
    """The highest VIS-R3 score and the frame (sequence index) that has it."""

    score: float
    frame: int


@dataclass
class RunResult:
    frame_count: int
    clip_range: tuple[int, int]
    suggested_range: tuple[int, int]
    keyframes: list[str]
    level_min: float
    level_max: float
    deflicker_ran: bool
    top_before: Top
    top_after: Top
    output: Path
    elapsed: float


class StepFailed(Exception):
    """Step ``step`` (1 to 7) called ``name`` raised ``error``."""

    def __init__(self, step: int, name: str, error: Exception):
        super().__init__(f"步骤 {step} 失败: {name}: {error}")
        self.step = step
        self.name = name
        self.error = error


def _top(scores: np.ndarray, frames: list[FrameResult]) -> Top:
    index = int(np.argmax(scores))
    return Top(float(scores[index]), frames[index].position)


def _range_text(clip_range: tuple[int, int]) -> str:
    return f"{clip_range[0]}–{clip_range[1]}"


@dataclass
class _Run:
    options: RunOptions
    reader: Callable[..., Mapping[str, str]]
    decoder: Callable[..., Any]
    runner: Callable[..., Any]
    project: Project = field(init=False)
    metas: list[FrameMeta] = field(init=False)
    names: list[str] = field(init=False)
    lum: list[float] = field(init=False)
    exposure: list[float] = field(init=False)
    suggested: tuple[int, int] = field(init=False)
    base: dict = field(init=False)
    frames: list[FrameResult] = field(init=False)
    before: np.ndarray = field(init=False)
    after: np.ndarray = field(init=False)
    deflicker_ran: bool = False

    @property
    def folder(self) -> Path:
        return self.options.project

    @property
    def first_last(self) -> tuple[int, int]:
        clip_range = self.project.clip_range
        assert clip_range is not None
        return clip_range

    def store(self) -> None:
        save(self.folder, self.project)

    def open_folder(self) -> str:
        o = self.options
        if (self.folder / PROJECT_FILE).exists():
            self.project = open_project(self.folder).project
            if self.project.footage.resolve() != o.footage:
                raise ValueError(f"项目的素材文件夹是 {self.project.footage},不是 {o.footage}")
        else:
            self.project = create(self.folder, o.footage)
        self.metas = load_folder(o.footage, self.reader).frames
        if not self.metas:
            raise ValueError(f"文件夹 {o.footage} 里没有 ARW 文件")
        self.names = [m.path.name for m in self.metas]
        metered = meter_frames(self.folder, self.metas, None, self.decoder)
        self.lum = [metered.lum.get(i, math.nan) for i in range(len(self.metas))]
        self.exposure = [m.camera_ev for m in self.metas]
        count = len(self.metas)
        note = ""
        if any(None in (m.capture_time, m.shutter_s, m.aperture, m.iso) for m in self.metas):
            gaps, stray, suggested = [], [], (0, count - 1)
            note = ",缺少拍摄时间或曝光数据,无法检测间隙,建议范围为全部帧"
        else:
            report = detect_gaps(
                [FrameExposure(m.capture_time, m.shutter_s, m.aperture, m.iso) for m in self.metas]
            )
            gaps, stray = report.gaps, report.stray
            assert report.suggested is not None
            suggested = report.suggested
        self.suggested = suggested
        set_clip_range(self.project, o.clip_range or self.project.clip_range or suggested, count)
        self.store()
        return (
            f"{count} 帧,间隙 {len(gaps)} 处,杂散帧 {len(stray)} 帧,"
            f"范围 {_range_text(self.first_last)}{note}"
        )

    def choose_keyframes(self) -> str:
        project = self.project
        if project.keyframes:
            made = "保留已有"
        else:
            first, last = self.first_last
            picked = suggest_keyframes(self.lum, first, last)
            project.keyframes = {self.names[i]: {} for i in picked}
            project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
            self.store()
            made = "建议"
        return f"{made} {len(project.keyframes)} 个"

    def read_grading(self) -> str:
        project = self.project
        self.base = ensure_base(self.folder, self.metas[0].path, runner=self.runner)
        filled = [name for name, params in project.keyframes.items() if not params]
        for name in filled:
            project.keyframes[name] = copy.deepcopy(self.base)
        if filled:
            project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
        first, last = self.first_last
        in_range = [
            k.name
            for k in resolve_keyframes(project.keyframes, self.names, first, last)
            if k.in_range
        ]
        library = self.folder / "lightcraft-library"
        catalog = catalog_names(library, self.folder, runner=self.runner)
        graded = [name for name in in_range if name in catalog]
        changed = []
        if graded:
            gradings = read_back(library, graded, self.folder, runner=self.runner).gradings
            for name in graded:
                if gradings[name].result != project.keyframes[name]:
                    project.keyframes[name] = gradings[name].result
                    changed.append(name)
            if changed:
                project.workflow.set_input(
                    Change.LC_GRADES, {name: project.keyframes[name] for name in graded}
                )
        self.store()
        return f"图库中有 {len(graded)} 个关键帧,读回后有变化 {len(changed)} 个"

    def transition(self) -> str:
        o, project = self.options, self.project
        if o.level is not None:
            project.level = LevelSettings(enabled=o.level > 0, strength=float(o.level))
        project.workflow.set_input(Change.LEVEL, (project.level.enabled, project.level.strength))
        self.frames = build_frames(
            self.folder, project, self.names, self.lum, self.exposure, runner=self.runner
        )
        write_frames_csv(self.folder, self.frames)
        project.workflow.complete(4)
        self.store()
        low, high = self.level_range()
        return f"{len(self.frames)} 帧,level 修正 {low:.3f} 到 {high:.3f}"

    def level_range(self) -> tuple[float, float]:
        if not self.project.level.enabled:
            return 0.0, 0.0
        applied = [f.corr * self.project.level.strength / 100 for f in self.frames]
        return min(applied), max(applied)

    def preview(self) -> str:
        render_preview(self.folder, self.project, self.frames, runner=self.runner)
        self.before = score_previews(self.folder, self.frames, self.project.deflicker.radius)
        self.after = self.before
        self.project.workflow.complete(5)
        self.store()
        top = _top(self.before, self.frames)
        return f"最高分 {top.score:.4f} (帧 {top.frame})"

    def deflicker(self) -> str:
        o, project = self.options, self.project
        settings = project.deflicker
        if o.deflicker == "off":
            return "未执行 (--deflicker off)"
        if o.deflicker == "auto" and not flagged(self.before, settings.threshold)[0]:
            project.workflow.mark_not_needed(6)
            self.store()
            return "不需要 (没有帧的分数超过阈值)"
        self.after = fit_and_recheck(
            self.folder, self.frames, self.folder / "deflicker", settings.radius, settings.strength
        )
        self.deflicker_ran = True
        project.workflow.complete(6)
        self.store()
        return (
            f"最高分 {_top(self.before, self.frames).score:.4f} -> "
            f"{_top(self.after, self.frames).score:.4f}"
        )

    def export(self) -> str:
        o, project = self.options, self.project
        if (o.engine or project.export.engine) == "fallback":
            raise NotImplementedError("fallback 渲染尚未实现 (EXP-R8)")
        given = {
            "size": SIZES[o.resolution] if o.resolution else None,
            "fps": o.fps,
            "crf": o.crf,
            "engine": o.engine,
        }
        update_export_settings(
            project,
            apply_deflicker=self.deflicker_ran,
            output=str(o.output),
            **{key: value for key, value in given.items() if value is not None},
        )
        self.store()
        export = project.export
        size = export.size
        render_export_frames(self.folder, project, self.frames, runner=self.runner)
        render_dir = self.folder / "render"
        stems = [Path(f.file).stem for f in self.frames]
        files = [render_dir / f"{stem}.jpg" for stem in stems]
        if self.deflicker_ran:
            lut_dir = render_dir / "lut"
            make_dir(lut_dir, parents=True, exist_ok=True)
            corrected = []
            for frame, stem, file in zip(self.frames, stems, files, strict=True):
                with Image.open(fp=file) as image:
                    rgb = np.asarray(image.convert("RGB"), np.uint8)
                lut = load_lut(self.folder / "deflicker", frame.position)
                target = lut_dir / f"{stem}.jpg"
                save_image(Image.fromarray(apply_lut(rgb, lut), "RGB"), target, quality=95)
                corrected.append(target)
            files = corrected
        width, height = output_size(files[0], size)
        encode_mp4(files, o.output, width=width, height=height, fps=export.fps, crf=export.crf)
        return f"{len(files)} 帧 -> {o.output}"


def summary_lines(result: RunResult) -> list[str]:
    """The summary printed after step 7 (WF-R7)."""
    before, after = result.top_before, result.top_after
    if result.deflicker_ran:
        after_text = f"{after.score:.4f} (帧 {after.frame})"
    else:
        after_text = f"未执行 {after.score:.4f} (帧 {after.frame})"
    return [
        "摘要",
        f"帧数: {result.frame_count}",
        f"剪辑范围: {_range_text(result.clip_range)}",
        f"关键帧: {len(result.keyframes)} 个 ({', '.join(result.keyframes)})",
        f"level 修正范围: {result.level_min:.3f} 到 {result.level_max:.3f}",
        f"去闪前最高分: {before.score:.4f} (帧 {before.frame})",
        f"去闪后最高分: {after_text}",
        f"输出文件: {result.output}",
        f"用时: {result.elapsed:.1f} 秒",
    ]


def run_headless(
    options: RunOptions,
    *,
    reader: Callable[..., Mapping[str, str]] = read_tags,
    decoder: Callable[..., Any] = decode_frame,
    runner: Callable[..., Any] = run,
    out: Callable[[str], None] = print,
) -> RunResult:
    """Run the seven steps in order, then print the summary; `StepFailed` on the first failure."""
    started = time.monotonic()
    state = _Run(options, reader, decoder, runner)
    steps = (
        state.open_folder,
        state.choose_keyframes,
        state.read_grading,
        state.transition,
        state.preview,
        state.deflicker,
        state.export,
    )
    for number, (name, step) in enumerate(zip(STEP_NAMES, steps, strict=True), start=1):
        out(f"步骤 {number}/7 {name}: 开始")
        try:
            details = step()
        except Exception as error:
            raise StepFailed(number, name, error) from error
        out(f"步骤 {number}/7 {name}: 完成 {details}")
    low, high = state.level_range()
    project = state.project
    first, last = state.first_last
    result = RunResult(
        frame_count=len(state.frames),
        clip_range=(first, last),
        suggested_range=state.suggested,
        keyframes=[k.name for k in resolve_keyframes(project.keyframes, state.names, first, last)],
        level_min=low,
        level_max=high,
        deflicker_ran=state.deflicker_ran,
        top_before=_top(state.before, state.frames),
        top_after=_top(state.after, state.frames),
        output=options.output,
        elapsed=time.monotonic() - started,
    )
    for line in summary_lines(result):
        out(line)
    return result
