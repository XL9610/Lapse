"""Step 4's compensation of camera white balance changes (LC-R15), `lapse run --wb-compensate`.

`compensate` takes the frames `build_frames` made and the places where the camera white balance
changed (`find_wb_jumps` with `WB_COMPENSATE_THRESHOLD`). For each place, in frame order, it
renders the previous frame and the place's frame with `lightcraft-cli render` at long edge 960,
solves the temperature and tint that remove the colour shift (`lapse.core.wb_compensation`) and
carries the change to the later frames as a ratio of white points. Only `wb.temp` and `wb.tint`
change, in new `FrameResult`s; nothing is written to the project except the trial renders in
`cache/wb-compensate/`, which are removed when `compensate` ends, however it ends. Like the step 6
render calls (LC-AC11) the trial renders carry no `--library`.

A trial render that fails or has too few usable pixels leaves its place uncompensated and step 4
goes on; a cancel stops it.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from lapse.core import wb_compensation as wbc
from lapse.core.project import Project
from lapse.core.transition_frames import FrameResult
from lapse.core.wb_jumps import WbJump
from lapse.guard import PathArg, make_dir, remove_tree, run, write_text
from lapse.lightcraft import LightCraftNotConfigured, LightCraftRenderError, lightcraft_config

TRIAL_FOLDER = "wb-compensate"  # inside the project's `cache/`
TRIAL_SIZE = 960
TRIAL_QUALITY = 95
LISTED = 5
NOT_ENOUGH = "可用像素不足"
RENDER_FAILED = "试渲染失败"


class _NotEnoughPixels(Exception):
    pass


def _with_wb(frame: FrameResult, temp: float, tint: float) -> FrameResult:
    wb = {**frame.params["wb"], "temp": temp, "tint": tint}
    return replace(frame, params={**frame.params, "wb": wb})


def compensate(
    project_dir: PathArg,
    project: Project,
    frames: Sequence[FrameResult],
    places: Sequence[WbJump],
    *,
    runner: Callable[..., Any] = run,
    cancelled: Callable[[], bool] = lambda: False,
) -> tuple[list[FrameResult], list[dict[str, Any]], dict[int, str]]:
    """The frames with their `wb.temp` and `wb.tint` compensated at ``places`` (ascending, the
    later frame of each change; never the first frame), one report item per place
    (``{"frame", "file", "delta", "residual", "applied"}``) and the reason of each place that was
    skipped (frame number to `NOT_ENOUGH` or `RENDER_FAILED`)."""
    config = lightcraft_config()
    if config.cli is None:
        raise LightCraftNotConfigured(config.status)
    cli = config.cli
    project_dir = Path(project_dir).absolute()
    cache = project_dir / "cache"
    trial = cache / TRIAL_FOLDER
    counter = 0

    def render(frame: FrameResult) -> np.ndarray:
        nonlocal counter
        counter += 1
        stem = f"{Path(frame.file).stem}-{counter}"
        settings, out = trial / f"{stem}.json", trial / f"{stem}.jpg"
        write_text(settings, json.dumps(frame.params, sort_keys=True, ensure_ascii=False))
        args: list[PathArg] = [
            cli,
            "render",
            project.footage / frame.file,
            "-o",
            out,
            "--settings",
            settings,
            "--size",
            str(TRIAL_SIZE),
            "--quality",
            str(TRIAL_QUALITY),
        ]
        result = runner(args, outputs=[out], cwd=project_dir, cancelled=cancelled)
        if result.returncode != 0:
            raise LightCraftRenderError(f"render {frame.file}: 退出码为 {result.returncode}")
        if not out.exists():
            raise LightCraftRenderError(f"render {frame.file}: 退出码为 0 但没有输出文件")
        with Image.open(fp=out) as image:
            return np.asarray(image.convert("RGB"))

    place_at = {place.frame: place for place in places}
    done: list[FrameResult] = []
    items: list[dict[str, Any]] = []
    reasons: dict[int, str] = {}
    ratio = np.ones(3)
    make_dir(trial, parents=True, exist_ok=True)
    try:
        for frame in frames:
            wb = frame.params["wb"]
            temp, tint = wbc.apply_ratio(wb["temp"], wb["tint"], ratio)
            place = place_at.get(frame.position)
            if place is not None and done:
                item = {"frame": place.frame, "file": frame.file, "delta": place.delta}
                start = _with_wb(frame, temp, tint)
                try:
                    solved = _solve(render, done[-1], start)
                except LightCraftRenderError:
                    solved, reason = None, RENDER_FAILED
                except _NotEnoughPixels:
                    solved, reason = None, NOT_ENOUGH
                if solved is None:
                    reasons[place.frame] = reason
                    items.append({**item, "residual": None, "applied": False})
                else:
                    items.append(
                        {
                            **item,
                            "residual": None if solved.reached else list(solved.residual),
                            "applied": solved.reached or solved.changed,
                        }
                    )
                    if solved.changed:
                        ratio = ratio * wbc.white_ratio((temp, tint), (solved.temp, solved.tint))
                        temp, tint = solved.temp, solved.tint
            done.append(
                frame if (temp, tint) == (wb["temp"], wb["tint"]) else _with_wb(frame, temp, tint)
            )
    finally:
        remove_tree(trial, cache)
    return done, items, reasons


def _solve(render: Callable[[FrameResult], np.ndarray], before: FrameResult, start: FrameResult):
    """`solve_white` for ``start`` against the render of ``before``; raises `_NotEnoughPixels`."""
    reference = render(before)

    def measure(temp: float, tint: float) -> tuple[float, float] | None:
        found = wbc.chroma_difference(reference, render(_with_wb(start, temp, tint)))
        return None if found is None else (found[0], found[1])

    wb = start.params["wb"]
    solution = wbc.solve_white((wb["temp"], wb["tint"]), measure)
    if solution is None:
        raise _NotEnoughPixels
    return solution


def compensation_line(items: list[dict[str, Any]], reasons: dict[int, str]) -> str:
    """The one text line for the places (LC-R15 item 8): the first 5 and the total."""
    listed = "、".join(f"第 {i['frame']} 帧 {i['file']}" for i in items[:LISTED])
    more = "等" if len(items) > LISTED else ""
    line = f"已补偿 {len(items)} 处相机白平衡变化（{listed}{more}）。"
    short = [i for i in items if not i["applied"] or i["residual"] is not None]
    if short:
        parts = []
        for item in short[:LISTED]:
            if item["frame"] in reasons:
                parts.append(f"第 {item['frame']} 帧 {reasons[item['frame']]}")
            else:
                rg, bg = item["residual"]
                parts.append(f"第 {item['frame']} 帧 残差 R/G {rg:+.3f}、B/G {bg:+.3f}")
        etc = "等" if len(short) > LISTED else ""
        line += f"其中 {len(short)} 处没有完全补偿：{'；'.join(parts)}{etc}。"
    return line
