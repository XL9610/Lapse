"""The complete UI state as plain JSON data (UI-R1, UI-AC9). No Qt, no disk, no clock.

`build_state` turns the open project (or `None`), the LightCraft configuration and the steps with
a running task into one dict that `json.dumps` accepts. `state_json` serialises it with sorted keys
and no ASCII escaping, so equal inputs give byte-identical text. The stale rules stay in
`lapse.core.workflow`; this module only maps them to the UI-R2 words.

Step states, in order of precedence: a step with a running task is 运行中; steps 3, 4 and 5 are
未配置 while LightCraft is not configured (`detail` names the missing variables, e.g.
"LAPSE_LIGHTCRAFT_CLI、LAPSE_LIGHTCRAFT_APP"); a cancelled one is 未完成; otherwise the workflow
decides: stale 过期
(`detail` is the reasons in Chinese joined by "、", e.g. "关键帧有改动"; a finished step whose
earlier step was cancelled back to 可用 reads "<步骤名>没有跑完", and step 7, once exported, names
the earliest of steps 4 to 6 that is "<步骤名>已过期", "没有跑完" or "重跑过"), not needed
不需要, done 已完成, anything else 可用. A running step also has `progress`, its percent or None.
With no project open the workflow is an empty `Workflow()`, so step 1, 2, 6 and 7 are 可用 and
steps 3 to 5 are 可用 or 未配置 by the same rules.

Step 7 has `rerun_text` (WF-R4), None when steps 4, 5 (and 6 while 套用 is on) are done and not
stale, else e.g. "重跑读回并过渡、视觉预览，然后导出": step names, no numbers. Its execute key has
the action "open_export" (the export dialog, `project.export`, see `build_export_dialog`).

Notice (UI-R11): `notice` is `{"title", "text"}`, a short title and one sentence, or None; it may
also carry `action` = `{"label", "key"}` (`key` is the slot it calls: `repair` for a damaged
project, `open_releases` with `quiet`: true for a newer Lapse, UI-R27), which the page draws as one
key beside 关闭. `quiet` takes the orange of the key and the amber of the notice away.
`build_state` emits `action` and `quiet` only when present.

Browse-only (PRJ-R9, UI-R20 item 9): `project.browse_only` is true when the session found the
photo folder cannot be written (`Session.browse_only`), else false. Then steps 2 to 7 read 还不能做
(`dim`, `blocked` 1, an execute key that cannot be pressed) and say
"这个文件夹不能写入，只能浏览" in their display, tip (`tip_alert`) and execute tip; step 1 keeps
its words (已完成 once metered in memory); `project.keys` gives the same reason with both keys
off; the browse source is named 快速预览 and is always 正常; `status_line` is
"只能浏览 · 结果不会保存". The notice itself comes from the session.

Held (PRJ-R7, UI-R11): `project.held` is None, or `{"opener": <display name>, "pid": N}` when
another live process uses the folder (`build_state(held=(pid, name))`). It is shown read-only like a
restored folder (the same source labels), steps 2 to 7 read 还不能做 with `held_reason`, their
execute keys, `project.keys` and the range choice cannot be pressed, and `status_line` is
`held_line`. The holder's name is built in the session; `ui`, `cli` and `mcp` never reach a text.

Damaged (PRJ-R11, #238): `project.damaged` is None, or `{"items": [message, ...]}` when
`project.json` holds invalid values (`build_state(damaged=[...])`, the messages). The folder is
shown read-only from the footage, `cache/` and the frames table; no checked value of the project is
shown (caption without a clip range, no export settings, a dim clock), steps 1 to 7 read 还不能做
with `DAMAGED_REASON`, `project.keys` gives the same reason and `status_line` is `DAMAGED_LINE`.

Tip text (UI-R12) is state too, so the page computes nothing. A tip is two lines joined by "\n":
what the thing is, then its current state; a flag says when that state needs action (the page
shows the second line amber). Each step has `tip` (the whole status label for 过期 and 未配置, so a
truncated label can be read in full) and `tip_alert`, the execute key `execute.tip` and
`execute.tip_alert`. The top-level `tips` has the groups `columns`, `legend`, `transport`,
`sources` and `controls`, each key `{"text", "alert"}`. The top-level `tools` has the two lamps of
the top bar (UI-R13): `{"lightcraft": {"on", "label", "tip", "tip_alert"}, "ffmpeg": {...}}`, and
`status_line` the one-sentence status line (UI-R23). `lang` is the interface language and
`strings` the page's own words, id to text (`web.*`, `column.*`, `source.name.*`; `{name}` is
filled by the page).

The key frame keys (KF-R2): `project.keys` is `{add, remove, reason}` from `Session.key_state`,
whether 加关键帧 and 移除 and the shortcuts 1 and 0 can be pressed on the cursor frame; `reason` is
the second line of their tips.

Process keys (UI-R2): each step carries `state` (the seven words 可用, 运行中, 已完成, 过期, 未完成,
不需要, 未配置), `lamp` ("green", "amber", "white" or "off"), `small` (the key's small line) and
`small_amber`; step 2 has the amber lamp when nothing runs, step 1 is done and it has no key
frames and was never recorded. A running step comes first, then 未配置, then 未完成 (a step in
`cancelled`, the percent when it was cancelled or `(done, total)` for step 1, or a step that
completed before (`workflow.runs`), which survives reopening; only while its status is not done, so
a done step 3 stays 已完成), then the workflow words. `suggested` is the amber 建议 of a 可用 step 6
(VIS-R4). `blocked` is the number N of the first earlier step that never completed (还不能做:
step 2 to 4 need step 1, step 5 steps 1 and 4, step 6 step 5 (so 1 and 4 too), step 7 step 1;
only whether a step ever completed counts, never whether it is stale; while step 1 runs steps
2 to 7 are blocked by 1) or None; a blocked key is dimmed, has no lamp and no small line. With no
project open (待机, UI-R13) all seven keys read as 还不能做: `dim`, no lamp, no small line, and
step 1 is the pressed one; with a project open an 未配置 step shows 未配置 and the variables
instead (its `blocked` still holds N). `dim` is true for 还不能做, 未配置 and 待机.

Step display and execute key (UI-R15): `display` is `{"title", "text", "tone", "bar", "parameters"}`
for the selected step ("编号 名称", the one-line status with its reason or the scan result, the
tone "plain", "muted" or "amber", the progress bar `{"percent", "text"}` of a running step or
None, and the parameters of steps 4 and 6). `execute` is `{"label", "sub", "enabled", "style",
"action", "tip"}` per the UI-R15 table: style "orange" (the one key to press now, never a
disabled one) or "plain", action "run", "cancel", "open_export" (step 7) or None. A parameter
(UI-R8, UI-R9) is `{"key",
"label", "text", "value", "minus", "plus"}`: `minus` and `plus` are the values the - and + keys
send (5% for strengths, 0.005 for the threshold, one frame for the radius, the toggle for smooth
exposure), clamped to the range, so at an end they equal the current value. Steps 4 and 6 list
none while running, unconfigured or blocked.

Advice (UI-R19, VIS-R4): `scores` are the VIS-R3 scores of the clip-range frames, None when
unknown. With step 5 done and a step 6 that is 可用 or 不需要, `lapse.core.visual.flagged` against
the project's threshold decides: any frame over gives state 可用 and `advice` `{"text", "frames"}`
(the `position` values of `frames.csv` via `frame_numbers`; none while step 5 is stale or
without them), none gives 不需要. 建议 is not a seventh state: the step stays 可用 and
`advice` (None for every other step) is `suggested`: the amber lamp and small line of the key. The
step display then reads "建议 · N 帧超过阈值" and the execute key gives it as the reason; with
scores known the step 6 display also lists "最高分 x.xxxx". With step 6 done and current it lists
"最高分 0.073 → 0.019", the top before and after (`corrected`, VIS-R8), and says so when the second
is not lower; without `corrected` it names no score.

The per-frame table (UI-R3, UI-R14, UI-R17): `project.table` is `{"columns", "rows", "frames",
"cells", "marks", "inside", "over"}`, always present (`rows` 0 with no project or before step 1
wrote `cache/frames.csv`). `columns` are the 12 `{"key", "name"}` entries of UI-R3 in order. It is
column-major so 2000 frames stay small: `frames` are the absolute frame numbers of all frames of the
cached sequence in file order (not only the clip range), `cells[key]` one display string per row
for every column but `flags` (index "0017", time "HH:MM:SS", shutter "1/250" or "0.5s", aperture
"f/8", ISO, key "◆" or "", brightness and correction signed "+0.12", rendered "0.00", score
"0.0000"), `marks[i]` the flags of row i ("乱帧?", "断档" on the frame after a gap, "补值" where the
brightness or the camera exposure is missing; empty until step 1 is done, when detection has
finished, SEQ-R7), `inside[i]` whether row i is in the clip range and `over` the row indices whose
score is over the threshold (the `flagged` rule of the advice). A cell with no value is None, shown
as "·". Rows come from `build_table`, which `Session` calls with what it read from disk, once per
input change, never per push.

The curve screen (UI-R4): `project.scope` is built by `build_scope`, column-major like the table,
with one entry per cached frame in table order (index i matches `table.frames[i]`): `raw` (the
table's brightness), `target` (brightness plus correction, the smoothed target), `rendered` and
`deflick` (EV values, None where missing or not finite; `deflick` is None for every frame unless
step 6 is done and not stale), `color` (`[r, g, b]` or None without a browse image) and `time` (the
ISO capture time or None). `target_dashed` is true while the level switch is off,
`rendered_dashed` while step 5 is stale, `over` the rows over the deflicker threshold (only while
step 6 has not run) and `suspect` the rows flagged 乱帧? or 断档. With no project or before step 1
wrote its cache every list is empty. `Session` measures the colours and the deflickered brightness
once, in the background task of the rendered brightness, and `build_scope` only arranges them.

The monitor (UI-R5, UI-R22): with a project open `project.sources` lists the three picture sources
`browse`, `visual` and `deflick` as `{"id", "name", "state", "current"}` (state 正常, 过期 or 未生成
for the cursor's frame; while step 5 is not done, step 4 is and some key frame of the clip range
has an image in `preview/`, 视觉预览 reads 只有关键帧, or 过期 while step 4 is stale, for the whole
project: `MonitorInput.key_images`) and `project.monitor` is what the black screen shows for the
current frame of the chosen source: `source` (its name), `frame` ("帧 NNNN"), `shutter`,
`aperture`, `iso` and
`exposure` (the table's display strings, "--" where missing), `image` (a URL, or None), `aspect`
and `size` (of the photo), `stale` (the source is 过期), `output` ("16:9 输出", "9:16 输出", ...)
with `crop` (`{"x0", "x1", "y0", "y1"}` as fractions of the photo, `crop.crop_rect`) when the
photo's ratio differs from the export's, and, without an image, `missing` ("未生成") with one
`reason` line (never another source's image). For 视觉预览 while step 5 is not done only the key
frames of the clip range have an image, and a frame without one reads 未生成 with
"这一帧还没有预览图。执行“视觉预览”会渲染整段画面。" (`NO_KEY_PREVIEW_REASON`). `Session` finds
the files and passes a `MonitorInput`; this module only decides.
`project.readout` has the dot-matrix `clock`, the film time "MM:SS:FF" at the export fps
(`film_clock`; 00:00:00 on the clip range's first frame, the table's first frame without a range),
"--:--:--" with `clock_dim` true outside the range or with nothing to count from (`clock_is_dim`;
both are provisional owner choices), `frame` ("帧 0017 / 1061"), `exposure` ("曝光 1/100 · f/8 ·
ISO 100"), `shoot` ("拍摄 17:02:07", the frame's capture time, "拍摄 --" without one) and their
values without the label. `project.play` is `{"playing", "fps", "fps_choices", "can_set"}`: `fps`
is the project's `export.fps` and `can_set` is false when a rate change is refused (held, damaged,
browse-only, a step running); the tip then names the reason. `play_start`,
`play_step` and `step_frame` are the stepping rules (frame numbers in table order, no frame
skipped); the timer that calls them lives in the window. `project.rev` changes when the table and
scope were rebuilt.

The export dialog (EXP-R2, EXP-AC9): `project.export` is built by `build_export_dialog` from the
settings, the workflow and `project.export_output`: `open` (`Session.export_open`), `title`, the
choices `size`, `aspect`, `fps`, `crf`, `engine` (each with its value, its options and the texts
beside them), `position` (`value`, its text and a hint; `image` and its `aspect`: the picture the
film is made from, whatever source the monitor shows; `crop` as in `project.monitor`, None when
there is no frame to move; `missing` instead of a picture), `replaces` (a line when the output file
exists),
`deflicker` (`on`, `enabled`, `reason`), `footer`, `condition` (`{title, text, tone}`), `primary`
(`{label, enabled, reason}`), `cancel` (`{label, enabled, action, step}`, the footer's left key,
`step` the argument of `cancel_step`), `run` (None, or `{bar: {percent, text}, stopping}` while the
export runs: its steps before it, one at a time, then step 7; the condition shows the step and
its place in the chain, or the phase and its numbers), `result` (None, or
`{kind: done|failed|cancelled}`; the condition then shows how it ended, and which step a chain
stopped at), `clean` (None, or `{kind: offer|cleaned, label, enabled, text}`, `text` why a clean
stopped: the 清理中间帧 key after a done export, then the freed size), `locked` (true while it
runs, from the first step to the end: every setting is disabled and the dialog cannot be closed)
and `tips` (`{text, alert}` for every key). The page only draws it.

Clip range (UI-R24): the top-level `range` is
`{can_edit, reason, min_frames, fps, keyframe_outside}` (`Session.range_edit_state`: whether the
window may set the range, and why not; the fewest frames; the export rate; the key frames out of
the range, which the page draws `◇`, also in the key column of the table). With step 1 done and a
range, step 1's `display` carries `range` (`{first, last, frames, seconds, fps, text, undecided}`,
the line "273 帧 · 成片 9.1 秒" the page shows when step 1 is selected; the two frame numbers are
the parameters') and `scan` (the scan result, the range line's tip). While the suggestion is
pending (`undecided`, the keys 采用建议范围 / 保留全部 are offered) the page keeps showing `text`,
the scan result, and the parameters still follow a drag; `text` is never changed. With `can_edit`
it also lists the parameters `range_in` and `range_out` (text `NNNN`, - and + one frame, the range
staying 2 frames or more). The key "keep all" (`display.choice`) is offered while the choice is
pending, and once the range was cut by hand (the execute key then reads "back to suggested"); when
the suggestion is all frames only "keep all" is offered. Step 2 counts only the key frames inside
the range and adds "范围外 M 个"; with none inside it reads like no key frames (UI-R15).

Reference region and transition (UI-R25): the top-level `region` is `Session.region_state`
(`region_view`): `{can_edit, reason, active, current, clear, needs_remeter, note}` and the texts of
the 参考区域 key, its 清除 key and their tips. `can_edit` is false, with the `reason`, while step 1
is not done, a task runs, the folder is browse-only, held or damaged; `active` is the selection
mode, `current` the stored region (x0, y0, x1, y1) or null, `clear` whether 清除 shows (selection
mode with a region), `needs_remeter` whether the notice 需要重新测光 is up, `note` the known-limit
line at the monitor's lower left (selection mode with a region). Step 4's parameters end with
`curve` (text 直线 or 平滑, value `linear` or `smooth`, - and + both give the other one) with
`enabled` and `tip`: not pressable, with the reason in the tip, when `region.can_edit` is false.

What is sent (UI-R1, UI-R7): `state_payload` gives the complete state text, or, while the folder and
`project.rev` are the same as in the state the page holds, a patch `{"patch": node}` of only what
changed, so a progress tick or a played frame sends the percent or the cursor and not the curves,
the colour bar or the table rows. `apply_patch` (and the page's merge, the same rules) turns the
held state and the patch into exactly the state `build_state` made.
"""

import json
import math
import os
import stat
from bisect import bisect_left, bisect_right
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Any

from lapse.core.crop import ASPECTS, crop_rect, cropped_in_lightcraft, film_aspect, film_size
from lapse.core.export_settings import CRF_HIGH_QUALITY, CRF_LOW_QUALITY
from lapse.core.frames import natural_key
from lapse.core.grading import GradeChange, grade_summary
from lapse.core.project import DeflickerSettings, ExportSettings, LevelSettings, Project
from lapse.core.visual import flagged
from lapse.core.workflow import Change, Status, Workflow, export_check
from lapse.env import load_env_local, setting
from lapse.export import check_output, default_file_name
from lapse.i18n import language, t, texts, tn
from lapse.lightcraft import LightCraftConfig
from lapse.lock import UNKNOWN_PID


def step_name(step: int) -> str:
    """The display name of UI step ``step`` (1 to 7)."""
    return t(f"step.name.{step}")


def state_word(code: str) -> str:
    """The display word of a step state code (`STATE_CODES`, or `blocked`)."""
    return t(f"state.{code}")


def _list(items: Iterable[str]) -> str:
    return t("state.list_sep").join(items)


def _steps_list(items: Iterable[str]) -> str:
    """Step numbers or names for a sentence: `4`, `4 and 5`, `4, 5 and 6` (zh: `4、5、6`)."""
    items = list(items)
    if len(items) < 2:
        return "".join(items)
    return t("state.list_sep").join(items[:-1]) + t("state.list_last_sep") + items[-1]


# The headless steps a UI step runs (UI-R15): step 4 is headless steps 3 and 4.
HEADLESS_STEPS = {1: (1, 1), 4: (3, 4), 5: (5, 5), 6: (6, 6)}
LIGHTCRAFT_STEPS = frozenset({3, 4, 5})
NEEDS = {2: (1,), 3: (1,), 4: (1,), 5: (1, 4), 6: (1, 4, 5), 7: (1,)}
MIN_CLIP_FRAMES = 2  # the fewest frames a clip range may keep (UI-R24)
STRENGTH_STEP = 5
THRESHOLD_STEP = 0.005
THRESHOLD_RANGE = (0.005, 0.2)
RADIUS_RANGE = (1, 15)
# The step state codes; the state JSON keeps the display word in `state` and the code in
# `state_code`. `blocked` is a step that cannot run yet; it is not one of the seven.
STATE_CODES = ("available", "running", "done", "stale", "cancelled", "not_needed", "not_configured")
ACTION_STATES = ("stale", "cancelled", "not_configured")
SOURCE_STATES = ("normal", "stale", "not_made", "keyframes_only", "quick")
TIP_KEYS = {
    "columns": (
        "index",
        "file",
        "time",
        "shutter",
        "aperture",
        "iso",
        "key",
        "raw",
        "correction",
        "rendered",
        "score",
        "flags",
    ),
    "legend": ("raw", "target", "rendered", "deflick", "keys", "suspect", "range"),
    "transport": ("previous", "play", "next", "speed", "add_key", "remove_key"),
    "sources": ("browse", "visual", "deflick"),
    "controls": (
        "close_notice",
        "repair",
        "open_releases",
        "diagnostics",
        "decrease",
        "increase",
        "keyframe",
    ),
}
COLUMNS = (
    "index",
    "file",
    "time",
    "shutter",
    "aperture",
    "iso",
    "key",
    "raw",
    "correction",
    "rendered",
    "score",
    "flags",
)
SOURCES = ("browse", "visual", "deflick")
SOURCE_IDS = SOURCES
FPS_CHOICES = (24, 25, 30)


def stale_reason(cause: Change) -> str:
    return t(f"stale.{cause.value}")


def source_word(code: str) -> str:
    """The display word of a picture source's state (`SOURCE_STATES`)."""
    return state_word("stale") if code == "stale" else t(f"source.state.{code}")


def browse_only_reason() -> str:
    return t("state.browse_only_reason")


def browse_only_line() -> str:
    return t("state.browse_only_line")


def damaged_reason() -> str:
    return t("state.damaged_reason")


def damaged_line() -> str:
    return t("state.damaged_line")


def held_reason(opener: str, pid: int) -> str:
    """PRJ-R7, UI-R11: a live other process holds the folder; ``opener`` is its display name."""
    if pid == UNKNOWN_PID:
        return t("state.held_unknown_reason")
    return t("state.held_reason", opener=opener, pid=pid)


def held_line(opener: str, pid: int) -> str:
    if pid == UNKNOWN_PID:
        return t("state.held_unknown_line")
    return t("state.held_line", opener=opener)


def __getattr__(name: str) -> Any:
    """The text constants tests import, for the language in use when they are read."""
    if name == "STATES":
        return tuple(state_word(code) for code in STATE_CODES)
    if name == "STEP_NAMES":
        return tuple(step_name(n) for n in range(1, 8))
    if name == "STALE_REASONS":
        return {cause: stale_reason(cause) for cause in Change}
    if name == "BROWSE_ONLY_REASON":
        return browse_only_reason()
    if name == "DAMAGED_REASON":
        return damaged_reason()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def about(step: int) -> str:
    """What step ``step`` does (the first line of its tip)."""
    return t(f"step.about.{step}")


def execute_about() -> str:
    """The first line of the execute key's tip."""
    return t("execute.about")


def _step_state(
    workflow: Workflow,
    step: int,
    lightcraft: LightCraftConfig,
    running: Collection[int],
    cancelled: Mapping[int, Any],
    changed: Sequence[str] = (),
    unusable: str = "",
) -> tuple[str, str]:
    """The state code (`STATE_CODES`) of a step and its detail text. ``unusable`` is the sentence
    of a LightCraft older than the supported one: its steps are as when it is not set up
    (LC-R1 case 3)."""
    if step in running:
        return "running", ""
    if step in LIGHTCRAFT_STEPS and unusable and lightcraft.configured:
        return "not_configured", unusable
    if step in LIGHTCRAFT_STEPS and not lightcraft.configured:
        return "not_configured", _list(lightcraft.missing)
    if workflow.status(step) is Status.NOT_DONE and (
        step in cancelled or workflow.runs.get(step, 0) > 0
    ):
        return "cancelled", t("state.detail_unfinished")
    if workflow.is_stale(step):
        return "stale", _list(_why_stale(workflow, step, changed))
    if workflow.status(step) is Status.NOT_NEEDED:
        return "not_needed", ""
    if workflow.status(step) is Status.DONE:
        return "done", ""
    return "available", ""


def _why_stale(workflow: Workflow, step: int, changed: Sequence[str] = ()) -> list[str]:
    """Every reason a stale step is stale, each once."""
    reasons = _stale_reasons(workflow, step, changed)
    export = workflow.export_cause() if step == 7 else None
    if export is not None:
        reasons.append(t(f"step.cause.{export[1]}", name=step_name(export[0])))
    return list(dict.fromkeys(reasons))


def _blocker(
    workflow: Workflow, step: int, step_one_running: bool, has_keys: bool = True
) -> int | None:
    """UI-R2 blocked: the first earlier step that never completed, None when step can run.
    Steps 3 and 4 also need key frames or a recorded step 2 (WF-R6a)."""
    if step == 1:
        return None
    if step_one_running:
        return 1
    found = next((n for n in NEEDS[step] if not workflow.ever_done(n)), None)
    if (
        found is None
        and step in (3, 4)
        and not (has_keys or workflow.ever_done(2) or workflow.ever_done(step))
    ):
        return 2
    return found


def export_rerun(workflow: Workflow, settings: ExportSettings) -> tuple[int, ...]:
    """WF-R4: the steps to re-run before export. None with the fallback engine (EXP-R8), which
    reads no keyframe, grading, preview or deflicker result."""
    if settings.engine == "fallback":
        return ()
    return export_check(workflow, settings.apply_deflicker).rerun


def _rerun_text(workflow: Workflow, rerun: tuple[int, ...]) -> str | None:
    """WF-R4: the steps to run before export by name, or None when nothing is needed."""
    if not rerun:
        return None
    names = _steps_list(step_name(s) for s in rerun)
    return t(f"state.{workflow.run_word(rerun)}_text", names=names)


def _readback(step: int, state: str, changes: list[GradeChange] | None, *, short: bool) -> str:
    """The step 4 read-back line (LC-AC6): the full summary for the tip, only the count of changed
    key frames for the display (the strip is narrow); empty outside a plain state."""
    if step != 4 or changes is None or state not in ("done", "available"):
        return ""
    if not short:
        return t("state.readback", summary=grade_summary(changes))
    return tn("state.readback_short", len(changes)) if changes else t("state.readback_none")


def _running_word(percent: int | None) -> str:
    return state_word("running") if percent is None else t("state.running_percent", percent=percent)


def _tip(
    step: int,
    state: str,
    detail: str,
    percent: int | None,
    *,
    no_project: bool,
    advice: dict[str, Any] | None = None,
    blocker: int | None = None,
    readback: str = "",
) -> str:
    """The step's tip: what it does, then why it is in this state (UI-R12)."""
    if no_project and step == 1:
        why = t("tip.why.no_folder")
    elif blocker is not None:
        why = t("tip.why.blocked", step=blocker, name=step_name(blocker))
    elif state == "running":
        why = _running_word(percent)
    elif readback:
        why = readback
    elif state == "done":
        why = state_word(state)
    elif advice is not None:
        why = tn("tip.why.advice", len(advice["frames"]))
    elif state == "available":
        why = t("tip.why.can_run")
    elif state == "not_needed":
        why = t("tip.why.not_needed", why=not_needed_why(step))
    elif state == "cancelled":
        why = detail
    else:
        why = f"{state_word(state)} · {detail}"
    return f"{about(step)}\n{why}"


def not_needed_why(step: int) -> str:
    return t("state.none_over") if step == 6 else t("state.nothing_to_do")


def _needs_action(state: str, advice: Any, blocker: int | None, no_project: bool) -> bool:
    """UI-R12: the tip's state line is amber when the key is stale, unconfigured, unfinished,
    advised or cannot be used yet."""
    return no_project or blocker is not None or advice is not None or state in ACTION_STATES


def _phrase(entry: Mapping[str, Any]) -> tuple[str, bool]:
    """A step's state as the second tip line of the things that depend on it, and whether it needs
    action."""
    n, state = entry["step"], entry["state_code"]
    if state == "done":
        return t("phrase.done", step=n), False
    if state == "stale":
        return t("phrase.stale", step=n), True
    if state == "not_configured":
        return t("phrase.not_configured", step=n), True
    if state == "running":
        return t("phrase.running", step=n), False
    if state == "not_needed":
        return t("phrase.not_needed", step=n), False
    if entry["blocked"] is not None:
        return t("phrase.blocked", step=n), True
    return t("phrase.not_run", step=n), n != 6 or entry["suggested"]


def _key_tip(keys: Mapping[str, Any], which: str) -> tuple[str, bool]:
    """The second tip line of a key frame key: why it cannot be pressed, else the cursor frame."""
    if keys["reason"] is None:
        return t("tip.key.no_change"), True
    # a missing table or a running step is something the user can fix; "already / not a key" is not
    needs_action = not keys["add"] and not keys["remove"]
    return keys["reason"], needs_action


def _speed_reason(
    running: Collection[int],
    browse_only: bool,
    held: tuple[int, str] | None,
    damaged: Sequence[str] | None,
) -> str | None:
    """UI-R22: why the play row's rate keys cannot be pressed, or None when they can."""
    if held is not None:
        return t("speed.held", opener=held[1])
    if damaged is not None:
        return damaged_reason()
    if browse_only:
        return state_word("browse_only")
    if running:
        return t("speed.running", step=min(running))
    return None


def _fixed_tips(
    steps: Sequence[Mapping[str, Any]],
    info: Mapping[str, Any] | None,
    speed_reason: str | None = None,
    outside_keys: int = 0,
) -> dict[str, dict[str, dict[str, Any]]]:
    """The fixed tips (UI-R12), each `{"text", "alert"}`: `text` is two lines, the `TIPS` text and
    the state of the open project, `alert` is true when that state needs action."""
    none = (t("tip.state.no_project"), True)
    if info is None:
        have = raw = target = rendered = score = keys = suspect = clip = marks = correction = none
        transport_state = {key: none for key in TIP_KEYS["transport"]}
        source_state = {key: none for key in SOURCE_IDS}
    else:
        table, scope, play = info["table"], info["scope"], info["play"]
        rows = table["rows"]
        have = (tn("tip.state.frames", rows), False) if rows else (t("tip.state.no_data"), True)
        raw = (t("tip.state.metered"), False) if rows else have
        advice = steps[5]["advice"]
        score = _phrase(steps[4])
        if steps[4]["state_code"] == "done":
            score = (
                (tn("tip.state.over_threshold", len(advice["frames"])), True)
                if advice
                else (t("state.none_over"), False)
            )
        count = len(info["keyframe_frames"]) - outside_keys
        keys = (
            (tn("tip.state.keyframes", count), False)
            if count
            else (t("tip.state.no_keyframes"), False)
        )
        marked = sum(1 for m in table["marks"] if m)
        marks = (
            (tn("tip.state.marked", marked), False) if marked else (t("tip.state.no_marks"), False)
        )
        correction = _phrase(steps[3])
        rendered = _phrase(steps[4])
        target = (
            (t("tip.state.smooth_off"), False)
            if scope["target_dashed"]
            else (t("tip.state.smooth_on"), False)
        )
        suspect = (
            (tn("tip.state.suspect", len(scope["suspect"])), False)
            if scope["suspect"]
            else (t("tip.state.no_suspect"), False)
        )
        clip_range = info["clip_range"]
        clip = (
            (
                t("tip.state.clip", first=f"{clip_range[0]:04d}", last=f"{clip_range[1]:04d}"),
                False,
            )
            if clip_range
            else (t("tip.state.no_clip"), False)
        )
        frame_text = (t("tip.state.current_frame", frame=f"{info['frame']:04d}"), False)
        transport_state = {
            "previous": frame_text,
            "next": frame_text,
            "play": (
                t("tip.state.playing") if play["playing"] else t("tip.state.paused"),
                False,
            ),
            "speed": (
                (t("tip.state.fps", fps=play["fps"]), False)
                if speed_reason is None
                else (speed_reason, True)
            ),
            "add_key": _key_tip(info["keys"], "add"),
            "remove_key": _key_tip(info["keys"], "remove"),
        }
        source_state = {
            s["id"]: (
                t("tip.state.source", state=s["state"]),
                s["state_code"] != "normal",
            )
            for s in info["sources"]
        }
    column_state = {
        "index": have,
        "file": have,
        "time": have,
        "shutter": have,
        "aperture": have,
        "iso": have,
        "key": keys,
        "raw": raw,
        "correction": correction,
        "rendered": rendered,
        "score": score,
        "flags": marks,
    }
    legend_state = {
        "raw": raw,
        "target": target,
        "rendered": rendered,
        "deflick": none if info is None else _phrase(steps[5]),
        "keys": keys,
        "suspect": suspect,
        "range": clip,
    }
    controls = {
        "close_notice": (t("tip.state.close_notice"), False),
        "repair": (t("tip.state.repair"), False),
        "open_releases": (t("tip.state.open_releases"), False),
        "diagnostics": (t("tip.state.diagnostics"), False),
        "decrease": (t("tip.state.parameters"), False),
        "increase": (t("tip.state.parameters"), False),
        "keyframe": (t("tip.state.keyframe"), False),
    }
    states = {
        "columns": column_state,
        "legend": legend_state,
        "transport": transport_state,
        "sources": source_state,
        "controls": controls,
    }
    return {
        group: {
            key: {
                "text": f"{t(f'tip.{group}.{key}')}\n{states[group][key][0]}",
                "alert": states[group][key][1],
            }
            for key in TIP_KEYS[group]
        }
        for group in TIP_KEYS
    }


def _percent_text(cancelled: Any) -> str:
    if cancelled is None:
        return ""
    if isinstance(cancelled, tuple):
        return f"{cancelled[0]} / {cancelled[1]}"
    return f"{cancelled}%"


def time_text(remaining: float | None) -> str:
    """The remaining time of the step display's figure: "estimating" until it is known."""
    if remaining is None:
        return t("time.estimating")
    if int(remaining + 0.5) < 60:
        return t("time.seconds", count=max(int(remaining + 0.5), 1))
    minutes = int(remaining / 60 + 0.5)
    if remaining < 3600 and minutes < 60:
        return t("time.minutes", count=minutes)
    hours, minutes = divmod(minutes, 60)
    if minutes:
        return t("time.hours_minutes", hours=hours, minutes=minutes)
    return t("time.hours", hours=hours)


def _small(
    step: int,
    state: str,
    percent: int | None,
    cancelled: Any,
    suggested: bool,
    no_project: bool,
    metering: tuple[int, int, float | None] | None = None,
) -> tuple[str, bool]:
    """The small line of a process key (UI-R2) and whether it is amber."""
    if state == "running" and step == 1 and metering is not None:
        return f"{metering[0]} / {metering[1]}", False
    if state == "running":
        return _running_word(percent), False
    if state == "cancelled":
        text = _percent_text(cancelled)
        return (state_word(state) + " " + text).strip(), True
    if suggested:
        return state_word("suggested"), True
    return state_word(state), state == "stale"


def _lamp(state: str, suggested: bool) -> str:
    if state == "running":
        return "white"
    if state == "done":
        return "green"
    if state in ("stale", "cancelled") or suggested:
        return "amber"
    return "off"


def _parameters(step: int, level: LevelSettings, deflicker: DeflickerSettings) -> list[dict]:
    """The parameters of steps 4 and 6 with the values their - and + keys send (UI-R8, UI-R9)."""

    def clamp(value: float, low: float, high: float) -> float:
        return min(max(value, low), high)

    def parameter(
        key: str, label: str, text: str, value: Any, minus: Any, plus: Any
    ) -> dict[str, Any]:
        return {
            "key": key,
            "label": label,
            "text": text,
            "value": value,
            "minus": minus,
            "plus": plus,
        }

    def strength(key: str, value: float) -> dict[str, Any]:
        return parameter(
            key,
            t("param.strength"),
            f"{value:g}%",
            value,
            clamp(value - STRENGTH_STEP, 0, 100),
            clamp(value + STRENGTH_STEP, 0, 100),
        )

    if step == 4:
        return [
            parameter(
                "level_enabled",
                t("param.smooth"),
                t("param.on") if level.enabled else t("param.off"),
                level.enabled,
                not level.enabled,
                not level.enabled,
            ),
            strength("level_strength", level.strength),
        ]
    if step == 6:
        threshold = deflicker.threshold
        radius = deflicker.radius
        return [
            parameter(
                "threshold",
                t("param.threshold"),
                f"{threshold:.3f}",
                threshold,
                round(clamp(threshold - THRESHOLD_STEP, THRESHOLD_RANGE[0], THRESHOLD_RANGE[1]), 3),
                round(clamp(threshold + THRESHOLD_STEP, THRESHOLD_RANGE[0], THRESHOLD_RANGE[1]), 3),
            ),
            parameter(
                "radius",
                t("param.radius"),
                tn("param.radius_value", radius),
                radius,
                int(clamp(radius - 1, RADIUS_RANGE[0], RADIUS_RANGE[1])),
                int(clamp(radius + 1, RADIUS_RANGE[0], RADIUS_RANGE[1])),
            ),
            strength("strength", deflicker.strength),
        ]
    return []


def _range_parameters(clip: tuple[int, int], frame_count: int) -> list[dict]:
    """Step 1's parameters (UI-R24 item 3): the in-point and the out-point with the values their
    - and + keys send, one frame each way, the range staying 2 frames or more."""
    first, last = clip

    def parameter(key: str, label: str, value: int, minus: int, plus: int) -> dict[str, Any]:
        return {
            "key": key,
            "label": label,
            "text": f"{value:04d}",
            "value": value,
            "minus": minus,
            "plus": plus,
        }

    return [
        parameter(
            "range_in",
            t("param.range_in"),
            first,
            max(first - 1, 0),
            min(first + 1, last - MIN_CLIP_FRAMES + 1),
        ),
        parameter(
            "range_out",
            t("param.range_out"),
            last,
            max(last - 1, first + MIN_CLIP_FRAMES - 1),
            min(last + 1, frame_count - 1),
        ),
    ]


def _range_line(project: Project, frame_count: int) -> dict[str, Any]:
    """Step 1's display once done (UI-R24 item 4): the clip range, its frames and the length of the
    film at the export rate, to one decimal (half up, as the page rounds a live drag)."""
    first, last = project.clip_range
    frames = last - first + 1
    fps = project.export.fps
    seconds = math.floor(frames / fps * 10 + 0.5) / 10
    return {
        "first": first,
        "last": last,
        "frames": frames,
        "seconds": seconds,
        "fps": fps,
        "text": t(
            "range.display",
            frames=tn("range.frames", frames),
            seconds=f"{seconds:.1f}",
        ),
    }


def region_view(
    can_edit: bool,
    reason: str | None,
    active: bool,
    current: Sequence[float] | None,
    needs_remeter: bool,
) -> dict[str, Any]:
    """The top-level `region` (UI-R25): whether the key can be pressed and why not, the selection
    mode, the stored region, whether 清除 shows, the 需要重新测光 notice, the known limit line at
    the monitor's lower left (selection mode with a region) and the texts of the keys and tips."""
    state = t("region.set") if current is not None else t("region.whole")
    return {
        "can_edit": can_edit,
        "reason": reason,
        "active": active,
        "current": None if current is None else list(current),
        "clear": active and current is not None,
        "needs_remeter": needs_remeter,
        "note": t("region.limit") if active and current is not None else None,
        "label": t("region.key"),
        "small": state,
        "clear_label": t("region.clear"),
        "tip": f"{t('region.tip')}\n{t('region.limit') if reason is None else reason}",
        "tip_alert": reason is not None,
        "clear_tip": t("region.clear_tip"),
        "remeter_tip": t("region.remeter_tip"),
    }


def _curve_parameter(curve: str, edit: Mapping[str, Any]) -> dict[str, Any]:
    """Step 4's third parameter, the transition (UI-R25 item 5, TR-R9): - and + both switch to the
    other of 直线 and 平滑. `enabled` and `tip` say whether it can be pressed and, if not, why."""
    other = "smooth" if curve == "linear" else "linear"
    reason = edit["reason"]
    shown = t(f"param.curve_{curve}")
    return {
        "key": "curve",
        "label": t("param.curve"),
        "text": shown,
        "value": curve,
        "minus": other,
        "plus": other,
        "enabled": bool(edit["can_edit"]),
        "tip": f"{t('param.curve_tip')}\n{shown if reason is None else reason}",
        "tip_alert": reason is not None,
    }


def _parameter_tips(display: dict[str, Any], reason: str | None) -> None:
    """UI-R12 for the parameters of a step display: every one gets a tip, what it does and what
    more or less of it means, then its value. With ``reason`` (a task runs, so `Session` refuses
    the change) they are all disabled and the display's `locked` is the reason, which the page
    shows as the second line of their tips; else `locked` is None. The reason is said once a
    display, not once a parameter: the state sent when a task starts stays small."""
    display["locked"] = reason if display["parameters"] else None
    for p in display["parameters"]:
        if "tip" not in p:  # the transition carries its own (UI-R25)
            p["tip"] = t(f"param.tip.{p['key']}") + f"\n{p['label']} {p['text']}"
            p["tip_alert"] = False
        p["enabled"] = reason is None and p.get("enabled", True)


def _detection_text(
    counts: tuple[int, int], frame_count: int, suggested: tuple[int, int] | None
) -> str:
    """Step 1's result once it is done (UI-R20 item 6): the gaps, the stray frames and the range."""
    gaps, stray = counts
    if gaps + stray == 0:
        return tn("scan.clean", frame_count)
    first, last = (0, frame_count - 1) if suggested is None else suggested
    return t("scan.detected", gaps=gaps, stray=stray, first=f"{first:04d}", last=f"{last:04d}")


def _scan_text(
    step: int,
    project: Project | None,
    frame_count: int | None,
    previews: int | None,
    scores,
    corrected,
    outside: int = 0,
) -> str:
    """What the selected step knows about its result: scan, keyframes, previews, top score.
    `outside` is the number of key frames out of the clip range, which do not count (KF-R3)."""
    keys = 0 if project is None else len(project.keyframes) - outside
    if step == 1 and frame_count is not None:
        return tn("scan.arw", frame_count)
    if step == 2:
        if not keys:
            return t("scan.no_keys") + (" · " + t("scan.outside", count=outside) if outside else "")
        return tn("scan.keys", keys) + (" · " + t("scan.outside", count=outside) if outside else "")
    if step == 3:
        return tn("scan.edit", keys)
    if step == 5 and previews is not None:
        return t("scan.no_previews") if not previews else tn("scan.previews", previews)
    if step == 6 and project is not None and scores:
        workflow = project.workflow
        if workflow.status(6) is not Status.DONE or workflow.is_stale(6):
            return t("scan.top_score", score=f"{max(scores):.4f}")
        if corrected:
            before, after = max(scores), max(corrected)
            key = "scan.top_change" if after < before else "scan.top_no_help"
            return t(key, before=f"{before:.3f}", after=f"{after:.3f}")
    return ""


def _display(
    step: int,
    state: str,
    detail: str,
    percent: int | None,
    cancelled: Any,
    advice: dict[str, Any] | None,
    blocker: int | None,
    scan: str,
    parameters: list[dict[str, Any]],
    readback: str = "",
    metering: tuple[int, int, float | None] | None = None,
    phase: str | None = None,
    stopped_phase: str | None = None,
    *,
    no_project: bool,
    unusable: bool = False,
) -> dict[str, Any]:
    title = f"{step} " + t(f"step.title.{step}")
    bar = None
    tone = "plain"
    if no_project and step == 1:
        title, text, tone = t("display.no_sequence"), t("display.no_sequence_hint"), "muted"
    elif state == "running" and step == 1 and metering is not None:
        done, total, remaining = metering
        text = t("display.metering")
        bar = {
            "percent": done * 100 // total if total else 0,
            "text": f"{done} / {total} · {time_text(remaining)}",
        }
    elif state == "running":
        text = phase or state_word("running")
        bar = {"percent": percent, "text": "" if percent is None else f"{percent}%"}
    elif blocker is not None:
        text, tone = t("display.blocked", step=blocker, name=step_name(blocker)), "muted"
    elif state == "not_configured":
        text, tone = t("display.not_configured", detail=detail), "amber"
        if unusable:  # it is set up, only too old: the sentence says what to do
            text = detail
    elif state == "cancelled" and step == 1 and isinstance(cancelled, tuple):
        text, tone = t("display.resume", done=cancelled[0], total=cancelled[1]), "amber"
    elif state == "cancelled":
        text = (state_word(state) + " " + _percent_text(cancelled)).strip()
        if stopped_phase is not None:
            text += " · " + t("display.stopped_at", phase=t(f"stage.short.{stopped_phase}"))
        tone = "amber"
    elif state == "stale":
        text, tone = f"{state_word(state)} · {detail}", "amber"
    elif advice is not None:
        text, tone = " · ".join(part for part in (advice["text"], scan) if part), "amber"
    else:
        text = " · ".join(part for part in (state_word(state), scan, readback) if part)
        if step == 2:
            text = scan
        tone = "muted"
    shown = [] if state in ("running", "not_configured") or blocker is not None else parameters
    return {
        "title": title,
        "text": text,
        "tone": tone,
        "bar": bar,
        "parameters": shown,
        "choice": None,
        "locked": None,
    }


def _execute(
    step: int,
    state: str,
    detail: str,
    ever_done: bool,
    advice: dict[str, Any] | None,
    blocker: int | None,
    metering: tuple[int, int, float | None] | None = None,
    *,
    no_project: bool,
    other: int | None = None,
) -> dict[str, Any]:
    """The execute key (UI-R15): the one action the selected step can do now; nothing starts while
    the step ``other`` runs."""
    label, sub, style, action = "—", "", "plain", None
    if no_project and step == 1:
        label = t("execute.waiting")
    elif state == "running":
        label, sub, action = (
            (t("execute.stop_metering"), t("execute.metered_kept"), "cancel")
            if step == 1
            else (
                t("execute.cancel"),
                t("execute.closes_lightcraft" if step == 3 else "execute.done_kept"),
                "cancel",
            )
        )
    elif blocker is not None or step == 2:
        pass
    elif state == "not_configured":
        label = state_word(state)
    elif state == "not_needed":
        label, sub = t("execute.not_needed"), not_needed_why(step)
    elif step == 7:
        label, action = t("execute.open_export"), "open_export"
        style = "orange" if state in ("available", "stale") and other is None else "plain"
    elif step == 3:
        label, action = t("execute.open_lightcraft"), "run"
        sub, style = (t("execute.edit_again"), "plain") if state == "done" else ("", "orange")
    elif state == "done" and step == 1:
        label = state_word(state)
    elif state == "done":
        label, sub, action = t("execute.rerun", step=step), t("execute.up_to_date"), "run"
    else:
        label = t("execute.rerun" if ever_done else "execute.run", step=step)
        sub = detail if advice is None else tn("execute.over", len(advice["frames"]))
        style, action = "orange", "run"
    if action == "run" and other is not None:
        sub, style, action = _wait_text(other), "plain", None
    enabled = action is not None
    if state == "running" and step == 1:
        kept = (
            t("execute.metered_will_keep")
            if not metering or not metering[0]
            else tn("execute.metered_will_keep_n", metering[0])
        )
        sub_tip = t("execute.resume_from_here", kept=kept)
        tip = f"{execute_about()}\n{label} · {sub_tip}"
    else:
        tip = execute_about() + "\n" + (f"{label} · {sub}" if sub else label)
    return {
        "label": label,
        "sub": sub,
        "enabled": enabled,
        "style": style,
        "action": action,
        "tip": tip,
        "tip_alert": _needs_action(state, advice, blocker, no_project),
    }


def _wait_text(step: int) -> str:
    """The execute key's small line while ``step`` runs: step 3 ends only when the user closes
    LightCraft, so the line says that."""
    return t("execute.wait.grading") if step == 3 else t("execute.wait.running", step=step)


def busy_text(kind: str, step: int) -> str:
    """Why ``kind`` (the start of the text id) is refused while ``step`` runs. Step 3 ends only when
    the user closes LightCraft, so waiting for it is no advice."""
    if step == 3:
        return t(f"{kind}.grading")
    return t(f"{kind}.running", step=step, name=step_name(step))


def _running_reason(running: Collection[int]) -> str:
    step = next(iter(running))
    return t("state.step_running", step=step, name=step_name(step))


def _range_keys(
    entry: dict[str, Any],
    project: Project,
    suggested: tuple[int, int] | None,
    frame_count: int | None,
    running: Collection[int],
    browse_only: bool,
    held: tuple[int, str] | None = None,
) -> None:
    """UI-R20 item 6 (SEQ-R11): step 1 done with a suggested range that is not all frames turns
    its execute key into the range choice, and its display gets the key "keep all" while the
    choice is pending. UI-R24 item 5: once the range was cut by hand (neither the suggested range
    nor all frames) the execute key reads "back to suggested" and the display keeps "keep all";
    with a suggested range that is all frames, only "keep all" is offered. Edits
    ``entry`` (step 1) in place; with no choice to make it stays done."""
    if suggested is None or not frame_count:
        return
    everything = (0, frame_count - 1)
    only_all = suggested == everything
    if only_all and project.clip_range in (None, everything):
        return

    def span(frames: tuple[int, int]) -> str:
        return f"{frames[0]:04d}–{frames[1]:04d}"

    def sub(frames: tuple[int, int]) -> str:
        return f"{span(frames)} · " + tn("range.frames", frames[1] - frames[0] + 1)

    current = project.clip_range
    pending = not project.range_chosen
    if pending:
        label, target, action = t("range.adopt"), suggested, "adopt_range"
    elif current == suggested:
        label, target, action = t("range.keep_all_now"), everything, "keep_all"
    else:
        label, target, action = t("range.back_to_suggested"), suggested, "adopt_range"
    reason = None
    if browse_only:
        reason = browse_only_reason()
    elif held is not None:
        reason = held_reason(held[1], held[0])
    elif running:
        reason = _running_reason(running)

    def tip(label: str, target: tuple[int, int], about: str) -> str:
        if reason is not None:
            state = reason
        else:
            frames = target[1] - target[0] + 1
            state = f"{label} · " + tn(
                "range.keeps" if current == target else "range.becomes",
                frames,
                span=span(target),
            )
        return f"{about}\n{state}"

    if not only_all:
        entry["execute"] = {
            "label": label,
            "sub": sub(target),
            "enabled": reason is None,
            "style": "orange" if pending and reason is None else "plain",
            "action": action,
            "tip": tip(label, target, execute_about()),
            "tip_alert": pending,
        }
    if pending and not only_all:
        entry["display"]["undecided"] = True  # the scan result stays the display text (UI-R24)
    if pending and not only_all or current not in (suggested, everything):
        entry["display"]["choice"] = {
            "label": t("range.keep_all"),
            "enabled": reason is None,
            "action": "keep_all",
            "tip": tip(
                t("range.keep_all"),
                everything,
                # with no suggested range to skip, the tip does not speak of one
                t("range.keep_all_plain" if only_all else "range.keep_all_about"),
            ),
            "tip_alert": False,
        }


def _keys_key(
    entry: dict[str, Any],
    suggested_keys: int | None,
    running: Collection[int],
    browse_only: bool,
    held: tuple[int, str] | None,
) -> None:
    """WF-R6a, UI-R15: step 2 with step 1 done and no key frames offers the orange "use suggested
    keyframes" key and the amber suggested lamp, also after the user removed them all. Edits
    ``entry`` (step 2) in place; without a suggestion (or a running step 1) the key stays —."""
    reason = None
    if browse_only:
        reason = browse_only_reason()
    elif held is not None:
        reason = held_reason(held[1], held[0])
    elif running:
        reason = _running_reason(running)
    intro = execute_about()
    label, sub = t("keys.adopt"), tn("keys.count", suggested_keys)
    entry["execute"] = {
        "label": label,
        "sub": sub,
        "enabled": reason is None,
        "style": "orange" if reason is None else "plain",
        "action": "adopt_keys",
        "tip": f"{intro}\n{label} · {sub}" if reason is None else f"{intro}\n{reason}",
        "tip_alert": True,
    }
    if reason is None:
        entry["suggested"] = True
        entry["lamp"] = "amber"
        entry["small"], entry["small_amber"] = state_word("suggested"), True
        entry["display"]["text"] = f"{state_word('suggested')} · {entry['display']['text']}"
        entry["display"]["tone"] = "amber"
        entry["tip"] = f"{about(2)}\n{state_word('suggested')} · {label}"
        entry["tip_alert"] = True


def _status_line(
    steps: Sequence[Mapping[str, Any]],
    metering: tuple[int, int, float | None] | None = None,
    imported: int | None = None,
    preparing: str | None = None,
) -> str:
    """``preparing`` is what step 3 does before LightCraft is open, said in place of "editing"."""
    for entry in steps:
        if entry["state_code"] == "running":
            if entry["step"] == 3 and preparing:
                return preparing
            text = (
                t(f"running.{entry['step']}")
                if entry["step"] in (1, 3)
                else t("running.step", name=step_name(entry["step"]))
            )
            if entry["step"] == 1 and metering is not None:
                return f"{text} · {metering[0]} / {metering[1]}"
            return text if entry["progress"] is None else f"{text} · {entry['progress']}%"
    if imported is not None and steps[0]["state_code"] == "done":
        return tn("status.imported", imported)
    stale = sum(1 for entry in steps if entry["state_code"] == "stale")
    return t("status.ready") if stale == 0 else tn("status.ready_stale", stale)


def caption(
    frame_count: int | None,
    clip_range: tuple[int, int] | None,
    times: Mapping[int, str | None] | None = None,
) -> str:
    """UI-R14: "N frames · clip A–B · first–last time", or "N frames · first–last time · interval"
    while the clip is still every frame.

    N is the frames in the clip, A and B are 4-digit absolute numbers. `times` is the ISO capture
    time by absolute frame number; without the first or last one the times are left out. The
    interval is the median between neighbours, in whole seconds or with one decimal.
    """
    if frame_count is None:
        return ""
    first, last = (0, frame_count - 1) if clip_range is None else clip_range
    parts = [tn("caption.frames", last - first + 1)]
    whole = (first, last) == (0, frame_count - 1)
    if not whole:
        parts.append(t("caption.clip", first=f"{first:04d}", last=f"{last:04d}"))
    times = times or {}
    start, end = times.get(first), times.get(last)
    if start and end:
        parts.append(f"{start[11:16]}–{end[11:16]}")
    if whole:
        known = [datetime.fromisoformat(when) for _, when in sorted(times.items()) if when]
        steps = [(b - a).total_seconds() for a, b in pairwise(known)]
        interval = round(median(steps), 1) if steps else 0
        if interval > 0:
            parts.append(t("caption.interval", seconds=f"{interval:g}"))
    return " · ".join(parts)


def _caption_now(
    frame_count: int | None,
    clip_range: tuple[int, int] | None,
    reading: bool,
    times: Mapping[int, str | None],
) -> str:
    """The path screen's right text: "reading" while step 1 runs (with the photo count if known)."""
    if not reading:
        return caption(frame_count, clip_range, times)
    return t("caption.reading") if not frame_count else tn("caption.reading_count", frame_count)


@dataclass(frozen=True)
class TableBase:
    """What the table knows from disk, one entry per row; None is a value that does not exist.

    `lum` and `corr` may be NaN (shown "·"). `marks` are the row's flags (UI-R3).
    """

    frames: list[int]
    files: list[str]
    times: list[datetime | None]
    shutter: list[float | None]
    aperture: list[float | None]
    iso: list[float | None]
    lum: list[float | None]
    corr: list[float | None]
    key: list[bool]
    marks: list[list[str]]
    inside: list[bool]


def _text(value: float | None, pattern: str) -> str | None:
    if value is None or not math.isfinite(value):
        return None
    shown = format(value, pattern)
    # a value that rounds to zero carries no sign: "0.00", not "-0.00" or "+0.00"
    return shown.lstrip("+-") if float(shown) == 0 else shown


def _shutter(seconds: float | None) -> str | None:
    if seconds is None or not math.isfinite(seconds) or seconds <= 0:
        return None
    return f"1/{round(1 / seconds)}" if seconds < 0.4 else f"{seconds:g}s"


def _empty_table() -> dict[str, Any]:
    return {
        "columns": [{"key": key, "name": t(f"column.{key}")} for key in COLUMNS],
        "rows": 0,
        "frames": [],
        "cells": {key: [] for key in COLUMNS if key != "flags"},
        "marks": [],
        "inside": [],
        "over": [],
    }


def build_table(
    base: TableBase | None,
    rendered: Mapping[int, float] | None = None,
    scores: Sequence[float] | None = None,
    score_frames: Sequence[int] | None = None,
    threshold: float = 0.0,
) -> dict[str, Any]:
    """The `project.table` value (UI-R3). `rendered` is the preview brightness by absolute frame
    number, `scores` the VIS-R3 scores of `score_frames` (absolute numbers, same length): of the
    corrected previews once step 6 is done and current, else of the previews."""
    table = _empty_table()
    if base is None or not base.frames:
        return table
    by_frame: dict[int, float] = {}
    over: set[int] = set()
    if scores is not None and score_frames is not None and len(scores) == len(score_frames):
        by_frame = dict(zip(score_frames, scores, strict=True))
        over = {score_frames[i] for i in flagged(scores, threshold)[1]}
    rendered = rendered or {}
    cells = table["cells"]
    for i, frame in enumerate(base.frames):
        when = base.times[i]
        aperture = _text(base.aperture[i], "g")
        cells["index"].append(f"{frame:04d}")
        cells["file"].append(base.files[i])
        cells["time"].append(None if when is None else when.strftime("%H:%M:%S"))
        cells["shutter"].append(_shutter(base.shutter[i]))
        cells["aperture"].append(None if aperture is None else "f/" + aperture)
        cells["iso"].append(_text(base.iso[i], ".0f"))
        cells["key"].append("◆" if base.key[i] else "")
        cells["raw"].append(_text(base.lum[i], "+.2f"))
        cells["correction"].append(_text(base.corr[i], "+.2f"))
        cells["rendered"].append(_text(rendered.get(frame), ".2f"))
        cells["score"].append(_text(by_frame.get(frame), ".4f"))
    table["rows"] = len(base.frames)
    table["frames"] = list(base.frames)
    table["marks"] = [list(marks) for marks in base.marks]
    table["inside"] = list(base.inside)
    table["over"] = [i for i, frame in enumerate(base.frames) if frame in over]
    return table


def _ev(value: float | None) -> float | None:
    return None if value is None or not math.isfinite(value) else round(float(value), 4)


def _empty_scope() -> dict[str, Any]:
    return {
        "raw": [],
        "target": [],
        "rendered": [],
        "deflick": [],
        "color": [],
        "time": [],
        "target_dashed": False,
        "rendered_dashed": False,
        "over": [],
        "suspect": [],
        "front": None,
    }


def build_scope(
    project: Project | None,
    base: TableBase | None,
    over: Sequence[int] = (),
    rendered: Mapping[int, float] | None = None,
    deflick: Mapping[int, float] | None = None,
    colors: Sequence[Sequence[int] | None] | None = None,
    front: int | None = None,
) -> dict[str, Any]:
    """The `project.scope` value (UI-R4). `over` are the table's over-threshold rows, `rendered`
    and `deflick` the brightness by absolute frame number, `colors` one average colour (or None)
    per row, `front` the highest metered row while the import's metering runs (None otherwise)."""
    scope = _empty_scope()
    if project is None or base is None or not base.frames:
        return scope
    workflow = project.workflow
    rendered = rendered or {}
    shown = (
        deflick
        if deflick and workflow.status(6) is Status.DONE and not workflow.is_stale(6)
        else {}
    )
    for i, frame in enumerate(base.frames):
        lum, corr = base.lum[i], base.corr[i]
        both = lum is not None and corr is not None
        color = None if colors is None or i >= len(colors) else colors[i]
        when = base.times[i]
        scope["raw"].append(_ev(lum))
        scope["target"].append(_ev(lum + corr) if both else None)
        scope["rendered"].append(_ev(rendered.get(frame)))
        scope["deflick"].append(_ev(shown.get(frame)))
        scope["color"].append(None if color is None else [int(c) for c in color])
        scope["time"].append(None if when is None else when.isoformat())
    scope["front"] = front
    scope["target_dashed"] = not project.level.enabled
    scope["rendered_dashed"] = workflow.is_stale(5)
    if workflow.status(6) is not Status.DONE:
        scope["over"] = list(over)
    # the one place that compares with table text: the marks `TableBase` carries are display text
    stray, gap = t("mark.stray"), t("mark.gap")
    scope["suspect"] = [i for i, marks in enumerate(base.marks) if stray in marks or gap in marks]
    return scope


@dataclass(frozen=True)
class MonitorInput:
    """What `Session` found for the cursor's frame: the chosen source, which sources can show it,
    and the chosen source's image (a URL) with its pixel size. No file is read by this module."""

    source: str = "browse"
    available: Mapping[str, bool] | None = None
    image: str | None = None
    size: tuple[int, int] | None = None
    playing: bool = False
    fps: int = ExportSettings().fps  # the open project's export fps (`Session.monitor_input`)
    key_images: bool = False  # step 5 is not done and some key frame of the clip range has an image


def _last_in_clip(clip_range: Sequence[int] | None, frames: Sequence[int]) -> int | None:
    """The last cached frame at or before the clip's end (the last frame when there is no clip)."""
    if not frames:
        return None
    if clip_range is None:
        return frames[-1]
    return frames[max(bisect_right(frames, clip_range[1]) - 1, 0)]


def play_start(frame: int, clip_range: Sequence[int] | None, frames: Sequence[int]) -> int | None:
    """The frame play starts from: the cursor, or the clip's first frame when it is at the clip's
    last frame (or past it). None when there are no frames."""
    last = _last_in_clip(clip_range, frames)
    if last is None:
        return None
    if frame < last:
        return frame
    first = 0 if clip_range is None else bisect_left(frames, clip_range[0])
    return frames[min(first, len(frames) - 1)]


def play_step(
    frame: int, clip_range: Sequence[int] | None, frames: Sequence[int]
) -> tuple[int, bool]:
    """One play tick: the next frame in table order and whether play stops there. At or after the
    clip's last frame the cursor stays and play stops."""
    last = _last_in_clip(clip_range, frames)
    if last is None or frame >= last:
        return frame, True
    following = frames[bisect_right(frames, frame)]
    return following, following >= last


def step_frame(frame: int, delta: int, frames: Sequence[int]) -> int:
    """The previous (-1) or next (+1) cached frame, clamped at the ends of the cached frames."""
    if not frames:
        return frame + delta
    if delta > 0:
        index = bisect_right(frames, frame) - 1 + delta
    else:
        index = bisect_left(frames, frame) + delta
    return frames[min(max(index, 0), len(frames) - 1)]


def build_sources(
    workflow: Workflow,
    current: str,
    available: Mapping[str, bool] | None,
    browse_only: bool = False,
    importing: bool = False,
    key_images: bool = False,
) -> list[dict[str, Any]]:
    """The three picture sources and their state for the cursor's frame (UI-R5). `available` None
    means nothing is known and no source is marked not made. In ``browse_only`` the browse source is
    the quick preview and always normal. While step 1 runs (``importing``) the browse source keeps
    its name with the state quick and the other two are not made, whatever files exist. While step
    5 is not done, step 4 is and ``key_images`` (some key frame has an image), the visual preview
    key reads keyframes only (stale while step 4 is stale), for the whole project and not the
    cursor's frame. `state` is the display word, `state_code` one of `SOURCE_STATES`."""
    stale = {"browse": False, "visual": workflow.is_stale(5), "deflick": workflow.is_stale(6)}
    sources = []
    for source_id in SOURCES:
        name = t(f"source.name.{source_id}")
        if browse_only and source_id == "browse":
            name, code = source_word("quick"), "normal"
        elif importing:
            code = "quick" if source_id == "browse" else "not_made"
        elif source_id == "visual" and key_images and workflow.status(5) is not Status.DONE:
            code = "stale" if workflow.is_stale(4) else "keyframes_only"
        elif available is not None and not available.get(source_id, False):
            code = "not_made"
        else:
            code = "stale" if stale[source_id] else "normal"
        sources.append(
            {
                "id": source_id,
                "name": name,
                "state": source_word(code),
                "state_code": code,
                "current": source_id == current,
            }
        )
    return sources


def output_range(
    size: tuple[int, int] | None,
    settings: ExportSettings | None = None,
    frame: tuple[int, int] | None = None,
) -> tuple[str, dict[str, float]] | None:
    """EXP-R4: the output label and the crop of a photo whose ratio differs from the export's, as
    fractions of the photo. None when they match. ``frame`` is the size of the film's first frame,
    which decides the film's shape; without it the photo itself does."""
    if size is None or size[0] <= 0 or size[1] <= 0:
        return None
    settings = ExportSettings() if settings is None else settings
    frame = size if frame is None else frame
    film = film_size(frame, settings.size, settings.aspect)
    x0, y0, x1, y1 = crop_rect(size, film, settings.crop_position)
    if min(x1 - x0, y1 - y0) > 1 - 1e-3:
        return None
    crop = {"x0": round(x0, 4), "x1": round(x1, 4), "y0": round(y0, 4), "y1": round(y1, 4)}
    return t(f"output.{film_aspect(frame, settings.aspect).replace(':', '_')}"), crop


def framed_as_the_film(
    project: Project,
    source: str,
    size: tuple[int, int] | None = None,
    film_frame: tuple[int, int] | None = None,
) -> bool:
    """Whether the picture of ``source`` shows what the export renders. A crop made in LightCraft is
    in its previews and in its film, not in the browse images nor in the fallback engine's film.
    With a stale or missing preview the two differ in shape (``size`` against ``film_frame``, the
    size of the film's first frame) by more than the rounding of a small image."""
    if size and film_frame:
        if abs(size[0] * film_frame[1] / (size[1] * film_frame[0]) - 1) > 0.01:
            return False
    fallback = project.export.engine == "fallback"
    return (source == "browse") == fallback or not cropped_in_lightcraft(project.keyframes.values())


def _missing_reason(
    source: str,
    workflow: Workflow,
    advice: Mapping[str, Any] | None,
    importing: bool = False,
    key_only: bool = False,
    outside: bool = False,
    stopped: bool = False,
) -> str:
    """Why the monitor has no picture of ``source``. ``outside``: the frame is out of the clip
    range, which steps 5 and 6 do not render, so a rerun is no advice. ``stopped``: step 5 was
    stopped before its end; what it rendered is kept and a rerun goes on from there."""
    if source == "browse":
        return t("missing.browse")
    if importing:
        what = t("missing.visual" if source == "visual" else "missing.deflick")
        return what + t("sentence.gap") + t("missing.step_1_running")
    if outside:
        return t("missing.outside_range")
    if source == "visual":
        if stopped:
            return t("missing.visual_unfinished")
        if key_only:
            return t("missing.no_key_preview")
        if workflow.status(5) is not Status.DONE:
            return t("missing.visual") + t("sentence.gap") + t("missing.step_5_not_run")
        return t("missing.visual_file")
    if workflow.status(6) is not Status.DONE:
        reason = t("missing.deflick")
        if advice is not None:
            reason += t("sentence.gap") + tn("missing.advice", len(advice["frames"]))
        return reason
    return t("missing.deflick_params")


def _dash(value: str | None) -> str:
    return "--" if value is None else value


def build_monitor(
    monitor: MonitorInput,
    workflow: Workflow,
    table: Mapping[str, Any],
    row: int,
    frame: int,
    sources: Sequence[Mapping[str, Any]],
    advice: Mapping[str, Any] | None,
    importing: bool = False,
    *,
    project: Project,
    film_frame: tuple[int, int] | None = None,
    stopped: Collection[int] = (),
) -> dict[str, Any]:
    """The `project.monitor` value (UI-R5, UI-R22) for the cursor's frame and the chosen source.
    The export settings and ``film_frame`` give the output range (`output_range`), which is not
    drawn on a picture framed otherwise than the film (`framed_as_the_film`).
    While step 1 runs (``importing``) the browse source reads quick preview with the note
    "replaced by the browse image after metering" (else `note` is None)."""
    cells = table["cells"]
    shutter, aperture, iso = (
        _dash(cells[key][row]) if row >= 0 else "--" for key in ("shutter", "aperture", "iso")
    )
    current = next(s for s in sources if s["current"])
    has_image = monitor.image is not None
    size = monitor.size if has_image else None
    framed = framed_as_the_film(project, monitor.source, size, film_frame)
    out = output_range(size, project.export, film_frame) if framed else None
    quick = importing and current["id"] == "browse"
    clip = project.clip_range
    return {
        "source": source_word("quick") if quick else current["name"],
        "note": t("monitor.quick_note") if quick else None,
        "frame": t("monitor.frame", frame=f"{frame:04d}"),
        "shutter": shutter,
        "aperture": aperture,
        "iso": iso,
        "exposure": f"{shutter} · {aperture} · ISO {iso}",
        "image": monitor.image,
        "size": None if size is None else list(size),
        "aspect": None if size is None else round(size[0] / size[1], 6),
        "stale": has_image and current["state_code"] == "stale",
        "output": None if out is None else out[0],
        "crop": None if out is None else out[1],
        "missing": None if has_image else source_word("not_made"),
        "reason": None
        if has_image
        else _missing_reason(
            current["id"],
            workflow,
            advice,
            importing,
            current["id"] == "visual"
            and current["state_code"] in ("keyframes_only", "stale")
            and workflow.status(5) is not Status.DONE,
            clip is not None and not clip[0] <= frame <= clip[1],
            5 in stopped,
        ),
    }


# Provisional owner choices (not confirmed): the film clock's format, its dim text and the rule
# for when it is dim.
CLOCK_FORMAT = "{:02d}:{:02d}:{:02d}"
CLOCK_DIM = "--:--:--"


def film_clock(n: int, fps: int) -> str:
    """The film time 分:秒:帧 of the n-th frame (0 = the first) at `fps`; minutes are not capped."""
    return CLOCK_FORMAT.format(n // (fps * 60), (n // fps) % 60, n % fps)


def clock_is_dim(
    frame: int, row: int, clip_range: Sequence[int] | None, table: Mapping[str, Any], fps: int
) -> bool:
    """The clock is dim outside the clip range; with no range, when the frame is not in the table
    (an empty table too), as there is nothing to count from; and with an unusable fps (a
    hand-edited project.json)."""
    if not isinstance(fps, int) or fps <= 0:
        return True
    if clip_range is not None:
        return not clip_range[0] <= frame <= clip_range[1]
    return row < 0 or not table["frames"]


def build_readout(
    table: Mapping[str, Any],
    row: int,
    frame: int,
    clip_range: Sequence[int] | None,
    frame_count: int | None,
    fps: int,
) -> dict[str, Any]:
    """The `project.readout` value (UI-R22): the film clock (at the export fps) and the three text
    lines of the frame (frame, exposure, shot)."""
    cells = table["cells"]
    dim = clock_is_dim(frame, row, clip_range, table, fps)
    first = clip_range[0] if clip_range is not None else (table["frames"] or [frame])[0]
    clock = CLOCK_DIM if dim else film_clock(frame - first, fps)
    shoot_value = cells["time"][row] if row >= 0 and cells["time"][row] else "--"
    last = None  # the last frame of the sequence (UI-R22), so no frame is past it
    if table["frames"]:
        last = table["frames"][-1]
    elif frame_count:
        last = frame_count - 1
    frame_value = f"{frame:04d}" + ("" if last is None else f" / {last:04d}")
    exposure_value = "--"
    if row >= 0:
        parts = (_dash(cells[key][row]) for key in ("shutter", "aperture", "iso"))
        shutter, aperture, iso = parts
        exposure_value = f"{shutter} · {aperture} · ISO {iso}"
    return {
        "clock": clock,
        "clock_dim": dim,
        "frame": t("readout.frame", value=frame_value),
        "frame_value": frame_value,
        "exposure": t("readout.exposure", value=exposure_value),
        "exposure_value": exposure_value,
        "shoot": t("readout.shoot", value=shoot_value),
        "shoot_value": shoot_value,
    }


def build_export_output(project: Project, export_dir: Path | None) -> dict[str, Any]:
    """EXP-R2: the output path (the stored one or the default), whether it is the default, and
    the reason it may not be used (None when it may)."""
    settings = project.export
    path = settings.output
    if path is None:
        folder = (
            os.path.dirname(os.path.abspath(project.footage)) if export_dir is None else export_dir
        )
        path = os.path.join(
            folder, default_file_name(project.footage.name, settings.size, settings.fps)
        )
    reason = check_output(path, project.footage)
    return {
        "path": str(path),
        "default": settings.output is None,
        "reason": reason,
        "allowed": reason is None,
    }


LIGHTCRAFT_CHANGES = ("version", "lenses", "look")  # what `Session.lightcraft_changes` finds


def _stale_reasons(workflow: Workflow, step: int, changed: Sequence[str] = ()) -> list[str]:
    """``changed`` (`LIGHTCRAFT_CHANGES`) is why a finished step 4 was marked out of date (LC-R16,
    LC-R21): those sentences stand in the place of "step 4 did not finish"."""
    reasons = [stale_reason(cause) for cause in workflow.stale_causes(step)]
    for s in workflow.upstream_causes(step):
        if s == 3:
            reasons.append(t("step.cause.unread"))
        elif s == 4 and changed and workflow.status(4) is Status.DONE:
            reasons += [t(f"step.cause.lightcraft.{code}") for code in changed]
        else:
            reasons.append(t("step.cause.unfinished", name=step_name(s)))
    return reasons


def export_phase(phase: str) -> str:
    """The name of an export phase (`render`, `deflicker`, `encode`)."""
    return t(f"export.phase.{phase}")


def export_blocker(
    project: Project,
    output: Mapping[str, Any],
    *,
    ffmpeg: bool,
    lightcraft: LightCraftConfig,
    running: Collection[int],
    unusable: str = "",
) -> str | None:
    """Why the export cannot start now, None when it can (steps to re-run are not a reason here):
    the one rule of the primary key and of `Session.start_export`."""
    if not ffmpeg:
        return t("export.blocker.no_ffmpeg")
    if not output["allowed"]:
        return output["reason"]
    if running:
        return busy_text("export.blocker", min(running))
    if project.export.engine == "fallback":
        return t("export.blocker.fallback_deflicker") if project.export.apply_deflicker else None
    if not lightcraft.configured:
        return lightcraft.status
    return unusable or None


def _time_text(seconds: float) -> str:
    """The remaining time as N minutes (a minute or more) or N seconds."""
    if seconds >= 60:
        return t("export.minutes", count=math.ceil(seconds / 60))
    return t("export.seconds", count=max(1, math.ceil(seconds)))


def size_text(size: int) -> str:
    """A byte count in 1024-based units: `1023 B`, `5 KB`, `3.2 GB` (one decimal from MB up)."""
    if size < 1024:
        return f"{size} B"
    if size < 1024**2:
        return f"{size // 1024} KB"
    if size < 1024**3:
        return f"{size / 1024**2:.1f} MB"
    return f"{size / 1024**3:.1f} GB"


def _clean_text(freed: int) -> str:
    return t("export.freed", size=size_text(freed)) if freed else t("export.nothing_to_clean")


# the stages of the pass that reads the project again before an export renders its first frame
EXPORT_STAGES = ("restore", "migrate", "look", "readback", "transition", "score", "deflicker")


def _export_run(task: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
    """The condition display and `run` of an export that is running: the phase, its numbers and
    its bar (no percent while encoding). A step before the export (`position` in ``task``) shows
    its name, its place in the chain and its percent."""
    if "position" in task:
        step, percent = task["step"], task["percent"]
        title = t("export.step_title", step=step, name=step_name(step)) + (
            f" · {task['position']} / {task['total']}"
        )
        text = t("export.preparing") if percent is None else f"{percent}%"
        bar = {"percent": percent, "text": "" if percent is None else f"{percent}%"}
        return (
            {"title": title, "text": text, "tone": "plain"},
            {"bar": bar, "stopping": task["stopping"]},
        )
    phase, done, total, remaining = task["phase"], task["done"], task["total"], task["remaining"]
    title = export_phase(phase)
    if phase == "encode":
        return (
            {"title": title, "text": t("export.encoding"), "tone": "plain"},
            {"bar": {"percent": None, "text": ""}, "stopping": task["stopping"]},
        )
    if total is None:  # before the first frame: what is being done, with its count if it has one
        text, percent = t("export.preparing"), None
        name, at, of = task.get("stage") or ("", 0, None)
        if name in EXPORT_STAGES:
            text = t(f"stage.{name}") + (f" {at} / {of}" if of else "")
    elif not total:
        text, percent = t("export.nothing_to_render"), 100
    else:
        left = (
            t("time.estimating")
            if remaining is None
            else t("export.remaining", time=_time_text(remaining))
        )
        text, percent = f"{done} / {total} · {left}", min(100, done * 100 // total)
    bar = {"percent": percent, "text": "" if percent is None else f"{percent}%"}
    return (
        {"title": title, "text": text, "tone": "plain"},
        {"bar": bar, "stopping": task["stopping"]},
    )


def _export_condition(
    workflow: Workflow,
    rerun: Sequence[int],
    *,
    ffmpeg: bool,
    refused: str | None = None,
    busy: str | None = None,
    running: Collection[int] = (),
    stopped: Collection[int] = (),
    changed: Sequence[str] = (),
) -> dict[str, str]:
    """EXP-AC9: the block at the top of the dialog: ffmpeg missing, steps to re-run (WF-R4), the
    output refused, another task running or ready, in that order. Of the steps to run, those in
    ``stopped`` or completed before read "has not finished", the others "has not run"; nothing is
    said of one in ``running``."""
    if not ffmpeg:
        return {
            "title": t("export.condition.no_ffmpeg"),
            "text": t("export.condition.no_ffmpeg_text"),
            "tone": "amber",
        }
    if rerun:
        stale = [s for s in rerun if workflow.is_stale(s) and s not in running]
        parts = []
        rest = [s for s in rerun if s not in stale and s not in running]
        if stale:
            # a step named below as not finished is not also given as a reason here
            said = {t("step.cause.unfinished", name=step_name(s)) for s in rest}
            found = dict.fromkeys(r for s in stale for r in _stale_reasons(workflow, s, changed))
            reasons = _list([r for r in found if r not in said] or found)
            names = _steps_list(step_name(s) for s in stale)
            parts.append(tn("export.condition.stale", len(stale), names=names, reasons=reasons))
        unfinished = [s for s in rest if s in stopped or workflow.ever_done(s)]
        for word, group in (
            ("unfinished", unfinished),
            ("not_run", [s for s in rest if s not in unfinished]),
        ):
            if group:
                names = _steps_list(step_name(s) for s in group)
                parts.append(tn(f"export.condition.{word}", len(group), names=names))
        return {
            "title": tn(f"export.condition.{workflow.run_word(rerun)}", len(rerun)),
            "text": t("sentence.gap").join(parts),
            "tone": "amber",
        }
    if refused is not None:
        return {"title": t("export.condition.refused"), "text": refused, "tone": "amber"}
    if busy is not None:
        return {"title": busy, "text": t("export.condition.wait"), "tone": "amber"}
    return {
        "title": t("export.condition.ready"),
        "text": t("export.condition.ready_text"),
        "tone": "ok",
    }


def _export_result(result: Mapping[str, Any]) -> dict[str, str]:
    """The condition display of a finished export: done (the output path), failed (the reason) or
    cancelled; one that stopped at a step before the export names the step."""
    step = result.get("step")
    if step is not None:
        at = t("export.result.stopped_at", step=step, name=step_name(step))
        kept = t("export.result.steps_kept")
        if result["kind"] == "failed":
            text = t("export.result.failed_at", at=at, text=result["text"], kept=kept)
            return {"title": t("export.result.failed"), "text": text, "tone": "amber"}
        text = t("export.result.cancelled_at", at=at, kept=kept)
        return {"title": t("export.result.cancelled"), "text": text, "tone": "amber"}
    if result["kind"] == "done":
        return {"title": t("export.result.done"), "text": result["text"], "tone": "ok"}
    if result["kind"] == "failed":
        return {"title": t("export.result.failed"), "text": result["text"], "tone": "amber"}
    return {
        "title": t("export.result.cancelled"),
        "text": t("export.result.cancelled_text"),
        "tone": "amber",
    }


def _export_deflicker(project: Project) -> dict[str, Any]:
    """EXP-R2: 套用 can be turned on only while step 6 is done and fresh; a stored "on" that went
    stale stays on and can be turned off."""
    workflow, on = project.workflow, project.export.apply_deflicker
    fresh = workflow.status(6) is Status.DONE and not workflow.is_stale(6)
    if on or fresh:
        reason = ""
    elif workflow.status(6) is Status.NOT_NEEDED and not workflow.is_stale(6):
        reason = t("export.deflicker.not_needed")
    elif workflow.status(6) is Status.DONE:
        reason = t("export.deflicker.stale")
    else:
        reason = t("export.deflicker.not_run")
    return {"on": on, "enabled": on or fresh, "reason": reason}


def _tip_of(what: str, state: str, alert: bool = False) -> dict[str, Any]:
    return {"text": f"{what}\n{state}", "alert": alert}


def build_export_dialog(
    project: Project,
    output: Mapping[str, Any],
    *,
    name: str,
    frame_count: int | None,
    ffmpeg: bool,
    lightcraft: LightCraftConfig,
    running: Collection[int],
    film_frame: tuple[int, int],
    picture: MonitorInput,
    is_open: bool,
    task: Mapping[str, Any] | None = None,
    result: Mapping[str, Any] | None = None,
    clean: Mapping[str, Any] | None = None,
    stopped: Collection[int] = (),
    changed: Sequence[str] = (),
    unusable: str = "",
) -> dict[str, Any]:
    """EXP-R2, EXP-AC9: everything the export dialog draws, from the settings, the workflow and
    the output (`build_export_output`). `film_frame` is the size of the film's first frame, which
    gives the film its shape (EXP-R4), and `picture` what the crop is shown on: the picture the
    film is made from (`render.film_picture`);
    `running` are the steps with a task. `task` is the export while it runs (`phase`, `done`,
    `total`, `remaining`, `stopping`, and `stage` (name, done, total) before the first frame; or
    the step before it, with `step`, `position`, `total`,
    `percent`) and `result` how the last one ended (`kind`, `text`, and `step` when it stopped at a
    step before the export), both from `Session`. `stopped` are the steps that were stopped before
    their end (the rest of the steps to run never ran). `clean` is None, or `{freed}`: None while
    the intermediate frames can be cleaned, the bytes cleaned after that (EXP-R7)."""
    settings, workflow = project.export, project.workflow
    clip = project.clip_range
    count = frame_count if clip is None or frame_count is None else clip[1] - clip[0] + 1
    title = name
    if count is not None:
        title += " · " + tn("export.title_frames", count)
    if clip is not None:
        title += f" · {clip[0]:04d}–{clip[1]:04d}"
    tips: dict[str, dict[str, Any]] = {}

    def choices(
        key: str,
        label: str,
        values: Sequence[Any],
        current: Any,
        texts: Sequence[str],
        about: Mapping[Any, str] | None = None,
    ) -> list[dict[str, Any]]:
        options = []
        for value, text in zip(values, texts, strict=True):
            chosen = value == current
            what = f"{label} {text}" + (about[value] if about else "")
            tips[f"{key}_{value}"] = _tip_of(
                what, t("export.chosen") if chosen else t("export.click_to_choose")
            )
            options.append({"value": value, "label": text, "selected": chosen})
        return options

    wide, high = (1920, 1080), (3840, 2160)
    sizes = {"1080p": wide, "4K": high}
    chosen_size = "4K" if settings.size == high else "1080p"
    px = {
        label: " × ".join(str(n) for n in film_size(film_frame, size, settings.aspect))
        for label, size in sizes.items()
    }
    size = {
        "value": chosen_size,
        "text": px[chosen_size],
        "options": choices(
            "size",
            t("export.resolution"),
            list(sizes),
            chosen_size,
            list(sizes),
            {label: t("export.size_about", size=text) for label, text in px.items()},
        ),
    }
    ratio = film_aspect(film_frame, settings.aspect)
    aspects = {name: t("export.original") if name == "original" else name for name in ASPECTS[1:]}
    aspect = {
        "value": ratio,
        "options": choices(
            "aspect", t("export.aspect"), list(aspects), ratio, list(aspects.values())
        ),
    }
    if ratio == "original":
        footer = t("export.footer_original")
    else:
        moved = "_moved" if settings.crop_position != 0.5 else ""
        footer = t(f"export.footer{moved}", ratio=ratio)
    position = {
        "value": settings.crop_position,
        "text": "",
        "image": picture.image,
        "aspect": None if picture.size is None else round(picture.size[0] / picture.size[1], 6),
        "crop": None,
        "missing": t("missing.browse") if picture.image is None else None,
    }
    if picture.image is None:
        position["hint"] = ""
    elif not framed_as_the_film(project, picture.source, picture.size, film_frame):
        # cropped in LightCraft, and no up-to-date preview yet
        position["hint"] = t("export.position_unseen")
    else:
        out = output_range(picture.size, settings, film_frame)
        position["hint"] = t("export.position_whole" if out is None else "export.position_hint")
        if out is not None:
            position |= {"crop": out[1], "text": f"{settings.crop_position:.2f}"}
        if picture.source == "browse" and settings.engine != "fallback":
            position["hint"] += t("sentence.gap") + t("export.position_browse")
    fps = {
        "value": settings.fps,
        "text": "fps"
        if count is None
        else t("export.fps_text", seconds=f"{count / settings.fps:.1f}"),
        "options": choices(
            "fps", t("export.frame_rate"), FPS_CHOICES, settings.fps, [str(n) for n in FPS_CHOICES]
        ),
    }
    values = list(range(CRF_LOW_QUALITY, CRF_HIGH_QUALITY - 1, -1))
    crf = {
        "value": settings.crf,
        "text": f"CRF {settings.crf}",
        "values": values,
        "index": values.index(settings.crf),
        "low": t("export.low"),
        "high": t("export.high"),
    }
    tips["crf"] = _tip_of(t("export.crf_about"), t("export.crf_now", crf=settings.crf))
    engines = {"lightcraft": "LightCraft", "fallback": t("export.fallback_engine")}
    engine = {
        "value": settings.engine,
        "options": choices(
            "engine", t("export.engine"), list(engines), settings.engine, list(engines.values())
        ),
    }
    deflicker = _export_deflicker(project)
    tips["deflicker"] = _tip_of(
        t("export.deflicker_about"),
        (t("export.applied") if deflicker["on"] else t("export.not_applied"))
        + ("" if deflicker["enabled"] else t("export.reason_sep") + deflicker["reason"]),
    )
    tips["choose"] = _tip_of(
        t("export.choose_about"),
        output["reason"] or t("export.now_is", name=os.path.basename(output["path"])),
        output["reason"] is not None,
    )
    tips["path"] = _tip_of(t("export.path_about"), output["path"])
    rerun = export_rerun(workflow, settings)
    why = export_blocker(
        project, output, ffmpeg=ffmpeg, lightcraft=lightcraft, running=running, unusable=unusable
    )
    steps = _steps_list(str(s) for s in rerun)
    word = workflow.run_word(rerun)
    label = tn(f"export.{word}_label", len(rerun), steps=steps) if rerun else t("export.label")
    primary = {
        "label": label,
        "enabled": why is None,
        "reason": t("export.condition.ready") if why is None else why,
    }
    tips["primary"] = _tip_of(
        t("export.primary_about", label=label)
        if not rerun
        else t("export.primary_about_rerun", label=label),
        primary["reason"],
        why is not None,
    )
    run = None
    cancel = {"label": t("export.cancel"), "enabled": True, "action": "close_export", "step": None}
    tips["cancel"] = _tip_of(t("export.cancel_about"), t("export.saved"))
    busy = None
    if running:
        step = min(running)
        busy = t("state.step_running", step=step, name=step_name(step))
    condition = _export_condition(
        workflow,
        rerun,
        ffmpeg=ffmpeg,
        refused=output["reason"],
        busy=busy,
        running=running,
        changed=changed,
        stopped=stopped,
    )
    if why is not None and rerun and ffmpeg:
        # steps to rerun are named first (EXP-AC9), yet they are not why the key is dead
        end = "" if why.endswith(t("sentence.end")) else t("sentence.end")
        condition["text"] = (why + end + t("sentence.gap") + condition["text"]).strip()
    if task is not None:
        condition, run = _export_run(task)
        at = task.get("step", 7)
        primary = {
            "label": t("export.exporting"),
            "enabled": False,
            "reason": t("export.in_progress"),
        }
        tips["primary"] = _tip_of(t("export.exporting_about"), t("export.in_progress"))
        if task["stopping"]:
            cancel = {
                "label": t("export.cancelling"),
                "enabled": False,
                "action": "cancel_step",
                "step": at,
            }
            tips["cancel"] = _tip_of(t("export.cancelling_about"), t("export.cancelling_state"))
        else:
            cancel = {
                "label": t("export.cancel_export"),
                "enabled": True,
                "action": "cancel_step",
                "step": at,
            }
            tips["cancel"] = _tip_of(
                t("export.cancel_export_about"),
                t("export.steps_kept") if at != 7 else t("export.frames_kept"),
            )
    elif result is not None:
        condition = _export_result(result)
        cancel = {
            "label": t("export.close"),
            "enabled": True,
            "action": "close_export",
            "step": None,
        }
        tips["cancel"] = _tip_of(t("export.close_about"), t("export.saved"))
    clean_key = None
    if clean is not None and result is not None and result["kind"] == "done":
        if clean["freed"] is None:
            can = not running
            error = clean.get("error") or ""
            clean_key = {
                "kind": "offer",
                "label": t("export.clean"),
                "enabled": can,
                "text": error,
            }
            tips["clean"] = _tip_of(
                t("export.clean_about"),
                error or (t("export.can_clean") if can else t("export.step_running")),
                bool(error) or not can,
            )
        else:
            text = _clean_text(clean["freed"])
            clean_key = {"kind": "cleaned", "label": "", "enabled": False, "text": text}
            tips["clean"] = _tip_of(t("export.cleaned_about"), text)
    done = result is not None and result["kind"] == "done"
    replaces = is_open and task is None and not done and output["allowed"]
    return {
        "open": is_open,
        "title": title,
        "size": size,
        "aspect": aspect,
        "position": position,
        "replaces": t("export.replaces") if replaces and os.path.isfile(output["path"]) else None,
        "fps": fps,
        "crf": crf,
        "engine": engine,
        "deflicker": deflicker,
        "footer": footer,
        "condition": condition,
        "primary": primary,
        "cancel": cancel,
        "run": run,
        "result": None if result is None or task is not None else {"kind": result["kind"]},
        "locked": task is not None,
        "clean": clean_key,
        "tips": tips,
    }


def build_state(
    project: Project | None,
    lightcraft: LightCraftConfig,
    running: Collection[int] = (),
    *,
    name: str = "",
    frame_count: int | None = None,
    notice: Mapping[str, Any] | None = None,
    diagnostics: Mapping[str, Any] | None = None,
    progress: Mapping[int, int] | None = None,
    cancelled: Mapping[int, int | tuple[int, int] | None] | None = None,
    metering: tuple[int, int, float | None] | None = None,
    phase: str | None = None,
    stopped_phase: Mapping[int, str] | None = None,
    previews: int | None = None,
    scores: Sequence[float] | None = None,
    corrected: Sequence[float] | None = None,
    frame_numbers: Sequence[int] | None = None,
    frame: int = 0,
    keyframe_frames: Sequence[int] | None = None,
    keys: Mapping[str, Any] | None = None,
    table: Mapping[str, Any] | None = None,
    scope: Mapping[str, Any] | None = None,
    lightcraft_version: str | None = None,
    lightcraft_alert: str = "",
    lightcraft_works: bool = True,
    lightcraft_changes: Sequence[str] = (),
    lightcraft_unusable: str = "",
    ffmpeg: bool = False,
    monitor: MonitorInput | None = None,
    rev: int = 0,
    export_dir: Path | None = None,
    export_frame: tuple[int, int] | None = None,
    export_picture: MonitorInput | None = None,
    grade_changes: list[GradeChange] | None = None,
    folder_root: str = "",
    folder_rows: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    recent: Sequence[Mapping[str, Any]] = (),
    root_row: Mapping[str, Any] | None = None,
    export_open: bool = False,
    browse_only: bool = False,
    held: tuple[int, str] | None = None,
    damaged: Sequence[str] | None = None,
    export_task: Mapping[str, Any] | None = None,
    export_result: Mapping[str, Any] | None = None,
    export_clean: Mapping[str, Any] | None = None,
    suggested: tuple[int, int] | None = None,
    suggested_keys: int | None = None,
    detection: tuple[int, int] | None = None,
    imported: bool = False,
    focus_token: int = 0,
    focus_refine: bool = False,
    range_edit: Mapping[str, Any] | None = None,
    region: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The state for the page. `name` and `frame_count` describe the open project's header line.

    `notice` is the UI-R11 notice, `{"title", "text"}` (a short title and one sentence), or None.
    `diagnostics` is `{"offer", "package"}` (DIAG-R5): whether the notice reports a failure, and
    `Session.package` while the diagnostics dialog is open; see `build_diagnostics`.
    `progress` is the percent (0 to 100) of each running step; a running step without an entry has
    `progress` None. `cancelled` holds the steps whose task was cancelled, with the percent at that
    moment (step 1 gives `(done, total)`, None when unknown);
    `metering` is step 1's `(done, total, remaining seconds | None)` while it runs (None before the
    first report: `0 / frame_count`, or no numbers when the photo count is unknown). It builds the
    small line, the step display, the status line, the caption and `project.meter_label`;
    a step that a finished later step records as its cancelled upstream counts as cancelled too.
    `phase` is the phase text of the running step 4, 5 or 6, shown as the
    step display's text with the bar; `stopped_phase` maps a stopped step to the stage code it
    stopped in (`restore`, `readback` ...; the display reads `未完成 N% · 停在<stage>`). Both None:
    the display is as before.
    `previews` is the number of preview files on disk.
    `scores` are the VIS-R3 scores of the clip-range frames in order, None when unknown, and
    `corrected` those of the previews corrected by step 6 (VIS-R8).
    `frame` is the timeline cursor (UI-R18, memory only) and `keyframe_frames` the frame indices
    of the keyframes, None when unknown (no markers are drawn).
    `keys` is `{"add", "remove", "reason"}` (`Session.key_state`): whether the keys 加关键帧 and
    移除 (and the shortcuts 1 and 0) can be pressed on the cursor frame, and the second tip line
    (`project.keys`); without it both are disabled.
    `frame_numbers` are their absolute frame numbers (the `position` column of `frames.csv`), the
    same length and order; without them (or with another length) there is no advice.
    `table` is a `build_table` result and `scope` a `build_scope` result; without them they are
    empty.
    `lightcraft_version` and `ffmpeg` are what the top bar lamps show; `lightcraft_alert` is what
    is wrong with the configured LightCraft (its version, or it does not run: then
    `lightcraft_works` is False and its lamp is off). `lightcraft_changes` (`LIGHTCRAFT_CHANGES`)
    is why a finished step 4 is out of date by LightCraft itself: the reason the stale steps give.
    `lightcraft_unusable` is the LC-R1 sentence of a LightCraft older than the supported one: the
    lamp is off, steps 3 to 5 are as when it is not set up and an export that needs it waits.
    `monitor` is what `Session` found for the cursor's frame (default: 浏览图 without an image,
    not playing); `rev` is the revision of `table` and `scope`.
    `grade_changes` is the last step 4 read-back (`Session.grade_changes`, None when none was seen):
    step 4's display line and tip show it.
    `folder_root` and `folder_rows` (`list_folders` results by folder path) are the folder screen's
    `folders` (with the root's own row, `root_row`, as `folders.top`); every row and every
    `recent` entry carries its tip and `tip_alert`; `recent` are the `recent.listing` entries,
    shown as `recent` (SEQ-R13, PRJ-R10).
    `export_open` is whether the export dialog is open (`Session.export_open`); `export_task` the
    running export (`phase`, `done`, `total`, `remaining`, `stopping`) and `export_result` how the
    last one ended (`kind`, `text`), see `build_export_dialog`.
    `browse_only` is `Session.browse_only` (PRJ-R9): the folder cannot be written. `held` is
    `Session.held` as `(pid, display name)` (PRJ-R7): another live process uses the folder; it is
    shown read-only and steps 2 to 7, the keys and the status line carry the holder.
    `damaged` is the message of each invalid item of `project.json` (`Session.damaged`, PRJ-R11),
    None when the file is fine: no checked value of ``project`` is shown, every step is 还不能做 and
    the status line says to repair first.
    `suggested` is the SEQ-R7 suggested clip range (`Session.suggested_range`, None when unknown):
    with step 1 done it decides the keys of the range choice (`_range_keys`).
    `suggested_keys` is the number of key frames `Session.suggested_keyframes` offers (None when
    there is none to offer): with step 1 done and no key frames it makes step 2's key
    采用建议关键帧 (`_keys_key`).
    `detection` is `(gaps, stray frames)` of the same detection (`Session.detection_counts`): with
    step 1 done it makes step 1's display text. `imported` is `Session.imported`: the status line
    reads 已读取 N 张照片 once step 1 is done and nothing runs. `focus_token` and `focus_refine`
    (`Session`) go into `project.focus`, the step the page selects when the token changes.
    `range_edit` is `Session.range_edit_state` (UI-R24): `{"can_edit", "reason"}`, whether the clip
    range can be changed in the window and why not; without it it cannot (the top-level `range`).
    `region` is `Session.region_state` (UI-R25): the top-level `region`, and with its `can_edit` the
    step 4 parameter 过渡; without it the region cannot be set.
    """
    workflow = Workflow() if project is None else project.workflow
    changed, unusable = tuple(lightcraft_changes), lightcraft_unusable
    level = LevelSettings() if project is None else project.level
    deflicker = DeflickerSettings() if project is None else project.deflicker
    export_settings = ExportSettings() if project is None else project.export
    cancelled = {} if cancelled is None else cancelled
    no_project = project is None
    if 1 not in running or no_project:
        metering = None
    elif metering is None and frame_count:  # nothing reported yet: the photos the folder lists
        metering = (0, frame_count, None)
    why = browse_only_reason() if held is None or browse_only else held_reason(held[1], held[0])
    if damaged is not None:
        why = damaged_reason()
    edit = {"can_edit": False, "reason": None} if range_edit is None else dict(range_edit)
    clip = None if project is None or damaged is not None else project.clip_range
    # KF-R3: key frames out of the clip range are kept but do not count
    outside = [f for f in keyframe_frames or () if clip is not None and not clip[0] <= f <= clip[1]]
    inside_keys = 0 if project is None else max(len(project.keyframes) - len(outside), 0)
    steps = []
    for step in range(1, 8):
        state, detail = _step_state(
            workflow, step, lightcraft, running, cancelled, changed, unusable
        )
        refused = damaged is not None or ((browse_only or held is not None) and step > 1)
        if refused:
            state, detail = "blocked", why
        advice = None
        if (
            step == 6
            and scores is not None
            and state in ("available", "not_needed", "stale")
            and workflow.status(6) is not Status.DONE
            and workflow.status(5) is Status.DONE
            and not workflow.is_stale(5)
            and frame_numbers is not None
            and len(frame_numbers) == len(scores)
        ):
            over = flagged(scores, deflicker.threshold)[1]
            detail = ""
            if over:
                state = "available"
                text = f"{state_word('suggested')} · " + tn("advice.over", len(over))
                advice = {"text": text, "frames": [frame_numbers[i] for i in over]}
            else:
                state = "not_needed"
        percent = None if progress is None or state != "running" else progress.get(step)
        stopped = cancelled.get(step) if state == "cancelled" else None
        has_keys = inside_keys > 0
        blocked = 1 if refused else _blocker(workflow, step, 1 in running, has_keys)
        # with a project open a not set up step shows what to configure rather than blocked
        blocker = None if state == "not_configured" and not no_project else blocked
        small, small_amber = _small(
            step, state, percent, stopped, advice is not None, no_project, metering
        )
        scan = _scan_text(step, project, frame_count, previews, scores, corrected, len(outside))
        # the display has room for one reason, the first and how many more, and the execute key
        # for their number (the step's tip lists them all)
        brief = few = detail
        if (
            state == "stale"
            and not refused
            and len(why_stale := _why_stale(workflow, step, changed)) > 1
        ):
            brief = t("state.reasons_more", first=why_stale[0], count=len(why_stale) - 1)
            few = tn("state.reasons", len(why_stale))
        parameters = _parameters(step, level, deflicker)
        if (
            step == 1
            and state == "done"
            and edit["can_edit"]
            and clip is not None
            and frame_count
            and clip[1] < frame_count
        ):
            parameters = _range_parameters(clip, frame_count)
        steps.append(
            {
                "step": step,
                "name": t(f"step.key.{step}"),
                "state": state_word(state),
                "state_code": state,
                "detail": detail,
                "progress": percent,
                "advice": advice,
                "suggested": advice is not None,
                "blocked": blocked,
                "cancelled": stopped,
                "dim": no_project or state == "not_configured" or blocker is not None,
                "lamp": "off"
                if no_project or blocker is not None
                else _lamp(state, advice is not None),
                "small": "" if no_project or blocker is not None else small,
                "small_amber": small_amber and not no_project and blocker is None,
                "display": _display(
                    step,
                    state,
                    brief,
                    percent,
                    stopped,
                    advice,
                    blocker,
                    scan,
                    parameters,
                    _readback(step, state, grade_changes, short=True),
                    metering,
                    phase if state == "running" and step in running else None,
                    None
                    if stopped_phase is None or state != "cancelled"
                    else stopped_phase.get(step),
                    no_project=no_project,
                    unusable=bool(unusable) and lightcraft.configured,
                ),
                "execute": _execute(
                    step,
                    state,
                    few,
                    workflow.ever_done(step),
                    advice,
                    blocker,
                    metering,
                    no_project=no_project,
                    other=next((n for n in running if n != step), None),
                ),
                "tip": _tip(
                    step,
                    state,
                    detail,
                    percent,
                    no_project=no_project,
                    advice=advice,
                    blocker=blocker,
                    readback=_readback(step, state, grade_changes, short=False),
                ),
                "tip_alert": _needs_action(state, advice, blocker, no_project),
            }
            | (
                {"rerun_text": _rerun_text(workflow, export_rerun(workflow, export_settings))}
                if step == 7
                else {}
            )
        )
    if project is not None and steps[0]["state_code"] == "done":
        _range_keys(steps[0], project, suggested, frame_count, running, browse_only, held)
        if detection is not None and frame_count:
            steps[0]["display"]["text"] = _detection_text(detection, frame_count, suggested)
        if clip is not None and frame_count and clip[1] < frame_count:
            # UI-R24 item 4: the page shows the range line; the scan result is its hover tip
            steps[0]["display"]["range"] = _range_line(project, frame_count) | {
                "undecided": bool(steps[0]["display"].get("undecided"))
            }
            steps[0]["display"]["scan"] = steps[0]["display"]["text"]
    if (
        project is not None
        and steps[0]["state_code"] == "done"
        and steps[1]["state_code"] == "available"
        and not project.keyframes
        and not workflow.ever_done(2)
        and not running
    ):
        steps[1]["lamp"] = "amber"  # UI-R2: step 2 is what steps 3 and 4 wait for
    if (
        project is not None
        and suggested_keys
        and steps[0]["state_code"] == "done"
        and not inside_keys
    ):
        _keys_key(steps[1], suggested_keys, running, browse_only, held)
    if 3 in running:  # UI-R2, UI-R15: the steps after 3 wait for the user to close LightCraft
        waiting = _wait_text(3)
        for entry in steps[2:6]:
            if entry["step"] > 4 and entry["execute"]["sub"] != waiting:
                continue  # blocked or not needed: its own reason stays
            # a display with parameters beside the text has room for the short line only
            short = entry["step"] != 3 and bool(entry["display"]["parameters"])
            entry["display"]["text"] = t("display.grading_short" if short else "display.grading")
            if entry["step"] == 3 and phase:  # LightCraft is not open yet: what is being prepared
                entry["display"]["text"] = phase
            entry["tip"] = f"{about(entry['step'])}\n{t('display.grading')}"
    if project is not None:
        region = dict(
            region_view(False, None, False, project.region, False) if region is None else region
        )
        if steps[3]["display"]["parameters"]:
            steps[3]["display"]["parameters"].append(_curve_parameter(project.curve, region))
        waits = busy_text("notice.setting_unchanged", min(running)) if running else None
        for entry in steps:
            _parameter_tips(entry["display"], waits)
        if region["needs_remeter"]:  # UI-AC12: the notice's 重新测光 is the one orange key
            for entry in steps:
                entry["execute"]["style"] = "plain"
    if (
        held is not None or damaged is not None
    ) and not browse_only:  # step 1's key (a run, or the range choice) is dead too
        execute = steps[0]["execute"]
        if not execute["tip"].endswith(why):
            first = execute["tip"].split("\n")[0]
            execute |= {"enabled": False, "style": "plain", "tip": f"{first}\n{why}"}
            execute["tip_alert"] = True
    for entry in (
        steps if damaged is not None else steps[1:] if browse_only or held is not None else ()
    ):
        entry["display"]["text"] = why
        entry["tip"] = f"{about(entry['step'])}\n{why}"
        entry["execute"]["tip"] = f"{execute_about()}\n{why}"
    speed_reason = _speed_reason(running, browse_only, held, damaged)
    info = None
    if project is not None:
        table = _empty_table() if table is None else table
        monitor = MonitorInput() if monitor is None else monitor
        at = bisect_left(table["frames"], frame)
        row = at if at < len(table["frames"]) and table["frames"][at] == frame else -1
        advice = steps[5]["advice"]
        importing = 1 in running and not browse_only
        stopped_steps = [e["step"] for e in steps if e["state_code"] == "cancelled"]
        sources = build_sources(
            workflow,
            monitor.source,
            monitor.available,
            browse_only,
            importing,
            monitor.key_images,
        )
        shown = build_monitor(
            monitor,
            workflow,
            table,
            row,
            frame,
            sources,
            advice,
            importing,
            project=project,
            film_frame=export_frame,
            stopped=stopped_steps,
        )
        output = build_export_output(project, export_dir)
        dialog = build_export_dialog(
            project,
            output,
            name=name,
            frame_count=frame_count,
            ffmpeg=ffmpeg,
            lightcraft=lightcraft,
            running=running,
            film_frame=export_frame or (3, 2),
            picture=MonitorInput() if export_picture is None else export_picture,
            is_open=export_open,
            task=export_task,
            changed=changed,
            unusable=unusable,
            result=export_result,
            clean=export_clean,
            stopped=stopped_steps,
        )
        readout = build_readout(
            table, row, frame, project.clip_range, frame_count, project.export.fps
        )
        if damaged is not None:  # no value of the file is shown: the dialog never opens
            output = {"path": "", "default": True, "reason": damaged_reason(), "allowed": False}
            dialog = {"open": False, "locked": False}
            readout |= {"clock": CLOCK_DIM, "clock_dim": True}

        info = {
            "name": name,
            "parent": os.path.dirname(os.path.abspath(project.footage)).rstrip(os.sep) + os.sep,
            "footage": str(project.footage),
            "export_output": output,
            "export": dialog,
            "frame_count": frame_count,
            "clip_range": None if project.clip_range is None else list(project.clip_range),
            "caption": _caption_now(
                frame_count,
                None if damaged is not None else project.clip_range,
                1 in running,
                {} if scope is None else dict(zip(table["frames"], scope["time"], strict=False)),
            ),
            "meter_label": ""
            if metering is None
            else t("state.metered_label", done=metering[0], total=metering[1]),
            "log_note": (
                tn("state.reading_info", frame_count)
                if 1 in running and frame_count and table["rows"] == 0
                else ""
            ),
            "frame": frame,
            "keyframe_frames": [] if keyframe_frames is None else list(keyframe_frames),
            "browse_only": browse_only,
            "held": None if held is None else {"opener": held[1], "pid": held[0]},
            "damaged": None if damaged is None else {"items": list(damaged)},
            "keys": {"add": False, "remove": False, "reason": None} if keys is None else dict(keys),
            "table": table,
            "scope": _empty_scope() if scope is None else scope,
            "rev": rev,
            "sources": sources,
            "monitor": shown,
            "focus": {
                "step": _focus_step(steps),
                "token": focus_token,
                "refine": focus_refine,
            },
            "readout": readout,
            "play": {
                "playing": monitor.playing,
                "fps": monitor.fps,
                "fps_choices": list(FPS_CHOICES),
                "can_set": speed_reason is None,
            },
        }
    current = None if project is None else _folder_key(project.footage)
    return {
        "lang": language(),
        "strings": texts(*WEB_STRINGS),
        "project": info,
        "range": None
        if project is None
        else {
            "can_edit": edit["can_edit"],
            "reason": edit["reason"],
            "min_frames": MIN_CLIP_FRAMES,
            "fps": project.export.fps,
            "keyframe_outside": outside,
        },
        "region": None if project is None else region,
        "folders": {
            # nothing to pick: the photo folder is missing or holds no photo and no folder
            "empty": root_row is not None
            and not recent
            and (root_row["count"] is None or bool(root_row["dim"])),
            "root": folder_root,
            "top": _folder_state(root_row or folder_row_blank(folder_root), current),
            "rows": {
                path: [_folder_state(row, current) for row in rows]
                for path, rows in (folder_rows or {}).items()
            },
        },
        "recent": [
            {
                "path": item["path"],
                "name": Path(item["path"]).name or item["path"],
                "count": item["count"],
                "loaded": item["loaded"],
                "found": item["found"],
                "lapse": item["lapse"],
                "current": _folder_key(item["path"]) == current,
                **_folder_tip(
                    {
                        "path": item["path"],
                        "count": item["count"],
                        "lapse": item["lapse"],
                        "children": False,
                        "dim": False,
                        "found": item["found"],
                    },
                    _folder_key(item["path"]) == current,
                ),
            }
            for item in recent
        ],
        "steps": steps,
        "notice": None
        if notice is None
        else {"title": notice["title"], "text": notice["text"]}
        | ({"action": dict(notice["action"])} if "action" in notice else {})
        | ({"quiet": True} if notice.get("quiet") else {}),
        "diagnostics": build_diagnostics(**(diagnostics or {"offer": False, "package": None})),
        "tips": _fixed_tips(steps, info, speed_reason, len(outside)),
        "tools": {
            "lightcraft": {
                "on": lightcraft.configured and lightcraft_works and not unusable,
                "label": "LIGHTCRAFT"
                + ("" if lightcraft_version is None else f" {lightcraft_version}"),
                "tip_alert": not lightcraft.configured or lightcraft_alert != "",
                "tip": t("tool.lightcraft")
                + "\n"
                + (
                    lightcraft_alert or state_word("available")
                    if lightcraft.configured
                    else t("tool.lightcraft_missing", missing=_list(lightcraft.missing))
                ),
            },
            "ffmpeg": {
                "on": ffmpeg,
                "label": "FFMPEG",
                "tip_alert": not ffmpeg,
                "tip": t("tool.ffmpeg")
                + "\n"
                + (state_word("available") if ffmpeg else t("tool.ffmpeg_missing")),
            },
        },
        "status_line": browse_only_line()
        if browse_only
        else damaged_line()
        if damaged is not None
        else held_line(held[1], held[0])
        if held is not None
        else _status_line(steps, metering, frame_count if imported else None, phase),
    }


def build_diagnostics(offer: bool, package: Mapping[str, Any] | None) -> dict[str, Any]:
    """`offer`: the notice has the key 导出诊断包. `dialog`: the dialog's headline, its text and
    the files of the package (`Session.package`), None while it is closed."""
    if package is None:
        return {"offer": offer, "dialog": None}
    tone, title, text = "plain", t("diagnostics.files_title"), t("diagnostics.contents")
    if package["saved"] is not None:
        tone, title, text = "ok", t("diagnostics.saved_title"), str(package["saved"])
    elif package["error"] is not None:
        tone, title, text = "warn", t("diagnostics.not_saved_title"), package["error"]
    files = [{"name": name, "size": size_text(len(content))} for name, content in package["files"]]
    return {
        "offer": offer,
        "dialog": {"tone": tone, "title": title, "text": text, "files": files},
    }


def _focus_step(steps: Sequence[Mapping[str, Any]]) -> int:
    """UI-R20 item 8: the step the page selects after a folder loads. A running step; else the
    first that is stale, unfinished or advised (step 1 with its range choice pending too); else the
    first that can be run; else step 1. A step that is blocked or not configured is never chosen."""
    for entry in steps:
        if entry["state_code"] == "running":
            return entry["step"]
    open_steps = [e for e in steps if e["blocked"] is None and e["state_code"] != "not_configured"]
    for entry in open_steps:
        pending = entry["step"] in (1, 2) and entry["execute"]["style"] == "orange"
        if entry["state_code"] in ("stale", "cancelled") or entry["suggested"] or pending:
            return entry["step"]
    for entry in open_steps:
        if entry["state_code"] == "available":
            return entry["step"]
    return 1


def _folder_key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def folder_row_blank(root: str) -> dict[str, Any]:
    """The root's row before it is read: no count, no flag."""
    return {
        "name": root,
        "path": root,
        "count": None,
        "lapse": False,
        "children": False,
        "dim": False,
    }


def _folder_state(row: Mapping[str, Any], current: str | None) -> dict[str, Any]:
    """A folder row as the state shows it: its fields, `current` and its tip."""
    is_current = _folder_key(row["path"]) == current
    return {**row, "current": is_current, **_folder_tip(row, is_current)}


def _hidden(entry: os.DirEntry) -> bool:
    if entry.name.startswith("."):
        return True
    try:
        attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))


def _entries(folder: str | Path) -> list[os.DirEntry] | None:
    """The first-level entries of `folder` (names and kinds only), None when it cannot be read."""
    try:
        with os.scandir(folder) as scan:
            return list(scan)
    except OSError:
        return None


def _is_dir(entry: os.DirEntry) -> bool:
    try:
        return entry.is_dir()
    except OSError:
        return False


def _is_file(entry: os.DirEntry) -> bool:
    try:
        return entry.is_file()
    except OSError:
        return False


def _folder_info(path: str | Path, inner: list[os.DirEntry] | None) -> dict[str, Any]:
    """`count`, `lapse`, `children` and `dim` of the folder at ``path`` from its first-level entries
    ``inner`` (None when it cannot be read)."""
    count = None
    lapse = children = False
    if inner is not None:
        count = sum(1 for e in inner if e.name.lower().endswith(".arw") and _is_file(e))
        lapse = any(e.name == ".lapse" and _is_dir(e) for e in inner)
        children = any(_is_dir(e) and not _hidden(e) for e in inner)
    return {
        "path": str(path),
        "count": count,
        "lapse": lapse,
        "children": children,
        "dim": inner is not None and count == 0 and not children,
    }


def folder_row(folder: str | Path) -> dict[str, Any]:
    """The same fields as a `list_folders` row for ``folder`` itself (the root of the folder
    screen), its name being the whole path. Only names are read."""
    return {"name": str(folder), **_folder_info(folder, _entries(folder))}


def list_folders(folder: str | Path) -> list[dict[str, Any]]:
    """The folder screen's rows (SEQ-R13) for the direct sub-folders of `folder`, in natural order:
    `{"name", "path", "count", "lapse", "children", "dim"}`. `count` is the number of first-level
    `.arw` files (None when the folder cannot be read), `lapse` whether it has a `.lapse` folder,
    `children` whether it has a sub-folder, `dim` whether it has no photo and no sub-folder (false
    when unreadable). Dot-named and system-hidden folders are not listed. Only names are read: no
    file is opened, nothing is written and nothing is listed deeper than the sub-folders
    themselves (and their own names, for `children` and `dim`).
    """
    entries = _entries(folder)
    if entries is None:
        return []
    rows = []
    for entry in sorted(entries, key=lambda e: natural_key(e.name)):
        if not _is_dir(entry) or _hidden(entry):
            continue
        info = _folder_info(Path(folder) / entry.name, _entries(entry.path))
        rows.append({"name": entry.name, **info})
    return rows


def _folder_tip(row: Mapping[str, Any], current: bool) -> dict[str, Any]:
    """A folder row's tip (UI-R12): the full path, then its state; amber for a missing folder."""
    count = row["count"]
    if current:
        state = t("folder.current")
    elif row.get("found") is False:
        state = t("folder.not_found")
    elif row["dim"]:
        state = t("folder.no_arw_dim")
    elif count:
        state = tn("scan.arw", count) + (t("folder.has_data") if row["lapse"] else "")
    elif row["children"]:
        state = t("folder.expand")
    else:
        state = t("folder.unreadable") if count is None else t("folder.no_arw")
    # the path breaks after a separator, never inside a folder name with spaces
    path = str(row["path"]).replace(" ", "\u00a0").replace("\\", "\\\u200b").replace("/", "/\u200b")
    return {"tip": f"{path}\n{state}", "tip_alert": row.get("found") is False}


def photos_root(env: Mapping[str, str] | None = None, home: Path | None = None) -> Path:
    """The folder screen's root: `LAPSE_PHOTOS_DIR` or the user's setting when it is an existing
    folder, else the user's Pictures folder. Without `env` the environment is read after
    `load_env_local`, then the settings (`lapse.env.setting`)."""
    if env is None:
        load_env_local()
        value, _ = setting("LAPSE_PHOTOS_DIR")
    else:
        value = env.get("LAPSE_PHOTOS_DIR", "")
    if value and os.path.isdir(value):
        return Path(value)
    return (Path.home() if home is None else Path(home)) / "Pictures"


def state_json(state: dict[str, Any]) -> str:
    return json.dumps(state, sort_keys=True, ensure_ascii=False)


PATCH_ITEMS = 32
WEB_STRINGS = (
    "web.",
    "column.",
    "source.name.",
    "source.state.",
    "state.stale",
    "caption.clip",
    "caption.frames.",
    "range.display",
    "range.frames.",
)  # the ids of the page's own words (I18N-R5)


def _same(a: Any, b: Any) -> bool:
    return a is b or (type(a) is type(b) and a == b)


def _diff(old: Any, new: Any) -> dict[str, Any] | None:
    """The change from `old` to `new` as a node, None when equal: `{"s": value}` replaces,
    `{"d": {key: node}}` changes the listed keys of a dict with the same keys, `{"l": {index:
    node}}` the listed items of a list of dicts of the same length and `{"i": {index: item}}`
    sets the listed items (the new values themselves) of another list of the same length when at
    most `PATCH_ITEMS` differ."""
    if _same(old, new):
        return None
    if isinstance(old, dict) and isinstance(new, dict) and old.keys() == new.keys():
        changes = {key: _diff(old[key], new[key]) for key in new}
        return {"d": {key: node for key, node in changes.items() if node is not None}}
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        if all(isinstance(item, dict) for item in new):
            changes = {str(i): _diff(a, b) for i, (a, b) in enumerate(zip(old, new, strict=True))}
            return {"l": {key: node for key, node in changes.items() if node is not None}}
        items = {
            str(i): b for i, (a, b) in enumerate(zip(old, new, strict=True)) if not _same(a, b)
        }
        if len(items) <= PATCH_ITEMS:
            return {"i": items}
    return {"s": new}


def _apply(old: Any, node: Mapping[str, Any]) -> Any:
    """`old` with the changes of `node`; what it does not change is shared, not copied."""
    if "s" in node:
        return node["s"]
    if "d" in node:
        return {**old, **{key: _apply(old[key], change) for key, change in node["d"].items()}}
    if "i" in node:
        items = list(old)
        for key, item in node["i"].items():
            items[int(key)] = item
        return items
    items = list(old)
    for key, change in node["l"].items():
        items[int(key)] = _apply(items[int(key)], change)
    return items


def apply_patch(state: dict[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    """The state a page holds after it merges `patch` (the `patch` value of `state_payload`)."""
    return _apply(state, patch)


def state_payload(sent: dict[str, Any] | None, state: dict[str, Any]) -> str:
    """The text to send the page, which holds `sent` (None: nothing yet). The complete state text
    when a project opens or closes, its folder or its table and curves (`project.rev`) change;
    otherwise `{"patch": node}` with only what differs from `sent` (a progress tick, a played
    frame); an empty patch when nothing differs, which still tells the page a state arrived (a
    dragged frame of the scope ends with the first state after it)."""
    old, new = None if sent is None else sent["project"], state["project"]
    if old is None or new is None or old["footage"] != new["footage"] or old["rev"] != new["rev"]:
        return state_json(state)
    node = _diff(sent, state) or {"d": {}}
    return json.dumps({"patch": node}, sort_keys=True, ensure_ascii=False)
