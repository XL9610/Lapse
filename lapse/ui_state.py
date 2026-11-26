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
"""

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
) -> dict[str, Any]:
    """The state for the page. `name` and `frame_count` describe the open project's header line.

    `recent` is the recent project paths, newest first (at most 8 are kept). `notice` is the text
    of a refused open (UI-R11), or None. `progress` is the percent (0 to 100) of each running step;
    a running step without an entry has `progress` None.
    """
    workflow = Workflow() if project is None else project.workflow
    steps = []
    for step, step_name in enumerate(STEP_NAMES, start=1):
        state, detail = _step_state(workflow, step, lightcraft, running)
        percent = None if progress is None or state != "运行中" else progress.get(step)
        steps.append(
            {
                "step": step,
                "name": step_name,
                "state": state,
                "detail": detail,
                "progress": percent,
            }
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
    entries = [{"name": Path(path).name, "path": str(path)} for path in recent[:RECENT_LIMIT]]
    return {"project": info, "steps": steps, "recent": entries, "notice": notice}


def state_json(state: dict[str, Any]) -> str:
    return json.dumps(state, sort_keys=True, ensure_ascii=False)
