"""The headless `run` command: the seven WF-R7 steps without a UI.

`run_headless` calls the same core, render, preview, deflicker and export functions the UI will
call, one step after another, and prints one start line and one end line per step through `out`.
A step that raises any exception stops the run with `StepFailed`; no later step starts. The
project is saved after every state change. The project folder is the photo folder's `.lapse`
unless `--project` names another one outside it (`resolve_project`); it is made by the first
write (the lock), so a refused run leaves nothing behind. The only files this module writes
itself are the LUT-corrected frames in `render/lut/` (VIS-R7), through `lapse.guard`;
`render/<stem>.jpg` is never changed in place, because a re-run would apply the LUT twice. The
stored export size is the landscape preset; the MP4 is portrait (width and height swapped) when
the first rendered frame is taller than wide (EXP-R4) unless the export settings name an aspect
ratio, and the LUT frames keep the rendered
frames' pixel size.

On an existing project the stored clip range, level, curve, reference region and export settings
are kept; only the options given on the command line change them, and they are saved back. A new
project gets the `Project` defaults (level 100, curve linear, 1080p, 30 fps, CRF 18,
lightcraft). `__main__` prints every line as UTF-8.

Reference region (SEQ-R9): `RunOptions.region` sets (aligned to the metering grid), clears
(`"none"`) or keeps the project's region. It is applied while the sequence is loaded, so every
step sees the same `lum` (`sequence_cache.effective_lum`); a too-small region is refused as a bad
argument (`BadArgs`). A region without a usable grid stops the run with `NeedsRemeter` (step
failure) before the project is saved, and `RunOptions.remeter` (`--remeter`) decodes the frames
that lack a grid row or a camera white balance record again (SEQ-R14).

Camera white balance (LC-R14): after the read-back, when a key frame of the clip range has a
relative white balance (no ``scale: kelvin``), the changes of the recorded camera white balance
inside the clip range are reported as `RunResult.wb_jumps`, one text line and the summary's
`wb_jumps`; a project with no record gets one line and null. Only a warning: no parameter, file or
step state changes.

Camera white balance compensation (LC-R15): `RunOptions.wb_compensate` (`--wb-compensate`, off by
default, never stored) lets step 4 fold the changes of the camera white balance (above 0.01 in
log2(R/B)) into `wb.temp` and `wb.tint` of the later frames (`lapse.wb_compensate`), under the same
gate as LC-R14; the summary's `wb_compensation` lists the places. Without the option step 4 is
unchanged and renders nothing. Step 4 writes (or removes) `cache/wb_compensation.json`; the rebuild
for steps 5 to 7 applies it again without a render, and a record that does not fit the clip range
or photos is ignored and makes step 4 stale; `RunResult.wb_record_ignored` (the summary's
`wb_record_ignored`) is true when a run that rebuilds the frames found such a record and did not
apply it. Step 4 verifies every applied place after the key frame distribution and reports a
verification that failed ("核对时试渲染失败", "可用像素不足") in its line.

Moved photos (PRJ-R4): a project outside the photo folder records its path. A run on another
folder, or on a recorded one that is gone, is refused with the way out: `RunOptions.relocate`
(`--relocate`) points the project at the given folder when the metered photos are all there.

Staged runs: `RunOptions.from_step` and `to_step` (WF-R7 `--from`, `--to`) limit the run to those
steps. Every finished step is recorded in `project.workflow` (`complete`; step 6 may be
`mark_not_needed`). `check_ready` refuses before anything is written when a step before
`from_step` is not done or is stale, naming the first one (`NotReady`). A run that starts after
step 1 rebuilds the inputs it needs from the project folder with the same functions; `--range`
only applies when step 1 runs. With `emit` the run reports one event dict per step start and end
and the summary, and prints no text lines (`--json`).

Step 7 is `export_sequence`, the one export sequence (settings saved, `render_export_frames` or,
for the fallback engine, `render_fallback_export_frames`, the LUT pass, `encode_mp4`, step 7
complete) that `lapse run`, MCP and the UI's export task all call. The fallback engine (EXP-R8)
needs no LightCraft and no step but 1, and applies no deflicker LUT: asking for one with it is a
bad argument (`BadArgs`, before any step and any write). Step 7 records the engine that made the
film (`complete(7, engine=...)`): a fallback film depends on step 1, the clip range, the level and
the region only, so it is not stale for steps 2 to 6; it is stale when the engine chosen now
differs. `--level` is allowed with `--from 7` when the run is a fallback run, because step 7
applies it then.

Steps 5 to 7 render the frames from the render libraries (`lapse.render_library`, two passes, two
processes, LC-R19); only the trial renders of LC-R15 still call `render`.

Fixed camera profile (LC-R17, LC-R21): `RunOptions.fixed_look` (default on, `--no-fixed-look`) and
`rebuild_look` (`--rebuild-look`). `_Run.ensure_look` makes or reuses the profile in `look/`
(`lapse.fixed_look.prepare_look`, the `look` phase) when step 3 or a later start needs it; step 4
writes every frame's white balance in full and records the profile it was built with
(`Project.look_basis`), the renders get `look=` so each frame is rendered with its model's profile.
A changed profile, or the option switched, makes step 4 stale (`look_staleness` at the start of a
run). `RunResult.look` and `look_overridden` are the summary's `look` and `look_overridden`.

Mask transition (TR-R10): `RunOptions.mask_transition` (`--mask-transition on|off`, stored like the
curve, off for a new or old project) makes the frames' masks move between the key frames
(`lapse.core.mask_transition`), applied to the frames `build_frames` made. The masks that do not
move are `RunResult.mask_notes` (the summary's `mask_notes`; a list when step 4 ran with the
option on, None with the option off or when step 4 did not run) and, after step 4's line, text
lines; the first 5 and the total.

LightCraft version (LC-R1, LC-R16): a run that uses LightCraft first asks `--version` and
`lens.databaseStatus` (`_Run.check_lightcraft`) and decides with `lapse.lc_version`
`lightcraft_staleness` whether step 4 (and the steps after it) are stale because the version or
the lens count changed since the read-back that recorded them in `project.json`; it prints one
line, and `RunResult.lightcraft_version_changed`, `lens_database_changed` and `library_migrated`
(the same names in the summary) say what happened. A run that starts after step 3 is then
refused (`BadArgs`, code `stale_step`). Step 3 migrates an older key frame library first
(`lapse.lc_migrate`) and records the version and lens count; the stamps of the rendered images
record them, so images of another version are rendered again.

Cancel: `cancelled` is passed to every call that takes one and checked between steps. A cancel
raises `RunCancelledError`, apart from `StepFailed`; rendered frames stay on disk and `encode_mp4`
leaves no MP4. The summary has only the fields the executed steps produced. The project lock
(PRJ-R7) is taken by `__main__`, not here.
"""

import copy
import errno
import inspect
import json
import logging
import math
import re
import shutil
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import astuple, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from lapse.core.clip import set_clip_range
from lapse.core.export_settings import ExportSettings, update_export_settings
from lapse.core.frames import FrameMeta, LoadSummary, list_arw, read_tags
from lapse.core.grading import GradeChange, diff_params, grade_summary
from lapse.core.keyframes import resolve_keyframes, suggested_keyframes, transition_keys
from lapse.core.mask_transition import NonFiniteMaskNumber
from lapse.core.meter import decode_frame
from lapse.core.project import LevelSettings, Project
from lapse.core.project_check import ProjectDamaged
from lapse.core.transition_frames import FrameResult, with_mask_transition
from lapse.core.visual import apply_lut, flagged
from lapse.core.wb_jumps import WB_COMPENSATE_THRESHOLD, find_wb_jumps
from lapse.core.workflow import Change, Status, Workflow
from lapse.deflicker import load_lut
from lapse.diagnostics import log_step
from lapse.export import (
    ExportCancelled,
    FfmpegNotFoundError,
    InsufficientSpaceError,
    check_output,
    check_render_space,
    drive_label,
    encode_mp4,
    estimate_render_bytes,
    find_ffmpeg,
    output_size,
)
from lapse.fallback_render import (
    RAW_DECODER,
    FallbackDecoder,
    fallback_frames,
    render_fallback_export_frames,
)
from lapse.fixed_look import (
    LookError,
    LookRecord,
    PreparedLook,
    RenderLook,
    look_staleness,
    look_value,
    prepare_look,
)
from lapse.guard import RunCancelled, delete, make_dir, run, save_image
from lapse.i18n import t, tn
from lapse.lc_migrate import probe_photos
from lapse.lc_version import lightcraft_staleness
from lapse.lightcraft import (
    EXPECTED_VERSION,
    UNKNOWN_VERSION,
    LightCraftFormatError,
    LightCraftUnsupported,
    _count_xmp,
    lightcraft_config,
)
from lapse.preview import fit_and_recheck, score_previews
from lapse.project import (
    PROJECT_FILE,
    create,
    default_dir,
    ensure_base,
    is_default_dir,
    is_inside,
    is_photo_folder,
    open_project,
    read_base,
    read_project,
    relocate_footage,
    save,
)
from lapse.reconcile import key_names, reconcile_project
from lapse.render import (
    PREVIEW_QUALITY,
    PREVIEW_SIZE,
    _frame_size,
    build_frames,
    check_one_version,
    delete_old_key_images,
    export_long_edge,
    render_export_frames,
    render_preview,
    render_version,
    write_frames_csv,
)
from lapse.render import (
    render_key_frames as render_key_frame_images,
)
from lapse.sequence_cache import (
    NeedsRemeter,
    camera_wb_rows,
    compare_cache,
    effective_lum,
    name_key,
    set_region,
)
from lapse.sequence_cache import check_region as check_cached_region
from lapse.step1 import run_step1
from lapse.step3 import LightCraftInfo, prepare_step3, read_info, record_step3, restore_base
from lapse.wb_compensate import (
    apply_record,
    compensate,
    compensation_line,
    write_record,
)

_log = logging.getLogger(__name__)


def step_name(step: int) -> str:
    """The full name of step 1 to 7 in the current language, the same as in the window."""
    return t(f"step.name.{step}")


MASK_NOTES_LISTED = 5

SIZES = {"1080p": (1920, 1080), "4k": (3840, 2160)}


@dataclass(frozen=True)
class RunOptions:
    """The parsed arguments of `run`; the three paths are already absolute.

    `None` in `clip_range`, `level`, `curve`, `resolution`, `aspect`, `crop_position`, `fps`, `crf`
    or `engine` keeps the stored value; `None` in `deflicker` means the option was left out (`auto`
    when step 6 runs).
    `region` is the normalised box x0,y0,x1,y1 (SEQ-R9), the text `"none"` to clear the stored one,
    or `None` to keep it. `remeter` decodes again the frames that have no metering grid row or no
    camera white balance record (SEQ-R14). `wb_compensate` (`--wb-compensate`) makes step 4
    compensate the camera white balance changes (LC-R15); it is not stored. `relocate` points an
    existing project at `footage` when its photo folder has moved (PRJ-R4).
    """

    footage: Path
    project: Path  # `resolve_project` gives the default `.lapse` when no folder was named
    output: Path
    clip_range: tuple[int, int] | None = None
    level: int | None = None
    curve: str | None = None
    deflicker: str | None = None
    resolution: str | None = None
    aspect: str | None = None
    crop_position: float | None = None
    fps: int | None = None
    crf: int | None = None
    engine: str | None = None
    from_step: int = 1
    to_step: int = 7
    region: tuple[float, float, float, float] | str | None = None
    remeter: bool = False
    relocate: bool = False
    wb_compensate: bool = False
    fixed_look: bool = True
    rebuild_look: bool = False
    mask_transition: bool | None = None  # TR-R10; None keeps the stored value


@dataclass(frozen=True)
class Top:
    """The highest VIS-R3 score and the frame (sequence index) that has it."""

    score: float
    frame: int


@dataclass
class RunResult:
    """What a run produced; a field is `None` when no executed step produced it (staged runs)."""

    clip_range: tuple[int, int]
    suggested_range: tuple[int, int]
    elapsed: float
    frame_count: int | None = None
    keyframes: list[str] | None = None
    keyframes_outside: list[str] = field(default_factory=list)  # those out of the clip range
    keyframes_note: str | None = None  # KF-R3, KF-R6: key frames that took no part in step 4
    level_min: float | None = None
    level_max: float | None = None
    deflicker_ran: bool = False
    top_before: Top | None = None
    top_after: Top | None = None
    output: Path | None = None
    region: tuple[float, float, float, float] | None = None
    grade_changes: list[GradeChange] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)
    loaded: LoadSummary | None = None  # SEQ-R1: how the photos were sorted
    damaged: list[dict[str, Any]] = field(default_factory=list)  # `Step1Result.damaged`
    xmp_ignored: int = 0  # LC-R11: XMP files this run told the user about
    key_frame_failure: Exception | None = None
    photos_changed: str | None = None
    wb_jumps: list[dict[str, Any]] | None = None
    wb_compensation: list[dict[str, Any]] | None = None
    wb_record_ignored: bool = False
    lightcraft_version_changed: bool = False
    lens_database_changed: bool = False
    library_migrated: list[str] = field(default_factory=list)
    lightcraft_version_state: str | None = None
    lightcraft_version: str | None = None
    look: dict[str, Any] | None = None
    look_overridden: list[str] = field(default_factory=list)
    mask_notes: list[dict[str, Any]] | None = None  # TR-R10; None: off, or step 4 did not run

    @property
    def damaged_in_range(self) -> list[dict[str, Any]]:
        """The `damaged` photos of the clip range: those a film shows."""
        first, last = self.clip_range
        return [photo for photo in self.damaged if first <= photo["frame"] <= last]


class StepFailed(Exception):
    """Step ``step`` (1 to 7) called ``name`` raised ``error``."""

    def __init__(self, step: int, name: str, error: Exception):
        super().__init__(t("run.step_failed", step=step, name=name, error=error))
        self.step = step
        self.name = name
        self.error = error


class RunCancelledError(Exception):
    """The run was cancelled while step ``step`` called ``name`` was running or about to start."""

    def __init__(self, step: int, name: str):
        super().__init__(t("run.step_cancelled", step=step, name=name))
        self.step = step
        self.name = name


class BadArgs(Exception):
    """The options contradict each other; ``step`` is the step they belong to, or `None`."""

    def __init__(self, step: int | None, message: str, code: str = "bad_args"):
        super().__init__(message)
        self.step = step
        self.code = code


class NotReady(Exception):
    """Step ``step`` must be run first; ``code`` is `not_run` or `stale_step`."""

    def __init__(self, step: int, code: str, message: str):
        super().__init__(message)
        self.step = step
        self.code = code


def resolve_project(footage: Path, project: Path | str | None) -> Path:
    """The project folder of a run (PRJ-R1): the given one, or the footage's `.lapse`.

    A folder inside the footage folder (or the footage folder itself) other than its first-level
    `.lapse` is refused with `BadArgs`, symlinks resolved. Nothing is written.
    """
    footage = Path(footage).resolve()
    if project is None:
        return default_dir(footage)
    folder = Path(project).resolve()
    if is_inside(folder, footage) and not is_default_dir(folder, footage):
        raise BadArgs(
            None,
            t("run.project_inside_footage", folder=folder, footage=footage),
        )
    return folder


def find_project(path: Path | str) -> Path | None:
    """The project folder of ``path``, else `None`. A photo folder (ARW files in its first level)
    has only its `.lapse` as project data; its own `project.json` is never read. Any other folder
    is a project folder itself (external or a `.lapse`), or holds a `.lapse` that is."""
    folder = Path(path).resolve()
    if is_photo_folder(folder):
        data = default_dir(folder)
        return data if (data / PROJECT_FILE).is_file() else None
    for candidate in (folder, default_dir(folder)):
        if (candidate / PROJECT_FILE).is_file():
            return candidate
    return None


def only_root_file(path: Path | str) -> bool:
    """Whether ``path`` is a photo folder with a root `project.json` and no `.lapse` project."""
    folder = Path(path).resolve()
    return (
        is_photo_folder(folder)
        and (folder / PROJECT_FILE).is_file()
        and find_project(folder) is None
    )


def _engine(options: RunOptions) -> str:
    """The export engine of a run: the option, else the stored one, else the default."""
    if options.engine is not None:
        return options.engine
    try:
        return open_project(options.project).project.export.engine
    except FileNotFoundError:
        return "lightcraft"


def _fallback_run(options: RunOptions) -> bool:
    """A run that reaches step 7 with the fallback engine (EXP-R8). A run that stops before step 7
    never skips a step, whatever engine the project stores."""
    return options.to_step == 7 and _engine(options) == "fallback"


def check_project_file(options: RunOptions) -> None:
    """Refuse a damaged project.json (PRJ-R11) as `BadArgs` with code `project_damaged`: the
    messages one per line, then how to repair it. One that cannot be opened for another reason (a
    newer schema) is a plain `BadArgs`. First check of a run: nothing is written, not even the
    lock. A missing file is a new project."""
    folder = options.project
    try:
        read_project(folder)
    except FileNotFoundError:
        return
    except ProjectDamaged as damaged:
        command = f'lapse repair "{options.footage}"'
        if not is_default_dir(folder, options.footage):
            command += f' --project "{folder}"'
        text = f"{damaged}\n{t('run.repair_with', command=command)}"
        raise BadArgs(None, text, "project_damaged") from None
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise BadArgs(None, t("cli.error.unreadable", project=folder, error=error)) from error


def check_options(options: RunOptions) -> None:
    """Refuse options that contradict the step range; raises `BadArgs`. Nothing is written."""
    if options.from_step > options.to_step:
        raise BadArgs(None, t("run.from_after_to"))
    if options.relocate and not (options.project / PROJECT_FILE).is_file():
        raise BadArgs(None, t("cli.error.no_project_json", project=options.project))
    belongs = (
        ("--range", options.clip_range, 1),
        ("--level", options.level, 4),
        ("--curve", options.curve, 4),
        ("--mask-transition", options.mask_transition, 4),
        ("--region", options.region, 4),
        ("--resolution", options.resolution, 7),
        ("--aspect", options.aspect, 7),
        ("--crop-position", options.crop_position, 7),
        ("--fps", options.fps, 7),
        ("--crf", options.crf, 7),
        ("--engine", options.engine, 7),
    )
    for flag, value, step in belongs:
        if flag == "--level" and _fallback_run(options) and options.from_step <= 7:
            continue  # the fallback engine applies the level in step 7 (EXP-R8)
        if value is not None and not options.from_step <= step <= options.to_step:
            raise BadArgs(
                step,
                t(
                    "run.flag_outside_steps",
                    flag=flag,
                    step=step,
                    name=step_name(step),
                    first=options.from_step,
                    last=options.to_step,
                ),
            )
    if _fallback_run(options):
        if options.deflicker == "on":
            raise BadArgs(7, t("run.fallback_deflicker"))
        if options.curve is not None:
            raise BadArgs(4, t("run.fallback_curve"))
        if options.mask_transition is not None:
            raise BadArgs(4, t("run.fallback_mask"))
    if options.deflicker is not None and options.to_step < 6:
        raise BadArgs(
            6,
            t(
                "run.deflicker_outside_steps",
                name6=step_name(6),
                name7=step_name(7),
                first=options.from_step,
                last=options.to_step,
            ),
        )


def check_start(options: RunOptions) -> None:
    """Refuse what can only fail once steps have run (WF-R7) as `BadArgs`. Nothing is written.

    The photo folder must be there and hold ARW files. A run with step 7 also needs an output path
    the window would accept (`check_output`), ffmpeg, and space for what step 7 writes."""
    footage = options.footage
    try:
        project = open_project(options.project).project
    except (OSError, ValueError, KeyError, TypeError):  # none yet, or left to the later checks
        project = None
    if not footage.is_dir():
        if project is not None and project.footage.resolve() == footage:
            raise BadArgs(None, t("run.footage_missing", stored=footage, project=options.project))
        raise BadArgs(None, t("cli.error.not_folder", folder=footage))
    try:
        photos = len(list_arw(footage))
    except OSError as error:
        unreadable = t("mcp.file_unreadable", path=footage, error=error.strerror)
        raise BadArgs(None, unreadable) from error
    if not photos:
        raise BadArgs(None, t("run.no_arw", folder=footage))
    if options.to_step < 7:
        return
    reason = check_output(options.output, footage)
    if reason is not None:
        raise BadArgs(7, reason)
    try:
        find_ffmpeg()
        _check_space(options, project, photos)
    except (FfmpegNotFoundError, InsufficientSpaceError, OSError) as error:
        raise BadArgs(7, str(error)) from error


def _check_space(options: RunOptions, project: Project | None, photos: int) -> None:
    """The space check of step 7 (EXP-R3) with what is known before any step: every photo when there
    is no clip range yet, no deflicker copies unless asked for, any frame already in `render/` as
    up to date unless the resolution changes, the frame size of the resolution (a 9:16 film of
    landscape photos renders larger).
    Step 7 checks again with the real numbers."""
    clip_range = options.clip_range or (project and project.clip_range)
    first, last = clip_range or (0, photos - 1)
    count = max(min(last, photos - 1) - first + 1, 0)
    stored = ExportSettings() if project is None else project.export
    size = SIZES[options.resolution] if options.resolution else stored.size
    parents = (options.project, *options.project.parents)  # a new project has no folder yet
    folder = next((path for path in parents if path.exists()), options.project)
    same = size == stored.size
    rendered = len(list((options.project / "render").glob("*.jpg"))) if same else 0
    copies = count if options.deflicker == "on" else 0
    try:
        check_render_space(
            folder, estimate_render_bytes(max(count - rendered, 0) + copies, _frame_size(size[0]))
        )
    except InsufficientSpaceError as error:
        if clip_range:
            raise
        raise BadArgs(7, t("run.no_space_all", error=error, photos=photos)) from error


def check_region(options: RunOptions) -> None:
    """Refuse a box too small for the cached grid as `BadArgs`; no usable grid, no check."""
    if not isinstance(options.region, tuple):
        return
    try:
        check_cached_region(options.project, options.region)
    except ValueError as error:
        raise BadArgs(4, str(error)) from error


def step_state_code(workflow: Workflow, step: int) -> str:
    """The language-independent state of one step: not_needed, stale, done or not_run."""
    if workflow.is_stale(step):
        return "stale"
    if workflow.status(step) is Status.NOT_NEEDED:
        return "not_needed"
    return "done" if workflow.status(step) is Status.DONE else "not_run"


def step_state(workflow: Workflow, step: int) -> str:
    """The state text of one step in the current language (`step_state_code`)."""
    return t(f"run.state.{step_state_code(workflow, step)}")


def step_entry(step: int, code: str) -> dict[str, Any]:
    """One step of `status`: the number and `state_code` do not change with the language."""
    return {
        "step": step,
        "name": step_name(step),
        "state": t(f"run.state.{code}"),
        "state_code": code,
    }


def project_status(project: Project) -> dict[str, Any]:
    """The content of `lapse status --json`: step states, clip range, keyframes and output."""
    return {
        "steps": [step_entry(n, step_state_code(project.workflow, n)) for n in range(1, 8)],
        "clip_range": list(project.clip_range) if project.clip_range else None,
        "keyframes": sorted(project.keyframes),
        "output": project.export.output,
    } | ({"region": list(project.region)} if project.region else {})


def check_ready(options: RunOptions) -> None:
    """Refuse, before anything is written, when a step before `from_step` is not done or stale.

    A step the project marks "不需要" counts as done, and goes stale like one (WF-R5). Step 6 is
    not required with `--deflicker off`: the export applies no correction (EXP-R2, WF-R4). Raises
    `NotReady` naming the first such step. A missing project with `from_step` above 1 is a refusal
    naming step 1.
    """
    if options.from_step == 1:
        return
    try:
        project = open_project(options.project).project
        workflow = project.workflow
    except FileNotFoundError:
        raise NotReady(1, "not_run", t("run.need_step1", name=step_name(1))) from None
    engine = "fallback" if _fallback_run(options) else "lightcraft"
    blocked = first_blocking_step(workflow, options.from_step, options.deflicker, engine)
    if blocked is not None:
        raise blocked


def first_blocking_step(
    workflow: Workflow, from_step: int, deflicker: str = "auto", engine: str = "lightcraft"
) -> NotReady | None:
    """The `NotReady` for the first step before `from_step` that is stale or not done, else None.

    The one prerequisite check of `run --from` (`check_ready`). Step 7 with the fallback engine
    needs step 1 only (EXP-R8): it reads no keyframe, grading, preview or deflicker result, and a
    run with it skips steps 2 to 6.
    """
    for step in range(1, from_step):
        if engine == "fallback" and step > 1:
            continue
        if step == 6 and deflicker == "off":
            continue
        name = step_name(step)
        if workflow.is_stale(step):
            return NotReady(step, "stale_step", t("run.step_stale", step=step, name=name))
        if step == 3 and from_step == 4 and workflow.unread_grading():
            return NotReady(3, "stale_step", t("run.grading_unread"))
        if step == 6 and deflicker == "on" and workflow.status(6) is not Status.DONE:
            return NotReady(
                6,
                "bad_args",
                t("run.no_deflicker_result", name=name),
            )
        if workflow.status(step) is Status.NOT_DONE:
            return NotReady(step, "not_run", t("run.need_step", step=step, name=name))
    return None


def _top(scores: np.ndarray, frames: list[FrameResult]) -> Top:
    index = int(np.argmax(scores))
    return Top(float(scores[index]), frames[index].position)


def _steps_text(steps: list[int]) -> str:
    return t("run.steps_sep").join(str(step) for step in steps)


def _with_outside(text: str, count: int) -> str:
    """A line that counts the key frames of the clip range, with those out of it (KF-R3)."""
    return t("run.keys_outside", text=text, count=count) if count else text


def _range_text(clip_range: tuple[int, int]) -> str:
    return f"{clip_range[0]}–{clip_range[1]}"


def export_sequence(
    folder: Path,
    project: Project,
    frames: list[FrameResult],
    output: Path,
    settings: Mapping[str, Any],
    *,
    deflicker: bool,
    cancelled: Callable[[], bool] = lambda: False,
    runner: Callable[..., Any] = run,
    progress: Callable[[str, int, int | None], None] | None = None,
    fallback_decoder: FallbackDecoder = RAW_DECODER,
    version: str | None = None,
    look: RenderLook | None = None,
) -> list[Path]:
    """Step 7 (EXP-R3 to R5), the one export sequence of `lapse run`, MCP and the UI: save the
    export settings (``settings`` are the ones to change; 套用 is ``deflicker``) and the
    ``output`` path, render the frames, apply the LUTs into `render/lut/` when ``deflicker``,
    encode the MP4, complete step 7. Returns the files that were encoded.

    `progress(phase, done, total)` reports the phases `render` (frames to render now), `deflicker`
    (frames corrected) and `encode` (no counts: done 0, total None). Raises `NotImplementedError`
    `BadArgs` for the fallback engine with ``deflicker`` (before any write), `ExportCancelled` or
    `RunCancelled` on a cancel. The fallback engine (EXP-R8) renders with ``fallback_decoder``,
    applies no LUT and calls no runner.
    """
    fallback = (settings.get("engine") or project.export.engine) == "fallback"
    if fallback and deflicker:
        raise BadArgs(7, t("run.fallback_deflicker"))
    update_export_settings(project, apply_deflicker=deflicker, output=str(output), **settings)
    save(folder, project)
    export = project.export
    report = progress or (lambda phase, done, total: None)
    # the corrected frames are written whole, whatever `render/` already holds; the one space check
    # takes them together with the frames still to render
    frame_size = _frame_size(export_long_edge(folder, project, frames))
    lut_bytes = estimate_render_bytes(len(frames), frame_size) if deflicker else 0
    if fallback:
        render_fallback_export_frames(
            folder,
            project,
            frames,
            decoder=fallback_decoder,
            cancelled=cancelled,
            progress=lambda done, total: report("render", done, total),
        )
    else:
        render_export_frames(
            folder,
            project,
            frames,
            cancelled=cancelled,
            runner=runner,
            progress=lambda done, total: report("render", done, total),
            extra_bytes=lut_bytes,
            version=version,
            look=look,
        )
    render_dir = folder / "render"
    stems = [Path(f.file).stem for f in frames]
    files = [render_dir / f"{stem}.jpg" for stem in stems]
    if deflicker:
        lut_dir = render_dir / "lut"
        make_dir(lut_dir, parents=True, exist_ok=True)
        corrected = []
        report("deflicker", 0, len(frames))
        for n, (frame, stem, file) in enumerate(zip(frames, stems, files, strict=True), start=1):
            if cancelled():
                raise RunCancelled("cancelled while applying the deflicker")
            with Image.open(fp=file) as image:
                rgb = np.asarray(image.convert("RGB"), np.uint8)
            lut = load_lut(folder / "deflicker", frame.position)
            target = lut_dir / f"{stem}.jpg"
            try:
                save_image(Image.fromarray(apply_lut(rgb, lut), "RGB"), target, quality=95)
            except OSError as error:
                if error.errno != errno.ENOSPC:
                    raise
                if target.exists():
                    delete(target)
                drive = drive_label(folder)
                needed = estimate_render_bytes(1, frame_size)
                missing = max(needed - shutil.disk_usage(folder).free, 0)
                raise InsufficientSpaceError(
                    t("export.disk_full", drive=drive), drive, needed, missing
                ) from error
            corrected.append(target)
            report("deflicker", n, len(frames))
        files = corrected
    width, height = output_size(files[0], export.size, export.aspect)
    report("encode", 0, None)
    encode_mp4(
        files,
        output,
        width=width,
        height=height,
        fps=export.fps,
        crf=export.crf,
        position=export.crop_position,
        cancelled=cancelled,
    )
    project.workflow.complete(7, engine=export.engine)
    save(folder, project)
    return files


@dataclass
class _Run:
    options: RunOptions
    reader: Callable[..., Mapping[str, str]]
    decoder: Callable[..., Any]
    runner: Callable[..., Any]
    cancelled: Callable[[], bool]
    trial_runner: Callable[..., Any]  # `runner` without the progress count (LC-R15)
    project: Project = field(init=False)
    metas: list[FrameMeta] = field(init=False)
    loaded: LoadSummary = field(init=False)
    damaged: list[dict[str, Any]] = field(init=False)
    names: list[str] = field(init=False)
    lum: list[float] = field(init=False)
    exposure: list[float] = field(init=False)
    suggested: tuple[int, int] = field(init=False)
    base: dict = field(init=False)
    frames: list[FrameResult] = field(init=False)
    before: np.ndarray = field(init=False)
    after: np.ndarray = field(init=False)
    deflicker_ran: bool = False
    export_progress: Callable[[str, int, int | None], None] | None = None
    meter_progress: Callable[[Any], None] | None = None
    phase: Callable[[str, int, int | None], None] | None = None
    fallback_decoder: FallbackDecoder = RAW_DECODER
    grade_changes: list[GradeChange] = field(default_factory=list)
    opened_keys: set[str] = field(default_factory=set)  # step 3 of the window opened them
    keyframes_note: str | None = None
    xmp_ignored: int = 0
    photos_changed: str | None = None
    wb_jumps: list[dict[str, Any]] | None = None
    wb_unrecorded: bool = False
    wb_compensation: list[dict[str, Any]] | None = None
    wb_compensation_line: str | None = None
    wb_record_note: str | None = None  # step 4's compensation record was present but not applied
    wb_record_ignored: bool = False  # the same, kept for the result (the note is one-shot)
    lc_version: str | None = None  # `--version` now; None: LightCraft is not configured (LC-R16)
    lc_lenses: int | None = None  # the lens count now, None: unknown or being downloaded
    lc_unsupported: str | None = None  # the text for a LightCraft older than expected (LC-R1)
    lc_lines: list[str] = field(default_factory=list)
    lc_version_changed: bool = False
    lc_lens_changed: bool = False
    library_migrated: list[str] = field(default_factory=list)
    library_backup: Path | None = None
    lc_info: LightCraftInfo | None = None  # what `read_info` said at the start of the run
    lc_state: str | None = None  # "ok", "newer", "unreadable", "unsupported", "not_configured"
    lc_detected: str | None = None  # the version the CLI printed
    look: RenderLook | None = None  # the fixed camera profile of the run, None when off (LC-R17)
    look_record: LookRecord | None = None
    look_ready: bool = False
    look_changed: bool = False
    look_overridden: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # lines for the text output after a step
    mask_notes: list[dict[str, Any]] | None = None  # TR-R10; None: off, or step 4 did not run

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

    def check_lightcraft(self) -> None:
        """LC-R1, LC-R16: the version and the lens count LightCraft reports now, and whether they
        make step 4 stale. Run once at the start of a run that uses LightCraft; a stale step 4 is
        marked (with the steps after it) and saved, and the lines for it are kept for `out`.
        Raises `BadArgs` when the run starts after step 3, which would build on the old read-back.
        """
        o = self.options
        if _fallback_run(o) or o.to_step < 3:
            return
        info = None if lightcraft_config().cli is None else read_info(self.folder, self.runner)
        if info is None:
            self.lc_state = "not_configured"
            return
        self.lc_info, self.lc_state, self.lc_detected = info, info.code, info.version
        if info.code == "unsupported":
            self.lc_unsupported = info.message
            return
        self.lc_version = info.version or UNKNOWN_VERSION
        if info.code in ("newer", "unreadable"):  # a warning, the run goes on (LC-R1 cases 2, 4)
            self.lc_lines.append(info.message)
        if info.downloading:
            self.lc_lines.append(t("run.lens_downloading"))
        else:
            self.lc_lenses = info.lenses
        # an unreadable version is recorded as unknown but never compared: nothing can run anyway
        stale = lightcraft_staleness(self.folder, info.version, self.lc_lenses)
        if not stale.stale:
            return
        self.lc_version_changed = stale.version_changed
        self.lc_lens_changed = stale.lens_database_changed
        if stale.version_changed:
            if stale.recorded_version is None:
                line = t("run.version_changed_old", new=stale.version)
            else:
                line = t("run.version_changed", old=stale.recorded_version, new=stale.version)
            self.lc_lines.append(line)
        else:
            self.lc_lines.append(t("run.lens_changed", old=stale.recorded_lenses, new=stale.lenses))
        project = open_project(self.folder).project
        project.workflow.mark_stale_from(4)
        save(self.folder, project)
        if 3 < o.from_step:  # the read-back of step 3 is what has to be done again
            raise BadArgs(3, self.lc_lines[-1], "stale_step")

    def open_existing(self) -> None:
        opened = open_project(self.folder)
        self.project, stored = opened.project, opened.project.footage
        if stored.resolve() != self.options.footage:
            if not self.options.relocate:
                raise ValueError(
                    t("run.footage_mismatch", stored=stored, given=self.options.footage)
                )
            self.project = relocate_footage(self.folder, self.project, self.options.footage)

    def load_sequence(
        self, on_progress: Callable[[Any], None] | None = None, *, reconcile: bool = False
    ) -> tuple[list, list, str]:
        """Read and meter the footage; the gaps, the stray frames and a note for the step line.

        With ``reconcile`` a project whose step 1 is done is brought in line with photos that
        changed since (SEQ-R12 item 5, the UI's rule), before the cache is rewritten; without it
        such a folder is refused before anything is written (a restore for a later step).
        """
        o = self.options

        def check_found(loaded) -> None:
            if not loaded.frames:
                raise ValueError(t("run.no_arw", folder=o.footage))
            if self.project.workflow.status(1) is Status.DONE:
                diff = compare_cache(self.folder, [f.path for f in loaded.frames])
                if diff.baseline and diff.changed:
                    if not reconcile:  # a later step cannot carry on with other photos
                        raise BadArgs(
                            1,
                            t("run.photos_changed_rerun"),
                            code="stale_step",
                        )
                    notice = reconcile_project(self.project, loaded.frames, diff)
                    self.photos_changed = notice["text"]

        result = run_step1(
            o.footage,
            self.folder,
            reader=self.reader,
            decoder=self.decoder,
            cancelled=self.cancelled,
            on_info=check_found,
            on_progress=on_progress,
            remeter=o.remeter,
        )
        if result.cancelled:
            raise RunCancelled("cancelled while metering")
        self.metas, self.loaded = result.loaded.frames, result.loaded.summary
        self.damaged = result.damaged
        self.names = [m.path.name for m in self.metas]
        whole = [result.metered.lum.get(i, math.nan) for i in range(len(self.metas))]
        region = self.project.region
        if o.region == "none":
            region = None
        elif o.region is not None:
            try:
                region = set_region(self.folder, o.region)
            except NeedsRemeter:
                raise
            except ValueError as error:
                raise BadArgs(4, str(error)) from error
        self.lum = effective_lum(self.folder, self.metas, whole, region)
        if o.region is not None:
            self.project.workflow.adopt_unrecorded(Change.REGION, self.project.region)
            self.project.region = region
            self.project.workflow.set_input(Change.REGION, region)
        self.exposure = [m.camera_ev for m in self.metas]
        gaps, stray, suggested = result.gaps, result.stray, result.suggested
        assert suggested is not None
        note = ""
        if not result.complete_data:
            note = t("run.step1_incomplete")
        self.suggested = suggested
        return gaps, stray, note

    def open_folder(self) -> str:
        o = self.options
        if (self.folder / PROJECT_FILE).exists():
            self.open_existing()
        else:
            self.project = create(self.folder, o.footage)
        gaps, stray, note = self.load_sequence(self.meter_progress, reconcile=True)
        count = len(self.metas)
        if o.clip_range or self.project.clip_range is None:  # it sets the range itself: chosen
            self.project.range_chosen = True
        set_clip_range(
            self.project, o.clip_range or self.project.clip_range or self.suggested, count
        )
        self.project.workflow.complete(1)
        self.store()
        return tn(
            "run.step1_detail",
            count,
            gaps=len(gaps),
            stray=len(stray),
            range=_range_text(self.first_last),
            note=note,
        )

    def check_look(self) -> None:
        """LC-R21 at the start of a run: the profile option, or a project made before the profile,
        makes step 4 stale (`look_staleness`, which only reads project files). A profile whose
        files changed is found when it is made (`ensure_look`)."""
        o = self.options
        if _fallback_run(o) or o.to_step < 3 or lightcraft_config().cli is None:
            return
        stale = look_staleness(self.folder, o.fixed_look)
        if not stale.stale or stale.reason not in ("switch", "no_record"):
            return
        project = open_project(self.folder).project
        project.workflow.mark_stale_from(4)
        save(self.folder, project)
        if stale.reason == "no_record":
            self.look_changed = True
            self.lc_lines.append(t("look.old_project_line"))
        if o.from_step > 4:
            raise BadArgs(4, t("run.step_stale", step=4, name=step_name(4)), "stale_step")

    def adopt_look(self, prepared: PreparedLook | None) -> None:
        """Take the fixed profile of the run (None: switched off) and mark step 4 stale when it
        differs from the one step 4 was built with, or the option changed (LC-R21)."""
        self.look_ready = True
        done = self.project.workflow.status(4) is Status.DONE
        if prepared is None:
            if done and self.project.look_basis is not None:
                self.mark_look_stale()
            return
        self.notes += prepared.lines
        self.look_record = prepared.record
        self.look = prepared.look
        if done and look_value(prepared.record) != self.project.look_basis:
            self.mark_look_stale()

    def ensure_look(self) -> None:
        """The fixed camera profile when a run starts after step 3 (LC-R17 items 2 and 5): the one
        in `look/` when it can be used, else made now (the `look` phase)."""
        o = self.options
        if self.look_ready:
            return
        self.look_ready = True
        if _fallback_run(o) or lightcraft_config().cli is None or self.lc_unsupported:
            return
        prepared = None
        if o.fixed_look:
            first, last = self.first_last
            phase = self.phase
            prepared = prepare_look(
                self.folder,
                self.project.footage,
                self.names,
                [m.camera_model for m in self.metas],
                first,
                last,
                version=self.lc_version or EXPECTED_VERSION,
                runner=self.trial_runner,
                cancelled=self.cancelled,
                progress=phase and (lambda n, total: phase("look", n, total)),
                rebuild=o.rebuild_look,
            )
        self.adopt_look(prepared)

    def look_summary(self) -> dict[str, Any] | None:
        """`look` of the result (LC-R21 item 3): None when the profile is off or was not looked at,
        else whether it changed step 4 and the profile of each model."""
        if self.look is None or self.look_record is None:
            return None
        return {
            "changed": self.look_changed,
            "profiles": [
                {"model": p.model, "source": p.source, "file": p.file}
                for p in self.look_record.profiles
            ],
        }

    def mark_look_stale(self) -> None:
        self.look_changed = True
        self.project.workflow.mark_stale_from(4)
        self.store()
        if self.options.from_step > 4:
            raise BadArgs(4, t("run.step_stale", step=4, name=step_name(4)), "stale_step")

    def fix_white_balance(self) -> None:
        """LC-R17 item 7: with the profile on, every frame's white balance is written out in full:
        custom, with its temperature and tint, on the kelvin scale. A relative scale cannot be
        used with a profile (it would still follow each photo's camera white balance)."""
        if self.look is None:
            return
        for frame in self.frames:
            wb = frame.params["wb"]
            if wb.get("scale") != "kelvin":
                raise LookError(t("look.wb_relative", file=frame.file))
            wb["mode"] = "custom"

    def restore(self) -> None:
        """Rebuild what the steps before `from_step` left in memory, from the project folder.

        The files rewritten are the ones a full run would rewrite with the same content. The one
        thing recorded is the as-shot white balance a step 4 made without them needs: it is read,
        step 4 is marked stale and the run is refused, naming step 4.
        """
        first = self.options.from_step
        self.open_existing()
        phase = self.phase
        if phase:
            phase("restore", 0, None)
        self.load_sequence(phase and (lambda meter: phase("restore", meter.done, meter.total)))
        if _fallback_run(self.options):
            return
        if first >= 4:
            self.ensure_look()
        if first >= 5:
            if self.ensure_own_white_balance():
                # step 4 was made without them (before they were kept): its frames are out of
                # date; the run starts after it, so it is refused like a stale profile is
                # (`mark_look_stale`)
                self.project.workflow.mark_stale_from(4)
                self.store()
                raise BadArgs(4, t("run.step_stale", step=4, name=step_name(4)), "stale_step")
            self.frames = build_frames(
                self.folder,
                self.project,
                self.names,
                self.lum,
                self.exposure,
                runner=self.runner,
                on_phase=phase
                and (lambda *event: phase(*event) if event[0] == "whitebalance" else None),
            )
            self.fix_white_balance()
            self.move_masks()
            self.frames, fits = apply_record(
                self.folder, self.frames, self.names, self.first_last, self.key_positions()
            )
            if not fits:  # LC-R15 item 10: the record is for other photos; step 4 is out of date
                self.project.workflow.steps[4].upstream = (4,)
                self.wb_record_note = t("run.wb_record_ignored")
                self.wb_record_ignored = True
                self.store()
        if first >= 6:
            self.before = score_previews(
                self.folder,
                self.frames,
                progress=self.report("score"),
            )
            self.after = self.before
        if (
            first >= 7
            and self.options.deflicker != "off"
            and self.project.workflow.status(6) is Status.DONE
        ):
            settings = self.project.deflicker
            if phase:  # the longest part of the pass before an export, and it reports no count
                phase("deflicker", 0, None)
            self.after = fit_and_recheck(
                self.folder,
                self.frames,
                self.folder / "deflicker",
                settings.radius,
                settings.strength,
            )
            self.deflicker_ran = True

    def choose_keyframes(self) -> str:
        project = self.project
        if project.keyframes:
            made = "run.step2_kept"
        else:
            first, last = self.first_last
            project.keyframes = suggested_keyframes(self.names, self.lum, first, last)
            project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
            self.store()
            made = "run.step2_suggested"
        project.workflow.complete(2)
        self.store()
        inside = len(self.keys_in_range())
        return _with_outside(t(made, count=inside), len(project.keyframes) - inside)

    def keys_in_range(self) -> list[str]:
        first, last = self.first_last
        keys = resolve_keyframes(self.project.keyframes, self.names, first, last)
        return [k.name for k in keys if k.in_range]

    def read_grading(self) -> str:
        project, o = self.project, self.options
        phase = self.phase
        first, last = self.first_last
        in_range = [
            k.name
            for k in resolve_keyframes(project.keyframes, self.names, first, last)
            if k.in_range
        ]
        library = self.folder / "lightcraft-library"
        changed: list[GradeChange] = []
        read, total = 0, 0

        def counting_runner(args, **kwargs):
            nonlocal read
            result = self.runner(args, **kwargs)
            if phase and "develop.get" in args and library in args:
                read += 1
                phase("readback", min(read, total), total)
            return result

        def graded_count(count: int) -> None:
            nonlocal total
            total = count
            if phase:
                phase("readback", 0, count)

        if phase:
            phase("readback", 0, None)
        prep = prepare_step3(  # the same preparation as the window's step 3 (lapse.step3)
            self.folder,
            project.footage,
            names=self.names,
            models=[m.camera_model for m in self.metas],
            first=first,
            last=last,
            keyframes=in_range,
            fixed_look=o.fixed_look,
            rebuild_look=o.rebuild_look,
            info=self.lc_info,
            runner=self.runner,
            cancelled=self.cancelled,
            phase=phase,
            read_runner=counting_runner,
            on_graded=graded_count,
        )
        self.base = prep.base
        self.adopt_look(prep.look)
        self.notes += prep.result.notes
        if prep.old_base is not None:  # the base was made again: a key frame that still holds the
            for name, params in project.keyframes.items():  # old one never was graded (KF-R6)
                if params == prep.old_base:
                    project.keyframes[name] = {}
        for name, params in project.keyframes.items():
            project.keyframes[name] = params or copy.deepcopy(self.base)
        graded = prep.graded
        self.library_migrated = list(prep.result.library_migrated)
        self.library_backup = prep.result.backup
        if graded:
            gradings = prep.gradings
            for name in graded:
                if gradings[name].result != project.keyframes[name]:
                    params = diff_params(project.keyframes[name], gradings[name].result)
                    project.keyframes[name] = gradings[name].result
                    changed.append(GradeChange(name, tuple(params)))
            self.look_overridden = list(prep.result.look_overridden)
            if self.look_overridden:
                files = t("run.steps_sep").join(self.look_overridden)
                self.notes.append(t("look.overridden_line", files=files))
        if self.lc_version is not None:
            record_step3(project, prep, read_back=True)
        self.opened_keys = {name for name in project.keyframes if prep.catalog.get(name_key(name))}
        self.leave_out_ungraded(in_range)
        if prep.old_base is not None:  # another LightCraft made the base again: read them again
            project.own_wb = {}
            project.workflow.mark_stale_from(4)
        # recorded from what is there now, not from what this read-back changed (WF-R2)
        grades = {name: params for name, params in project.keyframes.items() if params}
        if all(params == self.base for params in grades.values()):
            grades = None
        project.workflow.set_input(Change.LC_GRADES, grades)
        project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
        project.workflow.complete(3)
        if not project.xmp_told:  # LC-R11: once per project, saved with the step
            self.xmp_ignored = _count_xmp([self.metas[0].path])
            project.xmp_told = self.xmp_ignored > 0
        self.store()
        self.grade_changes = changed
        self.check_wb_jumps()
        text = t("run.step3_detail", graded=len(graded), changed=len(changed))
        return (
            t("run.step3_summary", text=text, summary=grade_summary(changed)) if changed else text
        )

    def ensure_own_white_balance(self) -> bool:
        """TR-R3 with the kelvin scale: a key frame that was not graded and takes part, or with no
        key frame taking part the first frame of the clip range, uses its photo's own as-shot
        white balance, not the base's (the first photo of the folder). What is wanted depends on
        the clip range and on the key frames, so it is worked out wherever the frames are built
        (step 4, and the rebuild of a run that starts later): the names not yet in
        `Project.own_wb` are read in one go (`lc_migrate.probe_photos`, a temporary library) and
        the ones no longer wanted are dropped. A relative scale needs none (6500 / 0 is as shot
        for every photo), a graded key frame has its own read back. Returns whether a value read
        differs from the base's, i.e. whether frames built without it were wrong."""
        project = self.project
        base = ensure_base(self.folder, project.footage / self.names[0], runner=self.runner)
        taking = [name for name in self.keys_in_range() if project.keyframes.get(name)]
        if base["wb"].get("scale") != "kelvin":
            wanted: list[str] = []
        elif not taking:
            wanted = [self.names[self.first_last[0]]]
        else:
            graded = self.graded_keys(base)
            wanted = [name for name in taking if name not in graded]
        missing = [name for name in wanted if name not in project.own_wb]
        read: dict[str, list[float]] = {}
        if missing:
            seen = probe_photos(
                self.folder,
                project.footage,
                missing,
                lambda args, **kwargs: self.runner(args, **{"cancelled": self.cancelled, **kwargs}),
                failed_text="lc.own_wb_probe_failed",
            )
            for name, grading in seen.items():
                if grading.wb.scale != "kelvin":  # the base is: an inconsistent LightCraft
                    raise LightCraftFormatError(t("lc.own_wb_not_kelvin", file=name))
                read[name] = [grading.wb.temp, grading.wb.tint]
        project.own_wb = {name: project.own_wb.get(name) or read[name] for name in wanted}
        # a value equal to the base's changes no frame (a key frame opened and left as it is, or the
        # first photo itself)
        return any(pair != [base["wb"]["temp"], base["wb"]["tint"]] for pair in read.values())

    def graded_keys(self, base: Mapping | None = None) -> set[str]:
        """The key frames the user graded: opened by step 3 of the window, also when they were left
        as they are, or with a grading that is not the camera default."""
        base = read_base(self.folder) if base is None else base
        changed = {n for n, params in self.project.keyframes.items() if params and params != base}
        return changed | self.opened_keys

    def leave_out_ungraded(self, in_range: list[str]) -> None:
        """KF-R6: a key frame that was never graded gets empty params, so it takes no part in the
        transition. With none graded in the clip range those in it keep the camera default."""
        graded = self.graded_keys()
        default = set() if graded & set(in_range) else set(in_range)
        for name in set(self.project.keyframes) - graded - default:
            self.project.keyframes[name] = {}

    def key_frame_note(self) -> str | None:
        """What the user must know about the key frames of step 4: the ones of the clip range that
        take no part (KF-R6), that every graded one lies outside it (KF-R3), or that none was
        graded at all; else None."""
        keyframes, in_range = self.project.keyframes, self.keys_in_range()
        left = [name for name in in_range if not keyframes[name]]
        if left and len(left) < len(in_range):
            return tn("run.keys_ungraded", len(left), names=key_names(left))
        graded = self.graded_keys()
        if not graded:
            return t("run.keys_none_graded")
        if graded & set(in_range):
            return None
        return tn("run.keys_graded_outside", len(graded), names=key_names(sorted(graded)))

    def check_wb_jumps(self) -> None:
        """LC-R14: after the read-back, a camera white balance that changes inside the clip range
        is listed in `wb_jumps`, only when the white balance of a key frame of the clip range is
        relative (no ``scale: kelvin``): the ones that take part in the interpolation, the
        read-back values of a graded key frame and the camera default (`base.json`) when none was
        graded. No key frame in the clip range: nothing is checked. Without a record (an
        older project) nothing is checked and `wb_unrecorded` is set. Warning only: nothing is
        saved or changed."""
        numbers, recorded, self.wb_unrecorded = self.wb_records()
        if recorded is None:
            return
        self.wb_jumps = [
            {"frame": jump.frame, "file": self.names[jump.frame], "delta": jump.delta}
            for jump in find_wb_jumps(numbers, recorded)
        ]

    def wb_records(self) -> tuple[list[int], list | None, bool]:
        """The clip range's frame numbers and their camera white balance records, or None for the
        records when the check does not apply (all key frames of the transition are ``scale:
        kelvin``, or there is no record, which the third value says)."""
        first, last = self.first_last
        numbers = list(range(first, last + 1))
        keys = transition_keys(self.project.keyframes, self.names, first, last)
        if all(params.get("wb", {}).get("scale") == "kelvin" for _, params in keys):
            return numbers, None, False
        rows = camera_wb_rows(self.folder, self.metas)
        if rows is None:  # no file that matches frames.csv: an older project
            return numbers, None, True
        return numbers, [rows[i] for i in numbers], False

    def transition(self) -> str:
        o, project = self.options, self.project
        self.apply_level()
        project.workflow.adopt_unrecorded(Change.CURVE, project.curve)
        if o.curve is not None:
            project.curve = o.curve
        project.workflow.set_input(Change.CURVE, project.curve)
        project.workflow.adopt_unrecorded(Change.MASK_TRANSITION, project.mask_transition)
        if o.mask_transition is not None:
            project.mask_transition = o.mask_transition
        project.workflow.set_input(Change.MASK_TRANSITION, project.mask_transition)
        project.workflow.set_input(Change.REGION, project.region)
        self.ensure_own_white_balance()  # before the frames are built (TR-R3)
        self.frames = build_frames(
            self.folder,
            project,
            self.names,
            self.lum,
            self.exposure,
            runner=self.runner,
            on_phase=self.phase,
        )
        self.keyframes_note = self.key_frame_note()
        self.ensure_look()
        self.fix_white_balance()
        self.mask_notes = self.move_masks()
        record = self.compensate_white_balance() if o.wb_compensate else []
        write_record(self.folder, self.first_last, record)
        write_frames_csv(self.folder, self.frames)
        project.look_basis = look_value(self.look_record) if self.look is not None else None
        project.look_recorded = True
        project.workflow.complete(4)
        self.store()
        low, high = self.level_range()
        return t("run.step4_detail", count=len(self.frames), low=f"{low:.3f}", high=f"{high:.3f}")

    def move_masks(self) -> list[dict[str, Any]] | None:
        """TR-R10: with the option on, the masks of `self.frames` move between the key frames;
        returns the masks that do not move, None with the option off."""
        project = self.project
        if not project.mask_transition:
            return None
        first, last = self.first_last
        try:
            self.frames, notes = with_mask_transition(
                self.frames, project.keyframes, self.names, first, last, project.curve
            )
        except NonFiniteMaskNumber as bad:
            raise ValueError(
                t("run.mask_not_finite", file=bad.file, name=bad.name, item=bad.item)
            ) from bad
        return notes

    def key_positions(self) -> list[int]:
        """The positions of the key frames of the transition (LC-R15 item 6)."""
        first, last = self.first_last
        return [p for p, _ in transition_keys(self.project.keyframes, self.names, first, last)]

    def compensate_white_balance(self) -> list[dict[str, Any]]:
        """LC-R15: with the gate of LC-R14 (a relative white balance and a camera record), fold
        the camera white balance changes of the clip range into `self.frames` before they are
        written. Evaluated here, not taken from step 3, so a run from step 4 works. Without the
        gate `wb_compensation` stays None. Returns the record of the places that changed a value."""
        numbers, recorded, _ = self.wb_records()
        if recorded is None:
            return []
        places = find_wb_jumps(numbers, recorded, WB_COMPENSATE_THRESHOLD)
        self.wb_compensation = []
        if not places:
            return []
        self.frames, self.wb_compensation, reasons, record = compensate(
            self.folder,
            self.project,
            self.frames,
            places,
            self.key_positions(),
            runner=self.trial_runner,
            cancelled=self.cancelled,
        )
        self.wb_compensation_line = compensation_line(self.wb_compensation, reasons)
        return record

    def apply_level(self) -> None:
        """Store `--level` (else keep the stored level) and record it as the level input."""
        o, project = self.options, self.project
        if o.level is not None:
            project.level = LevelSettings(enabled=o.level > 0, strength=float(o.level))
        project.workflow.set_input(Change.LEVEL, (project.level.enabled, project.level.strength))

    def level_range(self) -> tuple[float, float]:
        if not self.project.level.enabled:
            return 0.0, 0.0
        applied = [f.corr * self.project.level.strength / 100 for f in self.frames]
        return min(applied), max(applied)

    def render_version(self) -> str | None:
        """What the stamps of the images record: the LightCraft version, with the lens count of
        the read-back when there is one (a lens database that changed renders the frames again)."""
        if self.lc_version is None:
            return None
        record = self.project.lightcraft
        return render_version(self.lc_version, None if record is None else record.lenses)

    def report(self, name: str) -> Callable[[int, int], None] | None:
        """`progress(done, total)` for `phase(name, ...)`; None when there is no `phase`."""
        phase = self.phase
        return phase and (lambda done, total: phase(name, done, total))

    def preview(self) -> str:
        # a step 5 that stops early must not leave a key frame picture it would render again
        delete_old_key_images(
            self.folder,
            self.project,
            self.frames,
            PREVIEW_SIZE,
            PREVIEW_QUALITY,
            "preview",
            self.render_version(),
            self.look,
        )
        render_preview(
            self.folder,
            self.project,
            self.frames,
            cancelled=self.cancelled,
            runner=self.runner,
            progress=self.report("preview"),
            version=self.render_version(),
            look=self.look,
        )
        self.before = score_previews(
            self.folder,
            self.frames,
            progress=self.report("score"),
        )
        self.after = self.before
        self.project.workflow.complete(5)
        self.store()
        top = _top(self.before, self.frames)
        return t("run.top_score", score=f"{top.score:.4f}", frame=top.frame)

    def key_frame_images(self, render: bool) -> Exception | None:
        """Step 4's last stage after it is saved; the failure (not a cancel) is returned.

        With `render` the key frames are rendered into `preview/`. Without it, and while step 5 is
        not DONE, the key frame images that are not up to date are deleted (nothing is rendered).
        """
        if not render:
            if self.project.workflow.status(5) is not Status.DONE:
                try:
                    delete_old_key_images(
                        self.folder,
                        self.project,
                        self.frames,
                        PREVIEW_SIZE,
                        PREVIEW_QUALITY,
                        "preview",
                        self.render_version(),
                        self.look,
                    )
                except OSError:  # a locked file: step 4 is saved, the run still ends normally
                    pass
            return None
        try:
            render_key_frame_images(
                self.folder,
                self.project,
                self.frames,
                cancelled=self.cancelled,
                runner=self.runner,
                progress=self.report("keyframes"),
                version=self.render_version(),
                look=self.look,
            )
        except (RunCancelled, ExportCancelled):
            return None
        except Exception as error:
            if self.cancelled():
                return None
            _log.error("the key frame images failed", exc_info=error)
            return error
        return None

    def report_empty(self) -> None:
        """The deflicker stage has nothing to do: it leaves the weighted sum."""
        if self.phase:
            self.phase("deflicker", 0, 0)

    def deflicker(self) -> str:
        o, project = self.options, self.project
        settings = project.deflicker
        if o.deflicker == "off":
            self.report_empty()
            return t("run.step6_off")
        project.workflow.set_input(Change.DEFLICKER_PARAMS, astuple(settings))
        if (o.deflicker or "auto") == "auto" and not flagged(self.before, settings.threshold)[0]:
            self.report_empty()
            project.workflow.mark_not_needed(6)
            self.store()
            return t("run.step6_not_needed")
        self.after = fit_and_recheck(
            self.folder,
            self.frames,
            self.folder / "deflicker",
            settings.radius,
            settings.strength,
            progress=self.report("deflicker"),
        )
        self.deflicker_ran = True
        project.workflow.complete(6)
        self.store()
        return t(
            "run.step6_detail",
            before=f"{_top(self.before, self.frames).score:.4f}",
            after=f"{_top(self.after, self.frames).score:.4f}",
        )

    def export(self) -> str:
        o = self.options
        if _fallback_run(o):
            # step 4 is skipped: the level strength is stored here, then `corr x strength` is built
            self.apply_level()
            self.store()
            self.frames = fallback_frames(self.project, self.names, self.lum, self.exposure)
        given = {
            "size": SIZES[o.resolution] if o.resolution else None,
            "aspect": o.aspect,
            "crop_position": o.crop_position,
            "fps": o.fps,
            "crf": o.crf,
            "engine": o.engine,
        }
        engine = o.engine or self.project.export.engine
        if o.from_step == 7 and engine != "fallback" and self.lc_version is not None:
            check_one_version(self.folder, self.frames, "render", self.lc_version)
        files = export_sequence(
            self.folder,
            self.project,
            self.frames,
            o.output,
            {key: value for key, value in given.items() if value is not None},
            deflicker=self.deflicker_ran and engine != "fallback",
            cancelled=self.cancelled,
            runner=self.runner,
            progress=self.export_progress,
            fallback_decoder=self.fallback_decoder,
            version=self.render_version(),
            look=self.look,
        )
        return tn("run.step7_detail", len(files), output=o.output)


def summary_lines(result: RunResult) -> list[str]:
    """The summary printed after the last step (WF-R7); only the fields that exist."""
    lines = [t("run.summary")]
    if result.frame_count is not None:
        lines.append(t("run.summary_frames", count=result.frame_count))
    lines.append(t("run.summary_range", range=_range_text(result.clip_range)))
    if result.region is not None:
        lines.append(t("run.summary_region", region=",".join(f"{v:.4g}" for v in result.region)))
    if result.keyframes is not None:
        inside = [name for name in result.keyframes if name not in result.keyframes_outside]
        text = t("run.summary_keyframes", count=len(inside), names=", ".join(inside))
        lines.append(_with_outside(text, len(result.keyframes_outside)))
    if result.level_min is not None and result.level_max is not None:
        lines.append(
            t(
                "run.summary_level",
                low=f"{result.level_min:.3f}",
                high=f"{result.level_max:.3f}",
            )
        )
    before, after = result.top_before, result.top_after
    if before is not None:
        lines.append(t("run.summary_before", score=f"{before.score:.4f}", frame=before.frame))
    if after is not None:
        if result.deflicker_ran:
            after_text = t("run.score_at", score=f"{after.score:.4f}", frame=after.frame)
        else:
            after_text = t("run.score_at_not_run", score=f"{after.score:.4f}", frame=after.frame)
        lines.append(t("run.summary_after", text=after_text))
    if result.skipped:
        lines.append(
            t(
                "run.summary_skipped",
                steps=_steps_text(result.skipped),
                why=t("run.fallback_skipped"),
            )
        )
    if result.output is not None:
        lines.append(t("run.summary_output", output=result.output))
    if line := damaged_line(result.damaged_in_range):
        lines.append(line)
    lines.append(t("run.summary_elapsed", seconds=f"{result.elapsed:.1f}"))
    return lines


WB_JUMPS_LISTED = 5


def wb_jumps_line(jumps: list[dict[str, Any]]) -> str:
    """The one text line for `wb_jumps` (LC-R14 item 3): the first 5 and the total."""
    listed = t("wb.list_sep").join(
        t("wb.place", frame=j["frame"], file=j["file"]) for j in jumps[:WB_JUMPS_LISTED]
    )
    more = t("wb.more") if len(jumps) > WB_JUMPS_LISTED else ""
    return tn("notice.wb_jumps.text", len(jumps), listed=listed, more=more)


def sort_line(loaded: LoadSummary) -> str | None:
    """SEQ-R1: photos have no shooting time, so all are in file name order; else None."""
    return tn("run.sorted_by_name", loaded.missing_time) if loaded.missing_time else None


def damaged_line(damaged: list[dict[str, Any]]) -> str | None:
    """SEQ-R1: every photo that is cut short or has no readable brightness; else None."""
    if not damaged:
        return None
    listed = t("wb.list_sep").join(t("wb.place", **photo) for photo in damaged)
    return tn("run.damaged_photos", len(damaged), listed=listed)


def _sorting(loaded: LoadSummary | None) -> dict[str, Any]:
    """The `--json` fields of SEQ-R1: how the photos were sorted, how many lack EXIF data."""
    return {
        "sort_basis": loaded and loaded.sort_basis,
        "missing_metadata": loaded and loaded.missing_metadata,
    }


def mask_notes_lines(notes: list[dict[str, Any]]) -> list[str]:
    """The text lines for `mask_notes` (TR-R10 item 5): the first 5 and, above 5, the total."""
    lines = [
        t(
            "run.line_mask_not_moved",
            from_file=n["from"],
            to_file=n["to"],
            name=re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(n["name"])),
            reason=t(f"run.mask_reason.{n['reason']}"),
        )
        for n in notes[:MASK_NOTES_LISTED]
    ]
    if len(notes) > MASK_NOTES_LISTED:
        lines.append(t("run.line_mask_not_moved_total", total=len(notes), listed=MASK_NOTES_LISTED))
    return lines


def summary_event(result: RunResult) -> dict[str, Any]:
    """The `--json` summary line: the fields of `summary_lines` as one object."""
    event: dict[str, Any] = {"event": "summary", "clip_range": list(result.clip_range)}
    event["suggested_range"] = list(result.suggested_range)
    for key in ("frame_count", "keyframes", "level_min", "level_max", "deflicker_ran"):
        event[key] = getattr(result, key)
    event["keyframes_outside"] = result.keyframes_outside
    event["keyframes_note"] = result.keyframes_note
    for key in ("top_before", "top_after"):
        top = getattr(result, key)
        event[key] = None if top is None else {"score": top.score, "frame": top.frame}
    event["skipped"] = result.skipped
    event |= _sorting(result.loaded)
    event["damaged_photos"] = result.damaged
    event["xmp_ignored"] = result.xmp_ignored
    event["photos_changed"] = result.photos_changed
    event["photos_changed_code"] = None if result.photos_changed is None else "photos_changed"
    event["wb_jumps"] = result.wb_jumps
    event["wb_compensation"] = result.wb_compensation
    event["wb_record_ignored"] = result.wb_record_ignored
    event["lightcraft_version_changed"] = result.lightcraft_version_changed
    event["lens_database_changed"] = result.lens_database_changed
    event["library_migrated"] = result.library_migrated
    event["lightcraft_version_state"] = result.lightcraft_version_state
    event["lightcraft_version"] = result.lightcraft_version
    event["look"] = result.look
    event["look_overridden"] = result.look_overridden
    event["mask_notes"] = result.mask_notes
    event["output"] = None if result.output is None else str(result.output)
    if result.region is not None:
        event["region"] = list(result.region)
    event["elapsed"] = result.elapsed
    return event


def _meter_report(progress: Callable[..., None] | None) -> Callable[[Any], None] | None:
    """The step 1 metering report for ``progress``, None when it takes only three arguments."""
    if progress is None:
        return None
    try:
        params = inspect.signature(progress).parameters.values()
    except (TypeError, ValueError):
        return None
    if not any(p.kind is p.VAR_POSITIONAL for p in params) and (
        sum(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) for p in params) < 4
    ):
        return None
    return lambda meter: progress(1, meter.done, meter.total, meter.remaining_s)


def run_headless(
    options: RunOptions,
    *,
    reader: Callable[..., Mapping[str, str]] = read_tags,
    decoder: Callable[..., Any] = decode_frame,
    runner: Callable[..., Any] = run,
    out: Callable[[str], None] = print,
    emit: Callable[[dict[str, Any]], None] | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[..., None] | None = None,
    export_progress: Callable[[str, int, int | None], None] | None = None,
    fallback_decoder: FallbackDecoder = RAW_DECODER,
    phase: Callable[[str, int, int | None], None] | None = None,
    render_key_frames: bool = False,
    on_photos_changed: Callable[[str], None] | None = None,
    on_wb_jumps: Callable[[list[dict[str, Any]]], None] | None = None,
    on_wb_compensation: Callable[[list[dict[str, Any]]], None] | None = None,
    on_wb_record_ignored: Callable[[], None] | None = None,
) -> RunResult:
    """Run steps `from_step` to `to_step`, then report the summary.

    Raises `StepFailed` on the first failure and `RunCancelledError` once `cancelled` is true.
    The text lines go to `out`; with `emit` the same facts go to it as event dicts instead.
    `progress(step, frames_done, total)` is called each time a LightCraft render finishes (the
    frames already up to date are not counted); `total` is the clip-range frame count once known.
    A `progress` that takes a fourth argument also gets `(1, done, total, remaining_s)` for every
    metered frame of step 1 (`remaining_s` None until known).
    `phase(name, done, total)` (only the UI passes it, never `progress`) reports where steps 3 to
    6 are: `restore` (the metering that re-reads the project before steps 3 to 6), `readback` (key
    frames read back), `whitebalance` (`(0, 0)` once: "asShot" key frames take the read-back
    values, nothing is solved; also the restore's before step 5 or 6), `transition` (step 4
    only), `preview` (frames rendered now, step 5), `score` (frames scored, step 5, or the
    restore's before step 6) and `deflicker` (LUTs fitted, step 6; `(0, 0)` when none is needed);
    `total` is None while
    unknown. The restore pass never calls a four-argument `progress`.
    `render_key_frames` (the window's step 4 task only; default off) adds a last stage to a run that
    ends at step 4: the key frames are rendered into `preview/` as step 5 renders them
    (`keyframes` phase, frames rendered now). Step 4 is already saved then, so a cancel or a
    failure of the stage does not raise: the run returns, and `RunResult.key_frame_failure` holds
    the exception of a failure. Without it, a run ending at step 4 while step 5 is not DONE deletes
    the key frame images in `preview/` that are not up to date (nothing is rendered).
    `export_progress(phase, done, total)` is the progress of step 7 (`export_sequence`).
    `RunResult.keyframes_note` is what step 4 says about key frames that take no part (KF-R6: never
    graded; KF-R3: every graded one is out of the clip range), one line after step 4, else None.
    When step 1 reconciled photos that changed (SEQ-R12 item 5), the notice's text goes to
    `on_photos_changed` at once, is printed as one line after step 1 and is
    `RunResult.photos_changed` (the summary's `photos_changed`, else None).
    After the read-back of step 3 (LC-R14), when a key frame of the clip range has a relative white
    balance (read back, or the camera default for one not read back), the jumps of the camera white
    balance (SEQ-R14) are `RunResult.wb_jumps` (a list of ``{"frame", "file", "delta"}``, empty
    when none; the summary's `wb_jumps`, else None) and go to `on_wb_jumps` at once; the text
    output prints one line for them after step 4's line, or `WB_UNRECORDED` when the project has no
    record to check with.
    With `RunOptions.wb_compensate` (LC-R15) step 4 compensates the places where the camera white
    balance changed by more than 0.01 (same gate as LC-R14, evaluated by step 4 itself): trial
    renders go through `runner` without the progress count, `RunResult.wb_compensation` (the
    summary's `wb_compensation`) is a list of ``{"frame", "file", "delta", "residual",
    "applied"}`` (empty when no place needs it; None without the option or the gate), it goes to
    `on_wb_compensation` after step 4, and the text output prints one line for it after the LC-R14
    one; a place whose verification after the distribution failed is listed there with
    "核对时试渲染失败" or "可用像素不足". `RunResult.wb_record_ignored` (the summary's
    `wb_record_ignored`) is true when steps 5 to 7 rebuilt the frames and a
    `cache/wb_compensation.json` was present but not applied, else false; `on_wb_record_ignored`
    is called at once when that is found.
    `RunResult.loaded` says how the photos were sorted (SEQ-R1): the `done` event of step 1 and
    the summary have `sort_basis` and `missing_metadata`, and the text output prints one line
    after step 1 when a photo has no shooting time. `RunResult.damaged` lists the photos that are
    cut short or whose brightness could not be read (`Step1Result.damaged`, the events'
    `damaged_photos`): one line after step 1 names them all, one in the summary those of the clip
    range. The first step 3 of a project with XMP files
    beside the photos prints one line (LC-R11) and gives their number as
    `RunResult.xmp_ignored` (the summary's `xmp_ignored`, else 0).
    """
    started = time.monotonic()
    current = 0
    rendered = 0
    count_lock = threading.Lock()

    def cancellable_runner(args, **kwargs):
        kwargs.setdefault("cancelled", cancelled)
        if progress and kwargs.get("on_line") is not None:
            streamed = kwargs["on_line"]

            def counting(text: str) -> None:  # one more frame when its `app.export` succeeded
                streamed(text)
                try:
                    line = json.loads(text)
                except ValueError:
                    return
                if isinstance(line, dict) and line.get("command") == "app.export":
                    if line.get("ok") is True:
                        count_frame()

            kwargs["on_line"] = counting
        result = runner(args, **kwargs)
        if progress and len(args) > 1 and args[1] == "render" and "--settings" in args:
            count_frame()  # a trial render of LC-R15, not a probe or the DNG of the profile
        return result

    def count_frame() -> None:
        nonlocal rendered
        with count_lock:
            rendered += 1
            frames = getattr(state, "frames", None)
            progress(current, rendered, len(frames) if frames else None)

    state = _Run(
        options,
        reader,
        decoder,
        cancellable_runner,
        cancelled,
        runner,
        export_progress=export_progress,
        meter_progress=_meter_report(progress),
        fallback_decoder=fallback_decoder,
        phase=phase,
    )
    _log.info("run %s", options)
    steps = (
        state.open_folder,
        state.choose_keyframes,
        state.read_grading,
        state.transition,
        state.preview,
        state.deflicker,
        state.export,
    )
    skipped: list[int] = []
    key_frame_failure: Exception | None = None
    restored = options.from_step == 1
    fallback = _fallback_run(options)
    try:
        restore_base(options.project)  # a half-done rebuild of `base.json` (lapse.step3)
        state.check_lightcraft()
        state.check_look()
    except (RunCancelled, ExportCancelled) as cancel:
        raise RunCancelledError(options.from_step, step_name(options.from_step)) from cancel
    except BadArgs:
        raise
    except Exception as error:
        first = max(options.from_step, 3)
        raise StepFailed(first, step_name(first), error) from error
    if not emit:
        for line in state.lc_lines:
            out(line)
    for number in range(options.from_step, options.to_step + 1):
        name, step = step_name(number), steps[number - 1]
        if cancelled():
            raise RunCancelledError(number, name)
        if fallback and 2 <= number <= 6:
            skipped.append(number)
            if emit:
                emit(
                    {
                        "event": "skipped",
                        "step": number,
                        "name": name,
                        "reason": t("run.fallback_skipped"),
                        "reason_code": "fallback_skipped",
                    }
                )
            else:
                out(t("run.line_skipped", step=number, name=name, why=t("run.fallback_skipped")))
            continue
        current, rendered = number, 0
        if emit:
            emit({"event": "start", "step": number, "name": name})
        else:
            out(t("run.line_start", step=number, name=name))
        try:
            with log_step(f"step {number} {name}", cancelled):
                if not restored:
                    restored = True
                    state.restore()
                    if state.wb_record_ignored and on_wb_record_ignored:
                        on_wb_record_ignored()  # at once, the steps after the rebuild take long
                if state.lc_unsupported and number in (3, 4, 5, 7):
                    raise LightCraftUnsupported(state.lc_unsupported)
                details = step()
        except (RunCancelled, ExportCancelled) as cancel:
            raise RunCancelledError(number, name) from cancel
        except BadArgs:
            raise
        except Exception as error:
            if cancelled():
                raise RunCancelledError(number, name) from error
            raise StepFailed(number, name, error) from error
        if emit:
            done = {"event": "done", "step": number, "name": name, "details": details}
            if number == 1:
                done |= _sorting(state.loaded) | {"damaged_photos": state.damaged}
            emit(done)
        else:
            out(t("run.line_done", step=number, name=name, details=details))
            if state.wb_record_note:
                out(state.wb_record_note)
                state.wb_record_note = None
            if number == 1:
                for line in filter(None, (damaged_line(state.damaged), sort_line(state.loaded))):
                    out(line)
            if number == 3 and state.xmp_ignored:
                out(tn("lc.xmp_notice", state.xmp_ignored))
            if number == 1 and state.photos_changed:
                out(t("run.photos_changed", text=state.photos_changed))
            if number == 3 and state.library_backup is not None:
                out(t("run.library_backup", backup=state.library_backup))
            for note in state.notes:
                out(note)
            state.notes.clear()
            if number == 4:  # after the step 4 line; a run that stops at step 3 prints none
                if state.keyframes_note:
                    out(state.keyframes_note)
                if state.wb_jumps:
                    out(wb_jumps_line(state.wb_jumps))
                elif state.wb_unrecorded:
                    out(t("run.wb_unrecorded"))
                if state.wb_compensation_line:
                    out(state.wb_compensation_line)
                for line in mask_notes_lines(state.mask_notes or []):
                    out(line)
        if number == 1 and state.photos_changed and on_photos_changed:
            on_photos_changed(state.photos_changed)
        if number == 3 and state.wb_jumps is not None and on_wb_jumps:
            on_wb_jumps(state.wb_jumps)
        if number == 4 and state.wb_compensation is not None and on_wb_compensation:
            on_wb_compensation(state.wb_compensation)
        if number == 4 and options.to_step == 4:
            key_frame_failure = state.key_frame_images(render_key_frames)
    project = state.project
    first, last = state.first_last
    frames = getattr(state, "frames", None)
    levels = state.level_range() if frames else (None, None)
    before, after = getattr(state, "before", None), getattr(state, "after", None)
    result = RunResult(
        clip_range=(first, last),
        suggested_range=state.suggested,
        elapsed=time.monotonic() - started,
        frame_count=len(frames) if frames else None,
        keyframes=(
            [k.name for k in resolve_keyframes(project.keyframes, state.names, first, last)]
            if project.keyframes
            else None
        ),
        keyframes_outside=sorted(set(project.keyframes) - set(state.keys_in_range())),
        keyframes_note=state.keyframes_note,
        level_min=levels[0],
        level_max=levels[1],
        deflicker_ran=state.deflicker_ran,
        top_before=None if before is None else _top(before, state.frames),
        top_after=None if after is None else _top(after, state.frames),
        output=options.output if options.to_step == 7 else None,
        region=project.region,
        grade_changes=state.grade_changes,
        skipped=skipped,
        loaded=state.loaded,
        damaged=state.damaged,
        xmp_ignored=state.xmp_ignored,
        key_frame_failure=key_frame_failure,
        photos_changed=state.photos_changed,
        wb_jumps=state.wb_jumps,
        wb_compensation=state.wb_compensation,
        wb_record_ignored=state.wb_record_ignored,
        lightcraft_version_state=state.lc_state,
        lightcraft_version=state.lc_detected,
        look=state.look_summary(),
        look_overridden=state.look_overridden,
        lightcraft_version_changed=state.lc_version_changed,
        lens_database_changed=state.lc_lens_changed,
        library_migrated=state.library_migrated,
        mask_notes=state.mask_notes,
    )
    if emit:
        emit(summary_event(result))
    else:
        for line in summary_lines(result):
            out(line)
    return result


def __getattr__(name: str) -> Any:
    """Text constants that tests import, resolved at access time in the current language."""
    if name == "STEP_NAMES":
        return tuple(step_name(step) for step in range(1, 8))
    ids = {
        "ROOT_FILE_CLI": "run.root_file_cli",
        "ROOT_FILE_MCP": "run.root_file_mcp",
        "WB_UNRECORDED": "run.wb_unrecorded",
    }
    if name in ids:
        return t(ids[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
