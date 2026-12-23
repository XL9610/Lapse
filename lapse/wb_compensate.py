"""Step 4's compensation of camera white balance changes (LC-R15), on by default
(`lapse run --no-wb-compensate` turns it off).

`compensate` takes the frames `build_frames` made and the places where the camera white balance
changed (`find_wb_jumps` with `WB_COMPENSATE_THRESHOLD`). For each place, in frame order, it
renders the previous frame and the place's frame with `lightcraft-cli render` at long edge 960,
solves the temperature and tint that remove the colour shift (`lapse.core.wb_compensation`) and
carries the change to the later frames as a ratio of white points (the solve), then spreads
the ratios between the key frames (`spread`, item 6). Only `wb.temp` and `wb.tint`
change, in new `FrameResult`s; nothing is written to the project except the trial renders in
`cache/wb-compensate/`, which are removed when `compensate` ends, however it ends. Like the step 6
render calls (LC-AC11) the trial renders carry no `--library`.

A trial render that fails (the program, the image) or has too few usable pixels leaves its place
uncompensated and step 4 goes on; a cancel stops it.

After the ratios are spread, `_verify` checks every applied place, also one that was already
within 0.01 at the start of the solve: previous and current frame are rendered with the final
values and the residual measured is the one reported. Only a place with a measured response is
corrected and spread again; the others are measured only. A verification render that fails or has
too few usable pixels keeps the best ratio measured so far (else the solved one), verification
goes on with the next place and the place is reported with `VERIFY_FAILED` or `NOT_ENOUGH`.

Step 4 keeps the places whose ratio it changed in `cache/wb_compensation.json` (`write_record`,
each with `frame`, `file` and `ratio` only; written whenever compensation ran with at least one
place, `places` empty when none was applied, removed otherwise).
Steps 5 to 7 that rebuild the frames on their own apply it again with `apply_record`, no render,
to the very values step 4 wrote. `wb_switch_changed` tells, from the project's files only, that
the switch and the record of step 4 disagree (item 11).
"""

import json
import math
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from lapse.core import wb_compensation as wbc
from lapse.core.keyframes import resolve_keyframes
from lapse.core.project import Project
from lapse.core.transition_frames import FrameResult
from lapse.core.wb_jumps import WB_COMPENSATE_THRESHOLD, WB_JUMP_THRESHOLD, WbJump, find_wb_jumps
from lapse.core.workflow import Status
from lapse.guard import PathArg, delete, make_dir, remove_tree, run, write_text
from lapse.lightcraft import LightCraftNotConfigured, LightCraftRenderError, lightcraft_config
from lapse.render import settings_text
from lapse.sequence_cache import camera_wb_rows_by_name

TRIAL_FOLDER = "wb-compensate"  # inside the project's `cache/`
TRIAL_SIZE = 960
TRIAL_QUALITY = 95
LISTED = 5
NOT_ENOUGH = "可用像素不足"
RENDER_FAILED = "试渲染失败"
VERIFY_FAILED = "核对时试渲染失败"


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
    keys: Sequence[int],
    *,
    runner: Callable[..., Any] = run,
    cancelled: Callable[[], bool] = lambda: False,
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[list[FrameResult], list[dict[str, Any]], dict[int, str], list[dict[str, Any]]]:
    """The frames with their `wb.temp` and `wb.tint` compensated at ``places`` (ascending, the
    later frame of each change; never the first frame), one report item per place
    (``{"frame", "file", "delta", "residual", "applied"}``) and the reason of each place that was
    skipped in the solve (frame number to `NOT_ENOUGH` or `RENDER_FAILED`) or whose verification
    failed (`VERIFY_FAILED` or `NOT_ENOUGH`; a place has at most one), and the record of the
    places whose ratio changed (``{"frame", "file", "ratio"}``, for `write_record`). The solve
    runs on frames that carry the ratios of the places before them; the frames returned have the
    ratios spread between the key frames at ``keys`` (`spread`, LC-R15 item 6) and verified for
    every applied place (`_verify`). Each report item also has ``complete`` and ``reason``
    (`judge`). ``on_progress(done, total)`` is called first with ``(0, 2 * len(places))`` and
    each time a place is finished in the solve and in the verification (LC-R15 item 12)."""
    config = lightcraft_config()
    if config.cli is None:
        raise LightCraftNotConfigured(config.status)
    cli = config.cli
    project_dir = Path(project_dir).absolute()
    cache = project_dir / "cache"
    trial = cache / TRIAL_FOLDER
    counter = 0
    total = 2 * len(places)
    finished = 0

    def tick() -> None:
        nonlocal finished
        finished += 1
        if on_progress:
            on_progress(finished, total)

    def render(frame: FrameResult) -> np.ndarray:
        nonlocal counter
        counter += 1
        stem = f"{Path(frame.file).stem}-{counter}"
        settings, out = trial / f"{stem}.json", trial / f"{stem}.jpg"
        write_text(settings, settings_text(frame.params))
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
        try:
            result = runner(args, outputs=[out], cwd=project_dir, cancelled=cancelled)
        except OSError as error:  # the program cannot be started
            raise LightCraftRenderError(f"render {frame.file}: 无法启动 {cli}") from error
        if result.returncode != 0:
            raise LightCraftRenderError(f"render {frame.file}: 退出码为 {result.returncode}")
        if not out.exists():
            raise LightCraftRenderError(f"render {frame.file}: 退出码为 0 但没有输出文件")
        try:
            with Image.open(fp=out) as image:
                return np.asarray(image.convert("RGB"))
        except OSError as error:  # an image that cannot be read counts as a failed render
            raise LightCraftRenderError(f"render {frame.file}: 图像无法读取") from error

    place_at = {place.frame: place for place in places}
    done: list[FrameResult] = []
    items: list[dict[str, Any]] = []
    reasons: dict[int, str] = {}
    record: list[dict[str, Any]] = []
    responses: dict[int, np.ndarray | None] = {}
    ratio = np.ones(3)
    make_dir(trial, parents=True, exist_ok=True)
    if on_progress:
        on_progress(0, total)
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
                            "residual": list(solved.residual),
                            "applied": solved.reached or solved.changed,
                        }
                    )
                    if solved.changed:
                        responses[place.frame] = solved.response
                        step = wbc.white_ratio((temp, tint), (solved.temp, solved.tint))
                        ratio = ratio * step
                        temp, tint = solved.temp, solved.tint
                        record.append(
                            {
                                "frame": place.frame,
                                "file": frame.file,
                                "ratio": [float(x) for x in step],
                            }
                        )
                tick()
            done.append(
                frame if (temp, tint) == (wb["temp"], wb["tint"]) else _with_wb(frame, temp, tint)
            )
        steps = {r["frame"]: np.array(r["ratio"]) for r in record}
        final = _verify(render, frames, steps, responses, keys, items, reasons, record, tick)
    finally:
        remove_tree(trial, cache)
    for item, (complete, reason) in zip(items, judge(items, reasons), strict=True):
        item.update(complete=complete, reason=reason)
    return final, items, reasons, record


def _verify(
    render: Callable[[FrameResult], np.ndarray],
    frames: Sequence[FrameResult],
    steps: dict[int, np.ndarray],
    responses: dict[int, np.ndarray | None],
    keys: Sequence[int],
    items: list[dict[str, Any]],
    reasons: dict[int, str],
    record: list[dict[str, Any]],
    tick: Callable[[], None],
) -> list[FrameResult]:
    """The frames spread between the key frames, after the check of LC-R15 item 6: in frame
    order each applied place (``items`` with ``applied``, also one already within `wbc.TARGET` at
    the start of the solve) is rendered with the previous frame at their final values. When
    `|Δrg|` or `|Δbg|` is over `wbc.TARGET` and the place has a measured response in
    ``responses`` its ratio is corrected with that 2x2 response and the ratios are spread again,
    at most `wbc.CORRECTIONS` times, keeping the ratio with the smallest residual; a place with
    no response is measured only. ``steps``, ``items`` and ``record`` are updated with the kept
    ratio and its residual (a place without a ratio change gets no record entry). A place
    whose trial render fails or has too few usable pixels keeps the best ratio measured so far,
    else the solved one, with the residual measured for that ratio (else the one of the solve);
    it is put in ``reasons`` as `VERIFY_FAILED` or `NOT_ENOUGH` and the next place is verified.
    ``tick()`` is called once for each place when it is finished, also one that is not applied."""
    positions = [f.position for f in frames]
    index = {p: i for i, p in enumerate(positions)}
    final = _spread_frames(frames, steps, keys)
    for item in items:
        if not item["applied"]:
            tick()
            continue
        at = item["frame"]
        response = responses.get(at)
        best: tuple[tuple[float, float], np.ndarray | None] | None = None
        for attempt in range(1 + wbc.CORRECTIONS):
            i = index[at]
            try:
                found = wbc.chroma_difference(render(final[i - 1]), render(final[i]))
            except LightCraftRenderError:
                reasons[at] = VERIFY_FAILED
                break
            if found is None:
                reasons[at] = NOT_ENOUGH
                break
            measured = (found[0], found[1])
            if best is None or max(map(abs, measured)) < max(map(abs, best[0])):
                best = (measured, steps.get(at))
            if max(map(abs, measured)) <= wbc.TARGET or response is None:
                break
            if attempt == wbc.CORRECTIONS:
                break
            wb = final[i].params["wb"]
            new = wbc.corrected(wb["temp"], wb["tint"], response, measured)
            steps[at] = steps[at] * wbc.white_ratio((wb["temp"], wb["tint"]), new)
            final = _spread_frames(frames, steps, keys)
        if best is not None and at in steps and best[1] is not steps[at]:
            steps[at] = best[1]
            final = _spread_frames(frames, steps, keys)
        if best is not None:
            item["residual"] = list(best[0])
        tick()
    for entry in record:
        entry["ratio"] = [float(x) for x in steps[entry["frame"]]]
    return final


def _spread_frames(
    frames: Sequence[FrameResult], steps: dict[int, np.ndarray], keys: Sequence[int]
) -> list[FrameResult]:
    """``frames`` with the ratios of ``steps`` (by position) spread between the key frames."""
    if not steps:
        return list(frames)
    done = []
    spread = wbc.spread([f.position for f in frames], steps, keys)
    for frame, g in zip(frames, spread, strict=True):
        wb = frame.params["wb"]
        temp, tint = wbc.apply_ratio(wb["temp"], wb["tint"], g)
        done.append(
            frame if (temp, tint) == (wb["temp"], wb["tint"]) else _with_wb(frame, temp, tint)
        )
    return done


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


def _over(residual: list[float]) -> bool:
    return max(abs(residual[0]), abs(residual[1])) > wbc.TARGET


def judge(items: list[dict[str, Any]], reasons: dict[int, str]) -> list[tuple[bool, str | None]]:
    """For each place of ``items`` whether it is completely compensated and, when not, the text
    that says why (LC-R15 item 8): the one judgement behind both the text line and the
    `complete` and `reason` of the report items."""
    judged: list[tuple[bool, str | None]] = []
    for item in items:
        if item["frame"] in reasons:
            judged.append((False, reasons[item["frame"]]))
        elif not item["applied"] or _over(item["residual"]):
            rg, bg = item["residual"]
            judged.append((False, f"残差 R/G {rg:+.3f}、B/G {bg:+.3f}"))
        else:
            judged.append((True, None))
    return judged


def compensation_line(items: list[dict[str, Any]], reasons: dict[int, str]) -> str:
    """The one text line for the places (LC-R15 item 8): the first 5 and the total."""
    listed = "、".join(f"第 {i['frame']} 帧 {i['file']}" for i in items[:LISTED])
    more = "等" if len(items) > LISTED else ""
    small = sum(1 for i in items if abs(i["delta"]) <= WB_JUMP_THRESHOLD)
    note = f"；其中 {small} 处变化较小，上面没有提示" if small else ""
    line = f"已补偿 {len(items)} 处相机白平衡变化（{listed}{more}{note}）。"
    short = [
        f"第 {item['frame']} 帧 {reason}"
        for item, (complete, reason) in zip(items, judge(items, reasons), strict=True)
        if not complete
    ]
    if short:
        etc = "等" if len(short) > LISTED else ""
        line += f"其中 {len(short)} 处没有完全补偿：{'；'.join(short[:LISTED])}{etc}。"
    return line


RECORD_FILE = "wb_compensation.json"


def write_record(
    project_dir: PathArg, clip_range: tuple[int, int], record: list[dict[str, Any]] | None
) -> None:
    """Keep the places step 4 compensated in `cache/wb_compensation.json` (LC-R15 item 10) for
    the steps that rebuild the frames, each as `frame`, `file` and `ratio`. A list is written,
    also an empty one (compensation ran, no place was applied); None removes the file."""
    target = Path(project_dir) / "cache" / RECORD_FILE
    if record is None:
        if target.exists():
            delete(target)
        return
    make_dir(target.parent, parents=True, exist_ok=True)
    text = json.dumps({"clip_range": list(clip_range), "places": record}, ensure_ascii=False)
    write_text(target, text)


def wb_records(
    project_dir: PathArg, project: Project, names: Sequence[str], clip_range: tuple[int, int]
) -> tuple[list[int], list | None, bool]:
    """The clip range's frame numbers and their camera white balance records, or None for the
    records when LC-R14 item 1 is not met (all key frames of the clip range are ``scale:
    kelvin``, or there is no record, which the third value says). Reads only."""
    first, last = clip_range
    in_range = [
        k.name for k in resolve_keyframes(project.keyframes, names, first, last) if k.in_range
    ]
    numbers = list(range(first, last + 1))
    keyframes = project.keyframes
    if all(keyframes[name].get("wb", {}).get("scale") == "kelvin" for name in in_range):
        return numbers, None, False
    rows = camera_wb_rows_by_name(project_dir, names)
    if rows is None:  # no file that matches frames.csv: an older project
        return numbers, None, True
    return numbers, [rows[i] for i in numbers], False


def wb_switch_changed(
    project_dir: PathArg,
    project: Project,
    names: Sequence[str],
    clip_range: tuple[int, int] | None,
    compensate: bool,
) -> bool:
    """True when the switch and the result of step 4 disagree (LC-R15 item 11): step 4 is done
    and either ``compensate`` is on, there is no `cache/wb_compensation.json`, LC-R14 item 1 is
    met and at least one place is above `WB_COMPENSATE_THRESHOLD`; or it is off and the file
    exists. An existing file with no places is not stale. Reads only files of the project;
    calls no LightCraft, render or decoder."""
    if project.workflow.status(4) is not Status.DONE or clip_range is None:
        return False
    recorded = (Path(project_dir) / "cache" / RECORD_FILE).exists()
    if not compensate:
        return recorded
    if recorded:
        return False
    numbers, rows, _ = wb_records(project_dir, project, names, clip_range)
    return rows is not None and bool(find_wb_jumps(numbers, rows, WB_COMPENSATE_THRESHOLD))


def _number(value: Any) -> float:
    """A finite float from a JSON number; anything else is a `ValueError`."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("not a finite number")
    return float(value)


def _read_record(
    target: Path, names: Sequence[str], clip_range: tuple[int, int]
) -> dict[int, tuple[str, np.ndarray]] | None:
    """The places of ``target`` when the whole record is valid and fits the clip range and the
    photos, else None (a record is never applied in part). Only `frame`, `file` and `ratio` are
    read; other keys, like the `temp` and `tint` older records have, are ignored."""
    first, last = clip_range
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if data["clip_range"] != [first, last]:
            return None
        places: dict[int, tuple[str, np.ndarray]] = {}
        for p in data["places"]:
            frame = p["frame"]
            ratio = [_number(x) for x in p["ratio"]]
            if isinstance(frame, bool) or not isinstance(frame, int):
                return None
            if len(ratio) != 3 or min(ratio) <= 0 or not first < frame <= last:
                return None
            if not isinstance(p["file"], str) or names[frame] != p["file"]:
                return None
            places[frame] = (p["file"], np.array(ratio))
    except (OSError, ValueError, KeyError, TypeError, IndexError, RecursionError, OverflowError):
        return None
    return places


def apply_record(
    project_dir: PathArg,
    frames: Sequence[FrameResult],
    names: Sequence[str],
    clip_range: tuple[int, int],
    keys: Sequence[int],
) -> tuple[list[FrameResult], bool]:
    """``frames`` with the recorded ratios spread between the key frames at ``keys`` again,
    without a render, to the very values step 4 wrote, and True; no record gives the frames and
    True. A record that is not valid, or does not fit the clip range or the photos, is not
    applied: the frames and False."""
    target = Path(project_dir) / "cache" / RECORD_FILE
    if not target.exists():
        return list(frames), True
    places = _read_record(target, names, clip_range)
    if places is None:
        return list(frames), False
    steps = {frame: place[1] for frame, place in places.items()}
    try:
        with np.errstate(all="raise"):
            done = _spread_frames(frames, steps, keys)
        finite = all(math.isfinite(f.params["wb"]["temp"] + f.params["wb"]["tint"]) for f in done)
    except (ArithmeticError, ValueError, np.linalg.LinAlgError):
        return list(frames), False
    return (done, True) if finite else (list(frames), False)
