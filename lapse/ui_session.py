"""The UI's open project, its lock and the recent list (UI-R11, UI-R13, PRJ-R7), with no Qt.

`Session.open_dir` reads `project.json` for the footage folder, calls `guard.init`, takes the lock
with opener `ui` and only then opens the project; a live holder gives the UI-R11 notice and the
open project stays as it was. The previous project's lock is released when another one is
opened and on `close`. `state` is the complete UI state (`lapse.ui_state.build_state`).

Running a step (UI-R15): `run_step` starts a heavy task of the injected `TaskScheduler` over a
frozen snapshot of the inputs (`StepJob`, UI-R1b) and `cancel_step` asks it to stop. The toolbar's
step 1 is headless steps 1 and 2 (it suggests keyframes only when there are none), step 4 is
headless steps 3 and 4, 5 and 6 are the same numbers, and
step 3 is `edit_in_lightcraft` on the in-range keyframes (it ends when LightCraft closes; cancel
terminates it). Only one step runs at a time; step 2, step 7 and an 未配置 step start nothing.
`run_headless` writes the project after every finished step, so a cancelled or failed run keeps
what finished and marks nothing else done; when the task ends, successfully or not, the open
project is read again from disk (`on_ended`). A failure becomes the notice. `on_change` is called
on the dispatcher's thread after the running step, its progress or its end changes. `work` is the
task body (`run_job`), replaceable in tests.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lapse import guard, lock, recent
from lapse.core.frames import list_arw, load_folder, read_tags
from lapse.core.keyframes import resolve_keyframes
from lapse.core.project import Project, from_dict
from lapse.core.workflow import Status, StepRecord
from lapse.guard import init
from lapse.headless import RunCancelledError, RunOptions, check_options, check_ready, run_headless
from lapse.lightcraft import LightCraftConfig, edit_in_lightcraft, lightcraft_config
from lapse.project import PROJECT_FILE, create, open_project, save
from lapse.recent import save as save_recent
from lapse.tasks import TaskContext, TaskHandle, TaskScheduler, TaskState
from lapse.ui_state import STEP_NAMES, build_state

OPENER_NAMES = {"ui": "界面", "cli": "命令行", "mcp": "MCP 服务"}
RUNNABLE_STEPS = (1, 3, 4, 5, 6)
HEADLESS_STEPS = {1: (1, 2), 4: (3, 4), 5: (5, 5), 6: (6, 6)}
LIGHTCRAFT_STEPS = (3, 4, 5)


@dataclass(frozen=True)
class StepJob:
    """The inputs of one run, copied when it is submitted (UI-R1b)."""

    step: int
    footage: Path
    project_dir: Path
    clip_range: tuple[int, int] | None
    keyframes: tuple[str, ...]


def run_job(job: StepJob, context: TaskContext) -> None:
    """The task body: raises `RunCancelledError` or the step's own error."""
    if job.step == 3:
        names = [m.path.name for m in load_folder(job.footage, read_tags).frames]
        first, last = job.clip_range or (0, len(names) - 1)
        files = [
            job.footage / k.name
            for k in resolve_keyframes(dict.fromkeys(job.keyframes, {}), names, first, last)
            if k.in_range
        ]

        def runner(args, **kwargs):
            return guard.run(args, cancelled=context.cancelled, **kwargs)

        library = job.project_dir / "lightcraft-library"
        result = edit_in_lightcraft(library, files, job.project_dir, runner=runner)
        if result.state != "ok":
            raise RuntimeError(result.message)
        return
    first, last = HEADLESS_STEPS[job.step]
    options = RunOptions(
        footage=job.footage.resolve(),
        project=job.project_dir,
        output=job.project_dir / "export.mp4",
        from_step=first,
        to_step=last,
    )
    check_options(options)
    check_ready(options)

    def progress(headless_step: int, done: int, total: int | None) -> None:
        if total:
            context.publish(min(100, done * 100 // total))

    run_headless(
        options,
        out=lambda line: None,
        cancelled=context.cancelled,
        progress=progress,
    )


class Session:
    def __init__(
        self,
        recent_file: Path = recent.DEFAULT_FILE,
        scheduler: TaskScheduler | None = None,
        work: Callable[[StepJob, TaskContext], Any] = run_job,
        lightcraft: Callable[[], LightCraftConfig] = lightcraft_config,
    ) -> None:
        self.scheduler = scheduler
        self.work = work
        self.lightcraft = lightcraft
        self.on_change: Callable[[], None] | None = None
        self.running: int | None = None
        self.percent: int | None = None
        self._task: TaskHandle | None = None
        self._run_id = 0
        self._refusal: str | None = None
        self.recent_file = Path(recent_file)
        self.recent = recent.load(self.recent_file)
        self.project: Project | None = None
        self.project_dir: Path | None = None
        self.notice: str | None = None

    def open_dir(self, project_dir: Path | str) -> bool:
        """Lock and open ``project_dir``; on failure set the notice and change nothing else."""
        project_dir = Path(project_dir)
        if self._busy():
            return False
        if self.project_dir is not None and project_dir.resolve() == self.project_dir.resolve():
            self.notice = None
            return True
        try:
            text = (project_dir / PROJECT_FILE).read_text(encoding="utf-8")
            footage = from_dict(json.loads(text)).footage
        except (OSError, ValueError, KeyError, TypeError):
            self.notice = f"无法打开项目 {project_dir}：没有找到有效的 {PROJECT_FILE}"
            return False
        return self._take(project_dir, footage)

    def create(self, footage_dir: Path | str, project_dir: Path | str) -> bool:
        """Create a project and open it, with the same lock rule as `open_dir`."""
        project_dir = Path(project_dir)
        if self._busy():
            return False
        try:
            project = create(project_dir, Path(footage_dir))
        except (OSError, ValueError) as error:
            self._restore_guard(self.project)
            self.notice = f"无法新建项目：{error}"
            return False
        return self._take(project_dir, project.footage)

    def _busy(self) -> bool:
        """Refuse another project while a step runs, with the notice naming the step."""
        if self.running is None:
            return False
        name = STEP_NAMES[self.running - 1]
        self.notice = self._refusal = (
            f"步骤 {self.running} {name} 正在运行，请等它完成或先取消，再打开其他项目"
        )
        return True

    def _take(self, project_dir: Path, footage: Path) -> bool:
        previous = self.project
        init([footage])
        try:
            lock.acquire(project_dir, "ui")
        except lock.ProjectLocked as error:
            self._restore_guard(previous)
            opener = OPENER_NAMES.get(error.opener, error.opener)
            self.notice = f"该项目正被 {opener} 使用（进程 {error.pid}）"
            return False
        except OSError as error:
            self._restore_guard(previous)
            self.notice = f"无法打开项目 {project_dir}：{error}"
            return False
        try:
            opened = open_project(project_dir)
        except (OSError, ValueError, KeyError, TypeError) as error:
            lock.release(project_dir)
            self._restore_guard(previous)
            self.notice = f"无法打开项目 {project_dir}：{error}"
            return False
        self.close()
        self.project, self.project_dir = opened.project, project_dir
        self.recent = recent.push(self.recent, project_dir)
        save_recent(self.recent_file, self.recent)
        self.notice = None
        return True

    @staticmethod
    def _restore_guard(previous: Project | None) -> None:
        if previous is not None:
            init([previous.footage])

    def run_step(self, step: int) -> bool:
        """Start step ``step`` in the background; False (nothing started) when it is refused."""
        project, project_dir = self.project, self.project_dir
        if (
            self.scheduler is None
            or project is None
            or project_dir is None
            or self.running is not None
            or step not in RUNNABLE_STEPS
            or (step in LIGHTCRAFT_STEPS and not self.lightcraft().configured)
        ):
            return False
        job = StepJob(
            step, project.footage, project_dir, project.clip_range, tuple(project.keyframes)
        )
        self.running, self.percent, self.notice = step, None, None
        self._run_id += 1
        run_id = self._run_id
        self._task = self.scheduler.submit_heavy(
            lambda snapshot, context: self._body(snapshot, context),
            job,
            on_partial=lambda partial: self._partial(run_id, partial),
        )
        return True

    def cancel_step(self, step: int) -> bool:
        """Ask the running step ``step`` to stop; its finished part stays on disk."""
        if self._task is None or self.running != step:
            return False
        self._task.cancel()
        if self._task.state is TaskState.INCOMPLETE:  # it never started, so no end is posted
            self._end()
        return True

    def _body(self, job: StepJob, context: TaskContext) -> None:
        try:
            self.work(job, context)
        except Exception as error:
            if context.cancelled() or isinstance(error, RunCancelledError | guard.RunCancelled):
                self._reset_cancelled(job)
                raise
            context.publish(("failed", str(error)))
            raise
        finally:
            context.publish(("ended", None))

    def _reset_cancelled(self, job: StepJob) -> None:
        """UI-R2: a cancelled re-run of a completed step goes back to 可用, whether the user
        cancelled or the window closed. Step 3 deletes nothing, so a finished one stays finished."""
        if job.step == 3:
            return
        project = open_project(job.project_dir).project
        if project.workflow.status(job.step) is Status.DONE:
            project.workflow.steps[job.step] = StepRecord()
            save(job.project_dir, project)

    def _partial(self, run_id: int, partial: Any) -> None:
        """On the UI thread: a progress percent, a failure text or the end of the task."""
        if run_id != self._run_id or self.running is None:
            return
        if isinstance(partial, int):
            self.percent = partial
        elif partial[0] == "failed":
            self.notice = f"步骤 {self.running} 失败：{partial[1]}"
        else:
            self._end()
            return
        if self.on_change is not None:
            self.on_change()

    def _end(self) -> None:
        if self.notice is not None and self.notice == self._refusal:
            self.notice = None
        self.running = self._task = self.percent = None
        self._run_id += 1
        self._reread()
        if self.on_change is not None:
            self.on_change()

    def _reread(self) -> None:
        """Read the project the run saved; the in-memory one is not the newer."""
        if self.project_dir is not None:
            self.project = open_project(self.project_dir).project

    def close(self) -> None:
        """Cancel a running step, wait for it to end, then release the open project's lock."""
        if self._task is not None:
            self._task.cancel()
            self._task.wait()
        self.running = self._task = self.percent = None
        self._run_id += 1
        if self.project_dir is not None:
            lock.release(self.project_dir)
        self.project = self.project_dir = None

    def dismiss(self) -> None:
        self.notice = None

    def state(self, lightcraft: LightCraftConfig) -> dict:
        frame_count = None
        if self.project is not None and self.project.footage.is_dir():
            frame_count = len(list_arw(self.project.footage))
        previews = None
        if self.project_dir is not None:
            previews = len(list((self.project_dir / "preview").glob("*.jpg")))
        running = () if self.running is None else (self.running,)
        progress = (
            {} if self.running is None or self.percent is None else {self.running: self.percent}
        )
        return build_state(
            self.project,
            lightcraft,
            running,
            name="" if self.project_dir is None else self.project_dir.name,
            frame_count=frame_count,
            recent=self.recent,
            notice=self.notice,
            progress=progress,
            previews=previews,
        )
