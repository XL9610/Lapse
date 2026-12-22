"""Entry point: `uv run lapse` or `python -m lapse`.

`python -m lapse ui` opens the workbench window (`lapse.app`: a QWebEngine view of `lapse/web/`
fed with the JSON state of `lapse.ui_state`). It starts in standby (UI-R13); a folder is loaded
with a click in the folder screen (UI-R21). `python -m lapse ui FOLDER` loads the photo folder
FOLDER at start through `Session.load_folder`, exactly like that click (a folder that does not
exist is an error, exit code 2, before the window opens). PySide6 is imported only on that path.

`python -m lapse run FOOTAGE [--project PROJECT] -o OUT.mp4` runs the seven workflow steps with no
UI (WF-R7); see `lapse.headless`. Without `--project` the project is `FOOTAGE/.lapse` (PRJ-R1),
made by the first write; a `--project` inside FOOTAGE other than its `.lapse` is refused (exit 2,
code `bad_args`) before anything is written. Options: `--range FIRST,LAST`, `--level 0-100`,
`--curve {linear,smooth}`, `--region X0,Y0,X1,Y1|none` (SEQ-R9 reference region, 0 to 1, snapped
to the metering grid; omitted keeps the stored one), `--remeter` (decode again the frames that
have no metering grid row or camera white balance record, needed once for a project metered
before they existed),
`--deflicker {auto,on,off}`, `--resolution {1080p,4k}`,
`--fps {24,25,30}`, `--crf 14-28`, `--engine {lightcraft,fallback}`. Options left out keep an
existing project's stored values (a new project gets level 100, curve linear, 1080p, 30 fps,
CRF 18, lightcraft); given ones override and are saved.
`main` forces stdout and stderr to UTF-8 whatever the locale.

`run --from N --to M` executes only steps N to M (1 to 7, default 1 and 7) and refuses, writing
nothing, when a step before N is not done or is stale. `run --json` prints one JSON object per
stdout line instead of the text lines: `start` and `done` per step, an `error` line on failure or
refusal (code `step_failed`, `not_run`, `stale_step`, `locked`, `bad_args` or `cancelled`) and a
final `summary` on success; when step 1 reconciled changed photos (SEQ-R12 item 5) the text
mode prints one line `照片有变化：<notice text>` after step 1 and the summary (and MCP
`status`) carries the same text as `photos_changed` (null when the photos did not change).
After the read-back of step 3 the text mode prints one line when the camera white balance changed
inside the clip range on a camera with relative white balance (LC-R14), or one line saying the
project has no `cache/camera_wb.npy` record; the summary (and MCP `status`) has `wb_jumps` (a list
of `{frame, file, delta}`, null when nothing was checked).
Step 4 compensates those changes (above 0.01) with small trial renders on cameras with relative
white balance (LC-R15); it is on by default, `--no-wb-compensate` turns it off, `--wb-compensate`
is still accepted and means the default; neither is remembered. The text mode prints one line
after the LC-R14 one (which then says "补偿情况见下一行"), and the summary (and MCP `status`) has
`wb_compensation` (a list of `{frame, file, delta, residual, applied, complete, reason}`, empty
when no place needs it, null when the option is off or the white balance is not relative or not
recorded). The text line also lists a place whose check after the key frame distribution failed
("核对时试渲染失败", "可用像素不足"); `complete` is false and `reason` is its text for a place
that fell short. The summary (and MCP `status`) has `wb_record_ignored` (bool): true when steps 5
to 7 rebuilt the frames and `cache/wb_compensation.json` was present but not applied, else false.
`wb_switch_changed` (bool) is true when step 4 was marked stale at the start because the switch
and the result of the last step 4 disagreed (LC-R15 item 11); the text mode prints one line
before step 4 then.
`python -m lapse status PATH [--json]` (PATH is a project folder, or
a photo folder, whose only project data is its `.lapse`; a `project.json` in the photo folder
itself is never read) lists the seven step
states, the clip range, the keyframes and the latest output; it only reads, takes no lock and
ignores one. `run` holds the project lock `lapse.lock` (opener `cli`, PRJ-R7) while it runs.
Ctrl+C cancels: the running program is stopped, rendered frames stay, no MP4 is left and the
lock is released.
`python -m lapse repair FOOTAGE [--project PROJECT]` repairs a project.json with invalid values
(PRJ-R11): it takes the project lock, saves the original as `project.damaged.json` and puts safe
values in the invalid items only. `run` and the MCP tools refuse such a project (exit 2, code
`project_damaged`) before anything is written; `status` lists the invalid items and exits 2.
`python -m lapse mcp` serves the WF-R8 MCP tools `status`, `run`, `cancel`, `scores` and `frame`
over stdio (see `lapse.mcp_server`); `mcp` is imported only on that path.
Exit status: 0 success, 1 a step failed, 2 bad arguments or refused (project locked, an earlier
step not done or stale), 130 cancelled.
"""

import argparse
import json
import math
import signal
import sys
import threading
from pathlib import Path
from typing import Any

from lapse import __version__
from lapse.core.export_settings import CRF_HIGH_QUALITY, CRF_LOW_QUALITY, ENGINES, FRAME_RATES
from lapse.core.visual import STRENGTH_MAX, STRENGTH_MIN
from lapse.env import load_env_local
from lapse.guard import init
from lapse.headless import (
    ROOT_FILE_CLI,
    SIZES,
    BadArgs,
    NotReady,
    RunCancelledError,
    RunOptions,
    StepFailed,
    check_options,
    check_project_file,
    check_ready,
    check_region,
    find_project,
    only_root_file,
    project_status,
    resolve_project,
    run_headless,
)
from lapse.lock import ProjectLocked, lock
from lapse.project import PROJECT_FILE, ProjectDamaged, read_project, repair_project

CANCELLED = 130


def _clip_range(text: str) -> tuple[int, int]:
    try:
        first, last = (int(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} 不是 FIRST,LAST") from None
    if not 0 <= first <= last:
        raise argparse.ArgumentTypeError(f"{text!r}: 需要 0 <= FIRST <= LAST")
    return first, last


def _level(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} 不是整数") from None
    if not STRENGTH_MIN <= value <= STRENGTH_MAX:
        raise argparse.ArgumentTypeError(f"{value} 不在 0 到 100 之间")
    return value


def _region(text: str) -> tuple[float, float, float, float] | str:
    if text.strip().lower() == "none":
        return "none"
    try:
        x0, y0, x1, y1 = (float(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} 不是 X0,Y0,X1,Y1 或 none") from None
    values = (x0, y0, x1, y1)
    # the 2 x 2 cell minimum depends on the picture orientation: checked once the grid is known
    if not all(math.isfinite(v) and 0.0 <= v <= 1.0 for v in values):
        raise argparse.ArgumentTypeError(f"参考区域 {values} 超出画面,坐标需要在 0 到 1 之间")
    if x0 >= x1 or y0 >= y1:
        raise argparse.ArgumentTypeError(f"参考区域 {values} 需要 x0 < x1 且 y0 < y1")
    return x0, y0, x1, y1


def _step(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} 不是整数") from None
    if not 1 <= value <= 7:
        raise argparse.ArgumentTypeError(f"{value} 不在 1 到 7 之间")
    return value


def _event(**fields: Any) -> None:
    print(json.dumps(fields, ensure_ascii=False), flush=True)


def _error_event(step: int | None, code: str, message: str) -> None:
    _event(event="error", step=step, code=code, message=message)


class _Parser(argparse.ArgumentParser):
    """Argument errors exit 2; with `--json` they are also an `error` line on stdout."""

    json_output = False

    def error(self, message: str):
        if _Parser.json_output:
            _error_event(None, "bad_args", message)
        super().error(message)


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="lapse")
    parser.add_argument("--version", action="version", version=f"lapse {__version__}")
    commands = parser.add_subparsers(dest="command")
    run = commands.add_parser("run", help="run all seven steps without a UI")
    run.add_argument("footage", help="folder of ARW files")
    run.add_argument(
        "--project",
        help="project folder outside FOOTAGE (default: FOOTAGE/.lapse, created if missing)",
    )
    run.add_argument("-o", dest="output", required=True, help="output MP4")
    run.add_argument("--range", dest="clip_range", type=_clip_range, metavar="FIRST,LAST")
    run.add_argument("--level", type=_level, metavar="0-100")
    run.add_argument("--curve", choices=("linear", "smooth"))
    run.add_argument("--region", type=_region, metavar="X0,Y0,X1,Y1|none")
    run.add_argument(
        "--remeter",
        action="store_true",
        help="decode again frames without a grid or white balance record",
    )
    run.add_argument(
        "--wb-compensate",
        dest="wb_compensate",
        action="store_true",
        default=True,
        help="step 4 compensates camera white balance changes (relative-scale cameras); "
        "on by default",
    )
    run.add_argument(
        "--no-wb-compensate",
        dest="wb_compensate",
        action="store_false",
        help="step 4 does not compensate camera white balance changes (on by default)",
    )
    run.add_argument("--deflicker", choices=("auto", "on", "off"), default=None)
    run.add_argument("--resolution", choices=tuple(SIZES))
    run.add_argument("--fps", type=int, choices=FRAME_RATES)
    run.add_argument(
        "--crf",
        type=int,
        choices=range(CRF_HIGH_QUALITY, CRF_LOW_QUALITY + 1),
        metavar=f"{CRF_HIGH_QUALITY}-{CRF_LOW_QUALITY}",
    )
    run.add_argument("--engine", choices=ENGINES)
    run.add_argument("--from", dest="from_step", type=_step, default=1, metavar="1-7")
    run.add_argument("--to", dest="to_step", type=_step, default=7, metavar="1-7")
    run.add_argument("--json", action="store_true", help="one JSON object per stdout line")
    status = commands.add_parser("status", help="show the step states of a project (read-only)")
    status.add_argument("project", help="project folder, or a photo folder (its .lapse is read)")
    status.add_argument("--json", action="store_true", help="print one JSON object")
    repair = commands.add_parser(
        "repair", help="put safe values in the invalid items of project.json (PRJ-R11)"
    )
    repair.add_argument("footage", help="folder of ARW files")
    repair.add_argument(
        "--project", help="project folder outside FOOTAGE (default: FOOTAGE/.lapse)"
    )
    ui = commands.add_parser("ui", help="open the workbench window")
    ui.add_argument(
        "folder",
        nargs="?",
        help="a photo folder (ARW files) to load at start, as a click in the folder screen does",
    )
    commands.add_parser("mcp", help="serve the tools status, run, cancel, scores, frame over stdio")
    return parser


def _status(args: argparse.Namespace) -> int:
    found = find_project(args.project)
    if found is None:
        if only_root_file(args.project):
            print(f"{args.project}：{ROOT_FILE_CLI}", file=sys.stderr)
        else:
            print(f"没有找到 project.json：{args.project}（也不在它的 .lapse 里）", file=sys.stderr)
        return 2
    folder = found
    try:
        project = read_project(folder)
    except ProjectDamaged as damaged:
        if args.json:
            items = [item.as_dict() for item in damaged.items]
            print(json.dumps({"damaged": True, "items": items}, ensure_ascii=False))
        else:
            print(damaged, file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"无法读取项目 {folder}: {error}", file=sys.stderr)
        return 2
    status = project_status(project)
    if args.json:
        print(json.dumps(status, ensure_ascii=False))
        return 0
    clip_range, keyframes = status["clip_range"], status["keyframes"]
    for step in status["steps"]:
        print(f"步骤 {step['step']}/7 {step['name']}: {step['state']}")
    print(f"剪辑范围: {'无' if clip_range is None else f'{clip_range[0]}–{clip_range[1]}'}")
    if project.region is not None:
        print(f"参考区域: {','.join(f'{v:.4g}' for v in project.region)}")
    print(f"关键帧: {len(keyframes)} 个 ({', '.join(keyframes)})")
    print(f"最近输出: {project.export.output or '无'}")
    return 0


def _repair(args: argparse.Namespace) -> int:
    footage = Path(args.footage).resolve()
    try:
        project = resolve_project(footage, args.project)
    except BadArgs as bad:
        print(bad, file=sys.stderr)
        return 2
    if not (project / PROJECT_FILE).is_file():
        print(f"没有找到 project.json：{project}", file=sys.stderr)
        return 2
    try:
        result = repair_project(project, "cli")
    except ProjectLocked as locked:
        print(locked, file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"无法读取项目 {project}: {error}", file=sys.stderr)
        return 2
    if not result.changed:
        print("项目文件没有问题")
        return 0
    for item in result.changed:
        print(item.text)
    print(f"原文件已另存为 {result.damaged_path}")
    return 0


def _refuse(args: argparse.Namespace, step: int | None, code: str, message: str, exit_code: int):
    if args.json:
        _error_event(step, code, message)
    else:
        print(message, file=sys.stderr)
    return exit_code


def _run(args: argparse.Namespace, options: RunOptions) -> int:
    def refuse(step: int | None, code: str, message: str, exit_code: int) -> int:
        return _refuse(args, step, code, message, exit_code)

    try:
        check_project_file(options)
        check_options(options)
    except BadArgs as bad:
        return refuse(bad.step, bad.code, str(bad), 2)
    try:
        check_ready(options)
    except NotReady as refusal:
        return refuse(refusal.step, refusal.code, str(refusal), 2)
    try:
        check_region(options)
    except BadArgs as bad:
        return refuse(bad.step, bad.code, str(bad), 2)
    init([options.footage])
    cancel = threading.Event()
    previous = signal.signal(signal.SIGINT, lambda number, frame: cancel.set())
    try:
        with lock(options.project, "cli"):
            run_headless(options, emit=_event_dict if args.json else None, cancelled=cancel.is_set)
    except ProjectLocked as locked:
        return refuse(None, "locked", str(locked), 2)
    except BadArgs as bad:
        return refuse(bad.step, bad.code, str(bad), 2)
    except StepFailed as failure:
        return refuse(failure.step, "step_failed", str(failure), 1)
    except RunCancelledError as stopped:
        return refuse(stopped.step, "cancelled", str(stopped), CANCELLED)
    finally:
        signal.signal(signal.SIGINT, previous)
    return 0


def _event_dict(event: dict[str, Any]) -> None:
    _event(**event)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    load_env_local()
    parser = _parser()
    _Parser.json_output = "--json" in (sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(argv)
    if args.command == "status":
        return _status(args)
    if args.command == "repair":
        return _repair(args)
    if args.command == "mcp":
        from lapse.mcp_server import serve

        serve()
        return 0
    if args.command == "ui":
        folder = None
        if args.folder is not None:
            folder = Path(args.folder)
            if not folder.is_dir():
                print(f"不是文件夹：{args.folder}", file=sys.stderr)
                return 2
        from lapse.app import run_ui

        return run_ui(folder)
    if args.command != "run":
        parser.print_help()
        return 0
    footage = Path(args.footage).resolve()
    try:
        project = resolve_project(footage, args.project)
    except BadArgs as bad:
        return _refuse(args, bad.step, bad.code, str(bad), 2)
    options = RunOptions(
        footage=footage,
        project=project,
        output=Path(args.output).resolve(),
        clip_range=args.clip_range,
        level=args.level,
        curve=args.curve,
        region=args.region,
        remeter=args.remeter,
        wb_compensate=args.wb_compensate,
        deflicker=args.deflicker,
        resolution=args.resolution,
        fps=args.fps,
        crf=args.crf,
        engine=args.engine,
        from_step=args.from_step,
        to_step=args.to_step,
    )
    return _run(args, options)


if __name__ == "__main__":
    raise SystemExit(main())
