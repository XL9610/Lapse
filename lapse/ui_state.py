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
also carry `action` = `{"label", "key"}` (only the damaged-project notices do, `key` is `repair`),
which the page draws as one orange key beside 关闭. `build_state` emits `action` only when present.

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
`status_line` the one-sentence status line (UI-R23).

The key frame keys (KF-R2): `project.keys` is `{add, remove, reason}` from `Session.key_state`,
whether 加关键帧 and 移除 and the shortcuts 1 and 0 can be pressed on the cursor frame; `reason` is
the second line of their tips.

Process keys (UI-R2): each step carries `state` (the seven words 可用, 运行中, 已完成, 过期, 未完成,
不需要, 未配置), `lamp` ("green", "amber", "white" or "off"), `small` (the key's small line) and
`small_amber`. A running step comes first, then 未配置, then 未完成 (a step in `cancelled`, the
percent when it was cancelled or `(done, total)` for step 1, or a step that completed before
(`workflow.runs`), which survives reopening; only while its status is not done, so a done step 3
stays 已完成), then the workflow words. `suggested` is the amber 建议 of a 可用 step 6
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
"action", "tip"}` per the UI-R15 table: style "orange" (the one key to press now) or "plain",
action "run", "cancel", "open_export" (step 7) or None. A parameter (UI-R8, UI-R9) is `{"key",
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
scores known the step 6 display also lists "最高分 x.xxxx".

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
and `size` (of the photo), `stale` (the source is 过期), `output` ("16:9 输出" or "9:16 输出") with
`crop` (`{"x0", "x1", "y0", "y1"}` as fractions of the photo, EXP-R4) when the photo's ratio differs
from the export's, and, without an image, `missing` ("未生成") with one `reason` line (never another
source's image). For 视觉预览 while step 5 is not done only the key frames of the clip range have
an image, and a frame without one reads 未生成 with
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
choices `size`, `fps`, `crf`, `engine` (each with its value, its options and the texts beside them),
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
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from lapse.core.export_settings import CRF_HIGH_QUALITY, CRF_LOW_QUALITY
from lapse.core.frames import natural_key
from lapse.core.grading import GradeChange, grade_summary
from lapse.core.project import DeflickerSettings, ExportSettings, LevelSettings, Project
from lapse.core.visual import flagged
from lapse.core.workflow import Change, Status, Workflow, export_check
from lapse.env import load_env_local
from lapse.export import check_output, default_file_name
from lapse.lightcraft import LightCraftConfig
from lapse.lock import UNKNOWN_PID

STEP_NAMES = (
    "打开文件夹",
    "关键帧",
    "LightCraft 编辑",
    "读回并过渡",
    "视觉预览",
    "视觉去闪",
    "渲染导出",
)
# The headless steps a UI step runs (UI-R15): step 4 is headless steps 3 and 4.
HEADLESS_STEPS = {1: (1, 1), 4: (3, 4), 5: (5, 5), 6: (6, 6)}
LIGHTCRAFT_STEPS = frozenset({3, 4, 5})
STALE_REASONS = {
    Change.CLIP_RANGE: "剪辑范围有改动",
    Change.KEYFRAMES: "关键帧有改动",
    Change.LC_GRADES: "调色有改动",
    Change.LEVEL: "亮度平滑设置有改动",
    Change.CURVE: "过渡方式有改动",
    Change.MASK_TRANSITION: "蒙版过渡设置有改动",
    Change.REGION: "参考区域有改动",
    Change.DEFLICKER_PARAMS: "去闪参数有改动",
    Change.EXPORT_SETTINGS: "导出引擎有改动",
}
NEEDS = {2: (1,), 3: (1,), 4: (1,), 5: (1, 4), 6: (1, 4, 5), 7: (1,)}
STRENGTH_STEP = 5
THRESHOLD_STEP = 0.005
THRESHOLD_RANGE = (0.005, 0.2)
RADIUS_RANGE = (1, 15)
RUNNING_TEXT = {1: "正在测光和生成浏览图", 3: "正在 LightCraft 中编辑"}
ABOUT = (
    "扫描素材文件夹：读 EXIF、测光、找断档和疑似乱帧",
    "标记关键帧，在 LightCraft 里只调这些帧（1 添加 · 0 移除）",
    "在 LightCraft 中给关键帧调色；调完回来运行步骤 4",
    "读回关键帧的调色参数，在关键帧之间过渡，并自动平滑曝光",
    "用每帧参数渲染小图，得到渲染后亮度曲线",
    "按渲染后亮度去掉残余闪动；有帧超过阈值时建议运行",
    "第 7 步：渲染导出。打开导出对话框",
)
EXPORT_CAUSES = {"stale": "已过期", "unfinished": "没有跑完", "rerun": "重跑过"}
NOT_NEEDED_WHY = {6: "没有帧超过阈值"}
TIPS = {
    "columns": {
        "index": "全序列的绝对帧号，和文件顺序一致",
        "file": "RAW 文件名",
        "time": "拍摄时间（EXIF）",
        "shutter": "快门速度",
        "aperture": "光圈",
        "iso": "感光度",
        "key": "关键帧：在 LightCraft 里只调这些帧",
        "raw": "拍摄亮度：由曝光参数和画面测光得到，单位 EV",
        "correction": "曝光修正：步骤 4 为抹平相邻帧的曝光台阶加的修正，单位 EV",
        "rendered": "渲染后亮度：视觉预览测得的实际亮度",
        "score": "去闪分数：这一帧相对前后帧的残余闪动，超过阈值时以琥珀色标出",
        "flags": "标记：疑似乱帧、断档、补值",
    },
    "legend": {
        "raw": "由曝光参数和画面测光得到的每帧亮度",
        "target": "步骤 4 自动平滑曝光后的目标亮度",
        "rendered": "步骤 5 视觉预览测得的实际亮度",
        "deflick": "步骤 6 视觉去闪之后的亮度",
        "keys": "关键帧的位置；点标记跳到那一帧",
        "suspect": "色带上的橙红条纹：疑似乱帧的区间",
        "range": "斜线部分在剪辑范围之外，不导出",
    },
    "transport": {
        "previous": "上一帧（←）",
        "play": "播放 / 暂停（空格）",
        "next": "下一帧（→）",
        "speed": "成片帧率，播放也按它走",
        "add_key": "在当前帧添加关键帧（1）",
        "remove_key": "移除当前帧的关键帧（0）",
    },
    "sources": {
        "browse": "浏览图：监视器显示快速生成的浏览图",
        "visual": "视觉预览：监视器显示步骤 5 渲染出的预览",
        "deflick": "去闪后：监视器显示步骤 6 去闪之后的画面",
    },
    "controls": {
        "close_notice": "关闭提示",
        "repair": "一键修复：修好项目文件里不合法的值",
        "decrease": "减小屏上反白的参数",
        "increase": "增大屏上反白的参数",
        "keyframe": "关键帧标记",
    },
}
COLUMNS = (
    ("index", "序号"),
    ("file", "文件名"),
    ("time", "时间"),
    ("shutter", "快门"),
    ("aperture", "光圈"),
    ("iso", "ISO"),
    ("key", "◆"),
    ("raw", "亮度"),
    ("correction", "修正"),
    ("rendered", "渲染后"),
    ("score", "去闪"),
    ("flags", "标记"),
)
SOURCES = (("browse", "浏览图"), ("visual", "视觉预览"), ("deflick", "去闪后"))
BROWSE_ONLY_REASON = "这个文件夹不能写入，只能浏览"
BROWSE_ONLY_LINE = "只能浏览 · 结果不会保存"


def held_reason(opener: str, pid: int) -> str:
    """PRJ-R7, UI-R11: a live other process holds the folder; ``opener`` is its display name."""
    if pid == UNKNOWN_PID:
        return "这个文件夹的锁文件读不出来，可能正被另一个程序使用，现在只能浏览"
    return f"这个文件夹正被 {opener} 使用（进程 {pid}），现在只能浏览"


DAMAGED_REASON = "项目文件损坏，先修复"
DAMAGED_LINE = "项目文件损坏 · 先修复"


def held_line(opener: str, pid: int) -> str:
    if pid == UNKNOWN_PID:
        return "锁文件读不出来 · 只能浏览"
    return f"被 {opener} 使用 · 只能浏览"


SOURCE_IDS = tuple(source_id for source_id, _ in SOURCES)
FPS_CHOICES = (24, 25, 30)
OUTPUT_RATIOS = {"16:9 输出": 16 / 9, "9:16 输出": 9 / 16}
STATES = ("可用", "运行中", "已完成", "过期", "未完成", "不需要", "未配置")
ACTION_STATES = ("过期", "未完成", "未配置")


def _step_state(
    workflow: Workflow,
    step: int,
    lightcraft: LightCraftConfig,
    running: Collection[int],
    cancelled: Mapping[int, Any],
) -> tuple[str, str]:
    if step in running:
        return "运行中", ""
    if step in LIGHTCRAFT_STEPS and not lightcraft.configured:
        return "未配置", "、".join(lightcraft.missing)
    if workflow.status(step) is Status.NOT_DONE and (
        step in cancelled or workflow.runs.get(step, 0) > 0
    ):
        return "未完成", "上次没有跑完"
    if workflow.is_stale(step):
        reasons = [STALE_REASONS[cause] for cause in workflow.stale_causes(step)]
        reasons += [STEP_NAMES[s - 1] + "没有跑完" for s in workflow.upstream_causes(step)]
        export = workflow.export_cause() if step == 7 else None
        if export is not None:
            reasons.append(STEP_NAMES[export[0] - 1] + EXPORT_CAUSES[export[1]])
        return "过期", "、".join(dict.fromkeys(reasons))
    if workflow.status(step) is Status.NOT_NEEDED:
        return "不需要", ""
    if workflow.status(step) is Status.DONE:
        return "已完成", ""
    return "可用", ""


def _ever_done(workflow: Workflow, step: int) -> bool:
    return workflow.status(step) is Status.DONE or workflow.runs.get(step, 0) > 0


def _blocker(
    workflow: Workflow, step: int, step_one_running: bool, has_keys: bool = True
) -> int | None:
    """UI-R2 还不能做: the first earlier step that never completed, None when step can run.
    Steps 3 and 4 also need key frames or a recorded step 2 (WF-R6a)."""
    if step == 1:
        return None
    if step_one_running:
        return 1
    found = next((n for n in NEEDS[step] if not _ever_done(workflow, n)), None)
    if (
        found is None
        and step in (3, 4)
        and not (has_keys or _ever_done(workflow, 2) or _ever_done(workflow, step))
    ):
        return 2
    return found


def export_rerun(workflow: Workflow, settings: ExportSettings) -> tuple[int, ...]:
    """WF-R4: the steps to re-run before export. None with the fallback engine (EXP-R8), which
    reads no keyframe, grading, preview or deflicker result."""
    if settings.engine == "fallback":
        return ()
    return export_check(workflow, settings.apply_deflicker).rerun


def _rerun_text(rerun: tuple[int, ...]) -> str | None:
    """WF-R4: the steps to re-run before export by name, or None when nothing is needed."""
    if not rerun:
        return None
    return "重跑" + "、".join(STEP_NAMES[s - 1] for s in rerun) + "，然后导出"


def _readback(step: int, state: str, changes: list[GradeChange] | None, *, short: bool) -> str:
    """The step 4 read-back line (LC-AC6): the full summary for the tip, only the count of changed
    key frames for the display (the strip is narrow); empty outside a plain state."""
    if step != 4 or changes is None or state not in ("已完成", "可用"):
        return ""
    if not short:
        return f"读回：{grade_summary(changes)}"
    return f"读回 {len(changes)} 个关键帧有改动" if changes else "读回没有变化"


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
        why = "还不能做：先在文件夹屏里点一个带数字的文件夹"
    elif blocker is not None:
        why = f"还不能做：需要先完成步骤 {blocker} {STEP_NAMES[blocker - 1]}"
    elif state == "运行中":
        why = "运行中" if percent is None else f"运行中 {percent}%"
    elif readback:
        why = readback
    elif state == "已完成":
        why = state
    elif advice is not None:
        why = f"建议做视觉去闪：{len(advice['frames'])} 帧超过阈值"
    elif state == "可用":
        why = "可以运行"
    elif state == "不需要":
        why = "不需要：" + NOT_NEEDED_WHY.get(step, "当前没有需要处理的内容")
    else:
        why = f"{state} · {detail}"
    return f"{ABOUT[step - 1]}\n{why}"


def _needs_action(state: str, advice: Any, blocker: int | None, no_project: bool) -> bool:
    """UI-R12: the tip's state line is amber when the key is stale, unconfigured, unfinished,
    advised or cannot be used yet."""
    return no_project or blocker is not None or advice is not None or state in ACTION_STATES


def _phrase(entry: Mapping[str, Any]) -> tuple[str, bool]:
    """A step's state as the second tip line of the things that depend on it, and whether it needs
    action."""
    n, state = entry["step"], entry["state"]
    if state == "已完成":
        return f"步骤 {n} 已完成", False
    if state == "过期":
        return f"步骤 {n} 已过期，需要重跑", True
    if state == "未配置":
        return f"步骤 {n} 没有配置", True
    if state == "运行中":
        return f"步骤 {n} 正在运行", False
    if state == "不需要":
        return f"步骤 {n} 不需要运行", False
    if entry["blocked"] is not None:
        return f"步骤 {n} 还不能做", True
    return f"步骤 {n} 还没有运行", n != 6 or entry["suggested"]


def _key_tip(keys: Mapping[str, Any], which: str) -> tuple[str, bool]:
    """The second tip line of a key frame key: why it cannot be pressed, else the cursor frame."""
    if keys["reason"] is None:
        return "当前帧不能改关键帧", True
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
        return f"被 {held[1]} 使用"
    if damaged is not None:
        return "项目文件损坏，先修复"
    if browse_only:
        return "只能浏览"
    if running:
        return f"正在运行步骤 {min(running)}"
    return None


def _fixed_tips(
    steps: Sequence[Mapping[str, Any]],
    info: Mapping[str, Any] | None,
    speed_reason: str | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """The fixed tips (UI-R12), each `{"text", "alert"}`: `text` is two lines, the `TIPS` text and
    the state of the open project, `alert` is true when that state needs action."""
    none = ("没有打开的项目", True)
    if info is None:
        have = raw = target = rendered = score = keys = suspect = clip = marks = correction = none
        transport_state = {key: none for key in TIPS["transport"]}
        source_state = {key: none for key in SOURCE_IDS}
    else:
        table, scope, play = info["table"], info["scope"], info["play"]
        rows = table["rows"]
        have = (f"共 {rows} 帧", False) if rows else ("还没有数据，先运行步骤 1", True)
        raw = ("已测光", False) if rows else have
        advice = steps[5]["advice"]
        score = _phrase(steps[4])
        if steps[4]["state"] == "已完成":
            score = (
                (f"{len(advice['frames'])} 帧超过阈值", True)
                if advice
                else ("没有帧超过阈值", False)
            )
        count = len(info["keyframe_frames"])
        keys = (f"{count} 个关键帧", False) if count else ("还没有关键帧", False)
        marked = sum(1 for m in table["marks"] if m)
        marks = (f"{marked} 帧有标记", False) if marked else ("没有标记", False)
        correction = _phrase(steps[3])
        rendered = _phrase(steps[4])
        target = (
            ("自动平滑曝光已关，曲线画成虚线", False)
            if scope["target_dashed"]
            else ("自动平滑曝光已开", False)
        )
        suspect = (
            (f"{len(scope['suspect'])} 帧疑似乱帧或断档", False)
            if scope["suspect"]
            else ("没有疑似乱帧", False)
        )
        clip_range = info["clip_range"]
        clip = (
            (f"剪辑范围 {clip_range[0]:04d}–{clip_range[1]:04d}", False)
            if clip_range
            else ("没有设置剪辑范围，导出全部帧", False)
        )
        frame_text = (f"当前帧 {info['frame']:04d}", False)
        transport_state = {
            "previous": frame_text,
            "next": frame_text,
            "play": ("正在播放" if play["playing"] else "已暂停", False),
            "speed": (
                (f"当前 {play['fps']} 帧/秒", False)
                if speed_reason is None
                else (speed_reason, True)
            ),
            "add_key": _key_tip(info["keys"], "add"),
            "remove_key": _key_tip(info["keys"], "remove"),
        }
        source_state = {
            s["id"]: (f"当前帧：{s['state']}", s["state"] != "正常") for s in info["sources"]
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
        "close_notice": ("这条提示不会自动消失", False),
        "repair": ("原来的文件另存为 project.damaged.json", False),
        "decrease": ("只有步骤 4 和 6 有参数可调", False),
        "increase": ("只有步骤 4 和 6 有参数可调", False),
        "keyframe": ("点一下，当前帧跳到这里", False),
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
            key: {"text": f"{first}\n{states[group][key][0]}", "alert": states[group][key][1]}
            for key, first in TIPS[group].items()
        }
        for group in TIPS
    }


def _percent_text(cancelled: Any) -> str:
    if cancelled is None:
        return ""
    if isinstance(cancelled, tuple):
        return f"{cancelled[0]} / {cancelled[1]}"
    return f"{cancelled}%"


def time_text(remaining: float | None) -> str:
    """The remaining time of the step display's figure: 正在估算 until it is known."""
    if remaining is None:
        return "正在估算"
    if int(remaining + 0.5) < 60:
        return f"约 {max(int(remaining + 0.5), 1)} 秒"
    minutes = int(remaining / 60 + 0.5)
    if remaining < 3600 and minutes < 60:
        return f"约 {minutes} 分钟"
    hours, minutes = divmod(minutes, 60)
    return f"约 {hours} 小时" + (f" {minutes} 分钟" if minutes else "")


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
    if state == "运行中" and step == 1 and metering is not None:
        return f"{metering[0]} / {metering[1]}", False
    if state == "运行中":
        return ("运行中" if percent is None else f"运行中 {percent}%"), False
    if state == "未完成":
        text = _percent_text(cancelled)
        return ("未完成 " + text).strip(), True
    if suggested:
        return "建议", True
    return state, state == "过期"


def _lamp(state: str, suggested: bool) -> str:
    if state == "运行中":
        return "white"
    if state == "已完成":
        return "green"
    if state in ("过期", "未完成") or suggested:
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
            "强度",
            f"{value:g}%",
            value,
            clamp(value - STRENGTH_STEP, 0, 100),
            clamp(value + STRENGTH_STEP, 0, 100),
        )

    if step == 4:
        return [
            parameter(
                "level_enabled",
                "平滑曝光",
                "开" if level.enabled else "关",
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
                "阈值",
                f"{threshold:.3f}",
                threshold,
                round(clamp(threshold - THRESHOLD_STEP, THRESHOLD_RANGE[0], THRESHOLD_RANGE[1]), 3),
                round(clamp(threshold + THRESHOLD_STEP, THRESHOLD_RANGE[0], THRESHOLD_RANGE[1]), 3),
            ),
            parameter(
                "radius",
                "半径",
                f"{radius} 帧",
                radius,
                int(clamp(radius - 1, RADIUS_RANGE[0], RADIUS_RANGE[1])),
                int(clamp(radius + 1, RADIUS_RANGE[0], RADIUS_RANGE[1])),
            ),
            strength("strength", deflicker.strength),
        ]
    return []


def _detection_text(
    counts: tuple[int, int], frame_count: int, suggested: tuple[int, int] | None
) -> str:
    """Step 1's result once it is done (UI-R20 item 6): the gaps, the stray frames and the range."""
    gaps, stray = counts
    if gaps + stray == 0:
        return f"{frame_count} 帧 · 没有断档和乱帧"
    first, last = (0, frame_count - 1) if suggested is None else suggested
    return f"断档 {gaps} 处 · 疑似乱帧 {stray} 张 · 建议剪辑 {first:04d}–{last:04d}"


def _scan_text(
    step: int, project: Project | None, frame_count: int | None, previews: int | None, scores
) -> str:
    """What the selected step knows about its result: scan, keyframes, previews, top score."""
    keys = 0 if project is None else len(project.keyframes)
    if step == 1 and frame_count is not None:
        return f"{frame_count} 张 ARW"
    if step == 2:
        if not keys:
            return "还没有关键帧 · 可以采用建议，或在当前帧按 1 自己添加"
        return f"{keys} 个关键帧 · 在当前帧按 1 添加、0 移除"
    if step == 3:
        return f"在 LightCraft 中给 {keys} 个关键帧调色，调完回来运行步骤 4"
    if step == 5 and previews is not None:
        return "还没有预览" if not previews else f"已有 {previews} 张预览"
    if step == 6 and scores is not None and len(scores) > 0:
        return f"最高分 {max(scores):.4f}"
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
) -> dict[str, Any]:
    title = f"{step} {STEP_NAMES[step - 1]}"
    bar = None
    tone = "plain"
    if no_project and step == 1:
        title, text, tone = "没有载入序列", "在文件夹屏里点一个带数字的文件夹", "muted"
    elif state == "运行中" and step == 1 and metering is not None:
        done, total, remaining = metering
        text = "测光和生成浏览图"
        bar = {
            "percent": done * 100 // total if total else 0,
            "text": f"{done} / {total} · {time_text(remaining)}",
        }
    elif state == "运行中":
        text = phase or "运行中"
        bar = {"percent": percent, "text": "" if percent is None else f"{percent}%"}
    elif blocker is not None:
        text, tone = f"需要先完成步骤 {blocker} {STEP_NAMES[blocker - 1]}", "muted"
    elif state == "未配置":
        text, tone = "未配置 · 需要在 .env.local 里设置 " + detail, "amber"
    elif state == "未完成" and step == 1 and isinstance(cancelled, tuple):
        text, tone = f"已完成 {cancelled[0]} / {cancelled[1]} 帧，再次运行会从这里继续", "amber"
    elif state == "未完成":
        where = detail if stopped_phase is None else f"停在{stopped_phase}"
        text = ("未完成 " + _percent_text(cancelled)).strip() + " · " + where
        tone = "amber"
    elif state == "过期":
        text, tone = f"过期 · {detail}", "amber"
    elif advice is not None:
        text, tone = " · ".join(part for part in (advice["text"], scan) if part), "amber"
    else:
        text = " · ".join(part for part in (state, scan, readback) if part)
        if step == 2:
            text = scan
        tone = "muted"
    shown = [] if state in ("运行中", "未配置") or blocker is not None else parameters
    return {
        "title": title,
        "text": text,
        "tone": tone,
        "bar": bar,
        "parameters": shown,
        "choice": None,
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
) -> dict[str, Any]:
    """The execute key (UI-R15): the one action the selected step can do now."""
    label, sub, style, action = "—", "", "plain", None
    if no_project and step == 1:
        label = "等待选择"
    elif state == "运行中":
        label, sub, action = (
            ("停止测光", "已测的保留", "cancel")
            if step == 1
            else ("取消", "已完成的保留", "cancel")
        )
    elif blocker is not None or step == 2:
        pass
    elif state == "未配置":
        label = "未配置"
    elif state == "不需要":
        label, sub = "不需要运行", NOT_NEEDED_WHY.get(step, "当前没有需要处理的内容")
    elif step == 7:
        label, sub, action = "打开导出…", "步骤 7", "open_export"
        style = "orange" if state in ("可用", "过期") else "plain"
    elif step == 3:
        label, action = "在 LightCraft 中打开", "run"
        sub, style = ("再次编辑", "plain") if state == "已完成" else ("", "orange")
    elif state == "已完成" and step == 1:
        label = "已完成"
    elif state == "已完成":
        label, sub, action = f"重跑步骤 {step}", "结果是最新的", "run"
    else:
        label = ("重跑" if ever_done else "运行") + f"步骤 {step}"
        sub = detail if advice is None else advice["text"].removeprefix("建议 · ")
        style, action = "orange", "run"
    enabled = action is not None
    if state == "运行中" and step == 1:
        kept = (
            "已测的会保留" if not metering or not metering[0] else f"已测的 {metering[0]} 帧会保留"
        )
        sub_tip = f"{kept}，再次运行从这里继续"
        tip = f"执行键：做选中步骤现在能做的那一个动作\n{label} · {sub_tip}"
    else:
        tip = "执行键：做选中步骤现在能做的那一个动作\n" + (f"{label} · {sub}" if sub else label)
    return {
        "label": label,
        "sub": sub,
        "enabled": enabled,
        "style": style,
        "action": action,
        "tip": tip,
        "tip_alert": _needs_action(state, advice, blocker, no_project),
    }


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
    its execute key into the range choice, and its display gets the key 保留全部 while the choice
    is pending. Edits ``entry`` (step 1) in place; with no choice to make it stays 已完成."""
    if suggested is None or not frame_count:
        return
    everything = (0, frame_count - 1)
    if suggested == everything:
        return

    def span(frames: tuple[int, int]) -> str:
        return f"{frames[0]:04d}–{frames[1]:04d}"

    def sub(frames: tuple[int, int]) -> str:
        return f"{span(frames)} · {frames[1] - frames[0] + 1} 帧"

    current = project.clip_range
    pending = not project.range_chosen
    if pending:
        label, target, action = "采用建议范围", suggested, "adopt_range"
    elif current == suggested:
        label, target, action = "改为保留全部", everything, "keep_all"
    else:
        label, target, action = "改回建议范围", suggested, "adopt_range"
    reason = None
    if browse_only:
        reason = BROWSE_ONLY_REASON
    elif held is not None:
        reason = held_reason(held[1], held[0])
    elif running:
        step = next(iter(running))
        reason = f"步骤 {step} {STEP_NAMES[step - 1]} 正在运行"

    def tip(label: str, target: tuple[int, int], about: str) -> str:
        if reason is not None:
            state = reason
        else:
            verb = "保持" if current == target else "改为"
            state = f"{label} · 剪辑范围{verb} {span(target)}（{target[1] - target[0] + 1} 帧）"
        return f"{about}\n{state}"

    entry["execute"] = {
        "label": label,
        "sub": sub(target),
        "enabled": reason is None,
        "style": "orange" if pending else "plain",
        "action": action,
        "tip": tip(label, target, "执行键：做选中步骤现在能做的那一个动作"),
        "tip_alert": pending,
    }
    if pending:
        entry["display"]["choice"] = {
            "label": "保留全部",
            "enabled": reason is None,
            "action": "keep_all",
            "tip": tip("保留全部", everything, "保留全部：不用建议范围，剪辑范围用全部帧"),
            "tip_alert": False,
        }


def _keys_key(
    entry: dict[str, Any],
    suggested_keys: int | None,
    running: Collection[int],
    browse_only: bool,
    held: tuple[int, str] | None,
) -> None:
    """WF-R6a, UI-R15: step 2 with step 1 done and no key frames offers the orange 采用建议关键帧
    key and the amber 建议 lamp, also after the user removed them all. Edits ``entry`` (step 2)
    in place; without a suggestion (or a running step 1) the key stays —."""
    reason = None
    if browse_only:
        reason = BROWSE_ONLY_REASON
    elif held is not None:
        reason = held_reason(held[1], held[0])
    elif running:
        step = next(iter(running))
        reason = f"步骤 {step} {STEP_NAMES[step - 1]} 正在运行"
    about = "执行键：做选中步骤现在能做的那一个动作"
    label, sub = "采用建议关键帧", f"{suggested_keys} 个"
    entry["execute"] = {
        "label": label,
        "sub": sub,
        "enabled": reason is None,
        "style": "orange",
        "action": "adopt_keys",
        "tip": f"{about}\n{label} · {sub}" if reason is None else f"{about}\n{reason}",
        "tip_alert": True,
    }
    if reason is None:
        entry["suggested"] = True
        entry["lamp"] = "amber"
        entry["small"], entry["small_amber"] = "建议", True
        entry["display"]["text"] = f"建议 · {entry['display']['text']}"
        entry["display"]["tone"] = "amber"
        entry["tip"] = f"{ABOUT[1]}\n建议 · 采用建议关键帧"
        entry["tip_alert"] = True


def _status_line(
    steps: Sequence[Mapping[str, Any]],
    metering: tuple[int, int, float | None] | None = None,
    imported: int | None = None,
) -> str:
    for entry in steps:
        if entry["state"] == "运行中":
            text = RUNNING_TEXT.get(entry["step"], "正在" + entry["name"])
            if entry["step"] == 1 and metering is not None:
                return f"{text} · {metering[0]} / {metering[1]}"
            return text if entry["progress"] is None else f"{text} · {entry['progress']}%"
    if imported is not None and steps[0]["state"] == "已完成":
        return f"已读取 {imported} 张照片 · 数据保存在这个文件夹的 .lapse 里"
    stale = sum(1 for entry in steps if entry["state"] == "过期")
    return "就绪" if stale == 0 else f"就绪 · {stale} 个步骤需要重跑"


def caption(frame_count: int | None, clip_range: tuple[int, int] | None) -> str:
    """UI-R14: "N 帧 · 剪辑 A–B" with N the frames in the clip and 4-digit absolute numbers."""
    if frame_count is None:
        return ""
    if clip_range is None:
        return f"{frame_count} 帧"
    first, last = clip_range
    return f"{last - first + 1} 帧 · 剪辑 {first:04d}–{last:04d}"


def _caption_now(frame_count: int | None, clip_range: tuple[int, int] | None, reading: bool) -> str:
    """The path screen's right text: 正在读取 while step 1 runs (with the photo count if known)."""
    if not reading:
        return caption(frame_count, clip_range)
    return "正在读取" if not frame_count else f"{frame_count} 张 · 正在读取"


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
    return format(value, pattern)


def _shutter(seconds: float | None) -> str | None:
    if seconds is None or not math.isfinite(seconds) or seconds <= 0:
        return None
    return f"1/{round(1 / seconds)}" if seconds < 0.4 else f"{seconds:g}s"


def _empty_table() -> dict[str, Any]:
    return {
        "columns": [{"key": key, "name": name} for key, name in COLUMNS],
        "rows": 0,
        "frames": [],
        "cells": {key: [] for key, _ in COLUMNS if key != "flags"},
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
    number, `scores` the VIS-R3 scores of `score_frames` (absolute numbers, same length)."""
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
    scope["suspect"] = [
        i for i, marks in enumerate(base.marks) if "乱帧?" in marks or "断档" in marks
    ]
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
    means nothing is known and no source is marked 未生成. In ``browse_only`` the browse source is
    the 快速预览 and always 正常. While step 1 runs (``importing``) the browse source keeps its name
    with the state 快速预览 and the other two are 未生成, whatever files exist. While step 5 is not
    done, step 4 is and ``key_images`` (some key frame has an image), the 视觉预览 key reads
    只有关键帧 (过期 while step 4 is stale), for the whole project and not the cursor's frame."""
    stale = {"browse": False, "visual": workflow.is_stale(5), "deflick": workflow.is_stale(6)}
    sources = []
    for source_id, name in SOURCES:
        if browse_only and source_id == "browse":
            name, state = "快速预览", "正常"
        elif importing:
            state = "快速预览" if source_id == "browse" else "未生成"
        elif source_id == "visual" and key_images and workflow.status(5) is not Status.DONE:
            state = "过期" if workflow.is_stale(4) else "只有关键帧"
        elif available is not None and not available.get(source_id, False):
            state = "未生成"
        else:
            state = "过期" if stale[source_id] else "正常"
        sources.append(
            {"id": source_id, "name": name, "state": state, "current": source_id == current}
        )
    return sources


def output_range(size: tuple[int, int] | None) -> tuple[str, dict[str, float]] | None:
    """EXP-R4: the output label and the crop of a photo whose ratio differs from the export's
    (landscape 16:9, portrait 9:16), as fractions of the photo. None when they match."""
    if size is None or size[0] <= 0 or size[1] <= 0:
        return None
    width, height = size
    label = "16:9 输出" if width >= height else "9:16 输出"
    aspect, target = width / height, OUTPUT_RATIOS[label]
    if abs(aspect - target) < 1e-3:
        return None
    crop = {"x0": 0.0, "x1": 1.0, "y0": 0.0, "y1": 1.0}
    if aspect > target:  # wider than the output: the sides go
        crop["x0"] = round((1 - target / aspect) / 2, 4)
        crop["x1"] = round(1 - crop["x0"], 4)
    else:  # taller: the top and bottom go
        crop["y0"] = round((1 - aspect / target) / 2, 4)
        crop["y1"] = round(1 - crop["y0"], 4)
    return label, crop


NO_KEY_PREVIEW_REASON = "这一帧还没有预览图。执行“视觉预览”会渲染整段画面。"


def _missing_reason(
    source: str,
    workflow: Workflow,
    advice: Mapping[str, Any] | None,
    importing: bool = False,
    key_only: bool = False,
) -> str:
    if source == "browse":
        return "浏览图还没有生成。步骤 1 还没有处理这一帧。"
    if importing:
        what = "视觉预览还没有生成。" if source == "visual" else "视觉去闪还没有执行。"
        return what + "步骤 1 正在运行。"
    if source == "visual":
        if key_only:
            return NO_KEY_PREVIEW_REASON
        if workflow.status(5) is not Status.DONE:
            return "视觉预览还没有生成。步骤 5 还没有执行。"
        return "这一帧的视觉预览文件缺失，需要重跑步骤 5。"
    if workflow.status(6) is not Status.DONE:
        reason = "视觉去闪还没有执行。"
        if advice is not None:
            reason += f"{len(advice['frames'])} 帧超过阈值，建议执行步骤 6。"
        return reason
    return "这一帧的视觉预览或去闪参数缺失，需要重跑步骤 5、6。"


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
) -> dict[str, Any]:
    """The `project.monitor` value (UI-R5, UI-R22) for the cursor's frame and the chosen source.
    While step 1 runs (``importing``) the browse source reads 快速预览 with the note
    测光后换成浏览图 (else `note` is None)."""
    cells = table["cells"]
    shutter, aperture, iso = (
        _dash(cells[key][row]) if row >= 0 else "--" for key in ("shutter", "aperture", "iso")
    )
    current = next(s for s in sources if s["current"])
    has_image = monitor.image is not None
    size = monitor.size if has_image else None
    out = output_range(size)
    quick = importing and current["id"] == "browse"
    return {
        "source": "快速预览" if quick else current["name"],
        "note": "测光后换成浏览图" if quick else None,
        "frame": f"帧 {frame:04d}",
        "shutter": shutter,
        "aperture": aperture,
        "iso": iso,
        "exposure": f"{shutter} · {aperture} · ISO {iso}",
        "image": monitor.image,
        "size": None if size is None else list(size),
        "aspect": None if size is None else round(size[0] / size[1], 6),
        "stale": has_image and current["state"] == "过期",
        "output": None if out is None else out[0],
        "crop": None if out is None else out[1],
        "missing": None if has_image else "未生成",
        "reason": None
        if has_image
        else _missing_reason(
            current["id"],
            workflow,
            advice,
            importing,
            current["id"] == "visual"
            and current["state"] in ("只有关键帧", "过期")
            and workflow.status(5) is not Status.DONE,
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
    lines of the frame (帧, 曝光, 拍摄)."""
    cells = table["cells"]
    dim = clock_is_dim(frame, row, clip_range, table, fps)
    first = clip_range[0] if clip_range is not None else (table["frames"] or [frame])[0]
    clock = CLOCK_DIM if dim else film_clock(frame - first, fps)
    shoot_value = cells["time"][row] if row >= 0 and cells["time"][row] else "--"
    last = None
    if clip_range is not None:
        last = clip_range[1]
    elif table["frames"]:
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
        "frame": "帧 " + frame_value,
        "frame_value": frame_value,
        "exposure": "曝光 " + exposure_value,
        "exposure_value": exposure_value,
        "shoot": "拍摄 " + shoot_value,
        "shoot_value": shoot_value,
    }


def build_export_output(
    project: Project, export_dir: Path | None, portrait: bool
) -> dict[str, Any]:
    """EXP-R2: the output path (the stored one or the default), whether it is the default, and
    the reason it may not be used (None when it may)."""
    settings = project.export
    path = settings.output
    if path is None:
        size = settings.size[::-1] if portrait else settings.size
        folder = (
            os.path.dirname(os.path.abspath(project.footage)) if export_dir is None else export_dir
        )
        path = os.path.join(folder, default_file_name(project.footage.name, size, settings.fps))
    reason = check_output(path, project.footage)
    return {
        "path": str(path),
        "default": settings.output is None,
        "reason": reason,
        "allowed": reason is None,
    }


def _stale_reasons(workflow: Workflow, step: int) -> list[str]:
    reasons = [STALE_REASONS[cause] for cause in workflow.stale_causes(step)]
    return reasons + [STEP_NAMES[s - 1] + "没有跑完" for s in workflow.upstream_causes(step)]


EXPORT_PHASES = {"render": "渲染中间帧", "deflicker": "去闪", "encode": "编码"}
EXPORT_ENCODING_TEXT = "正在编码，请稍候"
EXPORT_CANCELLED_TEXT = "没有生成文件。已渲染的中间帧保留，下次导出不用重新渲染。"
EXPORT_FALLBACK_DEFLICKER_WHY = "备用渲染（无调色）不套用视觉去闪：请关掉套用，或改用 LightCraft"


def export_blocker(
    project: Project,
    output: Mapping[str, Any],
    *,
    ffmpeg: bool,
    lightcraft: LightCraftConfig,
    running: Collection[int],
) -> str | None:
    """Why the export cannot start now, None when it can (steps to re-run are not a reason here):
    the one rule of the primary key and of `Session.start_export`."""
    if not ffmpeg:
        return "找不到 ffmpeg：请安装它并加入 PATH，或设置 LAPSE_FFMPEG"
    if not output["allowed"]:
        return output["reason"]
    if running:
        step = min(running)
        return f"步骤 {step} {STEP_NAMES[step - 1]} 正在运行，等它完成后再导出"
    if project.export.engine == "fallback":
        return EXPORT_FALLBACK_DEFLICKER_WHY if project.export.apply_deflicker else None
    if not lightcraft.configured:
        return lightcraft.status
    return None


def _time_text(seconds: float) -> str:
    """The remaining time as 剩余约 N 分钟 (a minute or more) or N 秒."""
    if seconds >= 60:
        return f"{math.ceil(seconds / 60)} 分钟"
    return f"{max(1, math.ceil(seconds))} 秒"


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
    return f"已释放 {size_text(freed)}" if freed else "没有要清理的中间帧"


def _export_run(task: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
    """The condition display and `run` of an export that is running: the phase, its numbers and
    its bar (no percent while encoding). A step before the export (`position` in ``task``) shows
    its name, its place in the chain and its percent."""
    if "position" in task:
        step, percent = task["step"], task["percent"]
        title = f"步骤 {step} {STEP_NAMES[step - 1]} · {task['position']} / {task['total']}"
        text = "准备中" if percent is None else f"{percent}%"
        bar = {"percent": percent, "text": "" if percent is None else f"{percent}%"}
        return (
            {"title": title, "text": text, "tone": "plain"},
            {"bar": bar, "stopping": task["stopping"]},
        )
    phase, done, total, remaining = task["phase"], task["done"], task["total"], task["remaining"]
    title = EXPORT_PHASES[phase]
    if phase == "encode":
        return (
            {"title": title, "text": EXPORT_ENCODING_TEXT, "tone": "plain"},
            {"bar": {"percent": None, "text": ""}, "stopping": task["stopping"]},
        )
    if not total:
        text, percent = ("准备中", None) if total is None else ("没有要渲染的帧", 100)
    else:
        left = "正在估算" if remaining is None else f"剩余约 {_time_text(remaining)}"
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
) -> dict[str, str]:
    """EXP-AC9: the block at the top of the dialog: ffmpeg missing, steps to re-run (WF-R4), the
    output refused, another task running or ready, in that order."""
    if not ffmpeg:
        return {
            "title": "找不到 ffmpeg",
            "text": "导出视频需要 ffmpeg。请安装 ffmpeg 并加入 PATH，"
            "或把 LAPSE_FFMPEG 设为它的路径。",
            "tone": "amber",
        }
    if rerun:
        stale = [s for s in rerun if workflow.is_stale(s)]
        parts = []
        if stale:
            reasons = "、".join(
                dict.fromkeys(r for s in stale for r in _stale_reasons(workflow, s))
            )
            names = "、".join(STEP_NAMES[s - 1] for s in stale)
            parts.append(f"{names}已过期：{reasons}。直接导出会用旧的每帧参数。")
        unfinished = [s for s in rerun if s not in stale]
        if unfinished:
            names = "、".join(STEP_NAMES[s - 1] for s in unfinished)
            parts.append(f"{names}还没有跑完。")
        return {
            "title": f"需要先重跑 {len(rerun)} 个步骤",
            "text": "".join(parts),
            "tone": "amber",
        }
    if refused is not None:
        return {"title": "不能导出到这里", "text": refused, "tone": "amber"}
    if busy is not None:
        return {"title": busy, "text": "等它完成后再导出", "tone": "amber"}
    return {"title": "可以导出", "text": "所有步骤的结果都是最新的。", "tone": "ok"}


def _export_result(result: Mapping[str, Any]) -> dict[str, str]:
    """The condition display of a finished export: done (the output path), failed (the reason) or
    cancelled; one that stopped at a step before the export names the step."""
    step = result.get("step")
    if step is not None:
        at = f"停在步骤 {step} {STEP_NAMES[step - 1]}"
        kept = "已完成的步骤保留，没有导出。"
        if result["kind"] == "failed":
            text = f"{at}：{result['text']}。{kept}"
            return {"title": "导出没有完成", "text": text, "tone": "amber"}
        return {"title": "已取消导出", "text": f"{at}，已取消。{kept}", "tone": "amber"}
    if result["kind"] == "done":
        return {"title": "导出完成", "text": result["text"], "tone": "ok"}
    if result["kind"] == "failed":
        return {"title": "导出没有完成", "text": result["text"], "tone": "amber"}
    return {"title": "已取消导出", "text": EXPORT_CANCELLED_TEXT, "tone": "amber"}


def _export_deflicker(project: Project) -> dict[str, Any]:
    """EXP-R2: 套用 can be turned on only while step 6 is done and fresh; a stored "on" that went
    stale stays on and can be turned off."""
    workflow, on = project.workflow, project.export.apply_deflicker
    fresh = workflow.status(6) is Status.DONE and not workflow.is_stale(6)
    if on or fresh:
        reason = ""
    elif workflow.status(6) is Status.NOT_NEEDED:
        reason = "步骤 6 当前不需要，没有可套用的结果"
    elif workflow.status(6) is Status.DONE:
        reason = "步骤 6 已过期，没有可套用的结果"
    else:
        reason = "步骤 6 还没有跑，没有可套用的结果"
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
    portrait: bool,
    is_open: bool,
    task: Mapping[str, Any] | None = None,
    result: Mapping[str, Any] | None = None,
    clean: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """EXP-R2, EXP-AC9: everything the export dialog draws, from the settings, the workflow and
    the output (`build_export_output`). `portrait` swaps the sizes (EXP-R4); `running` are the
    steps with a task. `task` is the export while it runs (`phase`, `done`, `total`, `remaining`,
    `stopping`; or the step before it, with `step`, `position`, `total`, `percent`) and `result`
    how the last one ended (`kind`, `text`, and `step` when it stopped at a step before the
    export), both from `Session`. `clean` is None, or `{freed}`: None while the intermediate frames
    can be cleaned, the bytes cleaned after that (EXP-R7)."""
    settings, workflow = project.export, project.workflow
    clip = project.clip_range
    count = frame_count if clip is None or frame_count is None else clip[1] - clip[0] + 1
    title = name
    if count is not None:
        title += f" · {count:,} 帧"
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
            tips[f"{key}_{value}"] = _tip_of(what, "已选中" if chosen else "点一下选用")
            options.append({"value": value, "label": text, "selected": chosen})
        return options

    wide, high = (1920, 1080), (3840, 2160)
    sizes = {"1080p": wide, "4K": high}
    chosen_size = "4K" if settings.size == high else "1080p"
    fit = (lambda size: size[::-1]) if portrait else (lambda size: size)
    px = {label: " × ".join(str(n) for n in fit(size)) for label, size in sizes.items()}
    size = {
        "value": chosen_size,
        "text": px[chosen_size],
        "options": choices(
            "size",
            "分辨率",
            list(sizes),
            chosen_size,
            list(sizes),
            {label: f"：成片 {text}" for label, text in px.items()},
        ),
    }
    fps = {
        "value": settings.fps,
        "text": "fps" if count is None else f"fps · 成片 {count / settings.fps:.1f} s",
        "options": choices("fps", "帧率", FPS_CHOICES, settings.fps, [str(n) for n in FPS_CHOICES]),
    }
    values = list(range(CRF_LOW_QUALITY, CRF_HIGH_QUALITY - 1, -1))
    crf = {
        "value": settings.crf,
        "text": f"CRF {settings.crf}",
        "values": values,
        "index": values.index(settings.crf),
        "low": "低",
        "high": "高",
    }
    tips["crf"] = _tip_of("质量（CRF）：数字越小画质越高，文件越大", f"现在是 CRF {settings.crf}")
    engines = {"lightcraft": "LightCraft", "fallback": "备用渲染（无调色）"}
    engine = {
        "value": settings.engine,
        "options": choices(
            "engine", "渲染引擎", list(engines), settings.engine, list(engines.values())
        ),
    }
    deflicker = _export_deflicker(project)
    tips["deflicker"] = _tip_of(
        "视觉去闪：把步骤 6 的去闪结果套用到导出",
        ("已套用" if deflicker["on"] else "没有套用")
        + ("" if deflicker["enabled"] else "：" + deflicker["reason"]),
    )
    tips["choose"] = _tip_of(
        "选择位置：换一个保存导出文件的位置",
        output["reason"] or "现在是 " + os.path.basename(output["path"]),
        output["reason"] is not None,
    )
    tips["path"] = _tip_of("导出文件：成片保存到这里", output["path"])
    rerun = export_rerun(workflow, settings)
    why = export_blocker(project, output, ffmpeg=ffmpeg, lightcraft=lightcraft, running=running)
    steps = "、".join(str(s) for s in rerun)
    label = f"重跑步骤 {steps}，然后导出" if rerun else "导出"
    primary = {"label": label, "enabled": why is None, "reason": "可以导出" if why is None else why}
    tips["primary"] = _tip_of(
        f"{label}：用当前设置生成视频" if not rerun else f"{label}：先重跑过期的步骤，再生成视频",
        primary["reason"],
        why is not None,
    )
    run = None
    cancel = {"label": "取消", "enabled": True, "action": "close_export", "step": None}
    tips["cancel"] = _tip_of("取消：关上导出窗口，不导出", "设置已经保存")
    busy = None
    if running:
        step = min(running)
        busy = f"步骤 {step} {STEP_NAMES[step - 1]} 正在运行"
    condition = _export_condition(
        workflow, rerun, ffmpeg=ffmpeg, refused=output["reason"], busy=busy
    )
    if task is not None:
        condition, run = _export_run(task)
        at = task.get("step", 7)
        primary = {"label": "导出中", "enabled": False, "reason": "正在导出"}
        tips["primary"] = _tip_of("导出中：正在生成视频", "正在导出")
        if task["stopping"]:
            cancel = {"label": "正在取消…", "enabled": False, "action": "cancel_step", "step": at}
            tips["cancel"] = _tip_of("取消导出：正在停止", "停下之后会告诉你")
        else:
            cancel = {"label": "取消导出", "enabled": True, "action": "cancel_step", "step": at}
            tips["cancel"] = _tip_of(
                "取消导出：停止导出，不生成文件",
                "已完成的步骤保留" if at != 7 else "已渲染的中间帧保留",
            )
    elif result is not None:
        condition = _export_result(result)
        cancel = {"label": "关闭", "enabled": True, "action": "close_export", "step": None}
        tips["cancel"] = _tip_of("关闭：关上导出窗口", "设置已经保存")
    clean_key = None
    if clean is not None and result is not None and result["kind"] == "done":
        if clean["freed"] is None:
            can = not running
            error = clean.get("error") or ""
            clean_key = {"kind": "offer", "label": "清理中间帧", "enabled": can, "text": error}
            tips["clean"] = _tip_of(
                "清理中间帧：删除导出用的中间帧，成片不受影响",
                error or ("可以清理" if can else "有步骤正在运行"),
                bool(error) or not can,
            )
        else:
            text = _clean_text(clean["freed"])
            clean_key = {"kind": "cleaned", "label": "", "enabled": False, "text": text}
            tips["clean"] = _tip_of("清理中间帧：已经清理", text)
    return {
        "open": is_open,
        "title": title,
        "size": size,
        "fps": fps,
        "crf": crf,
        "engine": engine,
        "deflicker": deflicker,
        "footer": f"H.264 · yuv420p · BT.709 · 中心裁成 {'9:16' if portrait else '16:9'}",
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
    progress: Mapping[int, int] | None = None,
    cancelled: Mapping[int, int | tuple[int, int] | None] | None = None,
    metering: tuple[int, int, float | None] | None = None,
    phase: str | None = None,
    stopped_phase: Mapping[int, str] | None = None,
    previews: int | None = None,
    scores: Sequence[float] | None = None,
    frame_numbers: Sequence[int] | None = None,
    frame: int = 0,
    keyframe_frames: Sequence[int] | None = None,
    keys: Mapping[str, Any] | None = None,
    table: Mapping[str, Any] | None = None,
    scope: Mapping[str, Any] | None = None,
    lightcraft_version: str | None = None,
    ffmpeg: bool = False,
    monitor: MonitorInput | None = None,
    rev: int = 0,
    export_dir: Path | None = None,
    export_portrait: bool = False,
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
) -> dict[str, Any]:
    """The state for the page. `name` and `frame_count` describe the open project's header line.

    `notice` is the UI-R11 notice, `{"title", "text"}` (a short title and one sentence), or None.
    `progress` is the percent (0 to 100) of each running step; a running step without an entry has
    `progress` None. `cancelled` holds the steps whose task was cancelled, with the percent at that
    moment (step 1 gives `(done, total)`, None when unknown);
    `metering` is step 1's `(done, total, remaining seconds | None)` while it runs (None before the
    first report: `0 / frame_count`, or no numbers when the photo count is unknown). It builds the
    small line, the step display, the status line, the caption and `project.meter_label`;
    a step that a finished later step records as its cancelled upstream counts as cancelled too.
    `phase` is the phase text of the running step 4, 5 or 6, shown as the
    step display's text with the bar; `stopped_phase` maps a stopped step to the phase it stopped
    in (the display reads `未完成 N% · 停在<phase>`). Both None: the display is as before.
    `previews` is the number of preview files on disk.
    `scores` are the VIS-R3 scores of the clip-range frames in order, None when unknown.
    `frame` is the timeline cursor (UI-R18, memory only) and `keyframe_frames` the frame indices
    of the keyframes, None when unknown (no markers are drawn).
    `keys` is `{"add", "remove", "reason"}` (`Session.key_state`): whether the keys 加关键帧 and
    移除 (and the shortcuts 1 and 0) can be pressed on the cursor frame, and the second tip line
    (`project.keys`); without it both are disabled.
    `frame_numbers` are their absolute frame numbers (the `position` column of `frames.csv`), the
    same length and order; without them (or with another length) there is no advice.
    `table` is a `build_table` result and `scope` a `build_scope` result; without them they are
    empty.
    `lightcraft_version` and `ffmpeg` are what the top bar lamps show.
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
    """
    workflow = Workflow() if project is None else project.workflow
    level = LevelSettings() if project is None else project.level
    deflicker = DeflickerSettings() if project is None else project.deflicker
    export_settings = ExportSettings() if project is None else project.export
    cancelled = {} if cancelled is None else cancelled
    no_project = project is None
    if 1 not in running or no_project:
        metering = None
    elif metering is None and frame_count:  # nothing reported yet: the photos the folder lists
        metering = (0, frame_count, None)
    why = BROWSE_ONLY_REASON if held is None or browse_only else held_reason(held[1], held[0])
    if damaged is not None:
        why = DAMAGED_REASON
    steps = []
    for step, step_name in enumerate(STEP_NAMES, start=1):
        state, detail = _step_state(workflow, step, lightcraft, running, cancelled)
        refused = damaged is not None or ((browse_only or held is not None) and step > 1)
        if refused:
            state, detail = "还不能做", why
        advice = None
        if (
            step == 6
            and scores is not None
            and state in ("可用", "不需要")
            and workflow.status(5) is Status.DONE
            and not workflow.is_stale(5)
            and frame_numbers is not None
            and len(frame_numbers) == len(scores)
        ):
            over = flagged(scores, deflicker.threshold)[1]
            if over:
                state = "可用"
                text = f"建议 · {len(over)} 帧超过阈值"
                advice = {"text": text, "frames": [frame_numbers[i] for i in over]}
            else:
                state = "不需要"
        percent = None if progress is None or state != "运行中" else progress.get(step)
        stopped = cancelled.get(step) if state == "未完成" else None
        has_keys = project is not None and bool(project.keyframes)
        blocked = 1 if refused else _blocker(workflow, step, 1 in running, has_keys)
        # with a project open an 未配置 step shows what to configure rather than 还不能做
        blocker = None if state == "未配置" and not no_project else blocked
        small, small_amber = _small(
            step, state, percent, stopped, advice is not None, no_project, metering
        )
        scan = _scan_text(step, project, frame_count, previews, scores)
        steps.append(
            {
                "step": step,
                "name": step_name,
                "state": state,
                "detail": detail,
                "progress": percent,
                "advice": advice,
                "suggested": advice is not None,
                "blocked": blocked,
                "cancelled": stopped,
                "dim": no_project or state == "未配置" or blocker is not None,
                "lamp": "off"
                if no_project or blocker is not None
                else _lamp(state, advice is not None),
                "small": "" if no_project or blocker is not None else small,
                "small_amber": small_amber and not no_project and blocker is None,
                "display": _display(
                    step,
                    state,
                    detail,
                    percent,
                    stopped,
                    advice,
                    blocker,
                    scan,
                    _parameters(step, level, deflicker),
                    _readback(step, state, grade_changes, short=True),
                    metering,
                    phase if state == "运行中" and step in running else None,
                    None if stopped_phase is None or state != "未完成" else stopped_phase.get(step),
                    no_project=no_project,
                ),
                "execute": _execute(
                    step,
                    state,
                    detail,
                    _ever_done(workflow, step),
                    advice,
                    blocker,
                    metering,
                    no_project=no_project,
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
                {"rerun_text": _rerun_text(export_rerun(workflow, export_settings))}
                if step == 7
                else {}
            )
        )
    if project is not None and steps[0]["state"] == "已完成":
        _range_keys(steps[0], project, suggested, frame_count, running, browse_only, held)
        if detection is not None and frame_count:
            steps[0]["display"]["text"] = _detection_text(detection, frame_count, suggested)
    if (
        project is not None
        and suggested_keys
        and steps[0]["state"] == "已完成"
        and not project.keyframes
    ):
        _keys_key(steps[1], suggested_keys, running, browse_only, held)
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
        entry["tip"] = f"{ABOUT[entry['step'] - 1]}\n{why}"
        entry["execute"]["tip"] = f"执行键：做选中步骤现在能做的那一个动作\n{why}"
    speed_reason = _speed_reason(running, browse_only, held, damaged)
    info = None
    if project is not None:
        table = _empty_table() if table is None else table
        monitor = MonitorInput() if monitor is None else monitor
        at = bisect_left(table["frames"], frame)
        row = at if at < len(table["frames"]) and table["frames"][at] == frame else -1
        advice = steps[5]["advice"]
        importing = 1 in running and not browse_only
        sources = build_sources(
            workflow,
            monitor.source,
            monitor.available,
            browse_only,
            importing,
            monitor.key_images,
        )
        output = build_export_output(project, export_dir, export_portrait)
        dialog = build_export_dialog(
            project,
            output,
            name=name,
            frame_count=frame_count,
            ffmpeg=ffmpeg,
            lightcraft=lightcraft,
            running=running,
            portrait=export_portrait,
            is_open=export_open,
            task=export_task,
            result=export_result,
            clean=export_clean,
        )
        readout = build_readout(
            table, row, frame, project.clip_range, frame_count, project.export.fps
        )
        if damaged is not None:  # no value of the file is shown: the dialog never opens
            output = {"path": "", "default": True, "reason": DAMAGED_REASON, "allowed": False}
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
                frame_count, None if damaged is not None else project.clip_range, 1 in running
            ),
            "meter_label": "" if metering is None else f"已测光 {metering[0]} / {metering[1]}",
            "log_note": (
                f"正在读取 {frame_count} 张照片的拍摄信息…"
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
            "monitor": build_monitor(
                monitor, workflow, table, row, frame, sources, advice, importing
            ),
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
        "project": info,
        "folders": {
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
        | ({"action": dict(notice["action"])} if "action" in notice else {}),
        "tips": _fixed_tips(steps, info, speed_reason),
        "tools": {
            "lightcraft": {
                "on": lightcraft.configured,
                "label": "LIGHTCRAFT"
                + ("" if lightcraft_version is None else f" {lightcraft_version}"),
                "tip_alert": not lightcraft.configured,
                "tip": "LightCraft：给关键帧调色的程序\n"
                + (
                    "可用"
                    if lightcraft.configured
                    else "未配置：需要在 .env.local 里设置 " + "、".join(lightcraft.missing)
                ),
            },
            "ffmpeg": {
                "on": ffmpeg,
                "label": "FFMPEG",
                "tip_alert": not ffmpeg,
                "tip": "ffmpeg：导出视频用的程序\n"
                + (
                    "可用"
                    if ffmpeg
                    else "找不到：请安装 ffmpeg 并加入 PATH，或把 LAPSE_FFMPEG 设为它的路径"
                ),
            },
        },
        "status_line": BROWSE_ONLY_LINE
        if browse_only
        else DAMAGED_LINE
        if damaged is not None
        else held_line(held[1], held[0])
        if held is not None
        else _status_line(steps, metering, frame_count if imported else None),
    }


def _focus_step(steps: Sequence[Mapping[str, Any]]) -> int:
    """UI-R20 item 8: the step the page selects after a folder loads. A running step; else the
    first that is stale, unfinished or advised (step 1 with its range choice pending too); else the
    first that can be run; else step 1. A step that is blocked or not configured is never chosen."""
    for entry in steps:
        if entry["state"] == "运行中":
            return entry["step"]
    open_steps = [e for e in steps if e["blocked"] is None and e["state"] != "未配置"]
    for entry in open_steps:
        pending = entry["step"] in (1, 2) and entry["execute"]["style"] == "orange"
        if entry["state"] in ("过期", "未完成") or entry["suggested"] or pending:
            return entry["step"]
    for entry in open_steps:
        if entry["state"] == "可用":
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
        state = "当前载入的文件夹"
    elif row.get("found") is False:
        state = "找不到这个文件夹，点了不会载入"
    elif row["dim"]:
        state = "这里没有 ARW，点了不会载入"
    elif count:
        state = f"{count} 张 ARW" + (" · 已有 Lapse 数据" if row["lapse"] else "")
    elif row["children"]:
        state = "点一下展开或收起"
    else:
        state = "读不了这个文件夹" if count is None else "这里没有 ARW"
    return {"tip": f"{row['path']}\n{state}", "tip_alert": row.get("found") is False}


def photos_root(env: Mapping[str, str] | None = None, home: Path | None = None) -> Path:
    """The folder screen's root: `LAPSE_PHOTOS_DIR` when it is an existing folder, else the user's
    Pictures folder. Without `env` the environment is read after `load_env_local`."""
    if env is None:
        load_env_local()
        env = os.environ
    value = env.get("LAPSE_PHOTOS_DIR", "")
    if value and Path(value).is_dir():
        return Path(value)
    return (Path.home() if home is None else Path(home)) / "Pictures"


def state_json(state: dict[str, Any]) -> str:
    return json.dumps(state, sort_keys=True, ensure_ascii=False)


PATCH_ITEMS = 32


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
