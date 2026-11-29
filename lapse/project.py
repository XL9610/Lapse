"""The project folder: create, save, open and relocate footage (PRJ-R1 to PRJ-R4).

The model and its JSON codec live in `lapse.core.project`. Every write goes through
`lapse.guard` (PRJ-R5); `create`, `open_project` and `relocate_footage` call `guard.init` with
the footage folder before anything is written.

The project data defaults to `<footage>/.lapse` (`default_dir`). The folder and its sub-folders
are made only when something is first written into them: `create` writes `project.json` and
nothing else, and opening a folder with no `.lapse` writes nothing. A project folder that is
the footage's own `.lapse` stores no `footage` key and no absolute path of the photo folder
(`project.json` then survives renaming or moving the photo folder; `open_project` takes the
footage as the folder's parent); any other project folder records the footage path.
"""

import copy
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lapse import guard
from lapse.core.frames import list_arw
from lapse.core.project import Project, from_dict, to_dict
from lapse.guard import (
    init,
    make_dir,
    make_project_dir,
    remove_tree,
    replace,
    run,
    write_text,
)
from lapse.lightcraft import (
    BaseRecoveryError,
    LightCraftCommandError,
    LightCraftFormatError,
    LightCraftNotConfigured,
    _call,
    _parse_develop,
    import_frames,
    lightcraft_config,
    set_autowrite_off,
)

PROJECT_FILE = "project.json"
BASE_FILE = "base.json"
THROWAWAY_LIBRARY = "lightcraft-base-tmp"
DATA_DIR = ".lapse"
FOLDERS = (  # the PRJ-R2 sub-folders, each made when something is first written in it
    "lightcraft-library",
    "cache",
    "cache/browse",
    "settings",
    "preview",
    "deflicker",
    "render",
)

_TEMP_FILE = PROJECT_FILE + ".tmp"
_BASE_TEMP_FILE = BASE_FILE + ".tmp"


@dataclass
class OpenedProject:
    project: Project
    footage_missing: bool


def default_dir(footage: Path) -> Path:
    """The default project folder of a photo folder: its first-level `.lapse` (PRJ-R1)."""
    return Path(footage) / DATA_DIR


def is_photo_folder(path: Path | str) -> bool:
    """Whether `path` is a photo folder: a directory with an ARW file in its first level. Its
    project data is only its `.lapse`; a `project.json` in the folder itself never counts."""
    try:
        return bool(list_arw(path))
    except OSError:
        return False


def _fold(path: Path) -> tuple[str, ...]:
    return tuple(part.casefold() for part in path.parts) if guard.WINDOWS else path.parts


def is_default_dir(project_dir: Path, footage: Path) -> bool:
    """Whether ``project_dir`` is exactly ``footage``'s first-level `.lapse` (resolved paths)."""
    return _fold(Path(project_dir).resolve()) == _fold(default_dir(Path(footage).resolve()))


def create(project_dir: Path, footage_dir: Path) -> Project:
    """Save a default project for ``footage_dir`` in ``project_dir``, which is made if missing."""
    project_dir, footage_dir = Path(project_dir), Path(footage_dir)
    if not footage_dir.is_dir():
        raise FileNotFoundError(f"footage folder {footage_dir} does not exist")
    if (project_dir / PROJECT_FILE).exists():
        raise FileExistsError(f"{project_dir / PROJECT_FILE} already exists")
    init([footage_dir])
    project = Project(footage=footage_dir.resolve())
    save(project_dir, project)
    return project


def save(project_dir: Path, project: Project) -> None:
    """Write project.json through a temp file and an atomic replace (PRJ-R3)."""
    project_dir = Path(project_dir)
    make_project_dir(project_dir)
    data = to_dict(project, with_footage=not is_default_dir(project_dir, project.footage))
    text = json.dumps(data, ensure_ascii=False, indent=2)
    temp = write_text(project_dir / _TEMP_FILE, text, encoding="utf-8")
    replace(temp, project_dir / PROJECT_FILE)


def is_inside(project_dir: Path, footage: Path) -> bool:
    """Whether ``project_dir`` is ``footage`` itself or lies inside it (resolved paths)."""
    folder, root = _fold(Path(project_dir).resolve()), _fold(Path(footage).resolve())
    return folder[: len(root)] == root


def read_project(project_dir: Path) -> Project:
    """Read project.json without touching the guard.

    Without a `footage` key the footage folder is the parent of ``project_dir``, which must be
    named `.lapse`; any other folder without the key is a `ValueError`.
    """
    project_dir = Path(project_dir)
    data = json.loads((project_dir / PROJECT_FILE).read_text(encoding="utf-8"))
    footage = None
    if "footage" not in data:
        resolved = project_dir.resolve()
        if _fold(Path(resolved.name)) != _fold(Path(DATA_DIR)):
            raise ValueError(
                f"项目文件夹 {project_dir} 的 project.json 没有素材文件夹,且它不是 .lapse"
            )
        footage = resolved.parent
    return from_dict(data, footage)


def open_project(project_dir: Path) -> OpenedProject:
    """Read project.json; a missing footage folder is reported, not refused (PRJ-R4)."""
    project = read_project(project_dir)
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


def read_base(project_dir: Path) -> dict[str, Any]:
    """The stored base parameters (the camera defaults) of the project (TR-R3)."""
    return json.loads((Path(project_dir) / BASE_FILE).read_text(encoding="utf-8"))


def _store_base(project_dir: Path, result: dict[str, Any]) -> None:
    text = json.dumps(result, ensure_ascii=False, indent=2)
    temp = write_text(project_dir / _BASE_TEMP_FILE, text, encoding="utf-8")
    replace(temp, project_dir / BASE_FILE)


def _remove_throwaway(throwaway: Path, project_dir: Path) -> None:
    if throwaway.exists() or throwaway.is_symlink():
        try:
            remove_tree(throwaway, project_dir)
        except OSError as error:
            raise LightCraftCommandError(f"临时图库没有删掉 ({error})") from error


def _recover_defaults(
    project_dir: Path, first_frame: Path, cli: Path, runner: Callable[..., Any]
) -> dict[str, Any]:
    """Read the camera defaults of a first frame that is already in the project library.

    Through a throwaway library `<project>/lightcraft-base-tmp` that is removed again; the
    project library is not named in any call. The throwaway is removed first on every failure.
    Raises `LightCraftCommandError` unwrapped for a command that failed or answered not ok, or
    when the throwaway cannot be removed (temporary, a retry helps; nothing is stored then),
    `BaseRecoveryError` where recovery cannot work (the import does not give exactly one id, an
    unknown structure, autoWrite not confirmed), and `guard.RunCancelled` on a cancel.
    """
    name = Path(first_frame).name
    throwaway = project_dir / THROWAWAY_LIBRARY
    _remove_throwaway(throwaway, project_dir)
    try:
        make_dir(throwaway)
        set_autowrite_off(throwaway, project_dir, runner=runner)
        imported = import_frames(throwaway, [first_frame], project_dir, runner=runner).imported
        if len(imported) != 1:
            raise LightCraftFormatError(f"首帧 {name} 没有导入临时图库")
        result = _call(
            runner, cli, throwaway, project_dir, "develop.get", json.dumps({"id": imported[0]})
        )
        _parse_develop(result, imported[0], name)
    except LightCraftCommandError:
        _discard_throwaway(throwaway, project_dir)
        raise
    except LightCraftFormatError as error:
        _discard_throwaway(throwaway, project_dir)
        raise BaseRecoveryError(f"首帧 {name} 的相机默认参数没有读出来：{error}") from error
    except BaseException:
        _discard_throwaway(throwaway, project_dir)
        raise
    _remove_throwaway(throwaway, project_dir)
    return result


def _discard_throwaway(throwaway: Path, project_dir: Path) -> None:
    """Clean up after a failure; a failure to clean up must not hide the first error."""
    try:
        _remove_throwaway(throwaway, project_dir)
    except LightCraftCommandError:
        pass


def ensure_base(
    project_dir: Path, first_frame: Path, *, runner: Callable[..., Any] = run
) -> dict[str, Any]:
    """Store the reset camera defaults of the first frame in base.json once (TR-R3, PRJ-R2).

    An existing base.json is returned untouched, with no LightCraft call. Raises
    `LightCraftNotConfigured` without writing when the CLI path is unset, and
    `LightCraftFormatError` for an unknown `develop.get` structure or a first frame that was
    not imported and is not a duplicate either. The UI's step 3 and `lapse run` call it before any
    keyframe is imported. When the import reports the first frame as a duplicate (it is already in
    the project library, ungraded or graded, and base.json is missing), the defaults are read
    through a throwaway library `lightcraft-base-tmp` in the project folder that is removed before
    base.json is written; the project library is only named in the detection import and keeps its
    entry and grading (`BaseRecoveryError` when that fails).
    """
    project_dir = Path(project_dir)
    if (project_dir / BASE_FILE).exists():
        return read_base(project_dir)
    config = lightcraft_config()
    if config.cli is None:
        raise LightCraftNotConfigured(config.status)
    library = project_dir / "lightcraft-library"
    make_dir(library, parents=True, exist_ok=True)
    set_autowrite_off(library, project_dir, runner=runner)
    first = import_frames(library, [first_frame], project_dir, runner=runner)
    if first.imported:
        result = _call(
            runner,
            config.cli,
            library,
            project_dir,
            "develop.get",
            json.dumps({"id": first.imported[0]}),
        )
        _parse_develop(result, first.imported[0], Path(first_frame).name)
    elif first.duplicates:
        result = _recover_defaults(project_dir, Path(first_frame), config.cli, runner)
    else:
        raise LightCraftFormatError(f"library.import: 首帧 {Path(first_frame).name} 已在图库中")
    _store_base(project_dir, result)
    return result
