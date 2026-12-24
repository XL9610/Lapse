"""Step 4's compensation of camera white balance changes (LC-R15), `lapse run --wb-compensate`.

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
each with `frame`, `file` and `ratio` only, removed when nothing was compensated).
Steps 5 to 7 that rebuild the frames on their own apply it again with `apply_record`, no render,
to the very values step 4 wrote.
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
from lapse.core.project import Project
from lapse.core.transition_frames import FrameResult
from lapse.core.wb_jumps import WB_JUMP_THRESHOLD, WbJump
from lapse.guard import PathArg, delete, make_dir, remove_tree, run, write_text
from lapse.i18n import t, tn
from lapse.lightcraft import LightCraftNotConfigured, LightCraftRenderError, lightcraft_config
from lapse.render import settings_text

TRIAL_FOLDER = "wb-compensate"  # inside the project's `cache/`
TRIAL_SIZE = 960
TRIAL_QUALITY = 95
LISTED = 5
_REASON_IDS = {
    "NOT_ENOUGH": "wb.not_enough",
    "RENDER_FAILED": "wb.render_failed",
    "VERIFY_FAILED": "wb.verify_failed",
}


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
) -> tuple[list[FrameResult], list[dict[str, Any]], dict[int, str], list[dict[str, Any]]]:
    """The frames with their `wb.temp` and `wb.tint` compensated at ``places`` (ascending, the
    later frame of each change; never the first frame), one report item per place
    (``{"frame", "file", "delta", "residual", "applied"}``) and the reason of each place that was
    skipped in the solve (frame number to `NOT_ENOUGH` or `RENDER_FAILED`) or whose verification
    failed (`VERIFY_FAILED` or `NOT_ENOUGH`; a place has at most one), and the record of the
    places whose ratio changed (``{"frame", "file", "ratio"}``, for `write_record`). The solve
    runs on frames that carry the ratios of the places before them; the frames returned have the
    ratios spread between the key frames at ``keys`` (`spread`, LC-R15 item 6) and verified for
    every applied place (`_verify`)."""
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
            raise LightCraftRenderError(t("wb.cannot_start", file=frame.file, cli=cli)) from error
        if result.returncode != 0:
            raise LightCraftRenderError(
                t("render.exit_code", file=frame.file, code=result.returncode)
            )
        if not out.exists():
            raise LightCraftRenderError(t("render.no_output", file=frame.file))
        try:
            with Image.open(fp=out) as image:
                return np.asarray(image.convert("RGB"))
        except OSError as error:  # an image that cannot be read counts as a failed render
            raise LightCraftRenderError(t("wb.image_unreadable", file=frame.file)) from error

    place_at = {place.frame: place for place in places}
    done: list[FrameResult] = []
    items: list[dict[str, Any]] = []
    reasons: dict[int, str] = {}
    record: list[dict[str, Any]] = []
    responses: dict[int, np.ndarray | None] = {}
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
                    solved, reason = None, t("wb.render_failed")
                except _NotEnoughPixels:
                    solved, reason = None, t("wb.not_enough")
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
            done.append(
                frame if (temp, tint) == (wb["temp"], wb["tint"]) else _with_wb(frame, temp, tint)
            )
        steps = {r["frame"]: np.array(r["ratio"]) for r in record}
        final = _verify(render, frames, steps, responses, keys, items, reasons, record)
    finally:
        remove_tree(trial, cache)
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
    it is put in ``reasons`` as `VERIFY_FAILED` or `NOT_ENOUGH` and the next place is verified."""
    positions = [f.position for f in frames]
    index = {p: i for i, p in enumerate(positions)}
    final = _spread_frames(frames, steps, keys)
    for item in items:
        if not item["applied"]:
            continue
        at = item["frame"]
        response = responses.get(at)
        best: tuple[tuple[float, float], np.ndarray | None] | None = None
        for attempt in range(1 + wbc.CORRECTIONS):
            i = index[at]
            try:
                found = wbc.chroma_difference(render(final[i - 1]), render(final[i]))
            except LightCraftRenderError:
                reasons[at] = t("wb.verify_failed")
                break
            if found is None:
                reasons[at] = t("wb.not_enough")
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


def compensation_line(items: list[dict[str, Any]], reasons: dict[int, str]) -> str:
    """The one text line for the places (LC-R15 item 8): the first 5 and the total."""
    listed = t("wb.list_sep").join(
        t("wb.place", frame=i["frame"], file=i["file"]) for i in items[:LISTED]
    )
    more = t("wb.more") if len(items) > LISTED else ""
    small = sum(1 for i in items if abs(i["delta"]) <= WB_JUMP_THRESHOLD)
    note = tn("wb.small_note", small) if small else ""
    line = tn("wb.compensated", len(items), listed=listed, more=more, note=note)
    short = [i for i in items if not i["applied"] or i["frame"] in reasons or _over(i["residual"])]
    if short:
        parts = []
        for item in short[:LISTED]:
            if item["frame"] in reasons:
                parts.append(
                    t("wb.place_reason", frame=item["frame"], reason=reasons[item["frame"]])
                )
            else:
                rg, bg = item["residual"]
                parts.append(
                    t("wb.place_residual", frame=item["frame"], rg=f"{rg:+.3f}", bg=f"{bg:+.3f}")
                )
        etc = t("wb.more") if len(short) > LISTED else ""
        line += t("sentence.gap") + tn(
            "wb.not_full", len(short), parts=t("wb.part_sep").join(parts), more=etc
        )
    return line


RECORD_FILE = "wb_compensation.json"


def write_record(
    project_dir: PathArg, clip_range: tuple[int, int], record: list[dict[str, Any]]
) -> None:
    """Keep the places step 4 compensated in `cache/wb_compensation.json` (LC-R15 item 10) for
    the steps that rebuild the frames, each as `frame`, `file` and `ratio`; with no place the
    file is removed."""
    target = Path(project_dir) / "cache" / RECORD_FILE
    if not record:
        if target.exists():
            delete(target)
        return
    make_dir(target.parent, parents=True, exist_ok=True)
    text = json.dumps({"clip_range": list(clip_range), "places": record}, ensure_ascii=False)
    write_text(target, text)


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


def __getattr__(name: str) -> str:
    """`NOT_ENOUGH`, `RENDER_FAILED`, `VERIFY_FAILED`: the reason texts in the current language."""
    if name in _REASON_IDS:
        return t(_REASON_IDS[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
