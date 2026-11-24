"""The project folder: create, save, open and relocate footage (PRJ-R1 to PRJ-R4).

The model and its JSON codec live in `lapse.core.project`. Every write goes through
`lapse.guard` (PRJ-R5); `create`, `open_project` and `relocate_footage` call `guard.init` with
the footage folder before anything is written.
"""

import copy
import json
from dataclasses import dataclass
from pathlib import Path

from lapse.core.project import Project, from_dict, to_dict
from lapse.guard import init, make_dir, replace, write_text

PROJECT_FILE = "project.json"
FOLDERS = (
    "lightcraft-library",
    "cache",
    "cache/browse",
    "settings",
    "preview",
    "deflicker",
    "render",
)

_TEMP_FILE = PROJECT_FILE + ".tmp"


@dataclass
class OpenedProject:
    project: Project
    footage_missing: bool


def create(project_dir: Path, footage_dir: Path) -> Project:
    """Lay out a new project folder that references ``footage_dir`` and save a default project."""
    project_dir, footage_dir = Path(project_dir), Path(footage_dir)
    if not footage_dir.is_dir():
        raise FileNotFoundError(f"footage folder {footage_dir} does not exist")
    if (project_dir / PROJECT_FILE).exists():
        raise FileExistsError(f"{project_dir / PROJECT_FILE} already exists")
    init([footage_dir])
    make_dir(project_dir, parents=True, exist_ok=True)
    for folder in FOLDERS:
        make_dir(project_dir / folder, exist_ok=True)
    project = Project(footage=footage_dir.resolve())
    save(project_dir, project)
    return project


def save(project_dir: Path, project: Project) -> None:
    """Write project.json through a temp file and an atomic replace (PRJ-R3)."""
    project_dir = Path(project_dir)
    text = json.dumps(to_dict(project), ensure_ascii=False, indent=2)
    temp = write_text(project_dir / _TEMP_FILE, text, encoding="utf-8")
    replace(temp, project_dir / PROJECT_FILE)


def open_project(project_dir: Path) -> OpenedProject:
    """Read project.json; a missing footage folder is reported, not refused (PRJ-R4)."""
    text = (Path(project_dir) / PROJECT_FILE).read_text(encoding="utf-8")
    project = from_dict(json.loads(text))
    init([project.footage])
    return OpenedProject(project, footage_missing=not project.footage.is_dir())


def relocate_footage(project_dir: Path, project: Project, new_footage: Path) -> Project:
    """Point ``project`` at ``new_footage``, save it and return the updated copy (PRJ-R4)."""
    new_footage = Path(new_footage)
    if not new_footage.is_dir():
        raise FileNotFoundError(f"footage folder {new_footage} does not exist")
    init([new_footage])
    relocated = copy.deepcopy(project)
    relocated.footage = new_footage.resolve()
    save(project_dir, relocated)
    return relocated
