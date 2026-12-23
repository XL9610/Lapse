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

The script files are written inside the project folder through `lapse.guard` and removed after
each pass. `check_export_stderr` is where LC-R20 item 3 (no `camera look:` line with a fixed
profile) belongs, and `expected_differences` where item 2's profile id and white balance checks
join the equality check.
"""

import errno
import json
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lapse import guard
from lapse.export import InsufficientSpaceError, estimate_render_bytes
from lapse.guard import PathArg, delete, make_dir, write_text
from lapse.lightcraft import (
    LightCraftNotConfigured,
    LightCraftRenderError,
    _call,
    _parse_catalog,
    check_library_busy,
    import_frames,
    lightcraft_config,
    set_autowrite_off,
)
from lapse.sequence_cache import name_key

RENDER_LIBRARIES = 2  # one process each (spec 12 §1.3: 4 are not faster than 2)
LIBRARY_NAME = "render-library-{number}"
SCRIPT_NAME = "render-library-{number}.script.jsonl"
EXPORT_ENVIRONMENT = {"LIGHTCRAFT_PROFILE": "1"}

RENDER_LIBRARY_EXIT = "渲染资料库 {library}：{command} 的进程退出码为 {code}"
RENDER_COMMAND_FAILED = "渲染资料库 {library}：命令 {command} 没有成功（第 {frame} 帧 {file}）"
RENDER_RESULT_MISSING = "渲染资料库 {library}：命令 {command} 没有结果（第 {frame} 帧 {file}）"
RENDER_READBACK_DIFFERS = (
    "第 {frame} 帧 {file}：写进渲染资料库的设置和读回的不一样（{item}），这一批没有出图"
)
RENDER_EXPORT_NO_FILE = "第 {frame} 帧 {file}：app.export 成功了但没有输出文件"


class ReadBackMismatch(LightCraftRenderError):
    """A frame's `develop.get` after `develop.merge` is not what was written (LC-R20 item 2)."""


@dataclass
class Job:
    """One frame to render: where it goes and how it is told to LightCraft."""

    frame: Any  # a `FrameResult`
    out: Path
    stamp: Path
    stamp_text: str
    photo_id: int | None = None
    done: bool = False
    suspect: bool = False  # its export failed or was running when the process ended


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


def check_export_stderr(stderr: str, jobs: Sequence[Job]) -> None:
    """The check of the second pass's stderr (LC-R20 item 3 comes here with the fixed profile)."""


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


class RenderBatch:
    """The frames of one `render_frames` call that are not up to date, rendered in two passes."""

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
    ):
        config = lightcraft_config()
        if config.cli is None:
            raise LightCraftNotConfigured(config.status)
        self.cli = config.cli
        self.project_dir, self.footage = project_dir, footage
        self.size, self.quality = size, quality
        self.cancelled, self.runner, self.disk_usage = cancelled, runner, disk_usage
        self.progress, self.full = progress, full
        self.groups: dict[int, list[Job]] = {}
        for job in jobs:
            self.groups.setdefault(library_index(job.frame.position, first), []).append(job)
        self.total = len(jobs)
        self.done = 0
        self.lock = threading.Lock()

    def run(self) -> None:
        """Both passes; raises the first error that is not a cancel, else `RunCancelled`."""
        if not self.groups:
            return
        try:
            self.each(self.prepare)
            self.each(self.write_and_check)
            self.each(self.export)
        finally:
            self.clean()

    def each(self, step: Callable[[int, list[Job]], None]) -> None:
        """``step`` for each library in parallel; after all have ended, the first error is raised
        (a cancel only when nothing else failed)."""
        if self.cancelled():
            raise guard.RunCancelled("cancelled before a render pass")
        with ThreadPoolExecutor(max_workers=RENDER_LIBRARIES) as pool:
            futures = [pool.submit(step, n, jobs) for n, jobs in sorted(self.groups.items())]
        errors = [e for e in (f.exception() for f in futures) if e is not None]
        for error in errors:
            if not isinstance(error, guard.RunCancelled):
                raise error
        if errors:
            raise errors[0]

    def prepare(self, number: int, jobs: list[Job]) -> None:
        """The library exists, writes no XMP, and holds every frame of ``jobs`` (LC-R18 item 4)."""
        library = library_path(self.project_dir, number)
        make_dir(library, parents=True, exist_ok=True)
        set_autowrite_off(library, self.project_dir, runner=self.runner)
        ids = self.catalog(library)
        missing = [j for j in jobs if name_key(j.frame.file) not in ids]
        if missing:
            import_frames(
                library,
                [self.footage / j.frame.file for j in missing],
                self.project_dir,
                runner=self.runner,
            )
            ids = self.catalog(library)
        for job in jobs:
            if name_key(job.frame.file) not in ids:
                raise LightCraftRenderError(
                    RENDER_RESULT_MISSING.format(
                        library=library,
                        command="library.import",
                        frame=job.frame.position,
                        file=job.frame.file,
                    )
                )
            job.photo_id = ids[name_key(job.frame.file)]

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

    def write_and_check(self, number: int, jobs: list[Job]) -> None:
        """Pass 1: write each frame's settings and check the read-back (LC-R19, LC-R20)."""
        library = library_path(self.project_dir, number)
        commands: list[dict[str, Any]] = []
        for job in jobs:
            commands += [
                {"command": "library.select", "params": {"ids": [job.photo_id]}},
                {"command": "develop.merge", "params": {"settings": job.frame.params}},
                {"command": "develop.get", "params": {"id": job.photo_id}},
            ]
        result = self.script_run(number, commands)
        if result.returncode != 0:
            raise LightCraftRenderError(
                RENDER_LIBRARY_EXIT.format(
                    library=library, command="--script", code=result.returncode
                )
            )
        lines = _result_lines(result.stdout)
        for index, command in enumerate(commands):
            job = jobs[index // 3]
            where = {
                "library": library,
                "command": command["command"],
                "frame": job.frame.position,
                "file": job.frame.file,
            }
            if index >= len(lines):
                raise LightCraftRenderError(RENDER_RESULT_MISSING.format(**where))
            if lines[index].get("ok") is not True:
                raise LightCraftRenderError(RENDER_COMMAND_FAILED.format(**where))
        for position, job in enumerate(jobs):
            wrong = expected_differences(job.frame.params, lines[3 * position + 2].get("result"))
            if wrong:
                raise ReadBackMismatch(
                    RENDER_READBACK_DIFFERS.format(
                        frame=job.frame.position, file=job.frame.file, item=wrong[0]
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
        seen = 0

        def on_line(text: str) -> None:
            nonlocal seen
            if not text.strip().startswith("{") or seen >= len(jobs):
                return
            try:
                line = json.loads(text)
            except ValueError:
                return
            job, seen = jobs[seen], seen + 1
            where = {"frame": job.frame.position, "file": job.frame.file}
            if not isinstance(line, dict) or line.get("ok") is not True:
                job.suspect = True
                failed.append(
                    LightCraftRenderError(
                        RENDER_COMMAND_FAILED.format(library=library, command="app.export", **where)
                    )
                )
            elif not job.out.exists():
                job.suspect = True
                failed.append(LightCraftRenderError(RENDER_EXPORT_NO_FILE.format(**where)))
            else:
                write_text(job.stamp, job.stamp_text)
                with self.lock:
                    job.done = True
                    self.done += 1
                    if self.progress is not None:
                        self.progress(self.done, self.total)

        try:
            try:
                result = self.script_run(
                    number,
                    commands,
                    [job.out for job in jobs],
                    env=EXPORT_ENVIRONMENT,
                    on_line=on_line,
                )
            finally:
                if seen < len(jobs):  # the export the process was in when it ended
                    jobs[seen].suspect = True
        except OSError as error:
            if error.errno != errno.ENOSPC:
                raise
            raise self.full(self.one_frame()) from error
        if (failed or result.returncode != 0) and (
            self.disk_usage(self.project_dir).free < self.one_frame()
        ):
            raise self.full(self.one_frame())
        if failed:
            raise failed[0]
        if result.returncode != 0:
            raise LightCraftRenderError(
                RENDER_LIBRARY_EXIT.format(
                    library=library, command="--script", code=result.returncode
                )
            )
        check_export_stderr(result.stderr.decode("utf-8", errors="replace"), jobs)

    def one_frame(self) -> int:
        return estimate_render_bytes(1, (self.size, self.size * 9 // 16))

    def clean(self) -> None:
        """No success line, no output: the file of a frame whose export failed or was running when
        the process ended is deleted. Frames the process never reached keep their earlier image;
        its stamp no longer matches, so it is rendered again."""
        for jobs in self.groups.values():
            for job in jobs:
                if job.suspect and not job.done:
                    for path in (job.out, job.stamp):
                        if path.exists():
                            delete(path)
