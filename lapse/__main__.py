"""Entry point: `uv run lapse` or `python -m lapse`. The workbench is not built yet.

`python -m lapse run FOOTAGE --project PROJECT -o OUT.mp4` runs the seven workflow steps with no
UI (WF-R7); see `lapse.headless`. Options: `--range FIRST,LAST`, `--level 0-100`,
`--deflicker {auto,on,off}`, `--resolution {1080p,4k}`, `--fps {24,25,30}`, `--crf 14-28`,
`--engine {lightcraft,fallback}`. Options left out keep an existing project's stored values (a new
project gets level 100, 1080p, 30 fps, CRF 18, lightcraft); given ones override and are saved.
`main` forces stdout and stderr to UTF-8 whatever the locale.

`run --from N --to M` executes only steps N to M (1 to 7, default 1 and 7) and refuses, writing
nothing, when a step before N is not done or is stale. `run --json` prints one JSON object per
stdout line instead of the text lines: `start` and `done` per step, an `error` line on failure or
refusal (code `step_failed`, `not_run`, `stale_step`, `locked`, `bad_args` or `cancelled`) and a
final `summary` on success. `python -m lapse status PROJECT [--json]` lists the seven step
states, the clip range, the keyframes and the latest output; it only reads, takes no lock and
ignores one. `run` holds the project lock `lapse.lock` (opener `cli`, PRJ-R7) while it runs.
Ctrl+C cancels: the running program is stopped, rendered frames stay, no MP4 is left and the
lock is released.
Exit status: 0 success, 1 a step failed, 2 bad arguments or refused (project locked, an earlier
step not done or stale), 130 cancelled.
"""

import argparse
import json
import signal
import sys
import threading
from pathlib import Path
from typing import Any

from lapse import __version__
from lapse.core.export_settings import CRF_HIGH_QUALITY, CRF_LOW_QUALITY, ENGINES, FRAME_RATES
from lapse.core.workflow import Status
from lapse.env import load_env_local
from lapse.guard import init
from lapse.headless import (
    SIZES,
    STEP_NAMES,
    NotReady,
    RunCancelledError,
    RunOptions,
    StepFailed,
    check_ready,
    run_headless,
)
from lapse.lock import ProjectLocked, lock
from lapse.project import open_project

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
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError(f"{value} 不在 0 到 100 之间")
    return value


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
    run.add_argument("--project", required=True, help="project folder (created if missing)")
    run.add_argument("-o", dest="output", required=True, help="output MP4")
    run.add_argument("--range", dest="clip_range", type=_clip_range, metavar="FIRST,LAST")
    run.add_argument("--level", type=_level, metavar="0-100")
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
    status.add_argument("project", help="project folder")
    status.add_argument("--json", action="store_true", help="print one JSON object")
    return parser


def _state(workflow, step: int) -> str:
    if workflow.status(step) is Status.NOT_NEEDED:
        return "不需要"
    if workflow.is_stale(step):
        return "已过期"
    return "已完成" if workflow.status(step) is Status.DONE else "未执行"


def _status(args: argparse.Namespace) -> int:
    folder = Path(args.project).resolve()
    try:
        project = open_project(folder).project
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"无法读取项目 {folder}: {error}", file=sys.stderr)
        return 2
    states = [_state(project.workflow, step) for step in range(1, 8)]
    clip_range = list(project.clip_range) if project.clip_range else None
    keyframes = sorted(project.keyframes)
    if args.json:
        steps = [
            {"step": n, "name": STEP_NAMES[n - 1], "state": state}
            for n, state in enumerate(states, start=1)
        ]
        print(
            json.dumps(
                {
                    "steps": steps,
                    "clip_range": clip_range,
                    "keyframes": keyframes,
                    "output": project.export.output,
                },
                ensure_ascii=False,
            )
        )
        return 0
    for number, state in enumerate(states, start=1):
        print(f"步骤 {number}/7 {STEP_NAMES[number - 1]}: {state}")
    print(f"剪辑范围: {'无' if clip_range is None else f'{clip_range[0]}–{clip_range[1]}'}")
    print(f"关键帧: {len(keyframes)} 个 ({', '.join(keyframes)})")
    print(f"最近输出: {project.export.output or '无'}")
    return 0


def _run(args: argparse.Namespace, options: RunOptions) -> int:
    def refuse(step: int | None, code: str, message: str, exit_code: int) -> int:
        if args.json:
            _error_event(step, code, message)
        else:
            print(message, file=sys.stderr)
        return exit_code

    if options.from_step > options.to_step:
        return refuse(None, "bad_args", "--from 不能大于 --to", 2)
    belongs = (
        ("--range", options.clip_range, 1),
        ("--level", options.level, 4),
        ("--resolution", options.resolution, 7),
        ("--fps", options.fps, 7),
        ("--crf", options.crf, 7),
        ("--engine", options.engine, 7),
    )
    for flag, value, step in belongs:
        if value is not None and not options.from_step <= step <= options.to_step:
            return refuse(
                step,
                "bad_args",
                f"{flag} 属于步骤 {step} {STEP_NAMES[step - 1]},不在 --from {options.from_step} "
                f"到 --to {options.to_step} 之内",
                2,
            )
    if options.deflicker is not None and options.to_step < 6:
        return refuse(
            6,
            "bad_args",
            f"--deflicker 属于步骤 6 {STEP_NAMES[5]} 和步骤 7 {STEP_NAMES[6]},不在 "
            f"--from {options.from_step} 到 --to {options.to_step} 之内",
            2,
        )
    try:
        check_ready(options)
    except NotReady as refusal:
        return refuse(refusal.step, refusal.code, str(refusal), 2)
    init([options.footage])
    cancel = threading.Event()
    previous = signal.signal(signal.SIGINT, lambda number, frame: cancel.set())
    try:
        with lock(options.project, "cli"):
            run_headless(options, emit=_event_dict if args.json else None, cancelled=cancel.is_set)
    except ProjectLocked as locked:
        return refuse(None, "locked", str(locked), 2)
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
    if args.command != "run":
        print(f"lapse {__version__}: the workbench is not implemented yet (see spec/).")
        return 0
    options = RunOptions(
        footage=Path(args.footage).resolve(),
        project=Path(args.project).resolve(),
        output=Path(args.output).resolve(),
        clip_range=args.clip_range,
        level=args.level,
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
