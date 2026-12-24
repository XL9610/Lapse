"""The project folder: create, save, open and relocate footage (PRJ-R1 to PRJ-R4).

The model and its JSON codec live in `lapse.core.project`. Every write goes through
`lapse.guard` (PRJ-R5); `create`, `open_project` and `relocate_footage` call `guard.init` with
the footage folder before anything is written.

The project data defaults to `<footage>/.lapse` (`default_dir`). The folder and its sub-folders
are made only when something is first written into them: `create` writes `project.json` and
nothing else, and opening a folder with no `.lapse` writes nothing. A project folder that is
the footage's own `.lapse` stores no `footage` key and no absolute path of the photo folder
(`project.json` then survives renaming or moving the photo folder; `open_project` takes the
footage as the folder's parent, whatever the file says); any other project folder records the
footage path.
"""

import contextlib
import copy
import csv
import json
from collections.abc import Callable
from dataclasses import astuple, dataclass
from pathlib import Path
from typing import Any

from lapse import guard
from lapse.core.frames import list_arw
from lapse.core.project import Project, _encode, check_schema, from_dict, to_dict
from lapse.core.project_check import (
    WHOLE_FILE,
    InvalidItem,
    ProjectDamaged,
    check_data,
    safe_data,
    unreadable_item,
    value_text,
)
from lapse.core.workflow import Change, Status
from lapse.guard import (
    init,
    make_dir,
    make_project_dir,
    remove_tree,
    replace,
    run,
    write_bytes,
    write_text,
)
from lapse.i18n import t
from lapse.lightcraft import (
    BaseRecoveryError,
    LightCraftCommandError,
    LightCraftFormatError,
    LightCraftNotConfigured,
    PhotoNotImported,
    _call,
    _parse_develop,
    import_frames,
    lightcraft_config,
    set_autowrite_off,
)
from lapse.lock import lock
from lapse.sequence_cache import CACHE_FILE, cache_names, compare_cache

PROJECT_FILE = "project.json"
DAMAGED_FILE = "project.damaged.json"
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


@dataclass(frozen=True)
class _Inspection:
    data: dict[str, Any] | None  # None: the file is no JSON object, `items` has the one item for it
    items: list[InvalidItem]
    frame_names: list[str] | None
    first_keyframes: dict[str, Any]


def _frame_names(project_dir: Path, data: dict, footage: Path) -> list[str] | None:
    """The `file` column of `cache/frames.csv` when step 1 is DONE in ``data`` and the file is
    readable and has one row per photo of ``footage`` (step 1 writes it progressively, so a short
    file is not trusted), else None."""
    try:
        done = data["workflow"]["steps"]["1"]["status"] == Status.DONE.name
    except (KeyError, TypeError):
        return None
    if not done or not (project_dir / CACHE_FILE).is_file():
        return None
    try:
        names = cache_names(project_dir)
    except (OSError, ValueError, csv.Error):
        return None
    if not names or not all(isinstance(name, str) and name for name in names):
        return None
    try:
        photos = len(list_arw(footage))
    except OSError:
        return None
    return names if len(names) == photos else None


class _Object(dict):
    """A decoded JSON object that remembers the keys given twice and their first values."""

    first: dict[str, Any]


def _object(pairs: list[tuple[str, Any]]) -> _Object:
    result = _Object(pairs)
    firsts: dict[str, Any] = {}
    result.first = {}
    for key, value in pairs:
        if key not in firsts:
            firsts[key] = value
        else:
            result.first[key] = firsts[key]
    return result


def _plain(value: Any) -> Any:
    """``value`` with every `_Object` turned back into a plain dict."""
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def _parse(raw: bytes) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """The decoded project.json (one parse) and the keyframe names given twice with the raw
    first entry of each; None when it is no JSON object."""
    try:
        loaded = json.loads(raw, object_pairs_hook=_object)
    except (ValueError, RecursionError):
        return None
    if not isinstance(loaded, dict):
        return None
    keyframes = loaded.get("keyframes")
    if isinstance(keyframes, _Object) and set(keyframes) == {"$dict"}:
        keyframes = keyframes["$dict"]
    first = dict(keyframes.first) if isinstance(keyframes, _Object) else {}
    return _plain(loaded), first


def _inspect(project_dir: Path, raw: bytes) -> _Inspection:
    parsed = _parse(raw)
    if parsed is None:
        return _Inspection(None, [unreadable_item()], None, {})
    data, first = parsed
    check_schema(data)
    names = _frame_names(project_dir, data, _footage_of(project_dir, data))
    return _Inspection(data, check_data(data, names, duplicate_keyframes=list(first)), names, first)


def _read_bytes(project_dir: Path) -> bytes:
    return (project_dir / PROJECT_FILE).read_bytes()


def check_project(project_dir: Path) -> list[InvalidItem]:
    """The invalid items of project.json (PRJ-R11), `[]` when healthy. Reads only: no guard, no
    write. A missing file and schema problems raise as `read_project` does."""
    project_dir = Path(project_dir)
    return _inspect(project_dir, _read_bytes(project_dir)).items


def _footage_of(project_dir: Path, data: dict | None, given: Path | None = None) -> Path:
    """The photo folder of the project: always the parent for a photo folder's own `.lapse`
    (PRJ-R1), so a `footage` key that came with a copied folder cannot send Lapse elsewhere; else
    the stored one. ``given`` is for a file that cannot be read (``data`` None)."""
    resolved = project_dir.resolve()
    named = _fold(Path(resolved.name)) == _fold(Path(DATA_DIR))
    if data and "footage" in data and not (named and is_photo_folder(resolved.parent)):
        return Path(data["footage"])
    if named:
        return resolved.parent
    if data is None and given is not None:
        return given
    raise ValueError(t("project.no_footage", folder=project_dir))


def _safe_project(inspection: _Inspection, footage: Path) -> tuple[Project, dict[str, Any]]:
    """The project with each invalid item at its safe value, and the new values by key."""
    if inspection.data is None:
        return Project(footage=footage), {WHOLE_FILE: None}
    data, new = safe_data(
        inspection.data, inspection.items, inspection.frame_names, inspection.first_keyframes
    )
    return from_dict(_encode(data), footage), new


def read_project(project_dir: Path) -> Project:
    """Read project.json without touching the guard.

    The footage folder is that of `_footage_of`; a folder that is no `.lapse` and stores none is a
    `ValueError`. Invalid values and a file that is no JSON object (PRJ-R11) raise `ProjectDamaged`.
    """
    project_dir = Path(project_dir)
    inspection = _inspect(project_dir, _read_bytes(project_dir))
    if inspection.items:
        try:
            safe = _safe_project(inspection, _footage_of(project_dir, inspection.data))[0]
        except (ValueError, KeyError, TypeError):
            safe = None
        raise ProjectDamaged(inspection.items, project_dir, safe)
    return from_dict(inspection.data, _footage_of(project_dir, inspection.data))


@dataclass(frozen=True)
class RepairedItem:
    key: str
    name: str
    old: Any
    new: Any  # the safe value, None when the entry is removed
    text: str


@dataclass(frozen=True)
class RepairResult:
    changed: list[RepairedItem]
    damaged_path: Path | None


def _group_inputs(project: Project) -> dict[str, tuple[Change, Any]]:
    export, level, deflicker = project.export, project.level, project.deflicker
    return {
        "export": (Change.EXPORT_SETTINGS, astuple(export)),
        "level": (Change.LEVEL, (level.enabled, level.strength)),
        "deflicker": (Change.DEFLICKER_PARAMS, astuple(deflicker)),
        "clip_range": (Change.CLIP_RANGE, project.clip_range),
        "keyframes": (Change.KEYFRAMES, project.keyframes),
        "region": (Change.REGION, project.region),
    }


def repair_project(
    project_dir: Path, opener: str = "cli", footage: Path | None = None
) -> RepairResult:
    """Repair the invalid values of project.json (PRJ-R11); takes the project lock itself.

    Under the lock: with no invalid item nothing is written. Else the original bytes are saved as
    `project.damaged.json` (overwritten), each invalid item gets its safe value and the project is
    saved (PRJ-R3). The workflow inputs of the changed groups are set, so staleness follows WF-R2;
    no step result, cache or LightCraft library is touched. A file that is no JSON object becomes a
    new project; ``footage`` is its photo folder where a project folder outside it cannot say it.
    Raises `ProjectLocked` when another process holds the project (the caller must not hold the
    lock), and the errors `read_project` raises for a schema problem, writing nothing.
    """
    project_dir = Path(project_dir)
    stored = _inspect(project_dir, _read_bytes(project_dir)).data
    footage = _footage_of(project_dir, stored, footage)
    guard.init([footage])
    with lock(project_dir, opener):
        original = _read_bytes(project_dir)
        inspection = _inspect(project_dir, original)
        if not inspection.items:
            return RepairResult([], None)
        project, new = _safe_project(inspection, footage)
        groups = _group_inputs(project)
        for key in groups.keys() & {item.key.split(".")[0] for item in inspection.items}:
            change, value = groups[key]
            project.workflow.set_input(change, value)
        changed = []
        for item in inspection.items:
            now = new[item.key]
            shown = (
                t("project.repair_removed")
                if item.key.startswith("keyframes.") and now is None
                else value_text(now)
            )
            changed.append(
                RepairedItem(
                    item.key,
                    item.name,
                    item.value,
                    now,
                    t("project.repair_file")
                    if item.key == WHOLE_FILE
                    else t("project.repair_line", name=item.name, old=item.value_text, new=shown),
                )
            )
        damaged = project_dir / DAMAGED_FILE
        replace(write_bytes(project_dir / _TEMP_FILE, original), damaged)
        save(project_dir, project)
    return RepairResult(changed, damaged)


def open_project(project_dir: Path) -> OpenedProject:
    """Read project.json; a missing footage folder is reported, not refused (PRJ-R4)."""
    project = read_project(project_dir)
    init([project.footage])
    return OpenedProject(project, footage_missing=not project.footage.is_dir())


def relocate_footage(project_dir: Path, project: Project, new_footage: Path) -> Project:
    """Point ``project`` at ``new_footage``, save it and return the updated copy (PRJ-R4).

    Every photo the project has metered must be there with its name, size and time (SEQ-R12 item
    5), else `ValueError` and nothing is written. More photos are left to step 1's reconcile."""
    new_footage = Path(new_footage)
    if not new_footage.is_dir():
        raise FileNotFoundError(t("cli.error.not_folder", folder=new_footage))
    # raises for a cache that cannot be read; without one there is nothing to check with either
    if not cache_names(project_dir) and project.workflow.status(1) is Status.DONE:
        raise ValueError(t("project.no_photo_record", folder=new_footage))
    diff = compare_cache(project_dir, list_arw(new_footage))
    if diff.removed or diff.replaced:
        raise ValueError(
            t(
                "project.other_photos",
                folder=new_footage,
                removed=len(diff.removed),
                replaced=len(diff.replaced),
            )
        )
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
            raise LightCraftCommandError(t("project.library_not_removed", error=error)) from error


def _recover_defaults(
    project_dir: Path, first_frame: Path, cli: Path, runner: Callable[..., Any]
) -> dict[str, Any]:
    """Read the camera defaults of a first frame that is already in the project library.

    Through a throwaway library `<project>/lightcraft-base-tmp` that is removed again; the
    project library is not named in any call. The throwaway is removed first on every failure.
    Raises `LightCraftCommandError` unwrapped for a command that failed or answered not ok, or
    when the throwaway cannot be removed (temporary, a retry helps; nothing is stored then),
    `PhotoNotImported` unwrapped for a photo LightCraft cannot open,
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
            raise LightCraftFormatError(t("project.first_not_imported", name=name))
        result = _call(
            runner, cli, throwaway, project_dir, "develop.get", json.dumps({"id": imported[0]})
        )
        _parse_develop(result, imported[0], name)
    except (LightCraftCommandError, PhotoNotImported):
        _discard_throwaway(throwaway, project_dir)
        raise
    except LightCraftFormatError as error:
        _discard_throwaway(throwaway, project_dir)
        raise BaseRecoveryError(t("project.defaults_unread", name=name, error=error)) from error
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

    An existing base.json is returned untouched, with no LightCraft call; one that cannot be read
    (a power cut left it empty or full of zeros) counts as missing. Raises
    `LightCraftNotConfigured` without writing when the CLI path is unset, and
    `LightCraftFormatError` for an unknown `develop.get` structure or a first frame that was
    not imported and is not a duplicate either. The UI's step 3 and `lapse run` call it before any
    keyframe is imported, and `render.build_frames` reads the defaults through it. When the import
    reports the first frame as a duplicate (it is already in the project library, ungraded or
    graded, and base.json is missing), the defaults are read through a throwaway library
    `lightcraft-base-tmp` in the project folder that is removed before base.json is written; the
    project library is only named in the detection import and keeps its entry and grading
    (`BaseRecoveryError` when that fails).
    """
    project_dir = Path(project_dir)
    with contextlib.suppress(FileNotFoundError, ValueError):  # not there, or not JSON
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
        raise LightCraftFormatError(t("project.first_in_library", name=Path(first_frame).name))
    _store_base(project_dir, result)
    return result
