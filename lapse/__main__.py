"""Entry point: `uv run lapse` or `python -m lapse`. The workbench is not built yet.

`python -m lapse run FOOTAGE --project PROJECT -o OUT.mp4` runs the seven workflow steps with no
UI (WF-R7); see `lapse.headless`. Options: `--range FIRST,LAST`, `--level 0-100`,
`--deflicker {auto,on,off}`, `--resolution {1080p,4k}`, `--fps {24,25,30}`, `--crf 14-28`,
`--engine {lightcraft,fallback}`. Options left out keep an existing project's stored values (a new
project gets level 100, 1080p, 30 fps, CRF 18, lightcraft); given ones override and are saved.
`main` forces stdout and stderr to UTF-8 whatever the locale.
Exit status: 0 success, 1 a step failed, 2 bad arguments.
"""

import argparse
import sys
from pathlib import Path

from lapse import __version__
from lapse.core.export_settings import CRF_HIGH_QUALITY, CRF_LOW_QUALITY, ENGINES, FRAME_RATES
from lapse.env import load_env_local
from lapse.headless import SIZES, RunOptions, StepFailed, run_headless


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


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lapse")
    parser.add_argument("--version", action="version", version=f"lapse {__version__}")
    commands = parser.add_subparsers(dest="command")
    run = commands.add_parser("run", help="run all seven steps without a UI")
    run.add_argument("footage", help="folder of ARW files")
    run.add_argument("--project", required=True, help="project folder (created if missing)")
    run.add_argument("-o", dest="output", required=True, help="output MP4")
    run.add_argument("--range", dest="clip_range", type=_clip_range, metavar="FIRST,LAST")
    run.add_argument("--level", type=_level, metavar="0-100")
    run.add_argument("--deflicker", choices=("auto", "on", "off"), default="auto")
    run.add_argument("--resolution", choices=tuple(SIZES))
    run.add_argument("--fps", type=int, choices=FRAME_RATES)
    run.add_argument(
        "--crf",
        type=int,
        choices=range(CRF_HIGH_QUALITY, CRF_LOW_QUALITY + 1),
        metavar=f"{CRF_HIGH_QUALITY}-{CRF_LOW_QUALITY}",
    )
    run.add_argument("--engine", choices=ENGINES)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    load_env_local()
    args = _parser().parse_args(argv)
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
    )
    try:
        run_headless(options)
    except StepFailed as failure:
        print(f"步骤 {failure.step} 失败: {failure.name}: {failure.error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
