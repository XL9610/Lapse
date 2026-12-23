"""`lapse mcp`: the WF-R8 MCP server over stdio, a thin layer over `lapse.headless`.

Five tools: `status` and `scores` and `frame` only read; `run` starts `run_headless` on a
background thread and returns at once; `cancel` stops it. One run at a time per server: a second
`run` is refused naming the running project and step. The run holds the project lock (PRJ-R7,
opener `mcp`) from before it starts until it has finished, failed or been cancelled. When the
client goes away (stdin closed) or the server is asked to end, the run is cancelled the same way
and the server waits for it, so no program and no lock file is left.

Only protocol messages reach stdout (`run_headless` is given `emit`, never `out`); the `mcp`
library also points fd 1 at stderr while it serves. This module is imported only by `lapse mcp`.
`project` is optional for `run` (default: the `.lapse` inside `footage`; a folder inside the
footage other than its `.lapse` is refused as `bad_args`); the other tools take a project folder
or a photo folder whose `.lapse` is the project. Refusals are tool errors whose text starts with
the CLI's code (`bad_args`, `not_run`, `stale_step`, `locked`, `busy`, `not_found`). The tool
reads never call `open_project`, which would re-initialise the guard for another footage folder
in the middle of a run. `status` has top-level `photos_changed`, `wb_jumps` (LC-R14) and
`wb_compensation` (LC-R15, from `run`'s parameter `wb_compensate`, default false); each is the
active run's, else the last run's of that project, else null. `wb_record_ignored` (a bool, false
when unknown) says that a run rebuilding the frames did not apply `cache/wb_compensation.json`;
`wb_compensation` also reports the places whose verification failed. `status` also has
`lightcraft_version_changed`, `lens_database_changed` (bools) and `library_migrated` (file names)
of the last run (LC-R16); false and an empty list while a run is active or when unknown.
`run`'s parameter `mask_transition` ("on" or "off", the CLI's `--mask-transition`, TR-R10) and
`status`' `mask_notes` (the last run's masks that do not move; null while a run is active, when
the option was off, step 4 did not run or when unknown).
"""

import asyncio
import csv
import signal
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio.to_thread
import numpy as np
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver import Image as ImageResult
from mcp.server.mcpserver.exceptions import ToolError
from PIL import Image

from lapse import guard
from lapse.core.export_settings import CRF_HIGH_QUALITY, CRF_LOW_QUALITY, ENGINES, FRAME_RATES
from lapse.core.frames import read_tags
from lapse.core.meter import decode_frame
from lapse.core.project import Project
from lapse.core.transition_frames import FrameResult
from lapse.core.visual import apply_lut
from lapse.core.workflow import Status
from lapse.deflicker import load_lut
from lapse.headless import (
    ROOT_FILE_MCP,
    SIZES,
    STEP_NAMES,
    BadArgs,
    NotReady,
    RunCancelledError,
    RunOptions,
    StepFailed,
    check_options,
    check_project_file,
    check_ready,
    find_project,
    only_root_file,
    project_status,
    resolve_project,
    run_headless,
)
from lapse.lock import ProjectLocked, acquire, release
from lapse.preview import score_previews, score_with_stored_luts
from lapse.project import ProjectDamaged, default_dir, is_photo_folder, read_project

MAX_SIDE = 960
STAGES = ("preview", "deflickered", "final")
CANCEL_WAIT_SECONDS = 60


@dataclass
class _Active:
    """The run in progress: its project, its cancel flag and how far it has got."""

    project: Path
    cancel: threading.Event = field(default_factory=threading.Event)
    finished: threading.Event = field(default_factory=threading.Event)
    started: float = field(default_factory=time.monotonic)
    step: int = 0
    frame: int | None = None
    total: int | None = None
    photos_changed: str | None = None
    wb_jumps: list[dict[str, Any]] | None = None
    wb_compensation: list[dict[str, Any]] | None = None
    wb_record_ignored: bool = False

    def progress(self) -> dict[str, Any]:
        step = self.step
        return {
            "step": step,
            "name": STEP_NAMES[step - 1] if step else None,
            "frame": self.frame,
            "total": self.total,
            "elapsed": time.monotonic() - self.started,
        }


class _State:
    """The server's one run slot and the outcome of the last run."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active: _Active | None = None
        self.last: dict[str, Any] | None = None
        self.thread: threading.Thread | None = None

    def cancel_and_wait(self, timeout: float | None) -> None:
        with self.lock:
            active, thread = self.active, self.thread
        if active is not None:
            active.cancel.set()
        if thread is not None:
            thread.join(timeout)


def _error(code: str, message: str) -> ToolError:
    return ToolError(f"{code}: {message}")


def _resolve(project: str) -> Path:
    """The project folder of a `project` argument: a project folder, or a photo folder whose
    `.lapse` is the project (the folder `run` used by default); never the photo folder itself."""
    folder = Path(project).resolve()
    found = find_project(folder)
    if found is not None:
        return found
    data = default_dir(folder)
    return data if data.is_dir() or is_photo_folder(folder) else folder


def _read_project(folder: Path, given: str | None = None) -> Project:
    """Read `project.json` without `open_project`, which re-initialises the guard. ``given`` is
    the `project` argument ``folder`` was resolved from."""
    try:
        return read_project(folder)
    except FileNotFoundError:
        if given is not None and only_root_file(given):
            raise _error("not_found", ROOT_FILE_MCP) from None
        raise _error("not_found", f"项目 {folder} 不存在") from None
    except ProjectDamaged as damaged:
        raise _error("project_damaged", str(damaged)) from None
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise _error("not_found", f"无法读取项目 {folder}: {error}") from None


def _clip_frames(folder: Path, project: Project) -> list[FrameResult]:
    """The clip-range frames from `frames.csv` (step 4); only `position` and `file` are filled."""
    try:
        text = (folder / "frames.csv").read_text(encoding="utf-8")
    except FileNotFoundError:
        raise _error("not_run", "还没有 frames.csv,需要先执行步骤 4 过渡") from None
    rows = list(csv.DictReader(text.splitlines()))
    frames = [FrameResult(int(r["position"]), r["file"], 0.0, 0.0, {}, False) for r in rows]
    if not frames or project.clip_range is None:
        raise _error("not_run", "项目还没有剪辑范围内的帧")
    return frames


def _check_values(
    clip_range: list[int] | None,
    level: int | None,
    deflicker: str | None,
    resolution: str | None,
    fps: int | None,
    crf: int | None,
    engine: str | None,
    steps: tuple[int, int],
    mask_transition: str | None = None,
) -> None:
    """The value checks argparse does for the CLI options."""
    problems = []
    if clip_range is not None and not (
        len(clip_range) == 2 and 0 <= clip_range[0] <= clip_range[1]
    ):
        problems.append("range 需要 [FIRST, LAST] 且 0 <= FIRST <= LAST")
    if level is not None and not 0 <= level <= 100:
        problems.append(f"level {level} 不在 0 到 100 之间")
    if deflicker not in (None, "auto", "on", "off"):
        problems.append(f"deflicker {deflicker!r} 必须是 auto、on 或 off")
    if resolution is not None and resolution not in SIZES:
        problems.append(f"resolution {resolution!r} 必须是 {', '.join(SIZES)}")
    if fps is not None and fps not in FRAME_RATES:
        problems.append(f"fps {fps} 必须是 {', '.join(map(str, FRAME_RATES))}")
    if crf is not None and not CRF_HIGH_QUALITY <= crf <= CRF_LOW_QUALITY:
        problems.append(f"crf {crf} 不在 {CRF_HIGH_QUALITY} 到 {CRF_LOW_QUALITY} 之间")
    if engine is not None and engine not in ENGINES:
        problems.append(f"engine {engine!r} 必须是 {', '.join(ENGINES)}")
    if mask_transition not in (None, "on", "off"):
        problems.append(f"mask_transition {mask_transition!r} 必须是 on 或 off")
    for name, step in zip(("from_step", "to_step"), steps, strict=True):
        if not 1 <= step <= 7:
            problems.append(f"{name} {step} 不在 1 到 7 之间")
    if problems:
        raise _error("bad_args", ";".join(problems))


def _fit(image: Image.Image) -> Image.Image:
    """Downscale so the long side is at most `MAX_SIDE`; a smaller image is not enlarged."""
    long_side = max(image.size)
    if long_side <= MAX_SIDE:
        return image
    ratio = MAX_SIDE / long_side
    size = (max(1, round(image.width * ratio)), max(1, round(image.height * ratio)))
    return image.resize(size, Image.Resampling.LANCZOS)


def _read_rgb(path: Path) -> np.ndarray:
    try:
        with Image.open(fp=path) as image:
            return np.asarray(image.convert("RGB"), np.uint8)
    except FileNotFoundError:
        raise _error("not_found", f"文件不存在: {path}") from None
    except (OSError, ValueError) as error:
        raise _error("not_found", f"无法读取 {path}: {error}") from None


def _scores(project_dir: str) -> dict[str, Any]:
    folder = _resolve(project_dir)
    project = _read_project(folder, project_dir)
    frames = _clip_frames(folder, project)
    radius = project.deflicker.radius
    try:
        before = score_previews(folder, frames, radius)
        luts = folder / "deflicker"
        applied = project.workflow.status(6) is Status.DONE and all(
            (luts / f"{f.position:06d}.npy").exists() for f in frames
        )
        after = score_with_stored_luts(folder, frames, luts, radius) if applied else before
    except FileNotFoundError as error:
        raise _error("not_run", f"没有预览: {error}") from None
    assert project.clip_range is not None
    return {
        "clip_range": list(project.clip_range),
        "frames": [f.position for f in frames],
        "before": [float(v) for v in before],
        "after": [float(v) for v in after],
        "deflicker_ran": applied,
    }


def _frame(project_dir: str, index: int, stage: str) -> ImageResult:
    if stage not in STAGES:
        raise _error("bad_args", f"stage {stage!r} 必须是 {', '.join(STAGES)}")
    folder = _resolve(project_dir)
    project = _read_project(folder, project_dir)
    frames = _clip_frames(folder, project)
    match = [f for f in frames if f.position == index]
    if not match:
        first, last = frames[0].position, frames[-1].position
        raise _error("bad_args", f"帧 {index} 不在剪辑范围 {first} 到 {last} 之内")
    stem = Path(match[0].file).stem
    if stage == "final":
        render = folder / "render"
        path = render / "lut" / f"{stem}.jpg" if project.export.apply_deflicker else render
        rgb = _read_rgb(path if path.suffix else path / f"{stem}.jpg")
    else:
        rgb = _read_rgb(folder / "preview" / f"{stem}.jpg")
    if stage == "deflickered":
        try:
            rgb = apply_lut(rgb, load_lut(folder / "deflicker", index))
        except FileNotFoundError:
            raise _error("not_run", f"帧 {index} 没有去闪 LUT,需要先执行步骤 6") from None
    image = _fit(Image.fromarray(rgb, "RGB"))
    return ImageResult(data=guard.encode_jpeg(image), format="jpeg")


def build_server(
    state: _State,
    reader: Callable[..., Any],
    decoder: Callable[..., Any],
    runner: Callable[..., Any],
) -> MCPServer:
    server = MCPServer("lapse")

    @server.tool()
    async def status(project: str) -> dict[str, Any]:
        """Step states, clip range, keyframes and output of a project (read-only, ignores the
        lock), plus `running` and the `progress` of the current run when it is this project's."""
        folder = _resolve(project)
        with state.lock:
            starting = state.active is not None and state.active.project == folder
        try:
            result = project_status(await anyio.to_thread.run_sync(_read_project, folder, project))
        except ToolError as error:
            if not starting or str(error).startswith("project_damaged"):
                raise
            # The run has not written project.json yet.
            result = {
                "steps": [
                    {"step": n, "name": STEP_NAMES[n - 1], "state": "未执行"} for n in range(1, 8)
                ],
                "clip_range": None,
                "keyframes": [],
                "output": None,
            }
        with state.lock:
            active, last = state.active, state.last
            mine = active is not None and active.project == folder
            result["running"] = mine
            result["progress"] = active.progress() if mine and active else None
            result["photos_changed"] = active.photos_changed if mine and active else None
            result["outcome"] = last if last and last["project"] == str(folder) else None
            result["wb_jumps"] = active.wb_jumps if mine and active else None
            result["wb_compensation"] = active.wb_compensation if mine and active else None
            result["wb_record_ignored"] = bool(mine and active and active.wb_record_ignored)
            if not mine and result["outcome"]:
                summary = result["outcome"].get("summary") or {}
                result["wb_record_ignored"] = bool(summary.get("wb_record_ignored", False))
            summary = (result["outcome"] or {}).get("summary") or {} if not mine else {}
            result["lightcraft_version_changed"] = bool(
                summary.get("lightcraft_version_changed", False)
            )
            result["lens_database_changed"] = bool(summary.get("lens_database_changed", False))
            result["library_migrated"] = list(summary.get("library_migrated", []))
            result["mask_notes"] = summary.get("mask_notes")
            if result["photos_changed"] is None and result["outcome"]:
                summary = result["outcome"].get("summary") or {}
                result["photos_changed"] = summary.get("photos_changed")
            if result["wb_jumps"] is None and result["outcome"]:
                summary = result["outcome"].get("summary") or {}
                result["wb_jumps"] = summary.get("wb_jumps")
            if result["wb_compensation"] is None and result["outcome"]:
                summary = result["outcome"].get("summary") or {}
                result["wb_compensation"] = summary.get("wb_compensation")
        return result

    @server.tool()
    async def run(
        footage: str,
        output: str,
        ctx: Context,
        project: str | None = None,
        from_step: int = 1,
        to_step: int = 7,
        range: list[int] | None = None,
        level: int | None = None,
        deflicker: str | None = None,
        resolution: str | None = None,
        fps: int | None = None,
        crf: int | None = None,
        engine: str | None = None,
        wb_compensate: bool = False,
        mask_transition: str | None = None,
    ) -> dict[str, Any]:
        """Start steps `from_step` to `to_step` (the CLI's --from and --to) in the background and
        return at once; poll `status`. Options are those of `lapse run`; `range` is [FIRST, LAST].
        `wb_compensate` is `--wb-compensate` (LC-R15); `mask_transition` ("on" or "off") is
        `--mask-transition` (TR-R10).
        Without `project` the data goes to the `.lapse` folder inside `footage`.
        """
        try:
            folder = resolve_project(Path(footage), project)
        except BadArgs as refusal:
            raise _error(refusal.code, str(refusal)) from None
        with state.lock:
            if state.active is not None:
                active = state.active
                step = active.step
                where = f"步骤 {step} {STEP_NAMES[step - 1]}" if step else "正在启动"
                raise _error("busy", f"已有运行在进行: 项目 {active.project},{where}")
        _check_values(
            range,
            level,
            deflicker,
            resolution,
            fps,
            crf,
            engine,
            (from_step, to_step),
            mask_transition,
        )
        options = RunOptions(
            footage=Path(footage).resolve(),
            project=folder,
            output=Path(output).resolve(),
            clip_range=(range[0], range[1]) if range else None,
            level=level,
            deflicker=deflicker,
            resolution=resolution,
            fps=fps,
            crf=crf,
            engine=engine,
            wb_compensate=wb_compensate,
            mask_transition=None if mask_transition is None else mask_transition == "on",
            from_step=from_step,
            to_step=to_step,
        )
        try:
            check_project_file(options)
            check_options(options)
            check_ready(options)
        except (BadArgs, NotReady) as refusal:
            raise _error(refusal.code, str(refusal)) from None
        guard.init([options.footage])
        with state.lock:
            if state.active is not None:
                raise _error("busy", f"已有运行在进行: 项目 {state.active.project}")
            try:
                acquire(folder, "mcp")
            except ProjectLocked as locked:
                raise _error("locked", str(locked)) from None
            active = state.active = _Active(folder)
            token = (ctx.request_context.meta or {}).get("progress_token")
            session = ctx.request_context.session
            loop = asyncio.get_running_loop()
            state.thread = threading.Thread(
                target=_work,
                args=(state, active, options, (reader, decoder, runner), (session, token, loop)),
                name="lapse-run",
            )
            state.thread.start()
        return {"accepted": True, "project": str(folder), "from": from_step, "to": to_step}

    @server.tool()
    async def cancel(project: str) -> dict[str, Any]:
        """Cancel the run of `project`; returns once it has stopped and the lock is released."""
        folder = _resolve(project)
        with state.lock:
            active = state.active
        if active is None or active.project != folder:
            return {"cancelled": False, "message": f"项目 {folder} 没有正在进行的运行,无需取消"}
        active.cancel.set()
        stopped = await anyio.to_thread.run_sync(active.finished.wait, CANCEL_WAIT_SECONDS)
        with state.lock:
            last = state.last
        return {"cancelled": stopped, "outcome": last}

    @server.tool()
    async def scores(project: str) -> dict[str, Any]:
        """The VIS-R3 score of every clip-range frame before and after the deflicker LUTs."""
        return await anyio.to_thread.run_sync(_scores, project)

    @server.tool()
    async def frame(project: str, index: int, stage: str) -> ImageResult:
        """A JPEG (long side at most 960) of frame `index`: stage preview, deflickered or final."""
        return await anyio.to_thread.run_sync(_frame, project, index, stage)

    return server


def _work(
    state: _State,
    active: _Active,
    options: RunOptions,
    stand_ins: tuple[Callable[..., Any], Callable[..., Any], Callable[..., Any]],
    channel: tuple[Any, Any, asyncio.AbstractEventLoop],
) -> None:
    """The background thread: run, record the outcome, release the lock, then free the slot."""
    session, token, loop = channel
    reader, decoder, runner = stand_ins
    sent = 0

    def notify(message: str) -> None:
        nonlocal sent
        if token is None:
            return
        sent += 1
        future = asyncio.run_coroutine_threadsafe(
            session.send_progress_notification(token, sent, None, message), loop
        )
        future.add_done_callback(lambda done: done.exception())

    def on_event(event: dict[str, Any]) -> None:
        with state.lock:
            if event["event"] == "start":
                active.step, active.frame, active.total = event["step"], None, None
        if event["event"] != "summary":
            notify(f"步骤 {event['step']}/7 {event['name']}: {event['event']}")

    def on_progress(step: int, frames_done: int, total: int | None) -> None:
        with state.lock:
            active.frame, active.total = frames_done, total
        notify(f"步骤 {step}/7 帧 {frames_done}/{total if total is not None else '?'}")

    def on_photos_changed(text: str) -> None:
        with state.lock:
            active.photos_changed = text

    def on_wb_jumps(jumps: list[dict[str, Any]]) -> None:
        with state.lock:
            active.wb_jumps = jumps

    def on_wb_record_ignored() -> None:
        with state.lock:
            active.wb_record_ignored = True

    def on_wb_compensation(places: list[dict[str, Any]]) -> None:
        with state.lock:
            active.wb_compensation = places

    summary: dict[str, Any] = {}

    def collect(event: dict[str, Any]) -> None:
        if event["event"] == "summary":
            summary.update(event)
        on_event(event)

    outcome: dict[str, Any]
    try:
        run_headless(
            options,
            reader=reader,
            decoder=decoder,
            runner=runner,
            emit=collect,
            cancelled=active.cancel.is_set,
            progress=on_progress,
            on_photos_changed=on_photos_changed,
            on_wb_jumps=on_wb_jumps,
            on_wb_compensation=on_wb_compensation,
            on_wb_record_ignored=on_wb_record_ignored,
        )
        outcome = {"state": "done", "summary": summary}
    except StepFailed as failure:
        outcome = {"state": "failed", "step": failure.step, "message": str(failure)}
    except BadArgs as bad:
        outcome = {"state": "failed", "step": bad.step, "message": str(bad)}
    except RunCancelledError as stopped:
        outcome = {"state": "cancelled", "step": stopped.step, "message": str(stopped)}
    except Exception as error:
        outcome = {"state": "failed", "step": active.step, "message": str(error)}
    finally:
        release(options.project)
    outcome["project"] = str(options.project)
    with state.lock:
        state.last = outcome
        state.active = None
    active.finished.set()


def _use_utf8_streams() -> None:
    """Write stdout and stderr as UTF-8 whatever the system code page is."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def serve(
    reader: Callable[..., Any] = read_tags,
    decoder: Callable[..., Any] = decode_frame,
    runner: Callable[..., Any] = guard.run,
) -> None:
    """Serve over stdio until the client closes it; then cancel an active run and wait for it."""
    _use_utf8_streams()
    state = _State()
    server = build_server(state, reader, decoder, runner)

    def terminate(number, frame) -> None:
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, terminate)
    try:
        server.run("stdio")
    finally:
        state.cancel_and_wait(None)
