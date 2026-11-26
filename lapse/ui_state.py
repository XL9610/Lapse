"""The complete UI state as plain JSON data (UI-R1, UI-AC9). No Qt, no disk, no clock.

`build_state` turns the open project (or `None`), the LightCraft configuration and the steps with
a running task into one dict that `json.dumps` accepts. `state_json` serialises it with sorted keys
and no ASCII escaping, so equal inputs give byte-identical text. The stale rules stay in
`lapse.core.workflow`; this module only maps them to the UI-R2 words.

Step states, in order of precedence: a step with a running task is 运行中; steps 3, 4 and 5 are
未配置 while LightCraft is not configured (`detail` names the missing variables, e.g.
"LAPSE_LIGHTCRAFT_CLI、LAPSE_LIGHTCRAFT_APP"); otherwise the workflow decides: stale 过期
(`detail` is the reasons in Chinese joined by "、", e.g. "关键帧有改动"), not needed 不需要, done
已完成, anything else 可用. A running step also has `progress`, its percent or None. With no project
open the workflow is an empty `Workflow()`, so step 1, 2, 6 and 7 are 可用 and steps 3 to 5 are 可用
or 未配置 by the same rules.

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
have no button.
Only facts the project or the caller knows are listed: the frame count of the scan, the keyframe
count, and `previews`, the preview files on disk. The top-level `stale_pill` is
`{"step", "text"}` when the preview `source` ("visual" or "deflick", None when the page has no
such source yet) comes from a 过期 step 5 or 6, else None.
"""

import copy
import json
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from lapse.core.project import Project
from lapse.core.workflow import Change, Status, Workflow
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
STATES = ("可用", "运行中", "已完成", "过期", "不需要", "未配置")


def _step_state(
    workflow: Workflow, step: int, lightcraft: LightCraftConfig, running: Collection[int]
) -> tuple[str, str]:
    if step in running:
        return "运行中", ""
    if step in LIGHTCRAFT_STEPS and not lightcraft.configured:
        return "未配置", "、".join(lightcraft.missing)
    if workflow.is_stale(step):
        causes = workflow.stale_causes(step)
        return "过期", "、".join(STALE_REASONS[cause] for cause in causes)
    if workflow.status(step) is Status.NOT_NEEDED:
        return "不需要", ""
    if workflow.status(step) is Status.DONE:
        return "已完成", ""
    return "可用", ""


def _tip(step: int, state: str, detail: str, percent: int | None, *, no_project: bool) -> str:
    """The step's tip: what it does, then why it is in this state (UI-R12)."""
    if no_project and step == 7:
        why = "不可用：先打开一个项目"
    elif state == "运行中":
        why = "运行中" if percent is None else f"运行中 {percent}%"
    elif state == "已完成":
        why = state
    elif state == "可用":
        why = "可以运行"
    elif state == "不需要":
        why = "不需要：" + NOT_NEEDED_WHY.get(step, "当前没有需要处理的内容")
    else:
        why = f"{state} · {detail}"
    return f"{ABOUT[step - 1]}\n{why}"


def _facts(
    step: int, project: Project | None, frame_count: int | None, previews: int | None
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
    return []


def _card(
    step: int,
    state: str,
    detail: str,
    percent: int | None,
    lightcraft: LightCraftConfig,
    facts: list[dict[str, Any]],
) -> dict[str, Any]:
    if state == "运行中":
        status = state if percent is None else f"{state} {percent}%"
    elif detail:
        status = f"{state} · {detail}"
    else:
        status = state
    button = None
    note = ""
    missing: list[str] = []
    if state == "运行中":
        button = {"label": "取消", "action": "cancel", "style": "outline"}
    elif state == "未配置":
        missing = list(lightcraft.missing)
        note = "需要在 .env.local 里设置："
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
) -> dict[str, Any]:
    """The state for the page. `name` and `frame_count` describe the open project's header line.

    `recent` is the recent project paths, newest first (at most 8 are kept). `notice` is the text
    of a refused open (UI-R11), or None. `progress` is the percent (0 to 100) of each running step;
    a running step without an entry has `progress` None. `previews` is the number of preview files
    on disk and `source` the preview source shown ("visual" or "deflick"), None when unknown.
    """
    workflow = Workflow() if project is None else project.workflow
    steps = []
    for step, step_name in enumerate(STEP_NAMES, start=1):
        state, detail = _step_state(workflow, step, lightcraft, running)
        percent = None if progress is None or state != "运行中" else progress.get(step)
        card = None
        if step <= 6:
            facts = _facts(step, project, frame_count, previews)
            card = _card(step, state, detail, percent, lightcraft, facts)
        steps.append(
            {
                "step": step,
                "name": step_name,
                "state": state,
                "detail": detail,
                "progress": percent,
                "tip": _tip(step, state, detail, percent, no_project=project is None),
            }
            | ({} if card is None else {"card": card})
        )
    info = None
    if project is not None:
        info = {
            "name": name,
            "footage": str(project.footage),
            "frame_count": frame_count,
            "clip_range": None if project.clip_range is None else list(project.clip_range),
            "caption": caption(frame_count, project.clip_range),
        }
    pill = None
    stale_step = {"visual": 5, "deflick": 6}.get(source or "")
    if stale_step is not None and steps[stale_step - 1]["state"] == "过期":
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
