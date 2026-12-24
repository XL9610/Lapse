"""Render frames from LightCraft libraries (spec 12 LC-R18 items 4 and 5, LC-R19, LC-R20).

The frames to render are split between `RENDER_LIBRARIES` libraries
`<project>/cache/render-library-<n>/` by their position in the clip range (position modulo the
number). A library is a cache only Lapse uses: it is made with XMP write-back off and confirmed
(LC-R12), frames not yet in it are imported in add mode and reset (LC-R11), frames that are no
longer needed are left alone.

One batch is two passes, each one `run --library <library> --script <file>` per library, the
libraries in parallel (one process each):

1. write and check: `library.select`, `develop.merge {"settings": ...}`, `develop.get` for each
   frame. The read-back must equal what was written (compared for equality, LC-R20 item 2); a frame
   that differs stops the whole batch before any export.
2. export: one `app.export` per frame with `LIGHTCRAFT_PROFILE=1`. A frame is finished when its
   result line (streamed while the program runs) is a success and its output file exists; only then
   its stamp is written. A cancel ends the processes and deletes the output of every frame without
   a success line.

Between the passes (the read-back is right, nothing has been exported yet) the old stamp and image
of every frame to render are removed and its settings file is written, so a cancel or a failure
of the export never leaves an old image next to valid ones. A cancel before that leaves the files
as they were. When one library's process fails the other is stopped at once; the error is the first
one in time. Every long list (the import of a clip's frames) goes through a script file, never on
the command line; `check_export_stderr` is where LC-R20 item 3 (no `camera look:` line with a fixed
profile) lives.

The script files are written inside the project folder through `lapse.guard` and removed after
each pass, and every file a script makes LightCraft write is declared as an output of its run.
"""

import copy
import errno
import json
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from lapse import guard
from lapse.export import InsufficientSpaceError, estimate_render_bytes
from lapse.fixed_look import ensure_profiles
from lapse.guard import PathArg, delete, make_dir, write_text
from lapse.i18n import t, tn
from lapse.lightcraft import (
    LightCraftNotConfigured,
    LightCraftRenderError,
    PhotoNotImported,
    _call,
    _parse_catalog,
    _parse_import,
    check_library_busy,
    lightcraft_config,
    set_autowrite_off,
)
from lapse.sequence_cache import name_key

RENDER_LIBRARIES = 2  # one process each (spec 12 §1.3: 4 are not faster than 2)
LIBRARY_NAME = "render-library-{number}"
SCRIPT_NAME = "render-library-{number}.script.jsonl"
EXPORT_ENVIRONMENT = {"LIGHTCRAFT_PROFILE": "1"}

IMPORT_CHUNK = 100  # paths in one `library.import` line of a script
RESET_CHUNK = 500  # ids in one `develop.reset` line of a script


class ReadBackMismatch(LightCraftRenderError):
    """A frame's `develop.get` after `develop.merge` is not what was written (LC-R20 item 2)."""


@dataclass
class Job:
    """One frame to render: where it goes and how it is told to LightCraft."""

    frame: Any  # a `FrameResult`
    out: Path
    stamp: Path
    stamp_text: str
    settings: Path | None = None  # `settings/<stem>.json` and its text, written between the passes
    settings_text: str = ""
    model: str | None = None  # the camera model, for the profile of the fixed look
    params: Any = None  # what is merged: the frame's parameters with the library's profile id
    photo_id: int | None = None
    done: bool = False
    suspect: bool = False  # its export failed or was running when the process ended
    stamped: bool = False  # its stamp is written: the next run takes it as done
    checked: bool = False  # done, and the stderr of its library's export had no `camera look`


def library_index(position: int, first: int) -> int:
    """The render library of the frame at sequence ``position`` (clip range starts at ``first``)."""
    return (position - first) % RENDER_LIBRARIES


def library_path(project_dir: PathArg, number: int) -> Path:
    return Path(project_dir) / "cache" / LIBRARY_NAME.format(number=number)


def differences(expected: Any, got: Any, prefix: str, out: list[str]) -> None:
    """The dotted paths where ``got`` is not equal to ``expected`` (by value, 1 equals 1.0)."""
    if isinstance(expected, Mapping) and isinstance(got, Mapping):
        for key in sorted(expected.keys() | got.keys()):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key not in expected or key not in got:
                out.append(path)
            else:
                differences(expected[key], got[key], path, out)
    elif expected != got:
        out.append(prefix)


def expected_differences(params: Mapping[str, Any], got: Any) -> list[str]:
    """What is wrong with the read-back ``got`` of the settings ``params`` (LC-R20 item 2)."""
    found: list[str] = []
    differences(params, got, "", found)
    return found


def _commands_text(commands: Sequence[Mapping[str, Any]]) -> str:
    return "\n".join(json.dumps(c, ensure_ascii=False) for c in commands) + "\n"


def _result_lines(stdout: bytes) -> list[dict[str, Any]]:
    lines = []
    for text in stdout.decode("utf-8", errors="replace").splitlines():
        if text.strip().startswith("{"):
            try:
                value = json.loads(text)
            except ValueError:
                continue
            if isinstance(value, dict):
                lines.append(value)
    return lines


def _first_failure(lines: Sequence[Mapping[str, Any]]) -> int | None:
    """The index of the first result line whose `ok` is not true (§1.3: the script stops there)."""
    return next((i for i, line in enumerate(lines) if line.get("ok") is not True), None)


def _exit_error(library: Path, result: Any) -> LightCraftRenderError:
    stderr = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
    return LightCraftRenderError(
        t(
            "render.library_exit",
            library=library,
            command="--script",
            code=result.returncode,
            stderr=stderr[0] if stderr else "-",
        )
    )


def _exported_path(line: Mapping[str, Any]) -> Path | None:
    """`result.files[0].path` of an `app.export` result line (§1.3), None when it has none."""
    result = line.get("result")
    files = result.get("files") if isinstance(result, dict) else None
    first = files[0] if isinstance(files, list) and files else None
    path = first.get("path") if isinstance(first, dict) else None
    return Path(path) if isinstance(path, str) else None


class LookNotApplied(LightCraftRenderError):
    """An export printed a `camera look:` line although the fixed profile is on (LC-R20 item 3)."""


class RenderBatch:
    """The frames of one `render_frames` call that are not up to date, rendered in two passes.

    ``look`` maps a camera model to its profile file (the fixed look, LC-R17); None renders with
    the parameters as they are. Each job's `model` says which one it uses.
    """

    def __init__(
        self,
        project_dir: Path,
        footage: Path,
        first: int,
        jobs: Sequence[Job],
        *,
        size: int,
        quality: int,
        cancelled: Callable[[], bool],
        runner: Callable[..., Any],
        disk_usage: Callable[[PathArg], Any],
        progress: Callable[[int, int], None] | None,
        full: Callable[[int], InsufficientSpaceError],
        look: Mapping[str, Path] | None = None,
    ):
        config = lightcraft_config()
        if config.cli is None:
            raise LightCraftNotConfigured(config.status)
        self.cli = config.cli
        self.project_dir, self.footage = project_dir, footage
        self.size, self.quality = size, quality
        self.user_cancelled, self.runner, self.disk_usage = cancelled, runner, disk_usage
        self.progress, self.full, self.look = progress, full, look
        self.groups: dict[int, list[Job]] = {}
        for job in jobs:
            self.groups.setdefault(library_index(job.frame.position, first), []).append(job)
        self.total = len(jobs)
        self.done = 0
        self.lock = threading.Lock()
        self.stop = threading.Event()  # set by the first error: the other library stops too
        self.first_error: BaseException | None = None
        self.exporting = False  # the old images are gone, the exports have started
        self.discard = False  # an export showed the profile was not applied: nothing stays
        self.failed = False  # an error other than a cancel was raised

    def cancelled(self) -> bool:
        """What the processes poll: the user's cancel, or the other library having failed."""
        return self.user_cancelled() or self.stop.is_set()

    def run(self) -> None:
        """Both passes; raises the first error (in time), a cancel only when nothing else failed."""
        if not self.groups:
            return
        try:
            self.each(self.prepare)
            self.each(self.write_and_check)
            self.commit()
            self.each(self.export)
            self.stamp_all()  # the stderr of every export was checked: now the frames count
        except guard.RunCancelled:
            # only the user's cancel, with no other error: the frames whose own library's stderr
            # was read and was clean up to the cancel stay (they were exported with the profile)
            if self.user_cancelled() and not self.failed and not self.discard:
                self.stamp_all(only_checked=True)
            raise
        finally:
            self.clean()

    def each(self, step: Callable[[int, list[Job]], None]) -> None:
        """``step`` for each library in parallel; after all have ended the first error in time is
        raised."""
        if self.user_cancelled():
            raise guard.RunCancelled("cancelled before a render pass")

        def guarded(number: int, jobs: list[Job]) -> None:
            try:
                step(number, jobs)
            except BaseException as error:
                with self.lock:
                    self.failed = self.failed or not isinstance(error, guard.RunCancelled)
                    if self.first_error is None:
                        self.first_error = error
                self.stop.set()
                raise

        with ThreadPoolExecutor(max_workers=RENDER_LIBRARIES) as pool:
            for n, jobs in sorted(self.groups.items()):
                pool.submit(guarded, n, jobs)
        if self.first_error is not None:
            raise self.first_error

    def commit(self) -> None:
        """Between the passes: the old stamp and image of each frame go, its settings file is
        written. From here a cancel leaves no old image without its stamp."""
        for jobs in self.groups.values():
            for job in jobs:
                for old in (job.stamp, job.out):
                    if old.exists():
                        delete(old)
                if job.settings is not None:
                    write_text(job.settings, job.settings_text)
        self.exporting = True

    def prepare(self, number: int, jobs: list[Job]) -> None:
        """The library exists, writes no XMP, and holds every frame of ``jobs`` (LC-R18 item 4)."""
        library = library_path(self.project_dir, number)
        make_dir(library, parents=True, exist_ok=True)
        set_autowrite_off(library, self.project_dir, runner=self.runner)
        ids = self.catalog(library)
        missing = [j for j in jobs if name_key(j.frame.file) not in ids]
        if missing:
            self.import_frames(number, missing)
            ids = self.catalog(library)
        for job in jobs:
            if name_key(job.frame.file) not in ids:
                raise LightCraftRenderError(
                    t(
                        "render.result_missing",
                        library=library,
                        command="library.import",
                        frame=job.frame.position,
                        file=job.frame.file,
                    )
                )
            job.photo_id = ids[name_key(job.frame.file)]
        profile_ids: Mapping[str, str] = {}
        if self.look is not None:
            wanted = {job.model: self.look[job.model] for job in jobs if job.model is not None}
            profile_ids = ensure_profiles(
                self.runner, self.cli, library, self.project_dir, wanted, self.cancelled
            )
        for job in jobs:
            job.params = copy.deepcopy(job.frame.params)
            if self.look is not None:
                job.params["profile"] = {"id": profile_ids[job.model], "amount": 100.0}

    def import_frames(self, number: int, jobs: list[Job]) -> None:
        """`library.import` (add mode) of the frames, then `develop.reset` of what was imported
        (LC-R11), both through script files: a clip's frames do not fit on a command line."""
        paths = [str(self.footage / job.frame.file) for job in jobs]
        commands = [
            {
                "command": "library.import",
                "params": {"paths": paths[i : i + IMPORT_CHUNK], "mode": "add"},
            }
            for i in range(0, len(paths), IMPORT_CHUNK)
        ]
        lines = self.script_lines(number, commands)
        imported: list[int] = []
        failed: list[str] = []
        for line in lines:
            parsed = _parse_import(line.get("result"))
            imported += parsed[0]
            failed += parsed[3]
        resets = [
            {"command": "develop.reset", "params": {"ids": imported[i : i + RESET_CHUNK]}}
            for i in range(0, len(imported), RESET_CHUNK)
        ]
        if resets:
            self.script_lines(number, resets)
        if failed:  # after the reset, as `lightcraft.import_frames` does: the others are duplicates
            names = t("lc.list_sep").join(PureWindowsPath(path).name for path in failed)
            raise PhotoNotImported(tn("lc.not_imported", len(failed), names=names))

    def catalog(self, library: Path) -> dict[str, int]:
        result = _call(self.runner, self.cli, library, self.project_dir, "catalog.query")
        return {name_key(name): photo_id for photo_id, name in _parse_catalog(result)}

    def script_run(
        self,
        number: int,
        commands: list[dict[str, Any]],
        written: Sequence[Path] = (),
        **extra: Any,
    ) -> Any:
        """One `run --library ... --script ...` process; the script file is removed after it."""
        library = library_path(self.project_dir, number)
        script = self.project_dir / "cache" / SCRIPT_NAME.format(number=number)
        write_text(script, _commands_text(commands))
        try:
            result = self.runner(
                [self.cli, "run", "--library", library, "--script", script],
                outputs=[library, *written],  # every file the process makes LightCraft write
                cwd=self.project_dir,
                cancelled=self.cancelled,
                **extra,
            )
        finally:
            if script.exists():
                delete(script)
        check_library_busy(result, library)
        return result

    def script_lines(self, number: int, commands: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The result lines of a script that must all succeed, one per command and in order."""
        library = library_path(self.project_dir, number)
        result = self.script_run(number, commands)
        lines = _result_lines(result.stdout)
        bad = _first_failure(lines)
        if bad is not None:  # the line says what went wrong: before the exit code
            raise LightCraftRenderError(
                t(
                    "render.script_error",
                    library=library,
                    command=lines[bad].get("command"),
                    error=lines[bad].get("error"),
                )
            )
        if result.returncode != 0:
            raise _exit_error(library, result)
        for index, command in enumerate(commands):
            if index >= len(lines) or lines[index].get("command") != command["command"]:
                raise LightCraftRenderError(
                    t(
                        "render.result_missing",
                        library=library,
                        command=command["command"],
                        frame="-",
                        file="-",
                    )
                )
        if len(lines) > len(commands):
            raise LightCraftRenderError(
                t(
                    "render.line_unexpected",
                    library=library,
                    command=lines[len(commands)].get("command"),
                )
            )
        return lines

    def write_and_check(self, number: int, jobs: list[Job]) -> None:
        """Pass 1: write each frame's settings and check the read-back (LC-R19, LC-R20)."""
        library = library_path(self.project_dir, number)
        commands: list[dict[str, Any]] = []
        for job in jobs:
            commands += [
                {"command": "library.select", "params": {"ids": [job.photo_id]}},
                {"command": "develop.merge", "params": {"settings": job.params}},
                {"command": "develop.get", "params": {"id": job.photo_id}},
            ]
        result = self.script_run(number, commands)
        lines = _result_lines(result.stdout)
        bad = _first_failure(lines)
        if bad is not None:  # which frame, which file, which command, and LightCraft's own words
            job = jobs[bad // 3]
            raise LightCraftRenderError(
                t(
                    "render.command_error",
                    library=library,
                    frame=job.frame.position,
                    file=job.frame.file,
                    command=lines[bad].get("command"),
                    error=lines[bad].get("error"),
                )
            )
        if result.returncode != 0:
            raise _exit_error(library, result)
        for index, command in enumerate(commands):
            job = jobs[index // 3]
            where = {
                "library": library,
                "command": command["command"],
                "frame": job.frame.position,
                "file": job.frame.file,
            }
            if index >= len(lines) or lines[index].get("command") != command["command"]:
                raise LightCraftRenderError(t("render.result_missing", **where))
        if len(lines) > len(commands):
            raise LightCraftRenderError(
                t(
                    "render.line_unexpected",
                    library=library,
                    command=lines[len(commands)].get("command"),
                )
            )
        for position, job in enumerate(jobs):
            wrong = expected_differences(job.params, lines[3 * position + 2].get("result"))
            if wrong:
                raise ReadBackMismatch(
                    t(
                        "render.readback_differs",
                        frame=job.frame.position,
                        file=job.frame.file,
                        item=wrong[0],
                    )
                )

    def export(self, number: int, jobs: list[Job]) -> None:
        """Pass 2: one `app.export` per frame; a frame is done at its success line (LC-R19)."""
        library = library_path(self.project_dir, number)
        commands = [
            {
                "command": "app.export",
                "params": {
                    "path": str(job.out),
                    "ids": [job.photo_id],
                    "longEdge": self.size,
                    "quality": self.quality,
                },
            }
            for job in jobs
        ]
        failed: list[LightCraftRenderError] = []
        by_path = {job.out: job for job in jobs}

        def running() -> Job | None:
            """The frame whose export is the next one (the one a failure line is about)."""
            return next((job for job in jobs if not job.done and not job.suspect), None)

        def unexpected(line: Mapping[str, Any]) -> None:
            failed.append(
                LightCraftRenderError(
                    t("render.line_unexpected", library=library, command=line.get("command"))
                )
            )

        def on_line(text: str) -> None:
            if not text.strip().startswith("{"):
                return
            try:
                line = json.loads(text)
            except ValueError:
                return
            if not isinstance(line, dict):
                return
            if line.get("command") != "app.export":
                unexpected(line)
                return
            if line.get("ok") is not True:  # the script stops here (§1.3): `error` says why
                job = running()
                if job is None:
                    unexpected(line)
                    return
                job.suspect = True
                failed.append(
                    LightCraftRenderError(
                        t(
                            "render.command_error",
                            library=library,
                            frame=job.frame.position,
                            file=job.frame.file,
                            command="app.export",
                            error=line.get("error"),
                        )
                    )
                )
                return
            job = by_path.get(_exported_path(line))  # by the file it names, not by position
            if job is None or job.done:
                unexpected(line)
                return
            where = {"frame": job.frame.position, "file": job.frame.file}
            if not job.out.exists():
                job.suspect = True
                failed.append(LightCraftRenderError(t("render.export_no_file", **where)))
                return
            if self.look is None:  # with the profile on the stamps wait for the stderr check
                write_text(job.stamp, job.stamp_text)
                job.stamped = True
            with self.lock:
                job.done = True
                self.done += 1
                if self.progress is not None:
                    self.progress(self.done, self.total)

        try:
            try:
                try:
                    result = self.script_run(
                        number,
                        commands,
                        [job.out for job in jobs],
                        env=EXPORT_ENVIRONMENT,
                        on_line=on_line,
                    )
                except guard.RunCancelled as cancel:
                    seen = "camera look" in cancel.stderr.decode("utf-8", errors="replace")
                    if self.look is not None and seen:
                        self.discard = True  # LC-R20 item 3: the whole batch is void
                    else:
                        for job in jobs:  # exported before the cancel, and no line to fear
                            job.checked = job.done
                    raise
            finally:
                job = running()
                if job is not None:  # the export the process was in when it ended
                    job.suspect = True
        except OSError as error:
            if error.errno != errno.ENOSPC:
                raise
            raise self.full(self.one_frame()) from error
        if (failed or result.returncode != 0) and (
            self.disk_usage(self.project_dir).free < self.one_frame()
        ):
            raise self.full(self.one_frame())
        if failed:  # the line that says what failed comes before the exit code
            raise failed[0]
        if result.returncode != 0:
            raise _exit_error(library, result)
        undone = [job for job in jobs if not job.done]
        if undone:  # a clean exit with frames that never got a result line
            undone[0].suspect = True
            raise LightCraftRenderError(
                t(
                    "render.result_missing",
                    library=library,
                    command="app.export",
                    frame=undone[0].frame.position,
                    file=undone[0].frame.file,
                )
            )
        self.check_export_stderr(library, jobs, result.stderr.decode("utf-8", errors="replace"))
        for job in jobs:
            job.checked = True

    def stamp_all(self, only_checked: bool = False) -> None:
        """With the profile on the stamps are written when the whole batch passed: until then an
        image has no stamp, so a failure, a cancel or a failed check leaves nothing the next run
        would take as done (LC-R20 item 3)."""
        try:
            for jobs in self.groups.values():
                for job in jobs:
                    if job.done and not job.stamped and (job.checked or not only_checked):
                        write_text(job.stamp, job.stamp_text)
                        job.stamped = True
        except OSError as error:
            if error.errno != errno.ENOSPC:
                raise
            raise self.full(self.one_frame()) from error

    def check_export_stderr(self, library: Path, jobs: Sequence[Job], stderr: str) -> None:
        """With the fixed look on no photo may be fitted by LightCraft: any `camera look:` in the
        stderr (whatever its shape) means the profile was not applied and everything this batch
        exported is void (LC-R20 item 3)."""
        if self.look is None:
            return
        if "camera look" in stderr:
            self.discard = True
            raise LookNotApplied(
                t(
                    "render.look_not_applied",
                    library=library,
                    frame=jobs[0].frame.position,
                    file=jobs[0].frame.file,
                )
            )

    def one_frame(self) -> int:
        return estimate_render_bytes(1, (self.size, self.size * 9 // 16))

    def clean(self) -> None:
        """No stamp, no image. Once the exports have started the image and stamp of every frame
        that is not stamped go (an `app.export` may have half written its file; with the profile on
        a stamp is only written when the whole batch passed), and all of them when the profile was
        not applied. Before that nothing was touched."""
        if not self.exporting:
            return
        for jobs in self.groups.values():
            for job in jobs:
                if self.discard or not job.stamped:
                    for path in (job.out, job.stamp):
                        if path.exists():
                            delete(path)
