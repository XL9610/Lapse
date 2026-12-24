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
`--curve {linear,smooth}`, `--mask-transition {on,off}` (TR-R10, masks move between key frames;
omitted keeps the stored one, new and old projects are off; the summary's `mask_notes` lists the
masks that do not move, null when off or when step 4 did not run), `--region X0,Y0,X1,Y1|none`
(SEQ-R9 reference region, 0 to 1, snapped to the metering grid; omitted keeps the stored one),
`--remeter` (decode again the frames that have no metering grid row or camera white balance
record, needed once for a project metered before they existed), `--relocate` (PRJ-R4: the
photo folder of a `--project` project has moved to FOOTAGE; refused unless every metered photo
is there),
`--deflicker {auto,on,off}`, `--resolution {1080p,4k}`,
`--aspect {auto,16:9,9:16,1:1,original}`, `--crop-position 0-1` (0 left or top, 1 right or bottom),
`--fps {24,25,30}`, `--crf 14-28`, `--engine {lightcraft,fallback}`. Options left out keep an
existing project's stored values (a new project gets level 100, curve linear, 1080p, aspect auto,
crop position 0.5, 30 fps, CRF 18, lightcraft); given ones override and are saved.
`main` forces stdout and stderr to UTF-8 whatever the locale.

`run --from N --to M` executes only steps N to M (1 to 7, default 1 and 7) and refuses, writing
nothing, when a step before N is not done or is stale. `run --json` prints one JSON object per
stdout line instead of the text lines: `start` and `done` per step, an `error` line on failure or
refusal (code `step_failed`, `not_run`, `stale_step`, `locked`, `bad_args` or `cancelled`) and a
final `summary` on success; when step 1 reconciled changed photos (SEQ-R12 item 5) the text
mode prints one line `照片有变化：<notice text>` after step 1 and the summary (and MCP
`status`) carries the same text as `photos_changed` (null when the photos did not change).
When a photo has no shooting time (SEQ-R1) the text mode prints one line after step 1; the `done`
object of step 1 and the summary (and MCP `status`) have `sort_basis` (`capture_time` or
`filename`) and `missing_metadata` (photos that lack EXIF data). A photo whose data ends past the
end of its file, or whose brightness cannot be read, is named in one line after step 1 and, when
it is in the clip range, again in the summary; the same two objects have `damaged_photos` (a list
of `{frame, file}`), and the exit status stays 0. The first step 3 of a project
with XMP files beside the photos (LC-R11) prints one line; the summary has `xmp_ignored`, their
number (0 when there are none or it was said before).
A key frame that was never graded takes no part in the transition while another one is graded, and
none does outside the clip range (KF-R3, KF-R6): the text mode prints one line after step 4 when
that drops or replaces grading, or when none was graded yet; the summary has it as
`keyframes_note` (else null) and the key frames outside the range as `keyframes_outside`.
After the read-back of step 3 the text mode prints one line when the camera white balance changed
inside the clip range on a camera with relative white balance (LC-R14), or one line saying the
project has no `cache/camera_wb.npy` record; the summary (and MCP `status`) has `wb_jumps` (a list
of `{frame, file, delta}`, null when nothing was checked).
`--no-fixed-look` (LC-R17) turns the fixed camera profile off, `--rebuild-look` makes it again; the
summary (and MCP `status`) has `look` (null when off, else `{changed, profiles: [{model, source,
file}]}`) and `look_overridden` (key frame file names, LC-R18 item 3).
`--wb-compensate` (LC-R15, off by default, not remembered) lets step 4 compensate those changes
(above 0.01) with small trial renders on cameras with relative white balance: the text mode prints
one line after the LC-R14 one, and the summary (and MCP `status`) has `wb_compensation` (a list of
`{frame, file, delta, residual, applied}`, empty when no place needs it, null when the option is
off or the white balance is not relative or not recorded). The text line also lists a place
whose check after the key frame distribution failed ("核对时试渲染失败", "可用像素不足"). The
summary (and MCP `status`) has `wb_record_ignored` (bool): true when steps 5 to 7 rebuilt the
frames and `cache/wb_compensation.json` was present but not applied, else false.
`python -m lapse status PATH [--json]` (PATH is a project folder, or
a photo folder, whose only project data is its `.lapse`; a `project.json` in the photo folder
itself is never read) lists the seven step
states, the clip range, the keyframes and the latest output; it only reads, takes no lock and
ignores one. `run` holds the project lock `lapse.lock` (opener `cli`, PRJ-R7) while it runs.
Ctrl+C cancels: the running program is stopped, rendered frames stay, no MP4 is left and the
lock is released. On Windows closing the console window does the same.
`python -m lapse repair FOOTAGE [--project PROJECT]` repairs a project.json with invalid values
(PRJ-R11): it takes the project lock, saves the original as `project.damaged.json` and puts safe
values in the invalid items only. `run` and the MCP tools refuse such a project (exit 2, code
`project_damaged`) before anything is written; `status` lists the invalid items and exits 2.
`python -m lapse mcp` serves the WF-R8 MCP tools `status`, `run`, `cancel`, `scores` and `frame`
over stdio (see `lapse.mcp_server`); `mcp` is imported only on that path.
`python -m lapse diagnostics FILE.zip` lists the files of the diagnostics package and saves it as
the new file FILE.zip (spec 19). `ui`, `run` and `mcp` write the log files it holds.
Exit status: 0 success, 1 a step failed, 2 bad arguments or refused (project locked, an earlier
step not done or stale), 130 cancelled.
"""

import argparse
import ctypes
import json
import logging
import math
import signal
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from lapse import __version__, diagnostics, i18n
from lapse.core.crop import ASPECTS
from lapse.core.export_settings import (
    CRF_HIGH_QUALITY,
    CRF_LOW_QUALITY,
    ENGINES,
    FRAME_RATES,
    is_crop_position,
)
from lapse.core.visual import STRENGTH_MAX, STRENGTH_MIN
from lapse.env import load_env_local
from lapse.guard import FootageWriteError, init
from lapse.headless import (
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
    check_start,
    find_project,
    only_root_file,
    project_status,
    resolve_project,
    run_headless,
)
from lapse.i18n import t
from lapse.lock import ProjectLocked, lock
from lapse.project import PROJECT_FILE, ProjectDamaged, read_project, repair_project

CANCELLED = 130

# not `__name__`: under `python -m lapse` that is `__main__`, which has no log file
_log = logging.getLogger("lapse.main")


def _clip_range(text: str) -> tuple[int, int]:
    try:
        first, last = (int(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(t("cli.bad.clip_range", value=repr(text))) from None
    if not 0 <= first <= last:
        raise argparse.ArgumentTypeError(t("cli.bad.clip_order", value=repr(text)))
    return first, last


def _level(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(t("cli.bad.integer", value=repr(text))) from None
    if not STRENGTH_MIN <= value <= STRENGTH_MAX:
        raise argparse.ArgumentTypeError(t("cli.bad.level", value=value))
    return value


def _crop_position(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not is_crop_position(value):
        raise argparse.ArgumentTypeError(t("cli.bad.crop_position", value=repr(text)))
    return value


def _region(text: str) -> tuple[float, float, float, float] | str:
    if text.strip().lower() == "none":
        return "none"
    try:
        x0, y0, x1, y1 = (float(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(t("cli.bad.region", value=repr(text))) from None
    values = (x0, y0, x1, y1)
    # the 2 x 2 cell minimum depends on the picture orientation: checked once the grid is known
    if not all(math.isfinite(v) and 0.0 <= v <= 1.0 for v in values):
        raise argparse.ArgumentTypeError(t("meter.region_outside", region=str(values)))
    if x0 >= x1 or y0 >= y1:
        raise argparse.ArgumentTypeError(t("meter.region_inverted", region=str(values)))
    return x0, y0, x1, y1


def _step(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(t("cli.bad.integer", value=repr(text))) from None
    if not 1 <= value <= 7:
        raise argparse.ArgumentTypeError(t("cli.bad.step", value=value))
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
    parser = _Parser(prog="lapse-cli" if getattr(sys, "frozen", False) else "lapse")  # INS-R2
    parser.add_argument("--version", action="version", version=f"lapse {__version__}")
    commands = parser.add_subparsers(dest="command")
    run = commands.add_parser("run", help=t("cli.help.run"))
    run.add_argument("footage", help=t("cli.help.footage"))
    run.add_argument(
        "--project",
        help=t("cli.help.project_run"),
    )
    run.add_argument("-o", dest="output", required=True, help=t("cli.help.output"))
    run.add_argument("--range", dest="clip_range", type=_clip_range, metavar="FIRST,LAST")
    run.add_argument("--level", type=_level, metavar="0-100")
    run.add_argument("--curve", choices=("linear", "smooth"))
    run.add_argument("--mask-transition", choices=("on", "off"))
    run.add_argument("--region", type=_region, metavar="X0,Y0,X1,Y1|none")
    run.add_argument(
        "--remeter",
        action="store_true",
        help=t("cli.help.remeter"),
    )
    run.add_argument("--relocate", action="store_true", help=t("cli.help.relocate"))
    run.add_argument(
        "--wb-compensate",
        action="store_true",
        help=t("cli.help.wb_compensate"),
    )
    run.add_argument(
        "--no-fixed-look",
        action="store_true",
        help=t("cli.help.no_fixed_look"),
    )
    run.add_argument("--rebuild-look", action="store_true", help=t("cli.help.rebuild_look"))
    run.add_argument("--deflicker", choices=("auto", "on", "off"), default=None)
    run.add_argument("--resolution", choices=tuple(SIZES))
    run.add_argument("--aspect", choices=ASPECTS, help=t("cli.help.aspect"))
    run.add_argument(
        "--crop-position", type=_crop_position, metavar="0-1", help=t("cli.help.crop_position")
    )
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
    run.add_argument("--json", action="store_true", help=t("cli.help.json_lines"))
    status = commands.add_parser("status", help=t("cli.help.status"))
    status.add_argument("project", help=t("cli.help.status_project"))
    status.add_argument("--json", action="store_true", help=t("cli.help.json_object"))
    repair = commands.add_parser("repair", help=t("cli.help.repair"))
    repair.add_argument("footage", help=t("cli.help.footage"))
    repair.add_argument("--project", help=t("cli.help.project_repair"))
    ui = commands.add_parser("ui", help=t("cli.help.ui"))
    ui.add_argument(
        "folder",
        nargs="?",
        help=t("cli.help.ui_folder"),
    )
    commands.add_parser("mcp", help=t("cli.help.mcp"))
    package = commands.add_parser("diagnostics", help=t("cli.help.diagnostics"))
    package.add_argument("file", metavar="FILE.zip", help=t("cli.help.diagnostics_file"))
    return parser


def _status(args: argparse.Namespace) -> int:
    found = find_project(args.project)
    if found is None:
        if only_root_file(args.project):
            print(
                t("cli.error.root_file", project=args.project, why=t("run.root_file_cli")),
                file=sys.stderr,
            )
        else:
            print(t("cli.error.no_project_json_lapse", project=args.project), file=sys.stderr)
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
        print(t("cli.error.unreadable", project=folder, error=error), file=sys.stderr)
        return 2
    status = project_status(project)
    if args.json:
        print(json.dumps(status, ensure_ascii=False))
        return 0
    clip_range, keyframes = status["clip_range"], status["keyframes"]
    for step in status["steps"]:
        print(t("cli.status.step", step=step["step"], name=step["name"], state=step["state"]))
    shown = t("cli.none") if clip_range is None else f"{clip_range[0]}–{clip_range[1]}"
    print(t("run.summary_range", range=shown))
    if project.region is not None:
        print(t("run.summary_region", region=",".join(f"{v:.4g}" for v in project.region)))
    print(t("run.summary_keyframes", count=len(keyframes), names=", ".join(keyframes)))
    print(t("cli.status.last_output", output=project.export.output or t("cli.none")))
    return 0


def _repair(args: argparse.Namespace) -> int:
    footage = Path(args.footage).resolve()
    try:
        project = resolve_project(footage, args.project)
    except BadArgs as bad:
        print(bad, file=sys.stderr)
        return 2
    if not (project / PROJECT_FILE).is_file():
        print(t("cli.error.no_project_json", project=project), file=sys.stderr)
        return 2
    try:
        result = repair_project(project, "cli", footage)
    except ProjectLocked as locked:
        print(locked, file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(t("cli.error.unreadable", project=project, error=error), file=sys.stderr)
        return 2
    if not result.changed:
        print(t("cli.repair.fine"))
        return 0
    for item in result.changed:
        print(item.text)
    print(t("cli.repair.saved_as", path=result.damaged_path))
    return 0


def _diagnostics(args: argparse.Namespace) -> int:
    from lapse.ui_state import size_text

    target = Path(args.file).resolve()
    if target.suffix.lower() != ".zip":
        print(t("cli.diagnostics.not_zip", file=args.file), file=sys.stderr)
        return 2
    if target.exists():
        print(t("cli.diagnostics.exists", file=target), file=sys.stderr)
        return 2
    files = diagnostics.package()
    print(t("diagnostics.files_title"))
    for name, content in files:
        print(f"  {name}  {size_text(len(content))}")
    print(t("diagnostics.contents"))
    try:
        diagnostics.save_package(target, files)
    except FootageWriteError:
        print(t("diagnostics.in_photo_folder"), file=sys.stderr)
        return 2
    except OSError as error:
        print(t("cli.diagnostics.not_saved", error=error), file=sys.stderr)
        return 1
    print(t("cli.diagnostics.saved", path=target))
    return 0


def _refuse(args: argparse.Namespace, step: int | None, code: str, message: str, exit_code: int):
    # called in an `except` block: the log gets the whole traceback of a failed step
    _log.error(
        "exit %d, %s: %s",
        exit_code,
        code,
        message,
        exc_info=True if code == "step_failed" else None,
    )
    if args.json:
        _error_event(step, code, message)
    else:
        print(message, file=sys.stderr)
    return exit_code


_console_handlers = []  # kept for ever: the console may still be returning from one


@contextmanager
def _console_cancel() -> Iterator[Callable[[], bool]]:
    """The cancel check of a run: true after Ctrl+C, and on Windows also after Ctrl+Break or when
    the console window is closed.

    Python handles a signal only when the main thread runs. On Windows that thread does not wake
    up while it waits for the render threads, and the started programs do not end by themselves:
    they are not in this console (`guard.run`). So the console calls `stop`, on its own thread.
    """
    cancel, ended = threading.Event(), threading.Event()
    previous = signal.signal(signal.SIGINT, lambda number, frame: cancel.set())
    if sys.platform == "win32":

        @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint32)
        def stop(event: int) -> int:
            cancel.set()
            if event != signal.CTRL_C_EVENT:
                ended.wait(4)  # a closed console ends this program on return, or after 5 s
            return True

        _console_handlers.append(stop)
        ctypes.windll.kernel32.SetConsoleCtrlHandler(stop, True)
    try:
        yield cancel.is_set
    finally:
        ended.set()
        if sys.platform == "win32":
            ctypes.windll.kernel32.SetConsoleCtrlHandler(stop, False)
        signal.signal(signal.SIGINT, previous)


def _run(args: argparse.Namespace, options: RunOptions) -> int:
    def refuse(step: int | None, code: str, message: str, exit_code: int) -> int:
        return _refuse(args, step, code, message, exit_code)

    try:
        check_project_file(options)
        check_options(options)
        check_start(options)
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
    try:
        with _console_cancel() as cancelled, lock(options.project, "cli"):
            run_headless(options, emit=_event_dict if args.json else None, cancelled=cancelled)
    except ProjectLocked as locked:
        return refuse(None, "locked", str(locked), 2)
    except BadArgs as bad:
        return refuse(bad.step, bad.code, str(bad), 2)
    except StepFailed as failure:
        return refuse(failure.step, "step_failed", str(failure), 1)
    except RunCancelledError as stopped:
        return refuse(stopped.step, "cancelled", str(stopped), CANCELLED)
    return 0


def _event_dict(event: dict[str, Any]) -> None:
    _event(**event)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    load_env_local()
    i18n.language()  # the language is fixed here, before any text is built
    parser = _parser()
    _Parser.json_output = "--json" in (sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(argv)
    if args.command in ("ui", "run", "mcp"):
        diagnostics.start(sys.argv[1:] if argv is None else argv)
    if args.command == "diagnostics":
        return _diagnostics(args)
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
                print(t("cli.error.not_folder", folder=args.folder), file=sys.stderr)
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
        mask_transition=None if args.mask_transition is None else args.mask_transition == "on",
        region=args.region,
        remeter=args.remeter,
        relocate=args.relocate,
        wb_compensate=args.wb_compensate,
        fixed_look=not args.no_fixed_look,
        rebuild_look=args.rebuild_look,
        deflicker=args.deflicker,
        resolution=args.resolution,
        aspect=args.aspect,
        crop_position=args.crop_position,
        fps=args.fps,
        crf=args.crf,
        engine=args.engine,
        from_step=args.from_step,
        to_step=args.to_step,
    )
    return _run(args, options)


if __name__ == "__main__":
    raise SystemExit(main())
