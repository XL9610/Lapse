"""The UI's open project, its lock and the recent list (UI-R11, UI-R13, PRJ-R7), with no Qt.

`Session.open_dir` reads `project.json` for the footage folder, calls `guard.init`, takes the lock
with opener `ui` and only then opens the project; a live holder gives the UI-R11 notice and the
open project stays as it was. The previous project's lock is released when another one is
opened and on `close`. `state` is the complete UI state (`lapse.ui_state.build_state`).
"""

import json
from pathlib import Path

from lapse import lock, recent
from lapse.core.frames import list_arw
from lapse.core.project import Project, from_dict
from lapse.guard import init
from lapse.lightcraft import LightCraftConfig
from lapse.project import PROJECT_FILE, create, open_project
from lapse.recent import save as save_recent
from lapse.ui_state import build_state

OPENER_NAMES = {"ui": "界面", "cli": "命令行", "mcp": "MCP 服务"}


class Session:
    def __init__(self, recent_file: Path = recent.DEFAULT_FILE) -> None:
        self.recent_file = Path(recent_file)
        self.recent = recent.load(self.recent_file)
        self.project: Project | None = None
        self.project_dir: Path | None = None
        self.notice: str | None = None

    def open_dir(self, project_dir: Path | str) -> bool:
        """Lock and open ``project_dir``; on failure set the notice and change nothing else."""
        project_dir = Path(project_dir)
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
        try:
            project = create(project_dir, Path(footage_dir))
        except (OSError, ValueError) as error:
            self._restore_guard(self.project)
            self.notice = f"无法新建项目：{error}"
            return False
        return self._take(project_dir, project.footage)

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

    def close(self) -> None:
        """Release the open project's lock."""
        if self.project_dir is not None:
            lock.release(self.project_dir)
        self.project = self.project_dir = None

    def dismiss(self) -> None:
        self.notice = None

    def state(self, lightcraft: LightCraftConfig) -> dict:
        frame_count = None
        if self.project is not None and self.project.footage.is_dir():
            frame_count = len(list_arw(self.project.footage))
        return build_state(
            self.project,
            lightcraft,
            name="" if self.project_dir is None else self.project_dir.name,
            frame_count=frame_count,
            recent=self.recent,
            notice=self.notice,
        )
