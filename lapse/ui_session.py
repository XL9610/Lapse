"""The UI's open project, its lock and the recent list (UI-R11, UI-R13, PRJ-R7), with no Qt.

`Session.open_dir` reads `project.json` for the footage folder, calls `guard.init` and opens the
project; it takes no lock (PRJ-R7), so a folder another process holds still loads. Only a data
folder that is the photo folder's first-level `.lapse` is opened (an external project folder is
refused with a notice: the UI opens the photo folder). The lock with opener `ui` is taken once, by
`_ensure_lock`, immediately before the session's first write into the project folder (the first
accepted setting, the first step run; later writers call it too); a live holder gives the UI-R11
notice and nothing is written. A notice (`Session.notice`) is `{"title", "text"}`: a short title
and one sentence that says what happened and what to do. The lock is released when another project
is opened and on `close`. The recent list (PRJ-R10) records the photo folder with its ARW count and
the load time (`note_loaded` also records a folder that was only previewed and creates no
`.lapse`). `state` is the complete UI state (`lapse.ui_state.build_state`).

A folder held by another live process (PRJ-R7, #223) is loaded read-only: `Session.held` is
`(pid, display name)`, the load task ends after its info (`_Held`) with nothing written, no lock
taken and no decoder call; rows, cached values, images and the saved state are shown, every edit,
step and export is refused silently, `_lock_notice` never asks `lock.acquire` again and the
notice `held_notice` stays until `dismiss` or `close`. A click on the folder loads it again.

A folder whose `project.json` holds invalid values (PRJ-R11, #238, `ProjectDamaged`) is loaded
read-only too: `Session.damaged` is the `InvalidItem` list, memory only, `project` is a blank
`Project(footage)` (the stand-in of the error is never used) and the rows, browse images and
colours come from the footage, `cache/` and the frames table. No task starts, nothing is written
and no lock is held; every edit, step and export refuses silently, the notice `damaged_notice`
carries the action 一键修复 and `repair` calls `lapse.project.repair_project(opener="ui")` (the
session holds no lock then), loads the folder again and shows what changed. `_reread` enters the
same state when a task's save leaves a damaged file, and releases the lock. `dismiss` keeps it.

Running a step (UI-R15): `run_step` starts a heavy task of the injected `TaskScheduler` over a
frozen snapshot of the inputs (`StepJob`, UI-R1b) and `cancel_step` asks it to stop. The panel's
step 1 is headless steps 1 and 2 (it suggests keyframes only when there are none), step 4 is
headless steps 3 and 4, 5 and 6 are the same numbers, and
step 3 is `ensure_base` (when LightCraft is configured, so `base.json` exists before any keyframe is
imported; it recovers a project whose first frame is already in the project library) and then
`edit_in_lightcraft` on the in-range keyframes (it ends when LightCraft closes; cancel
terminates it). Only one step runs at a time; step 2, step 7 (`start_export`, below) and an
未配置 step start nothing here.
`run_headless` writes the project after every finished step, so a cancelled or failed run keeps
what finished and marks nothing else done; when the task ends, successfully or not, the open
project is read again from disk (`on_ended`). A cancelled run is remembered with its percent in
`cancelled` (the 未完成 state of UI-R2; the state ignores it for a step whose workflow status is
done, so a done step 3 stays 已完成) until the step runs again or the project closes. A failure
becomes the notice (`failure_notice`: the UI step's name, the cause in Chinese for the LightCraft
kinds, "可以再运行一次" only where a re-run can help, no internal step numbers or command names).
`on_change` is called on the dispatcher's thread after the running step, its progress or its end
changes. `work` is the task body (`run_job`), replaceable in tests.

Exporting (EXP-R3, WF-R6): `start_export` starts step 7 the same way (`running = 7`, `StepJob` with
the output path and 套用), the body `export_job` calls `run_headless` from step 7, i.e. the one
`headless.export_sequence`. It publishes `("export", phase, done, total, remaining)` into
`export_run`; the end sets `export_result` (`done` with the output path, `failed` with the Chinese
reason, `cancelled`), both memory only. `close_export` and the `set_export_*` setters do nothing
while step 7 runs.

The chain (#186): when `export_check` lists steps to re-run, `start_export` runs them first as
ordinary step tasks (`_launch`, one at a time): `_end` of each step reads the project it saved,
recomputes the list and submits the next task before `running` goes None (so there is no gap), then
submits step 7. A failure, a cancel or a step still listed stops the chain (`_follow_chain`) and
`export_result` carries `step`; `close` drops the chain first. `clean_export_frames` (EXP-R7) calls
`clean_render` once after a `done` result and keeps the bytes in `export_cleaned`.

Key frames (KF-R2): `add_key` and `remove_key` act on the cursor frame's RAW file name (from the
table) and follow the settings flow below (copy, `adopt_unrecorded`, `Change.KEYFRAMES` input, lock,
`save`, then `_reload_table`); a repeat add or a remove of a non-key changes nothing and shows no
notice. `key_state` is `project.keys`: whether each key can be pressed and the reason shown in its
tip. A folder locked by another process is found when the lock is taken and gives its notice; one
that cannot be written makes the session browse-only (below) and the edit is refused.

Clip range (UI-R24): `set_clip_ends(first, last)` is the one setter; `set_range_in`, `set_range_out`
and `set_range_from_cursor("in" | "out")` (I, O, 用当前帧) end in it, and `range_edit_state` says
whether the range can be set and why not.

Settings (UI-R8, UI-R9): `set_level_enabled`, `set_level_strength`, `set_deflicker_threshold`,
`set_deflicker_radius` and `set_deflicker_strength` return True when the value was accepted. The
page is not trusted, so each checks type and range (bool and non-numbers refused; strengths 0 to
100, threshold 0.005 to 0.2, radius an int 1 to 15) and a rejected value changes nothing and
sets a notice. An accepted value is set on a copy of the project with the matching WF-R3 input
(`Change.LEVEL`, `Change.DEFLICKER_PARAMS`), saved, and only then taken. While a step runs, or
with no project, every setter is refused with a notice that clears when the task ends, so the
end-of-task reread cannot drop an edit. In browse-only every setter is refused with no state
change. A finished step that never recorded the input (a
project from before it was recorded) takes the value before the change as its basis, so setting it
back returns the step to 已完成 (WF-R2). `on_change` runs after every call.

Reference region and transition (UI-R25): `set_region` aligns a dragged box to the cached
metering grid (`sequence_cache.set_region`) and stores it as `lapse run --region` does
(`Change.REGION` through `_set`), then reads the table again, so the curve screen and the log
follow without decoding; `clear_region` is `--region none`; `set_curve` is `--curve`
(`Change.CURVE`). Step 1 not done, a running task, browse-only, held and damaged refuse all of
them (`region_edit_state`, the `region` of the state); a box that is not four numbers, or under
2 x 2 cells, is refused with a notice and nothing is saved. `enter_region` (the 参考区域 key)
switches the monitor to the browse image and sets `active`, the selection mode (memory only;
another picture source, `leave_region`, a task or a close end it); a project with no usable grid
gets the notice 需要重新测光 with the key 重新测光 (`remeter`, step 1 again through
`load_folder(remeter=True)`) instead.

Advice (VIS-R4): with step 5 done, the VIS-R3 scores of the clip-range frames, in the order of
step 4's `frames.csv` (the project's frame order, one small file, no footage scan), are computed by
`score_fn(project_dir, files)` (None when previews are missing) when a project opens or a task
ends: on the scheduler's latest-only preview lane, or at once without a scheduler. A result for
another project is dropped. With step 6 done `deflick_fn` gives the scores of the corrected
previews too (VIS-R8, `corrected`), also while step 6 is stale: a setting put back makes it current
again. `state` passes both on. No setting changes either, so none measures them again.

The per-frame table (UI-R3): `read_table` reads `cache/frames.csv` and `frames.csv` into a
`TableBase` of all cached frames (the 乱帧? and 断档 flags by `detect_gaps` over the cached
sequence, only once step 1 is done; 补值 where the brightness or the camera exposure is missing)
when a project opens or a task ends; its brightness is `sequence_cache.effective_lum` with the
project's reference region (no usable metering grid: no value, never the whole-frame one). The
rendered brightness of each frame (`rendered_fn`, the preview brightness, step 5 done) is measured
in the same task as the scores, once, never while a state is built. The built table is cached and
dropped only when one of its inputs changes (scores, settings), so `set_frame` and a state push
read no file.

The curve screen (UI-R4): `colors_job` reads each cached frame's browse image once (downscaled to
one pixel, one image at a time) and `deflick_job` measures the brightness of the preview with its
stored LUT applied (step 6 done and not stale). Both run in the same task as the rendered
brightness (`colors_fn`, `deflick_fn`), are kept in `Session` and dropped with it, and
`build_scope` arranges them into `project.scope` once per input change; no footage or RAW decode.

The monitor (UI-R5, UI-R22): `source` (the chosen picture source, `set_source`) and `playing` are
memory-only like the frame cursor and reset with the folder. The rate is the project's
`export.fps` (`export_fps`, saved), changed by `set_export_fps`; `set_fps` is its alias.
`monitor_input` finds, for the cursor's frame only, which of the three sources can show it
and the chosen one's image: 浏览图 and 视觉预览 are files shown by URL (`cache/browse/<stem>.jpg`,
`preview/<stem>.jpg`), 去闪后 is the frame's preview with its stored LUT applied, made in
memory and shown as a data URL, never written. It is looked up once per (frame, source, task
end) and kept, so a state push for the same frame reads no file. The frame count and the
preview count are remembered (`_count`): a state push lists no folder. They are listed again
at a load, a reconcile, the end of a task, `refresh_folders` and `close` (`_forget_counts`),
and the preview count also at most once a second while a step reports progress, so "已有 N
张预览" follows step 5. `play`, `pause`, `toggle_play`, `step` and `tick` drive playback by the
stepping rules of `lapse.ui_state`; the window's timer calls `tick` every 1000 / fps ms, and
a tick that finds play stopped, or reaches the clip's last frame, stops it. `set_frame`
while playing keeps playing.

Loading a photo folder (SEQ-R12): `load_folder` is the one entry. It checks the folder (with ARW
files), stops a running step 1 and waits until it has really stopped (the measured frames stay
in `cache/`), refuses with a notice while any other step runs, then holds an in-memory
`Project(footage=...)` with `project_dir` = the folder's `.lapse` and writes nothing. A heavy task
runs `lapse.step1.run_step1`: its phase 1 info is handed over to `Session.loaded` (the frames, shown
at once, with a quick preview for the cursor frame while no browse image exists); right after it the
task takes the lock and reads `project.json` again if it exists (what `lapse run` saved meanwhile is
kept), then meters (only the frames missing from `cache/frames.csv`, or whose photo's size
differs from the cached stamp or whose modification time differs by more than 2 s; on Windows
names match case-insensitively, `sequence_cache.name_key`), detects, sets the clip range and
completes step 1, and saves: the first write. A live lock holder gives the notice and stops the
task with the frames still shown. A task cancelled while the info is read (`run_step1` checks
before each photo) or right after it takes no lock and writes nothing. A folder whose `.lapse` has
`project.json` with step 1 done is only restored, no task starts, when `compare_cache` (file
names and `stat`, no photo opened) finds no photo added, removed or replaced. Otherwise the
same task runs and, at its first write, reconciles (SEQ-R12 item 5): the clip range follows its
in and out photos by name (the suggested range when one is gone), key frames of removed photos
are dropped, step 1 goes to
未完成 and steps 4-6 stale (they stay stale after step 1 completes), all saved at once, and the
notice `changed_notice` is shown;
nothing in `preview/`, `render/`, `deflicker/` or `cache/browse/` is deleted.

A run from step 3 on (or the export chain) that the headless run refuses with `BadArgs` code
`stale_step` (the photos changed under the open project, WF-R7) is not a failure: `_body` publishes
`("stale", None)` (`stale_refused`; `export_job` lets that refusal through), `_partial` sets the
memory-only `_stale`, and `_end` drops the chain, sets no export result and calls
`load_folder(footage, recheck=True)` once. `recheck` skips only the same-folder shortcut; the load
path decides the rest (damaged, held, restored, or `LoadJob(after_stale=True)` that reconciles and
runs step 1 again). The one notice is `stale_notice` (title `照片变了`): the `changed_notice` text
plus the closing sentence, or the fixed text when the photos are the cache's again.

Browse-only (PRJ-R9, UI-R20 item 9): no probe file is written. The first real write that fails
with a permission or read-only refusal (`unwritable`: errno EACCES, EPERM, EROFS; on Windows
winerror 5 or 19; never `ProjectLocked`, `FootageWriteError` or `GuardNotInitialisedError`) is the
proof that the folder cannot be written: `_write_failed` releases the lock, removes only the empty
folders that attempt made, sets `browse_only` and the notice "只能浏览" (kept until the folder
changes or `close`; loading the same folder again tries again). A full disk, a file in use or any
other `OSError` does not: a failing save keeps the old values and shows its notice, and a failing
write of the metering keeps the decoded frames in memory (no second decode), shows
`unsaved_notice` and leaves step 1 未完成 and the session editable. The task runs step 1 again with
`store=False` (or keeps the frames it had already metered), and the
frames, `lum`, grids and detection stay in memory: the table is `memory_table` of them (also when
the metering could not be stored, over any incomplete `frames.csv`) and the project is never saved.
A failing save of the reconcile has its own notice, `project_unsaved_notice`. No lock is taken,
no edit and no step 1 to 7 run is accepted, and the monitor shows the ARW's quick preview
whatever the source. `close` and a folder change drop all of it.

`reader`, `decoder` and `quick_preview` are replaceable in tests.
"""

import base64
import contextlib
import copy
import csv
import errno
import itertools
import logging
import math
import os
import queue
import re
import threading
import time
from bisect import bisect_left
from collections.abc import Callable, Sequence
from dataclasses import astuple, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from lapse import (
    __version__,
    diagnostics,
    export,
    guard,
    i18n,
    lock,
    recent,
    settings,
    updates,
)
from lapse.core.clip import set_clip_range
from lapse.core.crop import ASPECTS, crop_rect, film_size
from lapse.core.export_settings import (
    CRF_HIGH_QUALITY,
    CRF_LOW_QUALITY,
    ENGINES,
    FRAME_RATES,
    is_crop_position,
    update_export_settings,
)
from lapse.core.frames import (
    FrameMeta,
    LoadedSequence,
    LoadSummary,
    camera_exposure,
    list_arw,
    load_folder,
    read_tags,
)
from lapse.core.grading import GradeChange
from lapse.core.keyframes import resolve_keyframes, suggested_keyframes
from lapse.core.meter import decode_frame
from lapse.core.project import ExportSettings, Project
from lapse.core.project_check import InvalidItem, ProjectDamaged
from lapse.core.sequence import FrameExposure, detect_gaps
from lapse.core.transition import CURVES
from lapse.core.transition_frames import FrameResult
from lapse.core.visual import apply_lut, luma, luma_scores, mean_log_brightness
from lapse.core.workflow import Change, Status
from lapse.deflicker import load_lut, lut_path
from lapse.export import (
    FfmpegNotFoundError,
    InsufficientSpaceError,
    check_output,
    clean_render,
    default_output_dir,
    find_ffmpeg,
    load_last_dir,
    save_last_dir,
    videos_dir,
)
from lapse.fixed_look import LookError, look_staleness
from lapse.guard import init
from lapse.headless import (
    WB_JUMPS_LISTED,
    BadArgs,
    RunCancelledError,
    RunOptions,
    StepFailed,
    check_options,
    check_ready,
    damaged_line,
    run_headless,
    sort_line,
)
from lapse.i18n import t, tn
from lapse.lc_migrate import LibraryMigrationError
from lapse.lc_version import lightcraft_staleness
from lapse.lightcraft import (
    EXPECTED_VERSION,
    BaseRecoveryError,
    LibraryBusyError,
    LightCraftCommandError,
    LightCraftConfig,
    LightCraftFormatError,
    LightCraftUnsupported,
    PhotoNotImported,
    edit_in_lightcraft,
    lightcraft_config,
)
from lapse.preview import PreviewError, TurnedPhotos, preview_curve, score_previews
from lapse.project import (
    PROJECT_FILE,
    create,
    is_default_dir,
    open_project,
    read_project,
    repair_project,
    save,
)
from lapse.quick_preview import read_quick_preview
from lapse.recent import save as save_recent
from lapse.reconcile import Notice, _notice, changed_notice, reconcile_project  # noqa: F401
from lapse.render import film_picture
from lapse.sequence_cache import (
    BROWSE_DIR,
    CACHE_FILE,
    NeedsRemeter,
    cached_lums,
    compare_cache,
    effective_lum,
    file_stamp,
    grids_lum,
    name_key,
    read_metas,
)
from lapse.sequence_cache import set_region as grid_region
from lapse.step1 import Step1Result, detect_step1, run_step1
from lapse.step3 import prepare_step3, record_in_project
from lapse.tasks import TaskContext, TaskHandle, TaskScheduler, TaskState
from lapse.ui_state import (
    HEADLESS_STEPS,
    MIN_CLIP_FRAMES,
    SOURCE_IDS,
    MonitorInput,
    TableBase,
    _ev,
    _folder_key,
    _text,
    browse_only_reason,
    build_export_output,
    build_scope,
    build_state,
    build_table,
    busy_text,
    damaged_reason,
    export_blocker,
    export_phase,
    export_rerun,
    folder_row,
    held_reason,
    list_folders,
    photos_root,
    play_start,
    play_step,
    region_view,
    step_frame,
    step_name,
)

_log = logging.getLogger(__name__)

_REVISIONS = itertools.count(1)
RUNNABLE_STEPS = (1, 3, 4, 5, 6)
LIGHTCRAFT_STEPS = (3, 4, 5)


def opener_name(opener: str, default: str | None = None) -> str:
    """The display name of a lock opener code (`ui`, `cli`, `mcp`); ``default`` (else the code
    itself) for any other."""
    if opener in lock.OPENERS:
        return t(f"opener.{opener}")
    return opener if default is None else default


def browse_only_notice() -> Notice:
    return {"title": t("notice.browse_only.title"), "text": t("notice.browse_only.text")}


def held_notice(opener: str, pid: int) -> Notice:
    """PRJ-R7, UI-R11: another live process uses the folder, which is shown read-only."""
    return {"title": t("notice.held.title"), "text": held_reason(opener, pid)}


def repair_action() -> dict[str, str]:
    return {"label": t("notice.repair.label"), "key": "repair"}


def update_notice(version: str) -> Notice:
    """The one notice that is no trouble: `quiet` takes its amber away (UI-R27)."""
    notice = _notice(
        t("notice.update.title", version=version), t("notice.update.text", current=__version__)
    )
    action = {"label": t("settings.download"), "key": "open_releases"}
    return notice | {"action": action, "quiet": True}


def damaged_notice(items: Sequence[InvalidItem]) -> Notice:
    """PRJ-R11: the invalid values of `project.json`, one message per line (without the prefix
    the title carries), with the repair key."""
    prefix = t("notice.damaged.prefix")  # the title says it, so its lines do not repeat it
    text = "\n".join(item.message.removeprefix(prefix) for item in items)
    return {"title": t("notice.damaged.title"), "text": text, "action": repair_action()}


def repair_failed_notice(error: Exception) -> Notice:
    """Why `repair_project` did not repair; the repair key stays for a retry."""
    if isinstance(error, lock.ProjectLocked):
        if error.pid == lock.UNKNOWN_PID:
            text = t("notice.repair_failed.locked_unknown")
        else:
            opener = opener_name(error.opener)
            text = t("notice.repair_failed.locked", opener=opener, pid=error.pid)
    elif isinstance(error, OSError):
        text = t("notice.repair_failed.write", why=_why_not_written(error))
    else:
        text = t("notice.repair_failed.unreadable")
    return {"title": t("notice.repair_failed.title"), "text": text, "action": repair_action()}


def repaired_notice(result: Any) -> Notice:
    """PRJ-R11: what `repair_project` changed, one line each, and where the original went."""
    title = t("notice.repaired.title")
    if not result.changed:
        return _notice(title, t("cli.repair.fine"))
    lines = [item.text for item in result.changed]
    lines.append(t("tip.state.repair"))
    return _notice(title, "\n".join(lines))


def unwritable(error: OSError) -> bool:
    """Whether ``error`` says the folder cannot be written (PRJ-R9 item 2): a permission or
    read-only refusal. A full disk, a file in use and any other `OSError` are not."""
    winerror = getattr(error, "winerror", None)
    if winerror is not None:  # on Windows several causes share errno EACCES
        return winerror in (5, 19)  # access denied, write-protected
    return error.errno in (errno.EACCES, errno.EPERM, errno.EROFS)


def _why_not_written(error: OSError) -> str:
    winerror = getattr(error, "winerror", None)
    if error.errno == errno.ENOSPC or winerror == 112:
        return t("write.disk_full")
    if winerror in (32, 33):
        return t("write.in_use")
    return t("write.error")


def unsaved_notice(error: OSError) -> Notice:
    """The notice for a write that failed for a reason other than the folder being unwritable."""
    why = _why_not_written(error)
    return _notice(t("notice.unsaved.title"), t("notice.unsaved.text", why=why))


def project_unsaved_notice(error: OSError) -> Notice:
    """The same for the save of the project data the reconcile changed (the metering goes on)."""
    why = _why_not_written(error)
    return _notice(t("notice.project_unsaved.title"), t("notice.project_unsaved.text", why=why))


def stale_notice(change: Notice | None) -> Notice:
    """The one notice after a `stale_step` refusal: ``change`` is the `changed_notice` the
    re-check's reconcile made (None: the photos are the same as the cache again)."""
    if change is None:
        return _notice(t("notice.stale.title"), t("notice.stale.restored"))
    return _notice(t("notice.stale.title"), t("notice.stale.changed", text=change["text"]))


def stale_refused(error: BaseException) -> bool:
    """Whether ``error`` is the refusal of a run from step 3 on because the photos changed."""
    return isinstance(error, BadArgs) and error.code == "stale_step"


@dataclass(frozen=True)
class StepJob:
    """The inputs of one run, copied when it is submitted (UI-R1b)."""

    step: int
    footage: Path
    project_dir: Path
    clip_range: tuple[int, int] | None
    keyframes: tuple[str, ...]
    output: Path | None = None  # step 7: the MP4
    deflicker: bool = False  # step 7: 套用 is on
    key_frames: bool = False  # step 4: the task also renders the key frames


@dataclass(frozen=True)
class LoadJob:
    """The inputs of a folder load: the folder, its data folder and the project to carry on."""

    footage: Path
    project_dir: Path
    project: Project
    holder: tuple[int, str] | None = None  # the live holder `lock.check` named at the click
    after_stale: bool = False  # a re-check after a `stale_step` refusal: the notice says so
    remeter: bool = False  # UI-R25: decode again the frames that have no metering grid


class _LoadRefused(Exception):
    """The lock is held by a live other process; the load stops before it writes."""


class _Held(Exception):
    """A live other process holds the folder: the load ends after its info, read-only."""


class _BrowseOnly(Exception):
    """The folder cannot be written; the load starts again without storing anything."""


LISTING_JOIN_TIMEOUT = 2.0  # seconds `Session.close` waits for the folder listing thread
FILL_BATCH = 16  # metered frames sent to the page at once while a load meters
FILL_SLICE = 50  # colour files read between two looks at a cancel
FILL_COLORS = 1000  # cached colours read and sent at once after the info
FILL_SECONDS = 0.25  # the longest a metered frame waits before it is sent
FRONT_FROM = 10  # metered frames from which the scope marks how far the metering is
EXPORT_ESTIMATE_AFTER = 3  # frames finished before a remaining time is shown


def known_reason(error: BaseException, cli: Path | None, lightcraft: bool) -> str | None:
    """The reason of a failure the user can act on (a full disk; a damaged preview; a photo that
    LightCraft cannot open or that lies on its side; the configured LightCraft program missing,
    only when ``lightcraft``: the failing phase or step runs it), else None. The program is checked
    as a file, not through the error's `filename`, which Windows may leave empty. The guard's own
    refusals are not a missing program."""
    cause = error.error if isinstance(error, StepFailed) else error
    if isinstance(cause, InsufficientSpaceError | PhotoNotImported | PreviewError | TurnedPhotos):
        return str(cause)
    refused = isinstance(cause, guard.FootageWriteError | guard.GuardNotInitialisedError)
    if (
        lightcraft
        and isinstance(cause, OSError)
        and not refused
        and cli is not None
        and not os.path.isfile(cli)
    ):
        return t("notice.lightcraft_missing")
    return None


LIGHTCRAFT_FAILURES = (
    (LightCraftUnsupported, "unsupported"),
    (LibraryBusyError, "busy"),
    (LibraryMigrationError, "migration"),
    (LookError, "look"),
    (BaseRecoveryError, "recovery"),
    (LightCraftCommandError, "command"),
    (LightCraftFormatError, "format"),
)


def window_text(error: BaseException) -> str:
    """The text of ``error`` for the window: the sentences that name a command line switch
    (``look.hint``, `--no-fixed-look`; ``cache.remeter_hint``, `--remeter`: the two error texts
    that can reach the window with one) are left out, the command line keeps them. It works through
    a `StepFailed` too, which has the cause's text in its own."""
    text = str(error)
    for hint in (t("look.hint"), t("cache.remeter_hint")):
        text = text.replace(hint, "")
    return text.rstrip()


def lightcraft_failure(error: BaseException) -> tuple[str, str] | None:
    """The (title, text) of a failure that LightCraft or its library caused, else None."""
    cause = error.error if isinstance(error, StepFailed) else error
    for kind, code in LIGHTCRAFT_FAILURES:
        if isinstance(cause, kind):
            params: dict[str, str] = {}
            if code == "format":
                params = {"version": EXPECTED_VERSION}
            elif code in ("unsupported", "busy", "migration", "look"):
                shown = window_text(cause)
                if code == "busy":
                    shown = re.sub(r"[.\u3002]+$", "", shown)  # the text adds its own full stop
                params = {"error": shown}
            return t(f"notice.lightcraft.{code}.title"), t(
                f"notice.lightcraft.{code}.text", **params
            )
    return None


def failure_notice(error: BaseException, step: int, reason: str | None) -> Notice:
    """The UI-R11 notice of a failed step ``step`` (the UI's step number, no internal numbers,
    command names or English of ours); "can run again" only where a re-run can help."""
    name = step_name(step)
    title = t("notice.step_failed.title")
    if reason is not None:
        return _notice(title, t("notice.step_failed.text", name=name, reason=reason))
    found = lightcraft_failure(error)
    if found is not None:
        return _notice(*found)
    cause = error.error if isinstance(error, StepFailed) else error
    if isinstance(cause, NeedsRemeter):  # the window has the key for it (UI-R25 item 4)
        text = t("notice.step_failed.text", name=name, reason=window_text(cause))
        return {**remeter_notice(), "text": text}
    return _notice(title, t("notice.step_failed.retry", name=name, cause=window_text(cause)))


def key_frames_notice(error: BaseException, cli: Path | None) -> Notice:
    """The notice of a failed key frame stage: step 4 is saved, only the pictures are missing."""
    reason = known_reason(error, cli, True)
    if reason is None:
        found = lightcraft_failure(error)
        reason = found[1] if found is not None else t("notice.lightcraft_render_failed")
    return _notice(
        t("notice.key_images.title"),
        t("notice.key_images.text", reason=reason.rstrip(t("notice.stop"))),
    )


def wb_jumps_text(jumps: list[dict[str, Any]]) -> str:
    """The LC-R14 item 3 sentence for the window: the first 5 jumps with 4-digit frames (UI-R14)."""
    listed = t("state.list_sep").join(
        t("notice.wb_jumps.item", frame=f"{j['frame']:04d}", file=j["file"])
        for j in jumps[:WB_JUMPS_LISTED]
    )
    more = t("notice.wb_jumps.more") if len(jumps) > WB_JUMPS_LISTED else ""
    return tn("notice.wb_jumps.text", len(jumps), listed=listed, more=more)


def wb_jumps_notice(jumps: list[dict[str, Any]]) -> Notice:
    return _notice(t("notice.wb_jumps.title"), wb_jumps_text(jumps))


def sort_notice(loaded: LoadSummary) -> Notice | None:
    """SEQ-R1: the photos are in file name order because some have no shooting time."""
    line = sort_line(loaded)
    return _notice(t("notice.sort.title"), line) if line else None


def broken_notice(damaged: list[dict[str, Any]]) -> Notice | None:
    """SEQ-R1: the photos that are cut short or have no readable brightness, by name."""
    line = damaged_line(damaged)
    return _notice(t("notice.damaged_photos.title"), line) if line else None


def photos_notice(damaged: list[dict[str, Any]], loaded: LoadSummary) -> Notice | None:
    """What step 1 says about the photos (SEQ-R1): the damaged ones, then the sort order."""
    return joined_notice(broken_notice(damaged), sort_notice(loaded))


def joined_notice(*notices: Notice | None) -> Notice | None:
    """One notice for several: the first one's title, each text on its own line (UI-R11)."""
    given = [notice for notice in notices if notice is not None]
    if not given:
        return None
    return _notice(given[0]["title"], "\n".join(notice["text"] for notice in given))


def export_job(job: StepJob, context: TaskContext) -> None:
    """Step 7 (EXP-R3 to R5, WF-R6): `run_headless` from step 7, which runs `export_sequence`.

    Publishes `("export", phase, done, total, remaining seconds or None)` and, while the project is
    read again before the first frame is rendered, `("export_stage", stage, done, total)`. Raises
    `RunCancelledError` on a cancel, else a `RuntimeError` whose text is the reason shown in the
    dialog: the exception's own text for a full disk, else the phase and that it failed.
    """
    assert job.output is not None
    options = RunOptions(
        footage=job.footage.resolve(),
        project=job.project_dir,
        output=job.output,
        from_step=7,
        to_step=7,
        deflicker="on" if job.deflicker else "off",
    )
    phase, began = None, 0.0

    def report(name: str, done: int, total: int | None) -> None:
        nonlocal phase, began
        if name != phase:
            phase, began = name, time.monotonic()
        remaining = None
        if total and EXPORT_ESTIMATE_AFTER <= done <= total:
            remaining = (time.monotonic() - began) / done * (total - done)
        context.publish(("export", name, done, total, remaining))

    def stage(name: str, done: int, total: int | None) -> None:
        if phase is None:  # what the export does before its first frame (the restore pass)
            context.publish(("export_stage", name, done, total))

    try:
        check_options(options)
        check_ready(options)
        result = run_headless(
            options,
            out=lambda line: None,
            cancelled=context.cancelled,
            export_progress=report,
            phase=stage,
        )
    except RunCancelledError:
        raise
    except Exception as error:
        if stale_refused(error):  # the photos changed: the window checks the folder again
            raise
        reason = known_reason(error, lightcraft_config().cli, phase in (None, "render"))
        if reason is not None:
            raise RuntimeError(reason) from error
        what = t("export.label") if phase is None else export_phase(phase)
        raise RuntimeError(t("export.failed", what=what)) from error
    if notice := broken_notice(result.damaged_in_range):  # the film is there, not all of it is good
        context.publish(("notice", notice))


STEP4_STAGES = (
    ("restore", 30),
    ("readback", 5),
    ("transition", 5),
    ("keyframes", 20),
)
STEP5_STAGES = (("restore", 15), ("preview", 60), ("score", 10))
STEP6_STAGES = (("restore", 25), ("score", 15), ("deflicker", 30))
PROGRESS_STAGES = {4: STEP4_STAGES, 5: STEP5_STAGES, 6: STEP6_STAGES}
STAGES = ("migrate", "look", "readback", "transition", "keyframes", "preview", "score", "deflicker")
# the preparation of LightCraft (`lapse.step3`): it may run in step 3, 4 or later and is not part
# of a step's percent, only of its text
PREPARE_STAGES = ("migrate", "look")


def prepare_text(name: str, done: int, total: int | None) -> str:
    """The text of a `PREPARE_STAGES` event: the profile counts what it has done."""
    label = stage_text(name)
    return f"{label} {min(done, total)} / {total}" if total else label


def stage_text(name: str) -> str:
    return t(f"stage.{name}")


def restore_text() -> str:
    return t("stage.restore")


def chain_failed_reason() -> str:
    return t("notice.chain_failed")


def __getattr__(name: str) -> Any:
    """The text constants tests import, for the language in use when they are read."""
    if name == "OPENER_NAMES":
        return {opener: opener_name(opener) for opener in lock.OPENERS}
    if name == "BROWSE_ONLY_NOTICE":
        return browse_only_notice()
    if name == "BROWSE_ONLY_REASON":
        return browse_only_reason()
    if name == "LIGHTCRAFT_MISSING":
        return t("notice.lightcraft_missing")
    if name == "STAGE_TEXTS":
        return {stage: stage_text(stage) for stage in STAGES}
    if name == "LIGHTCRAFT_NOTICES":
        raw = i18n.texts(
            "notice.lightcraft."
        )  # the texts as the table has them: `{error}` unfilled
        return tuple(
            (kind, raw[f"notice.lightcraft.{code}.title"], raw[f"notice.lightcraft.{code}.text"])
            for kind, code in LIGHTCRAFT_FAILURES
        )
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class StepProgress:
    """The one forward-only percent and the phase text of UI step 4, 5 or 6 from `run_headless`'s
    `phase` events, over the stage table of the step (`PROGRESS_STAGES`, weights by the issue's
    timings). A stage that reported total 0 leaves the sum; the percent is capped at 99 (100 is
    published by `run_job` when the step has ended). No Qt, no I/O."""

    def __init__(self, step: int = 4, key_frames: bool = True) -> None:
        self.stages = PROGRESS_STAGES[step]
        self.percent = 0
        self.text = restore_text()
        self.stage = "restore"  # the stage the text belongs to
        self._latest = -1
        self._fractions = [0.0] * len(self.stages)
        self._empty: set[int] = set()
        if not key_frames:  # the stage does not run: it is not part of the sum
            self._empty.update(
                i for i, (stage, _) in enumerate(self.stages) if stage == "keyframes"
            )

    def feed(self, name: str, done: int, total: int | None) -> tuple[int, str]:
        """Take one event; the percent and the text now."""
        order = [stage for stage, _ in self.stages]
        if name in PREPARE_STAGES:
            self.text, self.stage = prepare_text(name, done, total), name
            return self.percent, self.text
        if name not in order:
            return self.percent, self.text
        index = order.index(name)
        if index < self._latest or (name == "restore" and total is not None and done > total):
            return self.percent, self.text
        self._latest = index
        if total == 0:
            self._empty.add(index)
        positive = isinstance(total, int) and total > 0
        self._fractions[index] = min(1.0, done / total) if positive else 0.0
        for earlier in range(index):
            self._fractions[earlier] = 1.0
        weights = [w for i, (_, w) in enumerate(self.stages) if i not in self._empty]
        got = sum(
            w * self._fractions[i] for i, (_, w) in enumerate(self.stages) if i not in self._empty
        )
        self.percent = max(self.percent, min(99, math.floor(100 * got / sum(weights))))
        text = self._text(name, done, total)
        if text:
            self.text, self.stage = text, name
        return self.percent, self.text

    @staticmethod
    def _text(name: str, done: int, total: int | None) -> str:
        if name == "restore":
            restore = restore_text()
            return restore if total is None else f"{restore} {done} / {total}"
        label = stage_text(name)
        if total == 0:
            return ""
        if name == "transition" or total is None:
            return label
        return f"{label} {min(done + 1, total)} / {total}"


def outdate_read_back(project_dir: Path) -> None:
    """LightCraft is about to open: steps 4 to 7 are stale until it is read back (WF-R3). Saved
    before, so an edit is not missed when the window or LightCraft is stopped."""
    project = open_project(project_dir).project
    project.workflow.outdate_after(3)
    save(project_dir, project)


def run_job(job: StepJob, context: TaskContext) -> None:
    """The task body: raises `RunCancelledError` or the step's own error."""
    if job.step == 7:
        export_job(job, context)
        return
    if job.step == 3:
        frames = load_folder(job.footage, read_tags).frames
        names = [m.path.name for m in frames]
        first, last = job.clip_range or (0, len(names) - 1)
        files = [
            job.footage / k.name
            for k in resolve_keyframes(dict.fromkeys(job.keyframes, {}), names, first, last)
            if k.in_range
        ]

        def runner(args, **kwargs):
            kwargs.setdefault("cancelled", context.cancelled)
            return guard.run(args, **kwargs)

        prepared = None
        if lightcraft_config().configured:
            outdate_read_back(job.project_dir)  # before anything of the library is touched
            prepared = prepare_step3(
                job.project_dir,
                job.footage,
                names=names,
                models=[m.camera_model for m in frames],
                first=first,
                last=last,
                keyframes=[f.name for f in files],
                cancelled=context.cancelled,
                runner=runner,
                phase=lambda name, done, total: context.publish(
                    ("phase", prepare_text(name, done, total), None, name)
                ),
            )
            record_in_project(job.project_dir, prepared)
            context.publish(("phase", None, None, None))  # LightCraft opens: no stage any more
        library = job.project_dir / "lightcraft-library"
        after = prepared.after_import if prepared else None
        result = edit_in_lightcraft(
            library, files, job.project_dir, runner=runner, after_import=after
        )
        if result.state != "ok":
            raise RuntimeError(result.message)
        rating = xmp = None
        if result.rating_error:
            rating = _notice(t("notice.rating.title"), t("notice.rating.text"))
        if result.imported.xmp_count:
            project = open_project(job.project_dir).project
            if not project.xmp_told:  # LC-R11: once per project
                xmp = _notice(t("notice.xmp.title"), result.imported.xmp_notice)
                project.xmp_told = True
                with contextlib.suppress(OSError):  # not saved: it is said again the next time
                    save(job.project_dir, project)
        notice = joined_notice(rating, xmp)
        if notice is not None:
            context.publish(("notice", notice))
        return
    first, last = HEADLESS_STEPS[job.step]
    options = RunOptions(
        footage=job.footage.resolve(),
        project=job.project_dir,
        output=job.project_dir / "export.mp4",
        from_step=first,
        to_step=last,
    )
    check_options(options)
    check_ready(options)

    def progress(
        headless_step: int, done: int, total: int | None, remaining: float | None = None
    ) -> None:
        if headless_step == 1 and total:
            context.publish(("metering", done, total, remaining))
        elif total and job.step not in PROGRESS_STAGES:
            context.publish(min(100, done * 100 // total))

    phase = None
    if job.step in PROGRESS_STAGES:
        steps, shown = StepProgress(job.step, job.key_frames), (0, restore_text())

        def phase(name: str, done: int, total: int | None) -> None:
            nonlocal shown
            now = steps.feed(name, done, total)
            if now != shown:
                shown = now
                context.publish(("phase", now[1], now[0], steps.stage))

    result = run_headless(
        options,
        out=lambda line: None,
        cancelled=context.cancelled,
        progress=progress,
        phase=phase,
        render_key_frames=job.key_frames,
    )
    if job.step == 1 and (notice := photos_notice(result.damaged, result.loaded)):
        context.publish(("notice", notice))
    if job.step == 4:
        failure = keys = jumps = xmp = None
        if result.key_frame_failure is not None:
            failure = key_frames_notice(result.key_frame_failure, lightcraft_config().cli)
        if result.keyframes_note:
            keys = _notice(t("notice.keys_ungraded.title"), result.keyframes_note)
        if result.wb_jumps:
            jumps = wb_jumps_notice(result.wb_jumps)
        if result.xmp_ignored:  # step 3 was never run in the window: the read-back came first
            xmp = _notice(t("notice.xmp.title"), tn("lc.xmp_notice", result.xmp_ignored))
        notice = joined_notice(failure, keys, jumps, xmp)
        if notice is not None:
            kind = "notice" if result.key_frame_failure is None else "failure"
            context.publish((kind, notice))
    if job.step in PROGRESS_STAGES:
        context.publish(100)
    if job.step == 4:
        context.publish(("grades", result.grade_changes))


def score_job(project_dir: Path, files: list[str]) -> list[float] | None:
    """The VIS-R3 scores of the previews of ``files``; None when any preview is missing."""
    if not all((project_dir / "preview" / f"{Path(name).stem}.jpg").is_file() for name in files):
        return None
    frames = [FrameResult(i, name, 0.0, 0.0, {}, False) for i, name in enumerate(files)]
    try:
        return [float(score) for score in score_previews(project_dir, frames)]
    except (OSError, ValueError):
        return None


def frames_rows(project_dir: Path) -> tuple[list[str], list[int]] | None:
    """The file names and absolute frame numbers (`position`) in project order from step 4's
    `frames.csv`, read once; no footage scan."""
    try:
        with (project_dir / "frames.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        return [row["file"] for row in rows], [int(row["position"]) for row in rows]
    except (OSError, KeyError, ValueError):
        return None


def rendered_job(project_dir: Path, files: list[str]) -> list[float]:
    """The preview brightness of each of ``files`` (NaN for a missing or undecodable preview)."""
    frames = [FrameResult(i, name, 0.0, 0.0, {}, False) for i, name in enumerate(files)]
    return [float(v) for v in preview_curve(project_dir, frames)]


def colors_job(project_dir: Path, files: list[str]) -> list[tuple[int, int, int] | None]:
    """The average colour of each file's browse image (None when missing or undecodable)."""
    colors: list[tuple[int, int, int] | None] = []
    for name in files:
        path = project_dir / BROWSE_DIR / f"{Path(name).stem}.jpg"
        try:
            with Image.open(fp=path) as image:
                image.draft("RGB", (64, 64))
                r, g, b = image.convert("RGB").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
            colors.append((r, g, b))
        except (OSError, ValueError):
            colors.append(None)
    return colors


def deflick_job(
    project_dir: Path, files: list[str], positions: list[int]
) -> tuple[list[float], list[float] | None]:
    """The brightness of each preview with its stored LUT applied (NaN when either is missing) and
    the VIS-R8 scores of these corrected previews (None when any is missing)."""
    values, lumas = [], []
    for name, position in zip(files, positions, strict=True):
        try:
            with Image.open(fp=project_dir / "preview" / f"{Path(name).stem}.jpg") as image:
                rgb = np.asarray(image.convert("RGB"), np.uint8)
            rgb = apply_lut(rgb, load_lut(project_dir / "deflicker", position))
        except (OSError, ValueError):
            values.append(math.nan)
            continue
        values.append(float(mean_log_brightness(rgb)))
        lumas.append(luma(rgb))
    if not lumas or len(lumas) < len(files):
        return values, None
    return values, [float(score) for score in luma_scores(lumas).score]


def _previews(folder: Path) -> list[Path]:
    return list(folder.glob("*.jpg"))


def _file_image(path: Path) -> tuple[str, tuple[int, int]]:
    """A picture file's URL (the modification time keeps a re-made file from showing stale) and
    its pixel size."""
    with Image.open(fp=path) as image:
        size = image.size
    return f"{path.as_uri()}?v={path.stat().st_mtime_ns}", size


def _data_url(rgb: np.ndarray) -> tuple[str, tuple[int, int]]:
    """An RGB array as a JPEG data URL and its pixel size, made in memory only."""
    result = Image.fromarray(rgb)
    # the encoder's own output is a whole JPEG stream; no file or stream is written
    text = base64.b64encode(result.tobytes("jpeg", "RGB", 92)).decode("ascii")
    return "data:image/jpeg;base64," + text, result.size


def _deflicked(preview: Path, folder: Path, frame: int) -> tuple[str, tuple[int, int]]:
    """The preview with its stored LUT applied (as `deflick_job` does), made in memory only."""
    with Image.open(fp=preview) as image:
        rgb = np.asarray(image.convert("RGB"), np.uint8)
    return _data_url(apply_lut(rgb, load_lut(folder, frame)))


def _table_rows(path: Path) -> list[dict[str, str]]:
    """The rows of a table file the holder may be writing: nothing when it cannot be read."""
    try:
        return _csv_rows(path) or []
    except (OSError, ValueError, csv.Error):
        return []


def _csv_rows(path: Path) -> list[dict[str, str]] | None:
    try:
        with path.open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except (OSError, ValueError, csv.Error):
        return None


def _float(text: str | None) -> float | None:
    try:
        return float(text) if text not in (None, "") else None
    except ValueError:
        return None


def _when(text: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except ValueError:
        return None


def read_table(project_dir: Path, project: Project) -> TableBase | None:
    """All frames of `cache/frames.csv` as table rows; None before step 1 wrote it."""
    by_index: dict[int, dict[str, str]] = {}
    for row in _table_rows(project_dir / "cache" / "frames.csv"):
        try:  # a half-written row has no file or no number: skipped
            if row["file"]:
                by_index[int(row["index"])] = row
        except (KeyError, ValueError, TypeError):
            continue
    if not by_index:
        return None
    order = sorted(by_index)
    metas = [
        FrameMeta(
            Path(by_index[i]["file"]),
            _when(by_index[i].get("capture_time")),
            _float(by_index[i].get("shutter_s")),
            _float(by_index[i].get("aperture")),
            _float(by_index[i].get("iso")),
            None,
            None,
            False,
            math.nan,
        )
        for i in order
    ]
    graded: dict[int, tuple[float | None, float | None]] = {}
    for row in _table_rows(project_dir / "frames.csv"):
        try:
            graded[int(row["position"])] = (_float(row.get("lum")), _float(row.get("corr")))
        except (KeyError, ValueError, TypeError):
            continue
    whole = []
    for i in order:
        value = graded.get(i, (None, None))[0]
        value = _float(by_index[i].get("lum_ev")) if value is None else value
        whole.append(math.nan if value is None else value)
    try:  # the one place a region applies (SEQ-R9); without a usable grid there is no value
        shown = effective_lum(project_dir, metas, whole, project.region)
    except (NeedsRemeter, OSError, ValueError, EOFError):  # or a grid file mid-write
        shown = [math.nan] * len(whole)
    return _table_base(project, order, [by_index[i]["file"] for i in order], metas, graded, shown)


def memory_table(
    project: Project,
    frames: Sequence[FrameMeta],
    lum: dict[int, float],
    grids: dict[int, np.ndarray],
) -> TableBase:
    """The same rows from the frames, `lum` and metering grids of a load that stored nothing
    (no disk); `project.region` applies to the grids through `grids_lum`, like `effective_lum`."""
    shown = [lum.get(i, math.nan) for i in range(len(frames))]
    if project.region is not None:
        found = [grids.get(i) for i in range(len(frames))]
        shape = next((g.shape[1:] for g in found if g is not None), None)
        try:
            shown = (
                [math.nan] * len(frames)
                if shape is None
                else grids_lum(found, shape, project.region)
            )
        except NeedsRemeter:  # no usable grid: no value, as in the disk table
            shown = [math.nan] * len(frames)
    return _table_base(
        project, list(range(len(frames))), [f.path.name for f in frames], list(frames), {}, shown
    )


def fill_table(project: Project, frames: Sequence[FrameMeta], fill: dict[int, float]) -> TableBase:
    """The rows of a load's info (SEQ-R12): every photo, `fill` as its whole-frame brightness
    (no value yet: "·"), no flags (the detection comes with the end of step 1) and all inside."""
    if not frames:
        return TableBase([], [], [], [], [], [], [], [], [], [], [])
    shown = [fill.get(i, math.nan) for i in range(len(frames))]
    base = _table_base(
        project, list(range(len(frames))), [f.path.name for f in frames], list(frames), {}, shown
    )
    return replace(base, marks=[[] for _ in frames], inside=[True] * len(frames))


def _table_base(
    project: Project,
    order: list[int],
    names: list[str],
    metas: list[FrameMeta],
    graded: dict[int, tuple[float | None, float | None]],
    shown: list[float],
) -> TableBase:
    """The table rows of frames ``order`` (file ``names``, their ``metas``, ``shown`` brightness);
    the one place that builds the columns, from `cache/frames.csv` or from memory."""
    exposure = camera_exposure(metas)
    stray: set[int] = set()
    after_gap: set[int] = set()
    # SEQ-R7 detection has finished with step 1; before that there are no flags
    detected = project.workflow.status(1) is Status.DONE
    if detected and order == list(range(len(order))) and all(m.capture_time for m in metas):
        report = detect_gaps([FrameExposure(m.capture_time, 0.0, 0.0, 0.0) for m in metas])
        stray, after_gap = set(report.stray), {i + 1 for i in report.gaps}
    keyed = {name_key(k): v for k, v in project.keyframes.items()}
    keys = {
        k.name for k in resolve_keyframes(keyed, [name_key(n) for n in names], 0, len(names) - 1)
    }
    first, last = project.clip_range or (order[0], order[-1])
    base = TableBase([], [], [], [], [], [], [], [], [], [], [])
    for n, i in enumerate(order):
        meta = metas[n]
        corr = graded.get(i, (None, None))[1]
        lum = shown[n]
        marks = []
        if detected:
            if i in stray:
                marks.append(t("mark.stray"))
            if i in after_gap:
                marks.append(t("mark.gap"))
            if lum is None or not math.isfinite(lum) or not math.isfinite(exposure[n]):
                marks.append(t("mark.filled"))
        base.frames.append(i)
        base.files.append(names[n])
        base.times.append(meta.capture_time)
        base.shutter.append(meta.shutter_s)
        base.aperture.append(meta.aperture)
        base.iso.append(meta.iso)
        base.lum.append(lum)
        base.corr.append(corr)
        base.key.append(name_key(names[n]) in keys)
        base.marks.append(marks)
        base.inside.append(first <= i <= last)
    return base


EXPORT_SIZES = {"1080p": (1920, 1080), "4K": (3840, 2160)}


def _export_inputs(project: Project) -> tuple:
    """The EXPORT_SETTINGS input of the workflow (EXP-R2): every export setting."""
    return astuple(project.export)


def _ffmpeg_found() -> bool:
    try:
        find_ffmpeg()
    except FfmpegNotFoundError:
        return False
    return True


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def remeter_notice() -> Notice:
    """UI-R25 item 4: the project has no metering grid; the orange key starts step 1 again."""
    return {
        "title": t("region.remeter.title"),
        "text": t("region.remeter.text"),
        "action": {"label": t("region.remeter.label"), "key": "remeter"},
    }


def _region_box(value: Any) -> tuple[float, float, float, float] | None:
    """The four numbers x0, y0, x1, y1 of a region the page sent (0 to 1, the corner before the
    opposite one; a flat box is left to the grid check: too small), None when it is
    anything else."""
    if not isinstance(value, list | tuple) or len(value) != 4 or not all(map(_number, value)):
        return None
    x0, y0, x1, y1 = (float(v) for v in value)
    if not all(0.0 <= v <= 1.0 for v in (x0, y0, x1, y1)) or x0 > x1 or y0 > y1:
        return None
    return x0, y0, x1, y1


def _as_float(value: Any, valid: bool) -> Any:
    return float(value) if valid else value


def _same_source(old: Any, new: Any) -> bool:
    """Whether a cached suggestion was detected from ``new``: the same loaded sequence object, or
    the same `frames.csv` (folder and stamp)."""
    return old is new if isinstance(new, LoadedSequence) else old == new


class Session:
    def __init__(
        self,
        recent_file: Path | None = None,
        scheduler: TaskScheduler | None = None,
        work: Callable[[StepJob, TaskContext], Any] = run_job,
        lightcraft: Callable[[], LightCraftConfig] = lightcraft_config,
        score_fn: Callable[[Path, list[str]], list[float] | None] = score_job,
        rendered_fn: Callable[[Path, list[str]], list[float]] = rendered_job,
        colors_fn: Callable[[Path, list[str]], list] = colors_job,
        deflick_fn: Callable[
            [Path, list[str], list[int]], tuple[list[float], list[float] | None]
        ] = deflick_job,
        export_file: Path | None = None,
        reader: Callable[[Path], Any] = read_tags,
        decoder: Callable[[Path], Any] = decode_frame,
        quick_preview: Callable[[Path], np.ndarray | None] = read_quick_preview,
    ) -> None:
        self.scheduler = scheduler
        self.reader = reader
        self.decoder = decoder
        self.quick_preview = quick_preview
        self.loaded: LoadedSequence | None = None
        self.score_fn = score_fn
        self.rendered_fn = rendered_fn
        self.colors_fn = colors_fn
        self.deflick_fn = deflick_fn
        self.scores: list[float] | None = None
        self.corrected: list[float] | None = None  # the scores after step 6 (VIS-R8)
        self.rendered: dict[int, float] | None = None
        self.colors: list | None = None
        self.deflick: dict[int, float] | None = None
        self._scope: dict[str, Any] | None = None
        self._base: TableBase | None = None
        self._table: dict[str, Any] | None = None
        self.frame_numbers: list[int] | None = None
        self._score_id = 0
        self._score_task: TaskHandle | None = None
        self._rejection: Notice | None = None
        self.work = work
        self.lightcraft = lightcraft
        self.on_change: Callable[[], None] | None = None
        self.running: int | None = None
        self.percent: int | None = None
        # steps 4 to 6: what it is doing (`StepProgress`); memory only. `stopped_phase` is the
        # phase of a cancelled step 4, 5 or 6
        self.phase: str | None = None
        self.phase_stage: str | None = None  # its stage code
        self.stopped_phase: dict[int, str] = {}
        self.metering: tuple[int, int, float | None] | None = None  # step 1: done, total, seconds
        # a load's metered frames by index (whole-frame brightness), memory only; None otherwise
        self.fill: dict[int, float] | None = None
        self.cancelled: dict[int, int | tuple[int, int] | None] = {}
        self._cancel_asked = False
        self._task: TaskHandle | None = None
        self._run_id = 0
        self._refusal: Notice | None = None
        self.browse_only = False
        # a live other process holds the folder: (pid, display name), memory only (PRJ-R7)
        self.held: tuple[int, str] | None = None
        # `project.json` holds invalid values (PRJ-R11): the items, memory only, no lock held
        self.damaged: list[InvalidItem] | None = None
        self._held_known: dict[int, float] = {}  # the cached brightness the held load showed
        self._memory: tuple[list[FrameMeta], dict[int, float], dict[int, np.ndarray]] | None = None
        self.recent_file = Path(recent.default_file() if recent_file is None else recent_file)
        self.recent = recent.load(self.recent_file)
        self.root: Path = photos_root()
        self.folders: dict[str, list[dict]] = {}
        self._info_seen = self._progress_seen = -1
        self.root_row: dict | None = None  # the root's own row, read with its listing
        self._folder_ids: dict[str, int] = {}
        self._folder_pending: set[str] = set()
        self._dropped: set[str] = set()  # requests `close` dropped, listed again by a refresh
        self._lister: tuple[threading.Thread, queue.SimpleQueue] | None = None
        self.export_file = Path(
            export.default_export_file() if export_file is None else export_file
        )
        self.last_export_dir = load_last_dir(self.export_file)
        self.project: Project | None = None
        self.project_dir: Path | None = None
        self._locked = False
        self.notice: Notice | None = None
        self._failure: Notice | None = None  # the last notice that reports a failure
        self._logged: Notice | None = None
        # the diagnostics dialog (DIAG-R5): the files to save, then the place or why not
        self.package: dict[str, Any] | None = None
        self.frame = 0
        self.source = "browse"
        self.playing = False
        self.export_open = False
        self._export_output = ""
        self.export_run: dict[str, Any] | None = None  # step 7 running: phase, done, total
        self.export_result: dict[str, Any] | None = None  # how the last export ended
        self.export_cleaned: int | None = None  # bytes `clean_export_frames` freed
        self.clean_error: str | None = None  # why the last clean stopped
        self._stale = False  # the running task was refused for changed photos (memory only)
        self._chain: dict[str, int] | None = None  # steps before the export: position, total
        self.grade_changes: list[GradeChange] | None = None
        self._rev = 0
        self._suggestion: tuple[Any, int, tuple[int, int] | None, tuple[int, int]] | None = None
        # (table, clip range, region, suggestion) of `suggested_keyframes`
        self._key_suggestion: tuple[Any, ...] | None = None
        # a load or step 1 run ended in this session (the status line), the cursor moved since it
        # began (the jump at its end does not happen) and the page's focus token (UI-R20 item 8)
        self.imported = False
        self._cursor_moved = False
        self._focus_token = 0
        self._focus_refine = False
        self._refine_pending = False
        self._key_frames_run = False  # the running step 4 task also renders the key frames
        self._counts: dict[Path, int] = {}
        self._previews_forgotten = 0.0  # when the preview count was last dropped for a progress
        self._shown: tuple[tuple, MonitorInput] | None = None
        self._read_failed = False  # `_find_image` met a file it could not read
        # the settings page (UI-R26): whether it is open and what `settings.look` found last; the
        # look number drops the result of an older look
        self.settings_open = False
        self.programs: settings.Programs | None = None
        self._changes: tuple[tuple, tuple[str, ...]] = ((), ())  # `lightcraft_changes`, by input
        self.looking = False
        self._look_id = 0
        self.update: str | None = None  # a newer Lapse, until its notice is closed (UI-R27)
        self._preview_failed: set[int] = set()  # frames whose quick preview failed to read
        self._region_active = False  # UI-R25: the monitor is in selection mode (memory only)

    def open_dir(self, project_dir: Path | str) -> bool:
        """Open the `.lapse` data folder ``project_dir`` (no lock); on failure set the notice and
        change nothing else."""
        project_dir = Path(project_dir)
        if self._busy():
            return False
        if self.project_dir is not None and project_dir.resolve() == self.project_dir.resolve():
            self.notice = None
            return True
        if not project_dir.is_dir():
            self.notice = _notice(
                t("notice.not_loaded.title"), t("notice.not_loaded.missing", folder=project_dir)
            )
            return False
        try:
            footage = read_project(project_dir).footage
        except ProjectDamaged as error:  # `_take` shows it, for a default `.lapse` folder only
            footage = project_dir.parent if error.project is None else error.project.footage
        except (OSError, ValueError, KeyError, TypeError):
            self.notice = _notice(
                t("notice.not_loaded.title"), t("notice.not_loaded.no_data", folder=project_dir)
            )
            return False
        if not is_default_dir(project_dir, footage):
            self.notice = _notice(
                t("notice.not_loaded.title"), t("notice.not_loaded.elsewhere", folder=project_dir)
            )
            return False
        return self._take(project_dir, footage)

    def create(self, footage_dir: Path | str, project_dir: Path | str) -> bool:
        """Create a project and open it; it is saved, so the lock is taken at once."""
        project_dir = Path(project_dir)
        if self._busy():
            return False
        try:
            project = create(project_dir, Path(footage_dir))
        except (OSError, ValueError) as error:
            self._restore_guard(self.project)
            self.notice = _notice(
                t("notice.not_created.title"), t("notice.not_created.text", error=error)
            )
            return False
        if not self._take(project_dir, project.footage):
            return False
        refused = self._lock_notice()
        if refused is not None:
            self.notice = refused
        return refused is None

    def _restored(self) -> None:
        """A folder opened with no task: the cursor starts at the clip range's first frame and the
        page is told to select the first step to work on (once more when the scores land)."""
        clip = self._clip()
        self.frame = 0 if clip is None else clip[0]
        self._focus_token += 1
        self._focus_refine = False
        self._refine_pending = True

    def _busy(self, stoppable: bool = False) -> bool:
        """Refuse another project while a step runs, with the notice naming the step. With
        ``stoppable`` a running step 1 is not refused (the caller stops it)."""
        if self.running is None or (stoppable and self.running == 1):
            return False
        if not self.browse_only:
            self.notice = self._refusal = _notice(
                t("notice.not_loaded.title"),
                busy_text("notice.not_loaded", self.running),
            )
        return True

    def _take(self, project_dir: Path, footage: Path) -> bool:
        previous = self.project
        init([footage])
        try:
            opened = open_project(project_dir)
        except ProjectDamaged as error:
            return self._show_damaged(project_dir, footage, error.items)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self._restore_guard(previous)
            self.notice = self._failed(
                _notice(
                    t("notice.not_loaded.title"),
                    t("notice.not_loaded.unreadable", folder=project_dir, error=error),
                ),
                error,
            )
            return False
        self.close()
        self.project, self.project_dir = opened.project, project_dir
        self.note_loaded(opened.project.footage, self._arw_count(opened.project.footage))
        self.notice = None
        self._restored()
        self._reload_table()
        self._refresh_scores()
        return True

    def _show_damaged(self, project_dir: Path, footage: Path, items: Sequence[InvalidItem]) -> bool:
        """Load a folder whose `project.json` is damaged, read-only: the rows come from the
        footage, `cache/` and the frames table, the project is blank (no value of the file is
        used), no task starts, nothing is written and no lock is taken."""
        self.close()
        init([footage])
        self.project, self.project_dir = Project(footage=footage), project_dir
        self.damaged = list(items)
        self.note_loaded(footage, self._arw_count(footage))
        self.notice = self._failed(damaged_notice(items))
        self.refresh_folders()
        self._restored()
        self._reload_table()
        self._refresh_scores()
        return True

    def repair(self) -> bool:
        """一键修复: `repair_project` (the session holds no lock), then the folder loads again.
        False, with a notice, when the repair failed (the session stays damaged); False and
        silent when the folder is not damaged or a task runs."""
        project, project_dir = self.project, self.project_dir
        if self.damaged is None or project is None or project_dir is None or self.running:
            return False
        assert not self._locked
        footage = project.footage
        try:
            result = repair_project(project_dir, opener="ui")
        except (lock.ProjectLocked, OSError, ValueError) as error:
            self.notice = self._failed(repair_failed_notice(error), error)
            return False
        if not self.load_folder(footage):
            return False
        if self.damaged is None:
            self.notice = repaired_notice(result)
        return True

    def load_folder(
        self, footage: Path | str, *, recheck: bool = False, remeter: bool = False
    ) -> bool:
        """Load the photo folder ``footage`` (SEQ-R12): show its frames, restore its `.lapse` and
        meter by itself. False with a notice, changing nothing, when it is not a folder with ARW
        files, a step other than 1 runs, or its `project.json` is unreadable. A running step 1 is
        stopped and waited for first; its measured frames stay. ``recheck`` (only the session's own
        call after a `stale_step` refusal) skips the same-folder shortcut and nothing else;
        ``remeter`` (UI-R25, `remeter`) also skips it and the restored-folder shortcut, and meters
        again the frames that have no grid."""
        footage = Path(footage)
        count = self._arw_count(footage)
        if not os.path.isdir(footage) or not count:
            self.notice = _notice(
                t("notice.not_loaded.title"), t("notice.not_loaded.no_arw", folder=footage)
            )
            return False
        if (
            self.project is not None
            and not self.browse_only  # a browse-only or held folder is loaded again: the user
            and self.held is None  # may have fixed its permission, the holder may have gone
            and self.damaged is None  # or repaired the file
            and not recheck
            and not remeter
            and footage.resolve() == self.project.footage.resolve()
        ):
            self.notice = None
            return True
        if self._busy(stoppable=True) or self.scheduler is None:
            return False
        self._stale = False
        footage = footage.resolve()
        project_dir = footage / ".lapse"
        project = Project(footage=footage)
        if (project_dir / PROJECT_FILE).is_file():
            try:
                project = read_project(project_dir)
            except ProjectDamaged as error:
                return self._show_damaged(project_dir, footage, error.items)
            except (OSError, ValueError, KeyError, TypeError) as error:
                self.notice = self._failed(
                    _notice(
                        t("notice.not_loaded.title"),
                        t("notice.not_loaded.unreadable", folder=project_dir, error=error),
                    ),
                    error,
                )
                return False
            project.footage = footage
        self.close()
        init([footage])
        self.project, self.project_dir = project, project_dir
        self.note_loaded(footage, count)
        self.notice = None
        self.refresh_folders()
        holder = lock.check(project_dir)  # read-only; a held folder goes through the load task
        if (
            holder is None
            and not remeter
            and project.workflow.status(1) is Status.DONE
            and not compare_cache(project_dir, list_arw(footage)).changed
        ):
            self._restored()
            self._reload_table()
            self._refresh_scores()
            if recheck:
                self.notice = stale_notice(None)
            return True
        self._focus_token += 1
        self._focus_refine = False
        self.imported, self._cursor_moved = True, False
        self._reload_table()
        self.running, self.percent, self.metering, self.fill = 1, None, None, None
        self._cancel_asked = False
        self._run_id += 1
        run_id = self._run_id
        job = LoadJob(footage, project_dir, copy.deepcopy(project), holder, recheck, remeter)
        self._task = self.scheduler.submit_heavy(
            lambda snapshot, context: self._log_body(1, self._load_body, snapshot, context),
            job,
            on_partial=lambda partial: self._partial(run_id, partial),
        )
        return True

    @staticmethod
    def _log_body(step: int, body: Callable, job: Any, context: TaskContext) -> None:
        not_done = None
        try:
            with diagnostics.log_step(f"window step {step} {step_name(step)}", context.cancelled):
                not_done = body(job, context)
                if not_done is not None:
                    raise not_done
        except Exception as error:
            if error is not not_done:  # that one only names the end in the log
                raise

    def _load_body(self, job: LoadJob, context: TaskContext) -> Exception | None:
        """The task of `load_folder`: step 1 over `run_step1`, the first write after its info.
        A folder that cannot be written is metered in memory only (`browse_only`). Returns why
        step 1 did not finish when the window knows it already (DIAG-R2 item 2), else None."""
        project = job.project
        not_done: Exception | None = None
        seen: list[LoadedSequence] = []
        unsaved_change: list[Notice] = []  # the reconcile's notice while its save has failed
        shown_change: list[Notice] = []  # the same once it is saved and shown
        cache_dir = job.project_dir / "cache"
        # the folders that exist now; a failed attempt removes only the empty ones it made
        before = {d for d in (job.project_dir, cache_dir, cache_dir / "browse") if d.exists()}

        def not_writable(error: OSError, otherwise: Notice | None = None) -> bool:
            """A write failed: the notice (browse-only, else ``otherwise`` or unsaved), the empty
            folders this attempt made removed; True when the session is now browse-only."""
            notice = self._write_failed(error, otherwise or unsaved_notice(error))
            for folder in (cache_dir / "browse", cache_dir, job.project_dir):
                if folder not in before:
                    self._remove_empty(folder)
            context.publish(("refused", notice))
            return self.browse_only

        # what the page does not know yet: index to (brightness, colour), sent in batches
        pending: dict[int, tuple[float, Any]] = {}
        known: dict[int, float] = {}  # what the info sent with the rows
        gate = threading.Lock()
        last = [time.monotonic()]

        def flush() -> None:  # with ``gate`` held
            if pending:
                context.publish(("fill", dict(pending)))
                pending.clear()
            last[0] = time.monotonic()

        def on_frame(index: int, lum: float) -> None:
            if not math.isfinite(lum) or known.get(index) == lum:
                return
            color = None
            if seen:
                color = self._colors(job.project_dir, [seen[0].frames[index].path.name])[0]
            with gate:
                pending[index] = (lum, color)
                if len(pending) >= FILL_BATCH or time.monotonic() - last[0] >= FILL_SECONDS:
                    flush()

        color_threads: list[threading.Thread] = []

        def read_colors(loaded: LoadedSequence, indices: list[int]) -> None:
            """The cached frames' colours, read in slices of `FILL_SLICE` files (a cancel is seen
            between two slices) and sent in a few updates of `FILL_COLORS` frames (a complete
            `scope.color` each; `project.rev` stays)."""
            found: dict[int, Any] = {}
            for start in range(0, len(indices), FILL_SLICE):
                if context.cancelled():
                    return
                part = indices[start : start + FILL_SLICE]
                colors = self._colors(job.project_dir, [loaded.frames[i].path.name for i in part])
                found.update(zip(part, colors, strict=True))
                if len(found) >= FILL_COLORS or start + FILL_SLICE >= len(indices):
                    context.publish(("colors", dict(found)))
                    found.clear()

        def on_info(loaded: LoadedSequence) -> None:
            nonlocal project
            first = not seen
            seen[:] = [loaded]
            # the cache's brightness comes with the rows, in the one push that shows them; its
            # colours (a JPEG read each) follow from a thread, the metering does not wait for them
            try:  # a missing, partial or briefly unreadable cache shows nothing
                found = cached_lums(job.project_dir, loaded.frames)
            except (OSError, ValueError, KeyError, TypeError):
                found = {}
            known.clear()
            known.update(found)
            context.publish(("info", loaded, dict(found)))
            last[0] = time.monotonic()
            if found:
                reader_thread = threading.Thread(target=read_colors, args=(loaded, list(found)))
                color_threads.append(reader_thread)
                reader_thread.start()
            if self.browse_only or not first:
                return
            if context.cancelled():  # stopped: nothing is written into the folder being left
                return
            holders: list[lock.ProjectLocked] = []  # `acquire` refuses before it writes
            if job.holder is not None:  # named at the click: held, `acquire` is not asked
                holders.append(lock.ProjectLocked(*job.holder))
                refused = None
            else:
                refused = self._lock_notice(holders)
            if holders:
                context.publish(
                    ("held", holders[0].pid, opener_name(holders[0].opener, t("opener.other")))
                )
                raise _Held(str(holders[0]))
            if refused is not None:
                context.publish(("refused", refused))
                raise _BrowseOnly if self.browse_only else _LoadRefused(refused["text"])
            if (job.project_dir / PROJECT_FILE).is_file():
                project = open_project(job.project_dir).project
                context.publish(("project", copy.deepcopy(project)))
                if project.workflow.status(1) is Status.DONE:
                    diff = compare_cache(job.project_dir, [f.path for f in loaded.frames])
                    if diff.baseline and diff.changed:
                        notice = reconcile_project(project, loaded.frames, diff)
                        if job.after_stale:
                            notice = stale_notice(notice)
                        try:
                            save(job.project_dir, project)
                        except OSError as error:
                            if not_writable(error, project_unsaved_notice(error)):
                                raise _BrowseOnly from error
                            unsaved_change[:] = [notice]
                            return
                        context.publish(("project", copy.deepcopy(project)))
                        context.publish(("notice", notice))
                        shown_change[:] = [notice]

        def on_progress(progress) -> None:
            context.publish(("metering", progress.done, progress.total, progress.remaining_s))

        def meter(store: bool) -> Step1Result:
            try:
                return run_step1(
                    job.footage,
                    job.project_dir,
                    reader=self.reader,
                    decoder=self.decoder,
                    cancelled=context.cancelled,
                    on_info=on_info,
                    on_progress=on_progress,
                    on_frame=on_frame,
                    remeter=job.remeter,
                    store=store,
                )
            finally:  # the values still waiting always arrive, before the end
                for reader_thread in color_threads:
                    reader_thread.join()
                color_threads.clear()
                with gate:
                    flush()

        try:
            try:
                try:
                    result = meter(True)
                except _BrowseOnly:
                    result = meter(False)
            except OSError as error:
                if not hasattr(error, "metered"):  # not a write of the metering
                    raise
                if not not_writable(error):  # the folder may be writable, the metering is lost
                    not_done = error
                if error.metered is None:
                    result = meter(False)
                else:  # the frames were decoded: keep them, no second decode
                    gaps, stray, suggested, complete = detect_step1(seen[0].frames)
                    result = Step1Result(
                        seen[0],
                        error.metered,
                        context.cancelled(),
                        gaps,
                        stray,
                        suggested,
                        complete,
                    )
            if not_done is not None:  # step 1 stays 未完成: the rows are in memory, not on disk
                context.publish(("memory", self._memory_of(result)))
            elif result.cancelled:
                not_done = guard.RunCancelled("cancelled while metering")
            else:
                count = len(result.loaded.frames)
                set_clip_range(project, project.clip_range or (0, count - 1), count)
                project.workflow.complete(1)
                if not self.browse_only:
                    try:
                        save(job.project_dir, project)
                    except OSError as error:
                        notice = project_unsaved_notice(error) if unsaved_change else None
                        if not not_writable(error, notice):
                            not_done = error
                    else:
                        # the data is saved now: the notice names the change, the damaged photos
                        # and the sort order
                        found = photos_notice(result.damaged, result.loaded.summary)
                        if unsaved_change or found:
                            notice = joined_notice(*unsaved_change, *shown_change, found)
                            context.publish(("notice", notice))
            if self.browse_only and result.loaded.frames:
                context.publish(("memory", self._memory_of(result)))
                context.publish(("project", copy.deepcopy(project)))
        except (_LoadRefused, _Held) as refusal:
            not_done = refusal
        except Exception as error:
            context.publish(("failed", window_text(error), None, failure_notice(error, 1, None)))
            raise
        finally:
            context.publish(("ended", None))
        return not_done

    def _colors(self, project_dir: Path, files: list[str]) -> list:
        """`colors_fn` where a file the holder rewrites may be unreadable: no colour then."""
        try:
            return self.colors_fn(project_dir, files)
        except (OSError, ValueError):
            return [None] * len(files)

    @staticmethod
    def _memory_of(result: Step1Result) -> tuple:
        return list(result.loaded.frames), dict(result.metered.lum), dict(result.metered.grids)

    @staticmethod
    def _arw_count(footage: Path) -> int:
        try:
            return len(list_arw(footage))
        except OSError:
            return 0

    def note_loaded(self, footage: Path | str, count: int) -> None:
        """Record the photo folder ``footage`` first in the recent list (PRJ-R10).

        Writes only the recent file, never into the folder, so a folder that was only previewed
        gets no `.lapse`.
        """
        guarded = [Path(footage), *([self.project.footage] if self.project is not None else [])]
        init(guarded)
        loaded = datetime.now(UTC).isoformat(timespec="seconds")
        self.recent = recent.push(self.recent, footage, count, loaded)
        save_recent(self.recent_file, self.recent)

    def _lock_notice(self, holders: list[lock.ProjectLocked] | None = None) -> Notice | None:
        """Take the project lock once (opener `ui`) before the first write into the project.

        Returns None when it is held by this session, else the refusal notice (a live holder, or
        the folder cannot be written and the session is browse-only); nothing has been written
        then. No file is written to find out: the first real write failing decides (PRJ-R9). A
        folder held when this session loaded it (`held`) is refused with its notice and never
        asked again. The load passes ``holders`` to learn who holds the folder.
        """
        if self.held is not None:  # no retry: the folder never turns writable half-way
            return held_notice(self.held[1], self.held[0])
        if self._locked:
            return None
        if self.browse_only:
            return browse_only_notice()
        assert self.project_dir is not None
        created = not self.project_dir.exists()
        try:
            lock.acquire(self.project_dir, "ui")
        except lock.ProjectLocked as error:
            if holders is not None:
                holders.append(error)
            opener = opener_name(error.opener)
            if error.pid == lock.UNKNOWN_PID:
                return _notice(
                    t("notice.not_written.title"), t("notice.not_written.locked_unknown")
                )
            return _notice(
                t("notice.not_written.title"),
                t("notice.not_written.locked", opener=opener, pid=error.pid),
            )
        except OSError as error:
            if created:  # a folder this attempt made and could not fill is not left behind
                self._remove_empty(self.project_dir)
            return self._write_failed(
                error,
                _notice(
                    t("notice.not_written.title"),
                    t("notice.not_written.unwritable", folder=self.project_dir),
                ),
            )
        self._locked = True
        return None

    def _write_failed(self, error: OSError, otherwise: Notice) -> Notice:
        """A write of this session failed. A permission or read-only refusal means the folder
        cannot be written (PRJ-R9): the lock taken is released, the session is browse-only and the
        notice says so. Any other `OSError` is ``otherwise`` and changes nothing else. A refusal
        of the guard is a bug and raises."""
        if isinstance(error, guard.FootageWriteError | guard.GuardNotInitialisedError):
            raise error
        if not unwritable(error):
            return self._failed(otherwise, error)
        if self._locked and self.project_dir is not None:
            try:
                lock.release(self.project_dir)
            except OSError:
                pass
        self._locked = False
        self.browse_only = True
        self._shown = None
        self.notice = self._failed(browse_only_notice(), error)
        return self.notice

    def _failed(self, notice: Notice, error: BaseException | None = None) -> Notice:
        """``notice``, marked as the report of a failure: it offers the diagnostics package
        (DIAG-R5). ``error`` goes to the log; a failed task logs its own."""
        if error is not None:
            _log.error("%s", type(error).__name__, exc_info=error)
        self._failure = notice
        return notice

    @staticmethod
    def _remove_empty(folder: Path) -> None:
        try:
            if folder.is_dir() and not any(folder.iterdir()):
                guard.remove_dir(folder)
        except OSError:
            pass

    def _ensure_lock(self) -> bool:
        """`_lock_notice` that also sets the notice; True when the session may write."""
        refused = self._lock_notice()
        if refused is not None:
            self.notice = refused
        return refused is None

    @staticmethod
    def _restore_guard(previous: Project | None) -> None:
        if previous is not None:
            init([previous.footage])

    def run_step(self, step: int) -> bool:
        """Start step ``step`` in the background; False (nothing started) when it is refused."""
        project, project_dir = self.project, self.project_dir
        if (
            self.scheduler is None
            or project is None
            or project_dir is None
            or self.running is not None
            or self.browse_only
            or self.held is not None
            or self.damaged is not None
            or step not in RUNNABLE_STEPS
            or (step in LIGHTCRAFT_STEPS and not self.lightcraft().configured)
            or (step in LIGHTCRAFT_STEPS and self.unusable())
        ):
            return False
        if not self._keys_ready((step,)):
            return False
        job = self._step_job(step)
        self._launch(replace(job, key_frames=True) if step == 4 else job)
        return True

    def _keys_ready(self, steps: Sequence[int]) -> bool:
        """WF-R6a, before step 3 or 4 starts (``steps`` lists the ones about to): no key frame in
        the clip range (KF-R3) refuses with a notice and writes nothing; else the lock is taken
        (False when refused) and key frames with step 2 never recorded record it (the old windows
        never did). Never suggests. True when nothing about key frames stops the start."""
        project = self.project
        assert project is not None
        workflow = project.workflow
        if workflow.status(1) is Status.DONE and any(step in (3, 4) for step in steps):
            if not self._keys_in_range():
                text = "notice.no_keys.outside" if project.keyframes else "notice.no_keys.text"
                self._settle(False, _notice(t("notice.no_keys.title"), t(text)))
                return False
            if not self._ensure_lock():
                return False
            if workflow.runs.get(2, 0) == 0:
                copied = copy.deepcopy(project)
                copied.workflow.complete(2)
                try:
                    save(self.project_dir, copied)
                except OSError as error:
                    notice = _notice(
                        t("notice.key_not_saved.title"),
                        t("notice.key_not_saved.step_2", error=error),
                    )
                    return self._settle(False, self._write_failed(error, notice))
                self.project = copied
            return True
        return self._ensure_lock()

    def _keys_in_range(self) -> bool:
        """KF-R3, UI-R24 item 6: a key frame known to be out of the clip range does not count."""
        assert self.project is not None
        clip = self._clip()
        outside = [f for f in self._keyframe_frames() if clip and not clip[0] <= f <= clip[1]]
        return len(self.project.keyframes) > len(outside)

    def _export_running(self) -> bool:
        return self._chain is not None or (self.running == 7 and self.export_run is not None)

    def _step_job(self, step: int) -> StepJob:
        project, project_dir = self.project, self.project_dir
        assert project is not None and project_dir is not None
        return StepJob(
            step, project.footage, project_dir, project.clip_range, tuple(project.keyframes)
        )

    def _launch(self, job: StepJob) -> None:
        """Submit ``job`` as the one heavy task; its step is `running` from here on."""
        assert self.scheduler is not None
        self.running, self.percent, self.notice = job.step, None, None
        self._region_active = False  # UI-R25: a task ends the selection mode
        self.metering = self.fill = self.phase = self.phase_stage = None
        self._stale = False
        if job.step in PROGRESS_STAGES:
            self.percent, self.phase, self.phase_stage = 0, restore_text(), "restore"
        self._refine_pending = False
        if job.step == 1:
            self.imported, self._cursor_moved = True, False
        else:
            self.imported = False
        if job.step == 4:
            self.grade_changes = None
        self.cancelled.pop(job.step, None)
        self.stopped_phase.pop(job.step, None)
        self._cancel_asked = False
        self._key_frames_run = job.key_frames
        self._run_id += 1
        run_id = self._run_id
        self._task = self.scheduler.submit_heavy(
            lambda snapshot, context: self._log_body(job.step, self._body, snapshot, context),
            job,
            on_partial=lambda partial: self._partial(run_id, partial),
        )

    def cancel_step(self, step: int) -> bool:
        """Ask the running step ``step`` to stop; its finished part stays on disk."""
        # a chain's step or its export is the one task whatever step the page named: its state may
        # be older than the hand-over to the next task
        if self._task is None or (self.running != step and not self._export_running()):
            return False
        step = self.running
        self._cancel_asked = True
        self._task.cancel()
        if self._task.state is TaskState.INCOMPLETE:  # it never started, so no end is posted
            if step == 7:
                self.export_result = {"kind": "cancelled", "text": ""}
            elif self._chain is not None:
                self.export_result = {"kind": "cancelled", "text": "", "step": step}
            self._end()
        return True

    def _body(self, job: StepJob, context: TaskContext) -> None:
        try:
            self.work(job, context)
        except Exception as error:
            if context.cancelled() or isinstance(error, RunCancelledError | guard.RunCancelled):
                self._reset_cancelled(job)
                if job.step == 7 or self._chain is not None:
                    context.publish(("cancelled", None))
                raise
            if stale_refused(error):
                context.publish(("stale", None))
                raise
            reason = known_reason(error, self.lightcraft().cli, job.step in LIGHTCRAFT_STEPS)
            found = lightcraft_failure(error)
            context.publish(
                (
                    "failed",
                    window_text(error),
                    reason or (found[1] if found else None),
                    failure_notice(error, job.step, reason),
                )
            )
            raise
        finally:
            context.publish(("ended", None))

    def _reset_cancelled(self, job: StepJob) -> None:
        """UI-R2: a cancelled re-run of a completed step goes back to 可用, whether the user
        cancelled or the window closed. Step 3 deletes nothing, so a finished one stays finished."""
        if job.step == 3:
            return
        project = open_project(job.project_dir).project
        if project.workflow.status(job.step) is Status.DONE:
            project.workflow.reset_to_available(job.step)
            save(job.project_dir, project)

    def _partial(self, run_id: int, partial: Any) -> None:
        """On the UI thread: a progress percent, a failure text or the end of the task."""
        if run_id != self._run_id or self.running is None:
            return
        if isinstance(partial, int):
            self.percent = partial
            self._forget_previews()
            if self.running == 1 and self._progress_seen != run_id:  # `.lapse` exists by now
                self._progress_seen = run_id
                self.refresh_folders()
        elif partial[0] == "metering":
            _, done, total, remaining = partial
            self.metering = (done, total, remaining)
            self.percent = min(100, done * 100 // total)
            self._forget_previews()
            if self.running == 1 and self._progress_seen != run_id:  # `.lapse` exists by now
                self._progress_seen = run_id
                self.refresh_folders()
        elif partial[0] == "phase":
            _, self.phase, percent, self.phase_stage = partial
            if percent is not None:
                self.percent = percent
        elif partial[0] == "grades":
            self.grade_changes = partial[1]
        elif partial[0] == "info":
            self.loaded = partial[1]
            self._shown = None
            self._start_fill(partial[2])
            if self._info_seen != run_id:  # the first write made `.lapse`
                self._info_seen = run_id
                self.refresh_folders()
        elif partial[0] == "fill":
            self._apply_fill(partial[1])
        elif partial[0] == "colors":
            self._apply_colors(partial[1])
        elif partial[0] == "project":
            self.project = partial[1]
        elif partial[0] == "held":
            self.held = (partial[1], partial[2])
            self._held_known = dict(self.fill or {})
            self.imported = False
            self.notice = held_notice(partial[2], partial[1])
            self._shown = None
        elif partial[0] in ("refused", "notice"):
            self.notice = partial[1]
            self._shown = None
        elif partial[0] == "failure":
            self.notice = self._failed(partial[1])
        elif partial[0] == "export":
            _, phase, done, total, remaining = partial
            self.export_run = {"phase": phase, "done": done, "total": total, "remaining": remaining}
        elif partial[0] == "export_stage":
            if self.export_run is not None and self.export_run["total"] is None:
                self.export_run = {**self.export_run, "stage": tuple(partial[1:])}
        elif partial[0] == "memory":
            self._memory = partial[1]
        elif partial[0] == "cancelled" and self.running == 7:
            self.export_result = {"kind": "cancelled", "text": ""}
        elif partial[0] == "cancelled":
            self.export_result = {"kind": "cancelled", "text": "", "step": self.running}
        elif partial[0] == "stale":
            self._stale = True
        elif partial[0] == "failed" and self.running == 7:
            self.export_result = {"kind": "failed", "text": partial[1]}
        elif partial[0] == "failed" and self._chain is not None:
            reason = partial[2] or chain_failed_reason()
            self.export_result = {"kind": "failed", "text": reason, "step": self.running}
        elif partial[0] == "failed":
            self.notice = self._failed(partial[3])
        else:
            self._end()
            return
        if self.on_change is not None:
            self.on_change()

    def _end(self) -> None:
        if self.notice is not None and self.notice == self._refusal:
            self.notice = None
        if self._cancel_asked and not self._step_saved(self.running):
            if self.running == 1:
                self.cancelled[1] = None if self.metering is None else self.metering[:2]
            else:
                self.cancelled[self.running] = self.percent
                if self.running in PROGRESS_STAGES and self.phase is not None:
                    # the stage code; the display looks its text up
                    self.stopped_phase[self.running] = self.phase_stage
        step = self.running
        self._forget_counts()
        if step == 1:
            self.refresh_folders()
        stale = self._stale
        if step == 7:
            self.export_run = None
            if self.export_result is None and not stale:  # no failure, no cancel: it finished
                self.export_result = {"kind": "done", "text": self._export_output}
        self._run_id += 1
        self.fill = None
        self._reread()
        stale = stale and self.damaged is None and self.project is not None
        self._stale = False
        if self.held is not None:  # read-only: the cursor goes where a restored folder starts
            clip = self._clip()
            self.frame = 0 if clip is None else clip[0]
        elif step == 1 and not self._cancel_asked and self.damaged is None:
            self._jump_to_range()
        if (
            self._chain is not None
            and step != 7
            and self.damaged is None
            and not stale
            and self._follow_chain(step)
        ):
            self._reload_table()
            if self.on_change is not None:
                self.on_change()
            return
        self._chain = None
        key_frames = self._key_frames_run and step == 4
        self.running = self._task = self.percent = self.metering = self.fill = self.phase = None
        self._key_frames_run = False
        self._reload_table()
        if key_frames and self.held is None and self.damaged is None and not stale:
            self._show_key_frames()
        self._refresh_scores()
        if stale:  # the photos changed under the open project: check the folder like a load
            assert self.project is not None
            self.load_folder(self.project.footage, recheck=True)
        if self.on_change is not None:
            self.on_change()

    def _step_saved(self, step: int | None) -> bool:
        """Step 4 only: the run saved it as done (a cancel in the key frame stage leaves it so),
        so there is no cancelled or stopped step to show. Reads the saved project."""
        if step != 4 or self.project_dir is None:
            return False
        try:
            return open_project(self.project_dir).project.workflow.status(4) is Status.DONE
        except (OSError, ValueError):
            return False

    def _show_key_frames(self) -> None:
        """After the step 4 task: the source is 视觉预览 and, unless the cursor is on a key frame
        of the clip range, the cursor goes to the first one that has an image. Nothing changes when
        no key frame has an image."""
        base, project_dir, project = self._base, self.project_dir, self.project
        if base is None or project_dir is None or project is None:
            return
        if project.workflow.status(4) is not Status.DONE:
            return
        keys = [
            (frame, name)
            for frame, name, key, inside in zip(
                base.frames, base.files, base.key, base.inside, strict=True
            )
            if key and inside
        ]
        shown = [
            frame
            for frame, name in keys
            if self._is_file(project_dir / "preview" / f"{Path(name).stem}.jpg")
        ]
        if not shown:
            return
        self.source = "visual"
        self._region_active = False  # UI-R25: the selection mode is 浏览图 only
        if self.frame not in {frame for frame, _ in keys}:
            self._place(shown[0])

    def _jump_to_range(self) -> None:
        """UI-R20 item 6: step 1 has ended, the cursor goes to the first frame of the suggested
        range (the clip range's first without one), unless the user moved it since the run began."""
        project = self.project
        if project is None or self._cursor_moved or project.workflow.status(1) is not Status.DONE:
            return
        suggested = self.suggested_range() or project.clip_range
        if suggested is not None:
            self._place(suggested[0])

    def _follow_chain(self, step: int) -> bool:
        """The chain step ``step`` has ended and the project it saved is read. True when the next
        task is submitted (`running` never goes None between two), else the chain stops here and
        `export_result` says why."""
        chain, project = self._chain, self.project
        assert chain is not None and project is not None
        if self.export_result is None and self._cancel_asked:
            self.export_result = {"kind": "cancelled", "text": "", "step": step}
        rerun = export_rerun(project.workflow, project.export)
        if self.export_result is None and step in rerun:  # ended, yet not done: no loop
            self.export_result = {"kind": "failed", "text": chain_failed_reason(), "step": step}
        if self.export_result is not None:
            return False
        notice = self.notice
        if not rerun:
            self._chain = None
            self._launch_export()
        else:
            done = chain["position"]
            self._chain = {"position": done + 1, "total": done + len(rerun)}
            self._launch(self._step_job(rerun[0]))
        self.notice = notice  # what a step had to tell outlives the tasks after it
        return True

    def _reread(self) -> None:
        """Read the project the run saved; the in-memory one is not the newer."""
        if (
            not self.browse_only
            and self.held is None  # the holder's saves are not ours to follow
            and self.project_dir is not None
            and (self.project_dir / PROJECT_FILE).is_file()
        ):
            try:
                self.project = open_project(self.project_dir).project
            except ProjectDamaged as error:  # the run's save left invalid values (PRJ-R11)
                self._enter_damaged(error.items)

    def _enter_damaged(self, items: Sequence[InvalidItem]) -> None:
        """The open folder turned out damaged after a task: release the lock (the repair takes it
        itself), show the blank project read-only and the notice; nothing is raised."""
        assert self.project is not None and self.project_dir is not None
        if self._locked:
            try:
                lock.release(self.project_dir)
            except OSError:
                pass
        self._locked = False
        self.project = Project(footage=self.project.footage)
        self.damaged = list(items)
        self.export_open = False
        self.notice = self._failed(damaged_notice(items))

    def close(self) -> None:
        """Cancel a running step, wait for it to end, abandon the preview task (not waited, its
        result is dropped), then release the open project's lock."""
        self._chain = None  # no later step starts
        self._stale = False
        self._stop_lister()
        if self._task is not None:
            self._task.cancel()
            self._task.wait()
        if self._score_task is not None:
            self._score_task.cancel()
            self._score_task = None
        self.running = self._task = self.percent = self.metering = self.fill = self.phase = None
        self.cancelled, self.stopped_phase = {}, {}
        self._run_id += 1
        self._score_id += 1
        self.scores = self.corrected = self.frame_numbers = self.rendered = None
        self.colors = self.deflick = None
        self._base = self._table = self._scope = None
        self.browse_only, self._memory = False, None
        if self.notice == browse_only_notice() or self.held is not None or self.damaged is not None:
            self.notice = None
        self.held, self._held_known, self.damaged = None, {}, None
        self._preview_failed = set()
        if self.project_dir is not None and self._locked:
            lock.release(self.project_dir)
        self._locked = False
        self.project = self.project_dir = self.loaded = None
        self.frame = 0
        self.imported = self._cursor_moved = self._refine_pending = False
        self.source, self.playing = "browse", False
        self.export_open = False
        self.export_run = self.export_result = self.export_cleaned = self.clean_error = None
        self.grade_changes = None
        self._counts, self._shown, self._suggestion = {}, None, None
        self._key_suggestion = None
        self._region_active = False

    def _reload_table(self) -> None:
        """Read the table rows again; the one place a state's table reads files."""
        self._table = self._shown = None
        if self.project is None or self.project_dir is None:
            self._base = None
        elif self.fill is not None and self.loaded is not None:  # a load: rows from the info
            self._base = fill_table(self.project, self.loaded.frames, self.fill)
        elif self.held is not None:
            self._base = self._held_table()
        elif self.browse_only:  # nothing was stored: the rows come from the metering in memory
            self._base = None if self._memory is None else memory_table(self.project, *self._memory)
        else:
            if self._memory is not None:  # the metering was not saved: newer than any `frames.csv`
                self._base = memory_table(self.project, *self._memory)
            else:
                self._base = read_table(self.project_dir, self.project)

    def _held_table(self) -> TableBase | None:
        """The rows of a held folder (read-only): the saved `cache/frames.csv` when it matches the
        photos, else the rows of the load's info with the cached brightness."""
        assert self.project is not None and self.project_dir is not None
        try:
            stored = read_table(self.project_dir, self.project)
        except (OSError, ValueError, KeyError, TypeError):
            stored = None
        loaded = self.loaded
        names = [] if loaded is None else [name_key(f.path.name) for f in loaded.frames]
        if loaded is None or (stored is not None and [name_key(n) for n in stored.files] == names):
            return stored
        return fill_table(self.project, loaded.frames, self._held_known)

    def _start_fill(self, known: dict[int, float]) -> None:
        """The load's info is here: one row per photo, with the brightness the cache already
        knows in the same state (the colours follow, `_apply_colors`); `_table` is built again (one
        `project.rev`) and later batches only change values in place of copies."""
        assert self.loaded is not None
        self.fill = dict(known)
        self.colors = [None] * len(self.loaded.frames)
        self._reload_table()

    def _apply_fill(self, batch: dict[int, tuple[float, Any]]) -> None:
        """A batch of newly metered frames: copy-on-write of the cached table and scope (the
        window keeps the state it sent, which must not change), `project.rev` stays."""
        if self.fill is None or self.colors is None:
            return
        for i, (lum, color) in batch.items():
            self.fill[i] = lum
            self.colors[i] = color
            if self._base is not None:
                self._base.lum[i] = lum
        table, scope = self._table, self._scope  # a dropped table takes its scope with it
        if table is not None:
            raw = list(table["cells"]["raw"])
            for i, (lum, _) in batch.items():
                raw[i] = _text(lum, "+.2f")
            self._table = table | {"cells": table["cells"] | {"raw": raw}}
        if table is not None and scope is not None:
            raw, colors = list(scope["raw"]), list(scope["color"])
            for i, (lum, color) in batch.items():
                raw[i] = _ev(lum)
                colors[i] = None if color is None else [int(c) for c in color]
            self._scope = scope | {"raw": raw, "color": colors, "front": self._front()}

    def _apply_colors(self, found: dict[int, Any]) -> None:
        """The colours of cached frames, read after the info: a copy of `scope.color`."""
        if self.fill is None or self.colors is None:
            return
        for i, color in found.items():
            self.colors[i] = color
        if self._table is not None and self._scope is not None:
            colors = list(self._scope["color"])
            for i, color in found.items():
                colors[i] = None if color is None else [int(c) for c in color]
            self._scope = self._scope | {"color": colors}

    def _front(self) -> int | None:
        """The highest metered row once 10 rows have a value, while a load meters."""
        if self.fill is None or len(self.fill) < FRONT_FROM:
            return None
        return max(self.fill)

    def _refresh_scores(self) -> None:
        """Compute the scores for the advice (VIS-R4) and after step 6 (VIS-R8), the rendered
        brightness of the table, and the colours and deflickered brightness of the curve screen; a
        result for an older request is dropped."""
        if self.held is not None:  # no scores, no advice: the colours the load read stay
            self._score_id += 1
            return
        # the refine token belongs to the load's own refresh: a later one (an edit), a task or a
        # folder change drops it
        refine = (self._focus_token, self._run_id) if self._refine_pending else None
        self._refine_pending = False
        self._score_id += 1
        self.scores = self.corrected = self.frame_numbers = self.deflick = None
        self.colors = self.rendered = None
        self._table = None
        project, project_dir = self.project, self.project_dir
        if project is None or project_dir is None or self.browse_only:
            return
        files = None if self._base is None else list(self._base.files)
        names = rows = None
        if project.workflow.status(5) is Status.DONE and project.footage.is_dir():
            rows = frames_rows(project_dir)
        if rows is not None:
            names, numbers = rows
            first, last = project.clip_range or (0, None)
            if last is not None and len(names) != last - first + 1:
                names = None
            else:
                self.frame_numbers = numbers
        if files is None and names is None:
            return
        # also while step 6 is stale (nothing shows it then): a setting put back makes it current
        deflicked = project.workflow.status(6) is Status.DONE
        score_id = self._score_id
        numbers = self.frame_numbers

        def measure() -> tuple:
            colors = None if files is None else self.colors_fn(project_dir, files)
            if names is None:
                return None, None, None, colors, None
            brightness = self.rendered_fn(project_dir, names)
            found = {n: v for n, v in zip(numbers, brightness, strict=True) if math.isfinite(v)}
            deflick = corrected = None
            if deflicked:
                values, corrected = self.deflick_fn(project_dir, names, numbers)
                deflick = {n: v for n, v in zip(numbers, values, strict=True) if math.isfinite(v)}
            return self.score_fn(project_dir, names), corrected, found, colors, deflick

        def take(result: tuple) -> None:
            self.scores, self.corrected, self.rendered, self.colors, self.deflick = result

        if self.scheduler is None:
            take(measure())
            return

        def commit(result: tuple) -> None:
            if score_id == self._score_id:
                take(result)
                self._table = None
                if refine == (self._focus_token, self._run_id):  # the advice of step 6 is known now
                    self._focus_token += 1
                    self._focus_refine = True
                if self.on_change is not None:
                    self.on_change()

        self._score_task = self.scheduler.submit_preview(
            lambda snapshot, context: measure(), None, on_commit=commit
        )

    def _settle(self, ok: bool, notice: Notice | None = None) -> bool:
        if notice is not None:
            self.notice = self._rejection = notice
        elif (
            ok
            and not self.browse_only
            and self.notice is not None
            and self.notice == self._rejection
        ):
            self.notice = None
        if self.on_change is not None:
            self.on_change()
        return ok

    def _set(
        self,
        setting: str,
        allowed: str,
        valid: bool,
        apply,
        change,
        inputs,
        keep_table=False,
        reload=False,
    ) -> bool:
        """Validate, then set one value on a copy, save it and take the copy (UI-R8, UI-R9).
        `keep_table` leaves the table and curves (and `project.rev`) alone, for a setting they do
        not show; `reload` reads the table rows again (a clip range moves their flags)."""
        if self.project is None or self.project_dir is None:
            return self._settle(
                False,
                _notice(
                    t("notice.setting_unchanged.title"), t("notice.setting_unchanged.no_project")
                ),
            )
        if self.browse_only or self.held is not None or self.damaged is not None:
            return False
        if self.running is not None:
            self.notice = self._refusal = _notice(
                t("notice.setting_unchanged.title"),
                busy_text("notice.setting_unchanged", self.running),
            )
            return self._settle(False)
        if not valid:
            return self._settle(
                False,
                _notice(
                    t("notice.setting_unchanged.title"),
                    t("notice.setting_unchanged.invalid", setting=setting, allowed=allowed),
                ),
            )
        copied = copy.deepcopy(self.project)
        before = inputs(copied)
        if not apply(copied):
            return self._settle(True)
        copied.workflow.adopt_unrecorded(change, before)
        copied.workflow.set_input(change, inputs(copied))
        refused = self._lock_notice()
        if refused is not None:
            return self._settle(False, refused)
        try:
            save(self.project_dir, copied)
        except OSError as error:
            return self._settle(
                False,
                self._write_failed(
                    error,
                    _notice(
                        t("notice.setting_not_saved.title"),
                        t("notice.setting_not_saved.text", setting=setting, error=error),
                    ),
                ),
            )
        self.project = copied
        if reload:
            self._reload_table()
        elif not keep_table:
            self._table = None
        return self._settle(True)

    def suggested_range(self) -> tuple[int, int] | None:
        """The SEQ-R7 suggested clip range of the open folder once step 1 is done, else None.
        Detected in memory from the loaded photos, or from the shooting info in `frames.csv`
        (a restored folder); kept until either changes and dropped with the folder."""
        found = self._detected()
        return None if found is None else found[0]

    def detection_counts(self) -> tuple[int, int] | None:
        """`(gaps, stray frames)` of the same detection as `suggested_range`, None when unknown."""
        found = self._detected()
        return None if found is None else found[1]

    def _detected(self) -> tuple[tuple[int, int] | None, tuple[int, int]] | None:
        project, project_dir = self.project, self.project_dir
        if project is None or project_dir is None or project.workflow.status(1) is not Status.DONE:
            return None
        loaded = self.loaded
        key = loaded if loaded is not None else (project_dir, file_stamp(project_dir / CACHE_FILE))
        if self._suggestion is None or not _same_source(self._suggestion[0], key):
            try:
                frames = list(loaded.frames) if loaded is not None else read_metas(project_dir)
            except (OSError, ValueError, KeyError, TypeError):  # partial file: not kept, look again
                return None
            gaps, stray, suggested, _ = detect_step1(frames) if frames else ([], [], None, False)
            self._suggestion = (key, len(frames), suggested, (len(gaps), len(stray)))
        _, detected, suggested, counts = self._suggestion
        # photos added or removed since: no choice until the folder is loaded again (SEQ-R12)
        return (suggested, counts) if detected == self._frame_count() else None

    def _range_choice(self, adopt: bool) -> bool:
        """SEQ-R11: settle the clip range on the suggestion (``adopt``) or on all frames; False
        when there is no choice to make, nothing was written or a task is running."""
        suggested, count = self.suggested_range(), self._frame_count()
        if not count:
            return False
        everything = (0, count - 1)
        if suggested is None:
            return False
        if suggested == everything:  # nothing to go back to: 保留全部 once the range was cut
            if adopt or self._clip() in (None, everything):
                return False
        target = suggested if adopt else everything

        def apply(copied: Project) -> bool:
            if copied.clip_range == target and copied.range_chosen:
                return False
            set_clip_range(copied, target, count)
            copied.range_chosen = True
            return True

        try:
            return self._set(
                t("setting.name.clip_range"),
                t("setting.allowed.clip_range"),
                True,
                apply,
                Change.CLIP_RANGE,
                lambda p: p.clip_range,
                reload=True,
            )
        except ValueError:  # the range does not fit: nothing was changed
            return self._settle(
                False,
                _notice(
                    t("notice.setting_unchanged.title"),
                    t("notice.setting_unchanged.range_mismatch"),
                ),
            )

    def adopt_suggested_range(self) -> bool:
        """采用建议范围: the clip range becomes the suggested one and counts as chosen."""
        return self._range_choice(True)

    def keep_all_frames(self) -> bool:
        """保留全部: the clip range is all frames and counts as chosen."""
        return self._range_choice(False)

    def range_edit_state(self) -> dict[str, Any]:
        """UI-R24 item 7: whether the clip range can be edited in the window (`can_edit`) and, when
        it cannot, why (`reason`; None while no folder is open)."""
        project = self.project
        if project is None:
            return {"can_edit": False, "reason": None}
        reason = None
        if self.damaged is not None:
            reason = damaged_reason()
        elif self.browse_only:
            reason = browse_only_reason()
        elif self.held is not None:
            reason = held_reason(self.held[1], self.held[0])
        elif self.running is not None:
            reason = t("state.step_running", step=self.running, name=step_name(self.running))
        elif project.workflow.status(1) is not Status.DONE:
            reason = t("range.edit_not_done")
        return {"can_edit": reason is None, "reason": reason}

    def set_clip_ends(self, first: Any, last: Any, moved: str = "in") -> bool:
        """UI-R24: the clip range becomes ``first``..``last`` (frame numbers, inclusive), stored as
        `lapse run --range` stores it and counted as chosen (SEQ-R11). The single entry point of
        the grips, I / O and the step 1 parameters. Step 1 not done, values that are not whole
        numbers, an in-point after the out-point, under 2 frames or outside the sequence are
        refused with the reason as a notice; nothing is saved then. True when the range is the
        requested one (also when it already was)."""
        count = self._frame_count()
        project = self.project
        if (
            project is not None
            and self.damaged is None
            and not self.browse_only
            and self.held is None
            and self.running is None
        ):
            ints = all(isinstance(v, int) and not isinstance(v, bool) for v in (first, last))
            why = None
            if project.workflow.status(1) is not Status.DONE:
                why = t("range.edit_not_done")
            elif not ints:
                why = t(
                    "notice.setting_unchanged.invalid",
                    setting=t("setting.name.clip_range"),
                    allowed=t("setting.allowed.clip_ends"),
                )
            elif first > last:  # the refusal names the end that was moved ("in" or "out")
                why = t("notice.setting_unchanged.range_order" + ("_out" if moved == "out" else ""))
            elif first < 0 or not count or last >= count:
                why = t("notice.setting_unchanged.range_outside")
            elif last - first + 1 < MIN_CLIP_FRAMES:
                why = t("notice.setting_unchanged.range_short")
            if why is not None:
                return self._settle(False, _notice(t("notice.setting_unchanged.title"), why))
        target = (first, last)

        def apply(copied: Project) -> bool:
            if copied.clip_range == target and copied.range_chosen:
                return False
            set_clip_range(copied, target, count or 0)
            copied.range_chosen = True
            return True

        try:
            return self._set(
                t("setting.name.clip_range"),
                t("setting.allowed.clip_ends"),
                True,
                apply,
                Change.CLIP_RANGE,
                lambda p: p.clip_range,
                reload=True,
            )
        except ValueError:  # the range does not fit: nothing was changed
            return self._settle(
                False,
                _notice(
                    t("notice.setting_unchanged.title"),
                    t("notice.setting_unchanged.range_mismatch"),
                ),
            )

    def set_range_in(self, value: Any) -> bool:
        """The step 1 parameter 入点: the in-point becomes ``value``, the out-point stays."""
        clip = self._clip()
        return clip is not None and self.set_clip_ends(value, clip[1])

    def set_range_out(self, value: Any) -> bool:
        """The step 1 parameter 出点: the out-point becomes ``value``, the in-point stays."""
        clip = self._clip()
        return clip is not None and self.set_clip_ends(clip[0], value, "out")

    def set_range_from_cursor(self, end: Any) -> bool:
        """I, O and 用当前帧: the cursor frame becomes the clip's in-point (``end`` "in") or
        out-point ("out"), the other end stays; the same refusals as `set_clip_ends`."""
        count = self._frame_count()
        if end not in ("in", "out") or self.project is None or not count:
            return False
        first, last = self._clip() or (0, count - 1)
        if end == "in":
            return self.set_clip_ends(self.frame, last)
        return self.set_clip_ends(first, self.frame, "out")

    def key_state(self) -> dict[str, Any]:
        """Whether the keys 加关键帧 and 移除 can be pressed on the cursor frame, and why not."""
        name = self._cursor_file()
        if self.project is None or self.project_dir is None:
            return {"add": False, "remove": False, "reason": None}
        if self.damaged is not None:
            return {"add": False, "remove": False, "reason": damaged_reason()}
        if self.browse_only:
            return {"add": False, "remove": False, "reason": browse_only_reason()}
        if self.held is not None:
            reason = held_reason(self.held[1], self.held[0])
            return {"add": False, "remove": False, "reason": reason}
        if self.running is not None:
            step = t("state.step_running", step=self.running, name=step_name(self.running))
            return {"add": False, "remove": False, "reason": step}
        if self._base is None:
            return {"add": False, "remove": False, "reason": t("tip.state.no_data")}
        if name is None:
            return {"add": False, "remove": False, "reason": t("key.not_in_batch")}
        is_key = name_key(name) in {name_key(k) for k in self.project.keyframes}
        reason = t("key.is_key") if is_key else t("key.not_key")
        return {"add": not is_key, "remove": is_key, "reason": reason}

    def _cursor_file(self) -> str | None:
        """The RAW file name of the frame under the cursor; None when it is not in the table."""
        base = self._base
        if base is None:
            return None
        at = bisect_left(base.frames, self.frame)
        if at >= len(base.frames) or base.frames[at] != self.frame:
            return None
        return base.files[at]

    def add_key(self) -> bool:
        """Make the cursor frame a key frame (KF-R2); False when nothing changed."""
        return self._change_key(True)

    def remove_key(self) -> bool:
        """Remove the cursor frame from the key frames (KF-R2); False when nothing changed."""
        return self._change_key(False)

    def suggested_keyframes(self) -> dict[str, dict] | None:
        """The KF-R1 suggestion for the clip range and the region-applied brightness of the open
        folder, in memory only; None unless step 1 is done, no key frame is in the range and at
        least two frames in the range have a brightness. Kept until the table, the range or the
        region changes (dropped with the folder)."""
        project, base = self.project, self._base
        if (
            project is None
            or base is None
            or self._keys_in_range()
            or project.workflow.status(1) is not Status.DONE
            or base.frames != list(range(len(base.frames)))
            or not base.frames
        ):
            return None
        first, last = project.clip_range or (0, len(base.frames) - 1)
        key = (base, project.clip_range, project.region)
        if self._key_suggestion is None or self._key_suggestion[:3] != key:
            usable = sum(
                1 for v in base.lum[first : last + 1] if v is not None and math.isfinite(v)
            )
            found = suggested_keyframes(base.files, base.lum, first, last) if usable >= 2 else None
            self._key_suggestion = (*key, found)
        return self._key_suggestion[3]

    def adopt_suggested_keyframes(self) -> bool:
        """采用建议关键帧 (WF-R6a): add the suggestion to the key frames (all of them are out of
        the clip range, and kept) and record step 2; False, with nothing written, when there are key
        frames in the range, step 1 is not done, the folder is
        browse-only or held, a task runs or there is no suggestion."""
        if (
            self.browse_only
            or self.held is not None
            or self.damaged is not None
            or self.running is not None
        ):
            return False
        found = self.suggested_keyframes()
        if found is None:
            return False
        return self._store_keys(self.project.keyframes | copy.deepcopy(found))

    def _change_key(self, add: bool) -> bool:
        if self.key_state()["add" if add else "remove"] is False:
            return False
        name = self._cursor_file()
        assert self.project is not None and name is not None
        before = self.project.keyframes
        if add:  # one that was removed since the last read-back comes back with its grading
            grades = self.project.workflow.inputs[Change.LC_GRADES] or {}
            keys = {**before, name: copy.deepcopy(grades.get(name, {}))}
        else:
            keys = {k: v for k, v in before.items() if name_key(k) != name_key(name)}
        return self._store_keys(keys)

    def _store_keys(self, keys: dict[str, dict]) -> bool:
        """Save ``keys`` as the key frames (copy, `Change.KEYFRAMES`, lock, save, new table). A
        list that goes from empty to non-empty records step 2 when it never was (WF-R6a); later
        adds and removals leave step 2 as it is (WF-R3)."""
        assert self.project is not None and self.project_dir is not None
        copied = copy.deepcopy(self.project)
        before = copied.keyframes
        copied.workflow.adopt_unrecorded(Change.KEYFRAMES, before)
        copied.keyframes = keys
        copied.workflow.set_input(Change.KEYFRAMES, keys)
        if (
            keys
            and not before
            and copied.workflow.status(1) is Status.DONE
            and copied.workflow.runs.get(2, 0) == 0
        ):
            copied.workflow.complete(2)
        refused = self._lock_notice()
        if refused is not None:
            return self._settle(False, refused)
        try:
            save(self.project_dir, copied)
        except OSError as error:
            return self._settle(
                False,
                self._write_failed(
                    error,
                    _notice(
                        t("notice.key_not_saved.title"),
                        t("notice.key_not_saved.keys", error=error),
                    ),
                ),
            )
        self.project = copied
        self._reload_table()
        return self._settle(True)

    def _set_level(self, setting: str, allowed: str, valid: bool, field: str, value) -> bool:
        def apply(project: Project) -> bool:
            if getattr(project.level, field) == value:
                return False
            setattr(project.level, field, value)
            return True

        return self._set(
            setting,
            allowed,
            valid,
            apply,
            Change.LEVEL,
            lambda p: (p.level.enabled, p.level.strength),
        )

    def _set_deflicker(self, setting: str, allowed: str, valid: bool, field: str, value) -> bool:
        def apply(project: Project) -> bool:
            if getattr(project.deflicker, field) == value:
                return False
            setattr(project.deflicker, field, value)
            return True

        return self._set(
            setting,
            allowed,
            valid,
            apply,
            Change.DEFLICKER_PARAMS,
            lambda p: astuple(p.deflicker),
        )

    def set_level_enabled(self, value: Any) -> bool:
        return self._set_level(
            t("setting.name.smooth"),
            t("setting.allowed.on_off"),
            isinstance(value, bool),
            "enabled",
            value,
        )

    def set_level_strength(self, value: Any) -> bool:
        valid = _number(value) and 0 <= value <= 100
        return self._set_level(
            t("setting.name.smooth_strength"),
            t("setting.allowed.percent"),
            valid,
            "strength",
            _as_float(value, valid),
        )

    def set_deflicker_threshold(self, value: Any) -> bool:
        valid = _number(value) and 0.005 <= value <= 0.2
        return self._set_deflicker(
            t("setting.name.threshold"),
            t("setting.allowed.threshold"),
            valid,
            "threshold",
            _as_float(value, valid),
        )

    def set_deflicker_radius(self, value: Any) -> bool:
        valid = isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 15
        return self._set_deflicker(
            t("setting.name.radius"), t("setting.allowed.radius"), valid, "radius", value
        )

    def set_deflicker_strength(self, value: Any) -> bool:
        valid = _number(value) and 0 <= value <= 100
        return self._set_deflicker(
            t("setting.name.deflicker_strength"),
            t("setting.allowed.percent"),
            valid,
            "strength",
            _as_float(value, valid),
        )

    def region_edit_state(self) -> dict[str, Any]:
        """UI-R25 item 8: whether the reference region and the transition can be set in the window
        (`can_edit`) and, when they cannot, why (`reason`; None while no folder is open)."""
        project = self.project
        if project is None:
            return {"can_edit": False, "reason": None}
        reason = None
        if self.damaged is not None:
            reason = damaged_reason()
        elif self.browse_only:
            reason = browse_only_reason()
        elif self.held is not None:
            reason = held_reason(self.held[1], self.held[0])
        elif self.running is not None:
            reason = t("state.step_running", step=self.running, name=step_name(self.running))
        elif project.workflow.status(1) is not Status.DONE:
            reason = t("region.edit_not_done")
        return {"can_edit": reason is None, "reason": reason}

    def region_state(self) -> dict[str, Any] | None:
        """The top-level `region` of the state (UI-R25): `can_edit` and `reason`, `active` (the
        selection mode), `current` (the stored region or None), `clear` (the 清除 key shows),
        `needs_remeter` (the notice 需要重新测光 is up), `note` (the known limit line at the
        monitor's lower left) and the texts of the key. None while no folder is open. Reads no
        file."""
        project = self.project
        if project is None:
            return None
        edit = self.region_edit_state()
        action = None if self.notice is None else self.notice.get("action")
        return region_view(
            edit["can_edit"],
            edit["reason"],
            self._region_active and self.source == "browse" and edit["can_edit"],
            project.region,
            action is not None and action["key"] == "remeter",
        )

    def _region_refused(self, setting: str, allowed: str) -> bool:
        """True, with the refusal set, when the state refuses a region or transition change: no
        folder, a running task (a notice), browse-only, held or damaged (their own notice stays)
        and step 1 not done (a notice). The value is checked by the caller."""
        project = self.project
        if project is None or self.project_dir is None:
            self._settle(
                False,
                _notice(
                    t("notice.setting_unchanged.title"), t("notice.setting_unchanged.no_project")
                ),
            )
            return True
        if self.browse_only or self.held is not None or self.damaged is not None:
            return True
        if self.running is not None:
            self.notice = self._refusal = _notice(
                t("notice.setting_unchanged.title"),
                busy_text("notice.setting_unchanged", self.running),
            )
            self._settle(False)
            return True
        if project.workflow.status(1) is not Status.DONE:
            self._settle(
                False,
                _notice(t("notice.setting_unchanged.title"), t("region.edit_not_done")),
            )
            return True
        return False

    def _store_region(self, target: tuple[float, ...] | None) -> bool:
        """Set `Project.region` to ``target`` as `lapse run --region` does (WF-R2, `Change.REGION`)
        and read the table again: the curves and the log follow without decoding a photo."""

        def apply(copied: Project) -> bool:
            if copied.region == target:
                return False
            copied.region = target
            return True

        accepted = self._set(
            t("setting.name.region"),
            t("setting.allowed.region"),
            True,
            apply,
            Change.REGION,
            lambda p: p.region,
        )
        if accepted:
            self._reload_table()
        return accepted

    def enter_region(self) -> bool:
        """UI-R25 item 1: the 参考区域 key. The monitor shows the 浏览图 and takes a dragged
        rectangle. A refusal as for `set_region`; a project with no usable metering grid sets the
        notice 需要重新测光 with the key 重新测光 instead (item 4) and stays out of the mode."""
        if self._region_refused(t("setting.name.region"), t("setting.allowed.region")):
            return False
        assert self.project_dir is not None
        try:
            grid_region(self.project_dir, (0.0, 0.0, 1.0, 1.0))
        except NeedsRemeter:
            return self._settle(False, remeter_notice())
        self.set_source("browse")
        self._region_active = True
        return self._settle(True)

    def leave_region(self) -> None:
        """Leave the selection mode (the key again, Esc); the project is not touched."""
        self._region_active = False
        if self.on_change is not None:
            self.on_change()

    def set_region(self, region: Any) -> bool:
        """UI-R25 item 2: the reference region becomes ``region`` (x0, y0, x1, y1 of the upright
        picture, 0 to 1), aligned to the cached metering grid and stored as `lapse run --region`
        stores it. Not four such numbers, a box under 2 x 2 cells, step 1 not done, a task running
        and the other states of `region_edit_state` are refused with the reason as a notice and
        nothing is saved. A project with no usable grid gets the notice 需要重新测光. True when the
        region is the aligned one (also when it already was)."""
        name, allowed = t("setting.name.region"), t("setting.allowed.region")
        if self._region_refused(name, allowed):
            return False
        box = _region_box(region)
        if box is None:
            return self._settle(
                False,
                _notice(
                    t("notice.setting_unchanged.title"),
                    t("notice.setting_unchanged.invalid", setting=name, allowed=allowed),
                ),
            )
        assert self.project_dir is not None
        try:
            target = grid_region(self.project_dir, box)
        except NeedsRemeter:
            return self._settle(False, remeter_notice())
        except ValueError:
            return self._settle(
                False, _notice(t("notice.setting_unchanged.title"), t("region.too_small"))
            )
        return self._store_region(target)

    def clear_region(self) -> bool:
        """UI-R25 item 3: no reference region (the whole frame), as `--region none`."""
        if self._region_refused(t("setting.name.region"), t("setting.allowed.region")):
            return False
        return self._store_region(None)

    def set_curve(self, value: Any) -> bool:
        """UI-R25 item 5: the transition (TR-R9) becomes ``value``, "linear" or "smooth", stored
        as `lapse run --curve` stores it. Anything else, step 1 not done and the states of
        `region_edit_state` are refused with a notice."""
        name, allowed = t("setting.name.curve"), t("setting.allowed.curve")
        if self._region_refused(name, allowed):
            return False

        def apply(copied: Project) -> bool:
            if copied.curve == value:
                return False
            copied.curve = value
            return True

        return self._set(
            name,
            allowed,
            isinstance(value, str) and value in CURVES,
            apply,
            Change.CURVE,
            lambda p: p.curve,
            keep_table=True,
        )

    def remeter(self) -> bool:
        """UI-R25 item 5: the 重新测光 key. Step 1 runs again with the frames that have no
        metering grid decoded (existing browse images stay), as `lapse run --remeter`; refused,
        as a setting is, while a task runs, in browse-only, held or damaged."""
        if self._region_refused(t("setting.name.region"), t("setting.allowed.region")):
            return False
        assert self.project is not None
        return self.load_folder(self.project.footage, remeter=True)

    def dismiss(self) -> None:
        """Close the notice that shows: the one of a newer Lapse shows only without another."""
        if self.notice is None:
            self.update = None
        self.notice = None

    def open_diagnostics(self) -> None:
        """Make the diagnostics package and open the dialog that lists its files (DIAG-R5), also
        with no folder loaded. The one entry point: the notice, the export dialog, the settings
        page (#291)."""
        self.package = {"files": diagnostics.package(), "saved": None, "error": None}

    def close_diagnostics(self) -> None:
        self.package = None

    def save_diagnostics(self, target: Path | str) -> bool:
        """Save the listed files as the zip ``target``; the dialog says where, or why not."""
        if self.package is None:
            return False
        why = saved = None
        try:
            saved = diagnostics.save_package(target, self.package["files"])
        except guard.FootageWriteError:
            why = t("diagnostics.in_photo_folder")
        except OSError as error:
            _log.error("the diagnostics package was not saved", exc_info=error)
            why = t("diagnostics.no_permission") if unwritable(error) else _why_not_written(error)
        self.package |= {"saved": saved, "error": why}
        return saved is not None

    def _count(self, folder: Path, files: Callable[[Path], list[Path]]) -> int | None:
        """The files of ``folder``: listed once, then remembered until `_forget_counts`."""
        known = self._counts.get(folder)
        if known is None:
            try:
                known = self._counts[folder] = len(files(folder))
            except OSError:
                return None
        return known

    def _forget_counts(self) -> None:
        """The next read of each count lists its folder again."""
        self._counts.clear()

    def _forget_previews(self) -> None:
        """A step reports progress: the preview count is listed again, at most once a second."""
        now = time.monotonic()
        if self.project_dir is not None and now - self._previews_forgotten >= 1.0:
            self._previews_forgotten = now
            self._counts.pop(self.project_dir / "preview", None)

    def _frame_count(self) -> int | None:
        if self.project is None:
            return None
        return self._count(self.project.footage, list_arw)

    def set_frame(self, frame: int) -> bool:
        """UI-R18: the timeline cursor, clamped to 0 .. frame_count - 1; kept in memory only."""
        if self.project is None:
            return False
        self._cursor_moved = True
        self._place(frame)
        if self.on_change is not None:
            self.on_change()
        return True

    def _place(self, frame: int) -> None:
        """Put the cursor on ``frame``, clamped to 0 .. frame_count - 1 (no state is pushed)."""
        frame_count = self._frame_count()
        top = 0 if frame_count is None else max(frame_count - 1, 0)
        self.frame = min(max(int(frame), 0), top)

    def set_source(self, source: Any) -> bool:
        """UI-R5: choose the picture source; an unknown id or a non-string changes nothing."""
        if self.project is None or not isinstance(source, str) or source not in SOURCE_IDS:
            return False
        self.source = source
        if source != "browse":  # UI-R25: another picture source ends the selection mode
            self._region_active = False
        if self.on_change is not None:
            self.on_change()
        return True

    def set_fps(self, fps: Any) -> bool:
        """UI-R22: a play-row rate key is the export fps (`set_export_fps`)."""
        return self.set_export_fps(fps)

    def _frames(self) -> list[int]:
        return [] if self._base is None else self._base.frames

    def _clip(self) -> tuple[int, int] | None:
        return None if self.project is None else self.project.clip_range

    def play(self) -> bool:
        """Start playing from the cursor, or from the clip's first frame at the clip's end."""
        start = play_start(self.frame, self._clip(), self._frames())
        if self.project is None or start is None:
            return False
        self.frame, self.playing = start, True
        self._cursor_moved = True
        if self.on_change is not None:
            self.on_change()
        return True

    def pause(self) -> None:
        if self.playing:
            self.playing = False
            if self.on_change is not None:
                self.on_change()

    def toggle_play(self) -> bool:
        if self.playing:
            self.pause()
            return True
        return self.play()

    def step(self, delta: Any) -> bool:
        """The previous (-1) or next (+1) cached frame; playing goes on from there."""
        if delta not in (-1, 1) or isinstance(delta, bool):
            return False
        return self.set_frame(step_frame(self.frame, delta, self._frames()))

    def tick(self) -> bool:
        """One playback tick: the cursor moves to the next frame, play stops at the clip's last.
        Returns whether it is still playing."""
        if not self.playing:
            return False
        if self.project is None:
            self.playing = False
            return False
        self.frame, stopped = play_step(self.frame, self._clip(), self._frames())
        self._cursor_moved = True
        self.playing = not stopped
        if self.on_change is not None:
            self.on_change()
        return self.playing

    @property
    def export_fps(self) -> int:
        """The one frame rate of the project: the film's, the monitor's and the play timer's."""
        return ExportSettings().fps if self.project is None else self.project.export.fps

    def monitor_input(self) -> MonitorInput:
        """The sources and the chosen image for the cursor's frame, found once and kept."""
        workflow = None if self.project is None else self.project.workflow
        key = (
            self.frame,
            self.source,
            None
            if workflow is None
            else (workflow.status(4), workflow.status(5), workflow.status(6)),
            self._importing(),
            self._run_id,
        )
        if self._shown is None or self._shown[0] != key:
            self._read_failed = False
            found = self._find_image()
            if self._read_failed and self.held is not None:  # the holder may be writing: look again
                return replace(found, playing=self.playing, fps=self.export_fps)
            self._shown = (key, found)
        return replace(self._shown[1], playing=self.playing, fps=self.export_fps)

    def _importing(self) -> bool:
        """Step 1 runs and meters for real (browse-only keeps its own labels)."""
        return self.running == 1 and not self.browse_only

    def _find_image(self) -> MonitorInput:
        none = MonitorInput(self.source, {}, None, None)
        project, project_dir = self.project, self.project_dir
        if project is None or project_dir is None:
            return none
        named = self._cursor_file()
        loaded = self.loaded
        if named is None and loaded is not None and 0 <= self.frame < len(loaded.frames):
            named = loaded.frames[self.frame].path.name
        if named is None:
            return none
        stem = Path(named).stem
        workflow = project.workflow
        files = {
            "browse": project_dir / BROWSE_DIR / f"{stem}.jpg",
            "visual": project_dir / "preview" / f"{stem}.jpg",
        }
        lut = lut_path(project_dir / "deflicker", self.frame)
        # step 5 not done: only the key frames of the clip range show an image (step 4's stage)
        key_files = self._clip_key_files() if self._only_key_frames() else None
        key_images = key_files is not None and any(
            self._is_file(project_dir / "preview" / f"{Path(n).stem}.jpg") for n in key_files
        )
        available = {
            "browse": not self.browse_only and self._is_file(files["browse"]),
            "visual": (
                (
                    workflow.status(5) is Status.DONE
                    or (key_files is not None and named in key_files)
                )
                and self._is_file(files["visual"])
            ),
            "deflick": workflow.status(6) is Status.DONE
            and self._is_file(files["visual"])
            and self._is_file(lut),
        }
        if self._importing():  # a file of an earlier run is not shown while step 1 runs
            available["visual"] = available["deflick"] = False
        image, size = None, None
        quick = None
        if (
            not available["browse"]  # browse-only: never a browse file, always the quick preview
            and self.source == "browse"
            and loaded is not None
            and self.frame < len(loaded.frames)
        ):
            # SEQ-R10: until the browse image exists, the ARW's embedded JPEG, read only
            try:
                if self.frame not in self._preview_failed:
                    quick = self.quick_preview(loaded.frames[self.frame].path)
            except (OSError, ValueError):  # not read again until the folder is loaded again
                quick = None
                self._preview_failed.add(self.frame)
            available["browse"] = quick is not None
        if quick is not None:
            image, size = _data_url(quick)
        elif available.get(self.source):
            try:
                if self.source == "deflick":
                    image, size = _deflicked(files["visual"], project_dir / "deflicker", self.frame)
                else:
                    image, size = _file_image(files[self.source])
            except (OSError, ValueError, EOFError):  # missing, partial or in use: no image
                available[self.source], self._read_failed = False, True
        return MonitorInput(
            self.source, available, image, size, key_images=key_images and not self._importing()
        )

    def _only_key_frames(self) -> bool:
        """Step 4 is done and step 5 is not: `preview/` may hold only key frame images."""
        project = self.project
        return (
            project is not None
            and project.workflow.status(4) is Status.DONE
            and project.workflow.status(5) is not Status.DONE
        )

    def _clip_key_files(self) -> set[str]:
        """The RAW file names of the key frames inside the clip range."""
        base = self._base
        if base is None:
            return set()
        return {
            n
            for n, key, inside in zip(base.files, base.key, base.inside, strict=True)
            if key and inside
        }

    def _is_file(self, path: Path) -> bool:
        """`Path.is_file` where the holder may be renaming the file: unreadable is not a file."""
        try:
            return path.is_file()
        except OSError:
            self._read_failed = True
            return False

    def list_folders(self, path: str | Path) -> None:
        """Read the sub-folders of ``path`` for the folder screen (SEQ-R13) and cache the rows;
        calling it again reads again. With a scheduler a plain background thread of the session
        reads (names only, fast, never behind a step) and the commit runs on the scheduler's
        dispatcher; without one it runs at once. A result that is not the latest for its path, or
        arrives after `close`, is dropped."""
        key = str(path)
        folder_id = self._folder_ids[key] = self._folder_ids.get(key, 0) + 1

        def commit(rows: list[dict], top: dict | None) -> None:
            if folder_id == self._folder_ids[key]:
                self._folder_pending.discard(key)
                self.folders[key] = rows
                if top is not None:
                    self.root_row = top
                if self.on_change is not None:
                    self.on_change()

        if self.scheduler is None:
            commit(list_folders(path), self._root_row_of(key))
            return
        self._folder_pending.add(key)
        if self._lister is None:
            requests: queue.SimpleQueue = queue.SimpleQueue()
            thread = threading.Thread(
                target=self._list_loop,
                args=(requests, self.scheduler._dispatcher),
                name="lapse-folders",
                daemon=True,
            )
            self._lister = thread, requests
            thread.start()
        self._lister[1].put((key, folder_id, Path(path), commit))

    def _list_loop(self, requests: queue.SimpleQueue, dispatcher: Any) -> None:
        """The listing thread: one request after another until the stop mark (None)."""
        while (request := requests.get()) is not None:
            key, folder_id, path, commit = request
            if folder_id != self._folder_ids.get(key):
                continue  # a newer request for this path is queued
            rows, top = list_folders(path), self._root_row_of(key)
            dispatcher.post(lambda rows=rows, top=top, commit=commit: commit(rows, top))

    def _root_row_of(self, key: str) -> dict | None:
        """The root's own row when ``key`` is the root, else None."""
        return folder_row(key) if key == str(self.root) else None

    def refresh_folders(self) -> None:
        """List again the root and every folder already listed (counts and dots), in the
        background; the page calls it when the window regains focus and the session itself when a
        folder loads, at the first progress of its step 1 and when step 1 ends; it also asks again
        for a listing `close` dropped. Names only, never on a timer."""
        self._forget_counts()
        keys = {str(self.root), *self.folders, *self._dropped}
        self._dropped.clear()
        for key in keys:
            self.list_folders(key)

    def allowed_folder(self, path: str) -> str | None:
        """The path the session itself handed to the page that ``path`` names (the root, a listed
        row or a recent entry, compared by `ui_state._folder_key`), else None. The caller uses the
        returned known string, never the page's: that string is never resolved or opened."""
        if not isinstance(path, str) or not path:
            return None
        key = _folder_key(path)
        listed = (row["path"] for rows in self.folders.values() for row in rows)
        known = (str(self.root), *listed, *(item["path"] for item in self.recent))
        return next((item for item in known if _folder_key(item) == key), None)

    def _stop_lister(self) -> None:
        """Stop the listing thread and wait for it (bounded); its pending results are dropped."""
        for key in self._folder_ids:
            self._folder_ids[key] += 1
        self._dropped |= self._folder_pending  # asked again by the next refresh
        self._folder_pending.clear()
        if self._lister is not None:
            thread, requests = self._lister
            self._lister = None
            requests.put(None)
            thread.join(LISTING_JOIN_TIMEOUT)

    def _list_root(self) -> None:
        key = str(self.root)
        if key in self.folders or key in self._folder_pending:
            return
        if self.scheduler is None:  # state is being built: no on_change from here
            self.folders[key] = list_folders(self.root)
            self.root_row = folder_row(self.root)
        else:
            self.list_folders(self.root)

    def click_recent(self, path: str) -> bool:
        """A click on a recent entry (PRJ-R10): the folder is loaded through `load_folder`. A
        folder that is not found is not loaded and nothing changes; the open folder does nothing.
        True when it was loaded."""
        folder = Path(path)
        if not os.path.isdir(folder) or (
            self.project is not None and folder.resolve() == self.project.footage.resolve()
        ):
            return False
        return self.load_folder(folder)

    def start_setup(self) -> None:
        """At program start (UI-R26): look for the programs, and open the page as the first-start
        guide while no LightCraft has been confirmed."""
        self.settings_open = not self.lightcraft().configured
        self.check_programs()

    def open_settings(self) -> None:
        self.settings_open = True
        self.check_programs()

    def close_settings(self) -> None:
        self.settings_open = False

    def check_programs(self, picked: tuple[str, str] | None = None) -> None:
        """Run `settings.look` (with the file the user chose, ``picked``) on a thread of its own,
        never behind a step; without a scheduler at once. Only the newest look is kept."""
        self._look_id += 1
        look_id = self._look_id
        self.looking = True

        def commit(found: settings.Programs) -> None:
            if look_id == self._look_id:
                self.looking, self.programs = False, found
                if self.on_change is not None:
                    self.on_change()

        self._aside("lapse-programs", lambda: settings.look(picked), commit)

    def _aside(self, name: str, work: Callable[[], Any], commit: Callable[[Any], None]) -> None:
        """``commit`` the result of ``work``, which runs on a thread of its own, never behind a
        step and never waited for; without a scheduler at once."""
        if self.scheduler is None:
            commit(work())
            return
        dispatcher = self.scheduler._dispatcher

        def run() -> None:
            result = work()
            dispatcher.post(lambda: commit(result))

        threading.Thread(target=run, name=name, daemon=True).start()

    def check_update(self) -> None:
        """At program start (UI-R27): ask once whether there is a newer Lapse, unless the user
        switched that off (also while the answer is on its way)."""

        def commit(version: str | None) -> None:
            if version is not None and updates.enabled():
                self.update = version
                if self.on_change is not None:
                    self.on_change()

        if updates.enabled():
            self._aside("lapse-update", updates.newer_version, commit)

    def set_update_check(self, value: Any) -> None:
        """Switch it "on" (nothing is stored) or "off" from the next start on; off also closes the
        notice."""
        if value not in ("on", "off"):
            return
        stored = None if value == "on" else False
        if self._store_setting(lambda: i18n.write_settings(check_updates=stored)):
            self.update = self.update if value == "on" else None

    def _store_setting(self, write: Callable[[], None]) -> bool:
        """Write a setting; when it can't be written the page says so. True when it was."""
        found = self.programs or settings.Programs()
        try:
            write()
        except OSError as error:
            self.programs = replace(found, refused=settings.unsaved(error))
            return False
        self.programs = replace(found, refused=None)
        return True

    def use_lightcraft(self) -> None:
        """The user confirms the LightCraft the page shows: it is stored and the page closes."""
        found = self.programs
        if self.looking or found is None or not found.usable:
            return
        if self._store_setting(lambda: settings.use_lightcraft(found.cli, found.app)):
            self.programs = replace(found, confirmed=True, refused=None)
            self.settings_open = False

    def set_language(self, code: Any) -> None:
        """The language of the next start; `settings.SYSTEM` follows the system."""
        if code in (*i18n.LANGUAGES, settings.SYSTEM):
            stored = None if code == settings.SYSTEM else code
            self._store_setting(lambda: i18n.write_language(stored))

    def set_photos_root(self, folder: str | Path) -> None:
        """The folder the folder screen starts from; it is listed at once."""
        if os.path.isdir(folder) and self._store_setting(
            lambda: i18n.write_settings(photos_dir=str(Path(folder)))
        ):
            self.root, self.root_row = photos_root(), None
            self.list_folders(self.root)

    def unusable(self) -> str:
        """Why the LightCraft that is set up cannot be used, in one sentence, else "": it is older
        than the supported one (LC-R1 case 3), or a file an environment variable names for it is
        not there. Its steps are then as when it is not set up."""
        found = self.programs
        if found is None or not found.confirmed:
            return ""
        if found.gone:
            return found.alert
        if found.check is None:
            return ""
        return found.check.message if found.check.state == "unsupported" else ""

    def lightcraft_changes(self, programs: settings.Programs | None) -> tuple[str, ...]:
        """Why the finished step 4 of the project is out of date by LightCraft itself (LC-R16
        item 2, LC-R21): of "version", "lenses" (the lens database) and "look" (the fixed camera
        profile), judged by the functions `run_headless` uses. What is found marks step 4 and the
        finished later steps stale in memory, as the next run would; read again when the project,
        step 4 or the answer of LightCraft changes, never while a task runs."""
        project, folder = self.project, self.project_dir
        if project is None or folder is None or programs is None or self.damaged is not None:
            return ()
        if programs.check is None or programs.check.state == "unsupported":
            return ()  # nothing can run with it: nothing is compared (as `run_headless`)
        done = project.workflow.status(4) is Status.DONE
        key = (folder, id(project), done, programs.version, programs.lenses)
        if key == self._changes[0] or self.running is not None:
            return self._changes[1] if key[:2] == self._changes[0][:2] else ()
        found: list[str] = []
        try:
            stale = lightcraft_staleness(folder, programs.version, programs.lenses)
            found += ["version"] if stale.version_changed else []
            found += ["lenses"] if stale.lens_database_changed else []
            found += ["look"] if look_staleness(folder, True).stale else []
        except (OSError, ValueError, ProjectDamaged):
            found = []
        if found and done:
            project.workflow.mark_stale_from(4)
        self._changes = (key, tuple(found) if done else ())
        return self._changes[1]

    def state(self, lightcraft: LightCraftConfig) -> dict:
        self._list_root()
        notice = self.notice
        if notice is None and self.update is not None:
            notice = update_notice(self.update)
        if notice != self._logged:  # what the user was told
            self._logged = notice
            if notice is not None:
                _log.info("notice: %s: %s", notice["title"], notice["text"])
        frame_count = self._frame_count()
        previews = None
        if self.project_dir is not None:
            previews = self._count(self.project_dir / "preview", _previews) or 0
        running = () if self.running is None else (self.running,)
        progress = (
            {} if self.running is None or self.percent is None else {self.running: self.percent}
        )
        table = self._table_state()
        # what the configured LightCraft answered; nothing is claimed before it did
        programs = self.programs
        if programs is None or not programs.confirmed or not lightcraft.configured:
            programs = None
        page = None
        if self.settings_open:
            page = settings.settings_state(self.programs, self.looking, self.root)
        return {"settings": page} | build_state(
            self.project,
            lightcraft,
            running,
            name="" if self.project is None else self.project.footage.name,
            frame_count=frame_count,
            notice=notice,
            diagnostics={
                "offer": self.notice is not None and self.notice == self._failure,
                "package": self.package,
            },
            progress=progress,
            cancelled=self.cancelled,
            metering=self.metering,
            phase=self.phase,
            stopped_phase=self.stopped_phase,
            previews=previews,
            scores=self.scores,
            corrected=self.corrected,
            frame_numbers=self.frame_numbers,
            frame=self.frame,
            keyframe_frames=self._keyframe_frames(),
            range_edit=self.range_edit_state(),
            keys=self.key_state(),
            table=table,
            scope=self._scope_state(table),
            lightcraft_version=None if programs is None else programs.version,
            lightcraft_alert="" if programs is None else programs.alert,
            lightcraft_works=programs is None
            or (
                programs.version is not None
                and programs.check.state != "unsupported"
                and not programs.gone
            ),
            lightcraft_changes=self.lightcraft_changes(programs),
            lightcraft_unusable=self.unusable(),
            ffmpeg=_ffmpeg_found(),
            monitor=self.monitor_input(),
            browse_only=self.browse_only,
            held=self.held,
            damaged=None if self.damaged is None else [item.message for item in self.damaged],
            rev=self._rev,
            export_dir=self._export_dir(),
            export_frame=None if (first := self._film_picture()) is None else first[1],
            export_picture=self._export_picture(),
            grade_changes=self.grade_changes,
            folder_root=str(self.root),
            root_row=self.root_row,
            folder_rows=self.folders,
            recent=recent.listing(self.recent),
            export_open=self.export_open,
            export_task=self._export_task(),
            export_result=self.export_result,
            export_clean=self._export_clean(),
            suggested=self.suggested_range(),
            suggested_keys=None if (keys := self.suggested_keyframes()) is None else len(keys),
            detection=self.detection_counts(),
            imported=self.imported,
            focus_token=self._focus_token,
            focus_refine=self._focus_refine,
            region=self.region_state(),
        )

    def _export_task(self) -> dict[str, Any] | None:
        """The running export for the state: its phase, numbers and whether a cancel was asked."""
        if self._chain is not None and self.running is not None:
            return {
                "step": self.running,
                **self._chain,
                "percent": self.percent,
                "stopping": self._cancel_asked,
            }
        if self.running != 7 or self.export_run is None:
            return None
        return {**self.export_run, "stopping": self._cancel_asked}

    def _export_dir(self) -> Path | None:
        if self.project is None:
            return None
        return default_output_dir(self.project.footage, self.last_export_dir, videos_dir())

    def _film_picture(self, frame: int = 0) -> tuple[Path, tuple[int, int]] | None:
        """EXP-R4 as far as it is known before rendering: `film_picture` of the film's frame nearest
        to ``frame`` (the first one by default), None when there is none."""
        base, project_dir = self._base, self.project_dir
        if self.project is None or base is None or project_dir is None:
            return None
        first, last = self._clip() or (0, len(base.files) - 1)
        at = min(max(frame, first), last)
        if not 0 <= at < len(base.files):
            return None
        return film_picture(project_dir, self.project, base.files[at])

    def _export_picture(self) -> MonitorInput | None:
        """The picture the export dialog shows the crop on, whatever source the monitor shows."""
        found = self._film_picture(self.frame) if self.export_open else None
        if found is None:
            return None
        source = "visual" if found[0].parent.name == "preview" else "browse"
        try:
            return MonitorInput(source, {}, *_file_image(found[0]))
        except (OSError, ValueError):  # being replaced: the next state looks again
            return None

    def set_export_output(self, path: str) -> bool:
        """EXP-R2: store the chosen output path, even a refused one (the state shows the reason).
        The path's folder becomes the last used one only when the path is allowed."""
        ok = self._set(
            t("setting.name.export_output"),
            t("setting.allowed.export_output"),
            isinstance(path, str) and bool(path),
            lambda p: (
                self._export_changed()
                and p.export.output != path
                and bool(update_export_settings(p, output=path))
            ),
            Change.EXPORT_SETTINGS,
            _export_inputs,
            keep_table=True,
        )
        if ok and self.project is not None and check_output(path, self.project.footage) is None:
            folder = Path(path).parent
            if folder != self.last_export_dir:
                try:
                    save_last_dir(self.export_file, folder)
                except OSError:
                    return ok
                self.last_export_dir = folder
        return ok

    # --- the export dialog (EXP-R2, EXP-AC9): open flag, settings, the start ---

    def open_export(self) -> bool:
        """Open the export dialog; it needs an open project whose step 1 is done (EXP-R1)."""
        if (
            self.project is None
            or self.held is not None
            or self.damaged is not None
            or self.project.workflow.status(1) is not Status.DONE
        ):
            return False
        if not self.export_open:
            self.export_open = True
            if self.on_change is not None:
                self.on_change()
        return True

    def close_export(self) -> None:
        """Close the dialog and forget how the last export ended; not while it exports (its steps
        before step 7 included)."""
        if self.running == 7 or self._chain is not None:
            return
        self.export_result = self.export_cleaned = self.clean_error = None
        if self.export_open:
            self.export_open = False
            if self.on_change is not None:
                self.on_change()

    def _set_export(self, setting: str, allowed: str, valid: bool, **change: Any) -> bool:
        """Export settings through `_set`: ``change`` is the field (with the aspect ratio, also
        the crop position it resets) and its new value."""
        return self._set(
            setting,
            allowed,
            valid,
            lambda p: (
                self._export_changed()
                and any(getattr(p.export, field) != value for field, value in change.items())
                and bool(update_export_settings(p, **change))
            ),
            Change.EXPORT_SETTINGS,
            _export_inputs,
            keep_table=True,
        )

    def set_export_size(self, size: Any) -> bool:
        valid = isinstance(size, str) and size in EXPORT_SIZES
        return self._set_export(
            t("setting.name.export_size"),
            t("setting.allowed.export_size"),
            valid,
            size=EXPORT_SIZES.get(size) if valid else None,
        )

    def _crop_axis(self, aspect: str) -> str | None:
        """Which way the film of ``aspect`` cuts the photo: "x" (left and right), "y" (top and
        bottom) or None (nothing is cut, or no picture is known yet)."""
        found, project = self._film_picture(), self.project
        if found is None or project is None:
            return None
        frame = found[1]
        x0, y0, x1, y1 = crop_rect(frame, film_size(frame, project.export.size, aspect), 0.5)
        return "x" if x1 - x0 < 1 - 1e-3 else "y" if y1 - y0 < 1 - 1e-3 else None

    def set_export_aspect(self, aspect: Any) -> bool:
        """EXP-R4: the aspect ratio. The crop position is one number for whichever way the film
        cuts the photo, so a ratio that cuts the other way starts from the middle again."""
        valid = isinstance(aspect, str) and aspect in ASPECTS
        change: dict[str, Any] = {"aspect": aspect}
        if valid and self.project is not None:
            if self._crop_axis(aspect) != self._crop_axis(self.project.export.aspect):
                change["crop_position"] = 0.5
        return self._set_export(
            t("setting.name.export_aspect"),
            t("setting.allowed.export_aspect", choices=", ".join(ASPECTS)),
            valid,
            **change,
        )

    def set_export_crop_position(self, position: Any) -> bool:
        return self._set_export(
            t("setting.name.export_crop_position"),
            t("setting.allowed.export_crop_position"),
            is_crop_position(position),
            crop_position=position,
        )

    def set_export_fps(self, fps: Any) -> bool:
        valid = isinstance(fps, int) and not isinstance(fps, bool) and fps in FRAME_RATES
        return self._set_export(
            t("setting.name.export_fps"), t("setting.allowed.export_fps"), valid, fps=fps
        )

    def set_export_crf(self, crf: Any) -> bool:
        valid = (
            isinstance(crf, int)
            and not isinstance(crf, bool)
            and CRF_HIGH_QUALITY <= crf <= CRF_LOW_QUALITY
        )
        return self._set_export(
            t("setting.name.export_crf"),
            t("setting.allowed.export_crf", high=CRF_HIGH_QUALITY, low=CRF_LOW_QUALITY),
            valid,
            crf=crf,
        )

    def set_export_engine(self, engine: Any) -> bool:
        valid = isinstance(engine, str) and engine in ENGINES
        return self._set_export(
            t("export.engine"), t("setting.allowed.export_engine"), valid, engine=engine
        )

    def set_export_deflicker(self, on: Any) -> bool:
        """EXP-R2: 套用 turns on only while step 6 is done and fresh; turning off always works."""
        project = self.project
        fresh = (
            project is not None
            and project.workflow.status(6) is Status.DONE
            and not project.workflow.is_stale(6)
        )
        valid = isinstance(on, bool) and (
            not on or fresh or (project is not None and project.export.apply_deflicker)
        )
        return self._set_export(
            t("setting.name.export_deflicker"),
            t("setting.allowed.export_deflicker"),
            valid,
            apply_deflicker=on,
        )

    def _export_changed(self) -> bool:
        """A setting is being changed: the last export's result no longer applies. Always True."""
        self.export_result = self.export_cleaned = self.clean_error = None
        return True

    def start_export(self) -> bool:
        """The primary key of the dialog (EXP-R3): run the export as the one heavy task (WF-R6),
        after the steps `export_check` lists, each as an ordinary step task, one at a time (see
        `_follow_chain`). False, with nothing written or started, when the dialog's key could not
        be pressed."""
        project, project_dir = self.project, self.project_dir
        if (
            self.scheduler is None
            or project is None
            or project_dir is None
            or project.workflow.status(1) is not Status.DONE
            or self.running is not None
            or self.browse_only
            or self.held is not None
            or self.damaged is not None
        ):
            return False
        output = build_export_output(project, self._export_dir())
        if export_blocker(
            project,
            output,
            ffmpeg=_ffmpeg_found(),
            lightcraft=self.lightcraft(),
            running=(),
            unusable=self.unusable(),
        ):
            return False
        rerun = export_rerun(project.workflow, project.export)
        if not self._keys_ready(rerun):  # shown in the dialog too: the workbench under it is inert
            if self.notice is not None:
                self.export_result = {"kind": "failed", "text": self.notice["text"]}
            return False
        self._export_output = output["path"]
        self.export_result = self.export_cleaned = self.clean_error = None
        if rerun:
            self._chain = {"position": 1, "total": len(rerun)}
            self._launch(self._step_job(rerun[0]))
        else:
            self._launch_export()
        return True

    def _render_frames(self) -> bool:
        """Whether `render/` holds anything to clean."""
        folder = None if self.project_dir is None else self.project_dir / "render"
        return folder is not None and folder.is_dir() and any(folder.iterdir())

    def clean_export_frames(self) -> bool:
        """EXP-R7: delete the intermediate frames (`render/`) after a successful export, once;
        False, with nothing changed, while a task runs or when the dialog is not showing a done
        result or there is nothing to clean."""
        if (
            self.running is not None
            or self.project_dir is None
            or self.browse_only
            or self.held is not None
            or self.damaged is not None
            or self.export_result is None
            or self.export_result["kind"] != "done"
            or self.export_cleaned is not None
            or not self._render_frames()
            or not self._ensure_lock()
        ):
            return False
        try:
            self.export_cleaned = clean_render(self.project_dir)
        except (guard.FootageWriteError, guard.GuardNotInitialisedError):
            raise
        except OSError:
            self.clean_error = t("export.clean_failed")
        if self.on_change is not None:
            self.on_change()
        return True

    def _export_clean(self) -> dict[str, Any] | None:
        """The clean key for the state: None unless a done result shows and `render/` has frames
        (or was just cleaned)."""
        if self.export_result is None or self.export_result["kind"] != "done":
            return None
        if self.export_cleaned is not None:
            return {"freed": self.export_cleaned}
        if self._render_frames():
            return {"freed": None, "error": self.clean_error}
        return None

    def _launch_export(self) -> None:
        """Submit step 7 for the output path chosen at the start."""
        project, project_dir = self.project, self.project_dir
        assert project is not None and project_dir is not None
        job = replace(
            self._step_job(7),
            output=Path(self._export_output),
            deflicker=project.export.apply_deflicker,
        )
        self.export_run = {"phase": "render", "done": 0, "total": None, "remaining": None}
        self._launch(job)

    def _table_state(self) -> dict[str, Any]:
        """The cached table; built again only after `_table` was dropped by an input change."""
        if self._table is None:
            self._scope = None
            self._rev = next(_REVISIONS)
            threshold, scores = 0.0, self.scores
            if self.project is not None:
                threshold, workflow = self.project.deflicker.threshold, self.project.workflow
                if workflow.status(6) is Status.DONE and not workflow.is_stale(6):
                    scores = self.corrected  # the film is made with step 6's tables (VIS-R8)
            self._table = build_table(
                self._base, self.rendered, scores, self.frame_numbers, threshold
            )
        return self._table

    def _scope_state(self, table: dict[str, Any]) -> dict[str, Any]:
        """The cached curve screen value; built again together with the table."""
        if self._scope is None:
            self._scope = build_scope(
                self.project,
                self._base,
                table["over"],
                self.rendered,
                self.deflick,
                self.colors,
                self._front(),
            )
        return self._scope

    def _keyframe_frames(self) -> list[int]:
        if self._base is None:
            return []
        return [frame for frame, key in zip(self._base.frames, self._base.key, strict=True) if key]
