"""The complete UI state as plain JSON data (UI-R1, UI-AC9). No Qt, no disk, no clock.

`build_state` turns the open project (or `None`), the LightCraft configuration and the steps with
a running task into one dict that `json.dumps` accepts. `state_json` serialises it with sorted keys
and no ASCII escaping, so equal inputs give byte-identical text. The stale rules stay in
`lapse.core.workflow`; this module only maps them to the UI-R2 words.

Step states, in order of precedence: a step with a running task is 运行中; steps 3, 4 and 5 are
未配置 while LightCraft is not configured (`detail` names the missing variables, e.g.
"LAPSE_LIGHTCRAFT_CLI、LAPSE_LIGHTCRAFT_APP"); otherwise the workflow decides: stale 过期
(`detail` is the reasons in Chinese joined by "、", e.g. "关键帧有改动"; a finished step whose
earlier step was cancelled back to 可用 reads "<步骤名>没有跑完", and step 7, once exported, names
the earliest of steps 4 to 6 that is "<步骤名>已过期", "没有跑完" or "重跑过"), not needed
不需要, done 已完成, anything else 可用. A running step also has `progress`, its percent or None.
With no project open the workflow is an empty `Workflow()`, so step 1, 2, 6 and 7 are 可用 and
steps 3 to 5 are 可用 or 未配置 by the same rules.

Step 7 has `rerun_text` (WF-R4), None when steps 4, 5 (and 6 while it is done) are done and not
stale, else e.g. "重跑读回并过渡、视觉预览，然后导出": step names, no numbers, also the label of the
"重跑并导出" button. The step 7 button itself stays clickable when 过期.

Tip text (UI-R12) is state too, so the page computes nothing. Each step has `tip`: two lines joined
by "\n", what the step does and then why it is in its state (the whole status label for 过期 and
未配置, so a truncated label can be read in full). The top-level `tips` holds the fixed texts for
table headers, curve legend items, transport buttons and icon-only controls; the page shows only
the `controls` ones so far.

Step cards (UI-R15): steps 1 to 6 each have a `card` (step 7 has none), the page draws it from this
alone. `title` is "N · name"; `status` is the state word, with " · detail" for 过期 and 未配置 and
the percent for 运行中, so a truncated toolbar label is readable in full; `facts` are the body
lines (`text`, `muted`); `note` is one more line of text; `missing` the variable names of an
未配置 step, one per entry; `button` is `{"label", "action", "style"}` or None. Labels: 取消
(action "cancel") while running, otherwise 运行 (过期 and 已完成: 重跑; step 3: 在 LightCraft
中打开), style "outline" for 不需要 and 取消, "filled" otherwise. Step 2 and every 未配置 step
have no button. A step 3 to 6 card whose earlier steps (those before the headless step it runs
from, 3 for steps 3 and 4) are not done or are stale, by `headless.first_blocking_step` (the check
of `run --from`), has no button and the note "需要先完成步骤 N 名称" (the UI step whose button
clears the first blocker: headless step 2 is UI step 1, 3 is UI step 4);
未配置 and 运行中 win over it, and the `stale_pill` of such a step is None.
Only facts the project or the caller knows are listed: the frame count of the scan, the keyframe
count, and `previews`, the preview files on disk. The top-level `stale_pill` is
`{"step", "text"}` when the preview `source` ("visual" or "deflick", None when the page has no
such source yet) comes from a 过期 step 5 or 6, else None.

Card controls (UI-R8, UI-R9): `card["controls"]` is empty except on step 4 (`level_enabled`
switch, `level_strength` slider) and step 6 (`threshold`, `radius`, `strength` sliders); each entry
has `key`, `kind`, `label`, `value`, `min`, `max`, `step`, `text` and `disabled`. They are not
listed on an 未配置 card. While any step runs every control is `disabled` and `card["lock_tip"]`
says why (else None).

Advice (UI-R19, VIS-R4): `scores` are the VIS-R3 scores of the clip-range frames, None when
unknown. With step 5 done and a step 6 that is 可用 or 不需要, `lapse.core.visual.flagged` against
the project's threshold decides: any frame over gives state 可用 and `advice` `{"text", "frames"}`
(the `position` values of `frames.csv` via `frame_numbers`; none while step 5 is stale or
without them), none gives 不需要. 建议 is not a seventh state: the step stays 可用 and
`advice` (None for every other step) is drawn as an amber tag and note. The card then reads
"建议 · N 帧超过阈值"; with scores known a step 6 card also lists "最高分 x.xxxx".

The per-frame table (UI-R3, UI-R14, UI-R17): `project.table` is `{"columns", "rows", "frames",
"cells", "marks", "over"}`, always present (`rows` 0 with no project or no data). `columns` is the
12 `{"key", "name"}` entries of UI-R3 in order (序号 文件名 时间 快门 光圈 ISO ◆ 拍摄亮度 曝光修正
渲染后 去闪分数 标记; their tooltips are `tips["columns"]`, same keys). It is column-major so 2000
frames stay small: `frames` are the absolute frame numbers, `cells[key]` one display string per row
for every column but `flags` (index "0017", time "HH:MM:SS", shutter "1/250" or "0.5s", aperture
"f/8", ISO, key "◆" or "", brightness and correction signed "+0.12", rendered "0.00", score
"0.0000"), `marks[i]` the marks of row i (疑似乱帧, 断档 on the frame after a gap, 补值 when the
metering or the camera exposure E is missing, as `lapse.core.level` fills it), `over` the row
indices whose score is over the threshold (the `flagged` rule of the advice). A cell with no value
is None, shown as "—". Rows come from `build_table`, which `Session` calls with what it read from
disk, once per input change, not per push: no rows before step 1 (no `cache/frames.csv`) or
without a clip range; after step 1 the clip-range rows of `cache/frames.csv` (file, time, shutter,
aperture, ISO, shot brightness) with no correction, key frame, rendered brightness or score; after
step 4 `frames.csv` adds the correction, the key frame flag and its brightness; after step 5 the
rendered brightness (the preview brightness, measured once when the table is rebuilt) and, once
computed, the scores. Cells of a stale step stay as they are on disk.
"""

import copy
import json
import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from lapse.core.project import DeflickerSettings, LevelSettings, Project
from lapse.core.visual import flagged
from lapse.core.workflow import Change, Status, Workflow, export_check
from lapse.headless import first_blocking_step
from lapse.lightcraft import LightCraftConfig

STEP_NAMES = (
    "打开文件夹",
    "关键帧",
    "在 LightCraft 中编辑",
    "读回并过渡",
    "视觉预览",
    "视觉去闪",
    "渲染导出…",
)
# The headless steps a UI step runs (UI-R15): step 4 is headless steps 3 and 4.
HEADLESS_STEPS = {1: (1, 2), 4: (3, 4), 5: (5, 5), 6: (6, 6)}
LIGHTCRAFT_STEPS = frozenset({3, 4, 5})
RECENT_LIMIT = 8
STALE_REASONS = {
    Change.CLIP_RANGE: "剪辑范围有改动",
    Change.KEYFRAMES: "关键帧有改动",
    Change.LC_GRADES: "调色有改动",
    Change.LEVEL: "亮度平滑设置有改动",
    Change.DEFLICKER_PARAMS: "去闪参数有改动",
}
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
        "speed": "预览播放速度；导出帧率在导出对话框里另选",
        "add_key": "在当前帧添加关键帧（1）",
        "remove_key": "移除当前帧的关键帧（0）",
    },
    "controls": {"close_notice": "关闭提示"},
}
CARD_NOTES = {
    2: "在当前帧按 1 添加、0 移除，或用传输条上的 ◆ 按钮。关键帧有改动时，步骤 4、5、6 会过期。"
}
LOCK_TIP = "运行中，暂时不能改设置。等它完成或取消后再调。"
COLUMNS = (
    ("index", "序号"),
    ("file", "文件名"),
    ("time", "时间"),
    ("shutter", "快门"),
    ("aperture", "光圈"),
    ("iso", "ISO"),
    ("key", "◆"),
    ("raw", "拍摄亮度"),
    ("correction", "曝光修正"),
    ("rendered", "渲染后"),
    ("score", "去闪分数"),
    ("flags", "标记"),
)
STATES = ("可用", "运行中", "已完成", "过期", "不需要", "未配置")


def _step_state(
    workflow: Workflow, step: int, lightcraft: LightCraftConfig, running: Collection[int]
) -> tuple[str, str]:
    if step in running:
        return "运行中", ""
    if step in LIGHTCRAFT_STEPS and not lightcraft.configured:
        return "未配置", "、".join(lightcraft.missing)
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


def _rerun_text(workflow: Workflow) -> str | None:
    """WF-R4: the steps to re-run before export by name, or None when nothing is needed."""
    check = export_check(workflow, workflow.status(6) is Status.DONE)
    if not check.rerun:
        return None
    return "重跑" + "、".join(STEP_NAMES[s - 1] for s in check.rerun) + "，然后导出"


def _tip(
    step: int,
    state: str,
    detail: str,
    percent: int | None,
    *,
    no_project: bool,
    advice: dict[str, Any] | None = None,
) -> str:
    """The step's tip: what it does, then why it is in this state (UI-R12)."""
    if no_project and step == 7:
        why = "不可用：先打开一个项目"
    elif state == "运行中":
        why = "运行中" if percent is None else f"运行中 {percent}%"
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


def _facts(
    step: int,
    project: Project | None,
    frame_count: int | None,
    previews: int | None,
    scores: Sequence[float] | None = None,
) -> list[dict[str, Any]]:
    def fact(text: str, muted: bool = False) -> dict[str, Any]:
        return {"text": text, "muted": muted}

    keys = 0 if project is None else len(project.keyframes)
    if step == 1 and project is not None:
        facts = [
            fact("素材文件夹", True),
            fact(project.footage.name),
            fact(str(project.footage), True),
        ]
        if frame_count is not None:
            facts.append(fact(f"{frame_count} 张 ARW", True))
        return facts
    if step == 2:
        return [fact(f"{keys} 个关键帧"), fact(CARD_NOTES[2], True)]
    if step == 3:
        return [
            fact(f"在 LightCraft 中给 {keys} 个关键帧调色。调完回到这里，运行步骤 4 读回。", True)
        ]
    if step == 5 and project is not None:
        return [fact("还没有预览" if not previews else f"已有 {previews} 张预览")]
    if step == 6 and scores is not None and len(scores) > 0:
        return [fact(f"最高分 {max(scores):.4f}", True)]
    return []


def _controls(
    step: int, level: LevelSettings, deflicker: DeflickerSettings, disabled: bool
) -> list[dict[str, Any]]:
    def control(key, kind, label, value, low, high, step_size, text) -> dict[str, Any]:
        return {
            "key": key,
            "kind": kind,
            "label": label,
            "value": value,
            "min": low,
            "max": high,
            "step": step_size,
            "text": text,
            "disabled": disabled,
        }

    if step == 4:
        return [
            control("level_enabled", "switch", "自动平滑曝光", level.enabled, None, None, None, ""),
            control(
                "level_strength",
                "slider",
                "强度",
                level.strength,
                0,
                100,
                5,
                f"{level.strength:g}%",
            ),
        ]
    if step == 6:
        return [
            control(
                "threshold",
                "slider",
                "阈值",
                deflicker.threshold,
                0.005,
                0.2,
                0.001,
                f"{deflicker.threshold:.3f}",
            ),
            control(
                "radius", "slider", "窗口半径", deflicker.radius, 1, 15, 1, f"{deflicker.radius} 帧"
            ),
            control(
                "strength",
                "slider",
                "强度",
                deflicker.strength,
                0,
                100,
                5,
                f"{deflicker.strength:g}%",
            ),
        ]
    return []


def _ui_step(headless_step: int) -> int:
    """The UI step whose run completes `headless_step` (2 is run by step 1, 3 by step 4)."""
    for ui_step, (first, last) in HEADLESS_STEPS.items():
        if first <= headless_step <= last:
            return ui_step
    return headless_step


def _card(
    step: int,
    state: str,
    detail: str,
    percent: int | None,
    lightcraft: LightCraftConfig,
    facts: list[dict[str, Any]],
    controls: list[dict[str, Any]],
    advice: dict[str, Any] | None,
    lock_tip: str | None,
    blocker: int | None = None,
) -> dict[str, Any]:
    if state == "运行中":
        status = state if percent is None else f"{state} {percent}%"
    elif detail:
        status = f"{state} · {detail}"
    elif advice is not None:
        status = advice["text"]
    else:
        status = state
    button = None
    note = "" if advice is None else "建议做视觉去闪"
    missing: list[str] = []
    if state == "运行中":
        button = {"label": "取消", "action": "cancel", "style": "outline"}
    elif state == "未配置":
        missing = list(lightcraft.missing)
        note = "需要在 .env.local 里设置："
    elif blocker is not None:
        note = f"需要先完成步骤 {blocker} {STEP_NAMES[blocker - 1]}"
    elif step != 2:
        if step == 3:
            label = "在 LightCraft 中打开"
        else:
            label = "重跑" if state in ("过期", "已完成") else "运行"
        style = "outline" if state == "不需要" else "filled"
        button = {"label": label, "action": "run", "style": style}
    return {
        "title": f"{step} · {STEP_NAMES[step - 1]}",
        "status": status,
        "facts": [] if state == "未配置" else facts,
        "controls": [] if state == "未配置" else controls,
        "lock_tip": lock_tip,
        "note": note,
        "missing": missing,
        "button": button,
    }


def caption(frame_count: int | None, clip_range: tuple[int, int] | None) -> str:
    """UI-R14: "N 帧 · 剪辑 A–B" with N the frames in the clip and 4-digit absolute numbers."""
    if frame_count is None:
        return ""
    if clip_range is None:
        return f"{frame_count} 帧"
    first, last = clip_range
    return f"{last - first + 1} 帧 · 剪辑 {first:04d}–{last:04d}"


@dataclass(frozen=True)
class TableBase:
    """What the table knows from disk, one entry per row; None is a value that does not exist.

    `lum` and `corr` may be NaN (shown "—"). `marks` are the row's marks (UI-R3).
    """

    frames: list[int]
    files: list[str]
    times: list[datetime | None]
    shutter: list[float | None]
    aperture: list[float | None]
    iso: list[float | None]
    lum: list[float | None]
    corr: list[float | None]
    key: list[bool | None]
    marks: list[list[str]]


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
        key = base.key[i]
        cells["index"].append(f"{frame:04d}")
        cells["file"].append(base.files[i])
        cells["time"].append(None if when is None else when.strftime("%H:%M:%S"))
        cells["shutter"].append(_shutter(base.shutter[i]))
        aperture = _text(base.aperture[i], "g")
        cells["aperture"].append(None if aperture is None else "f/" + aperture)
        cells["iso"].append(_text(base.iso[i], ".0f"))
        cells["key"].append(None if key is None else "◆" if key else "")
        cells["raw"].append(_text(base.lum[i], "+.2f"))
        cells["correction"].append(_text(base.corr[i], "+.2f"))
        cells["rendered"].append(_text(rendered.get(frame), ".2f"))
        cells["score"].append(_text(by_frame.get(frame), ".4f"))
    table["rows"] = len(base.frames)
    table["frames"] = list(base.frames)
    table["marks"] = [list(marks) for marks in base.marks]
    table["over"] = [i for i, frame in enumerate(base.frames) if frame in over]
    return table


def build_state(
    project: Project | None,
    lightcraft: LightCraftConfig,
    running: Collection[int] = (),
    *,
    name: str = "",
    frame_count: int | None = None,
    recent: Sequence[str] = (),
    notice: str | None = None,
    progress: Mapping[int, int] | None = None,
    previews: int | None = None,
    source: str | None = None,
    scores: Sequence[float] | None = None,
    frame_numbers: Sequence[int] | None = None,
    frame: int = 0,
    keyframe_frames: Sequence[int] | None = None,
    table: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The state for the page. `name` and `frame_count` describe the open project's header line.

    `recent` is the recent project paths, newest first (at most 8 are kept). `notice` is the text
    of a refused open (UI-R11), or None. `progress` is the percent (0 to 100) of each running step;
    a running step without an entry has `progress` None. `previews` is the number of preview files
    on disk and `source` the preview source shown ("visual" or "deflick"), None when unknown.
    `scores` are the VIS-R3 scores of the clip-range frames in order, None when unknown.
    `frame` is the timeline cursor (UI-R18, memory only) and `keyframe_frames` the frame indices
    of the keyframes, None when unknown (no markers are drawn).
    `frame_numbers` are their absolute frame numbers (the `position` column of `frames.csv`), the
    same length and order; without them (or with another length) there is no advice.
    `table` is a `build_table` result; without it the table is empty.
    """
    workflow = Workflow() if project is None else project.workflow
    level = LevelSettings() if project is None else project.level
    deflicker = DeflickerSettings() if project is None else project.deflicker
    lock_tip = LOCK_TIP if running else None
    steps = []
    for step, step_name in enumerate(STEP_NAMES, start=1):
        state, detail = _step_state(workflow, step, lightcraft, running)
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
        card = None
        if step <= 6:
            facts = _facts(step, project, frame_count, previews, scores)
            controls = _controls(step, level, deflicker, bool(running))
            blocker = None
            if project is not None and step >= 3:
                from_step = 3 if step == 3 else HEADLESS_STEPS[step][0]
                blocked = first_blocking_step(workflow, from_step)
                blocker = None if blocked is None else _ui_step(blocked.step)
            card = _card(
                step, state, detail, percent, lightcraft, facts, controls, advice, lock_tip, blocker
            )
        steps.append(
            {
                "step": step,
                "name": step_name,
                "state": state,
                "detail": detail,
                "progress": percent,
                "advice": advice,
                "tip": _tip(
                    step, state, detail, percent, no_project=project is None, advice=advice
                ),
            }
            | ({} if card is None else {"card": card})
            | ({"rerun_text": _rerun_text(workflow)} if step == 7 else {})
        )
    info = None
    if project is not None:
        info = {
            "name": name,
            "footage": str(project.footage),
            "frame_count": frame_count,
            "clip_range": None if project.clip_range is None else list(project.clip_range),
            "caption": caption(frame_count, project.clip_range),
            "frame": frame,
            "keyframe_frames": [] if keyframe_frames is None else list(keyframe_frames),
            "table": _empty_table() if table is None else table,
        }
    pill = None
    stale_step = {"visual": 5, "deflick": 6}.get(source or "")
    if stale_step is not None and steps[stale_step - 1]["state"] == "过期":
        card = steps[stale_step - 1]["card"]
        if card["button"] is not None:
            pill = {"step": stale_step, "text": "过期 · " + steps[stale_step - 1]["detail"]}
    entries = [{"name": Path(path).name, "path": str(path)} for path in recent[:RECENT_LIMIT]]
    return {
        "project": info,
        "steps": steps,
        "recent": entries,
        "notice": notice,
        "tips": copy.deepcopy(TIPS),
        "stale_pill": pill,
    }


def state_json(state: dict[str, Any]) -> str:
    return json.dumps(state, sort_keys=True, ensure_ascii=False)
