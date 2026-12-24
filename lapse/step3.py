"""Everything that must happen before LightCraft is used for step 3, in one place (spec 12 LC-R1,
LC-R16 items 1 and 4, LC-R17 item 2, LC-R18 items 2 and 3).

`prepare_step3` is called by `run_headless` (the read-back of step 3) and by the window's step 3
before it launches LightCraft, so both do the same, in the same order:

1. the LightCraft version (`read_info`; too old raises `LightCraftUnsupported`, nothing else runs);
2. the key frame library is free (`catalog.query`; open in another program raises
   `LibraryBusyError`);
3. the key frames of an older library are backed up, migrated and checked (`lapse.lc_migrate`);
4. the camera defaults `base.json` (made again after a version or lens change, the old one kept if
   that fails);
5. the fixed camera profile is present, or made (`lapse.fixed_look.prepare_look`), unless switched
   off;
6. the key frames whose profile was changed in LightCraft are listed, and `after_import` is what
   `edit_in_lightcraft` calls to put the profile on the newly imported key frames.

It returns `Step3Prep`; `Step3Prep.result` has codes and data for a display, no text but
`warning`/`notes` that come from the version check and the profile generation. A failure raises the
error of the step with its text and LightCraft is not launched. A library that does not exist yet
is made by `ensure_base` and has nothing to migrate.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lapse import guard
from lapse.core.project import LightCraftRecord, Project
from lapse.fixed_look import (
    PreparedLook,
    ensure_profiles,
    keyframe_applier,
    overridden,
    prepare_look,
)
from lapse.guard import PathArg, delete, make_dir, move
from lapse.lc_migrate import Migration, migrate_keyframe_library
from lapse.lc_version import lightcraft_staleness
from lapse.lightcraft import (
    KEYFRAME_LIBRARY,
    UNKNOWN_VERSION,
    Grading,
    LightCraftNotConfigured,
    LightCraftUnsupported,
    catalog_names,
    check_version,
    lens_database_status,
    lightcraft_config,
    read_back,
)
from lapse.project import BASE_FILE, ensure_base, read_base, read_project, save
from lapse.sequence_cache import name_key


@dataclass(frozen=True)
class LightCraftInfo:
    """What LightCraft says about itself: `code` is "ok", "newer", "unreadable" or "unsupported"
    (older than expected); `message` is the text of `check_version` ("" for ok); `lenses` is the
    lens database's count (None when not asked, or while it is being downloaded)."""

    code: str
    version: str | None
    message: str
    lenses: int | None
    downloading: bool


def read_info(cwd: PathArg, runner: Callable[..., Any] = guard.run) -> LightCraftInfo | None:
    """The version (LC-R1) and the lens count (LC-R16 item 1) of the configured LightCraft, None
    when its path is not configured. The lens database is asked only when the version was read and
    is not too old."""
    check = check_version(cwd, runner=runner)
    if check.kind == "not_configured":
        return None
    lenses, downloading = None, False
    if check.kind != "unsupported" and check.version is not None:
        lens = lens_database_status(cwd, runner=runner)
        if lens is not None:
            downloading = lens.downloading
            lenses = None if lens.downloading else lens.lenses
    return LightCraftInfo(check.kind, check.version, check.message, lenses, downloading)


@dataclass(frozen=True)
class Step3Result:
    """What step 3's preparation did, as codes and data for a window or a summary."""

    version_state: str  # "ok", "newer" or "unreadable" ("unsupported" raises)
    version: str | None
    warning: str | None  # the text of the version check for "newer" and "unreadable"
    lenses: int | None
    lens_database_downloading: bool
    library_migrated: tuple[str, ...]  # key frame file names
    backup: Path | None  # the backup made by this call, None when no migration ran
    base_rebuilt: bool
    look: dict[str, Any] | None  # `{"changed", "profiles"}` as the run result; None when off
    look_generated: bool
    look_overridden: tuple[str, ...]
    notes: tuple[str, ...]  # lines of the profile generation to show


@dataclass
class Step3Prep:
    result: Step3Result
    info: LightCraftInfo
    library: Path
    graded: list[str]  # the in-range key frames that are in the library
    gradings: Mapping[str, Grading]  # their `develop.get`, after the migration
    migration: Migration | None
    base: dict[str, Any]
    catalog: Mapping[str, bool]  # `name_key` of each photo in the library -> whether it has a star
    old_base: dict[str, Any] | None  # the camera defaults a rebuild replaced, else None
    look: PreparedLook | None
    after_import: Callable[[Any], None] | None  # for `edit_in_lightcraft`


def record_step3(project: Project, prep: Step3Prep, *, read_back: bool) -> None:
    """Record in `project.lightcraft` what the preparation found (LC-R16 items 1 and 4); the caller
    saves. With ``read_back`` (the run's step 3, which reads the key frames back) the version and
    the lens count are recorded too; without it (the window's step 3, which only prepares) only the
    verification is: the key frame library, checked under this version, has `process` and `scale`
    as the fresh import has them. The version stays as the last read-back left it, so a version
    change is still seen by `lightcraft_staleness`, and a project without a record gets none."""
    info, old = prep.info, project.lightcraft
    version = info.version or UNKNOWN_VERSION
    if old is None and not read_back:
        return
    verified_before = old is not None and old.verified == version
    process = old.process if old is not None and verified_before else None
    scale = old.scale if old is not None and verified_before else None
    verified = version if process is not None else None
    if prep.migration is not None and prep.migration.verified:  # the check passed (or was not due)
        process, verified, scale = prep.migration.process, version, prep.migration.scale
    if read_back:
        lenses = None if old is None else old.lenses
        lenses = info.lenses if info.lenses is not None else lenses
        project.lightcraft = LightCraftRecord(version, lenses, process, verified, scale)
    elif old is not None:
        project.lightcraft = LightCraftRecord(old.version, old.lenses, process, verified, scale)


def record_in_project(project_dir: Path, prep: Step3Prep) -> None:
    """The window's step 3: `record_step3` into the saved project (the verification only); a
    folder with no project file yet records nothing."""
    try:
        project = read_project(project_dir)
    except FileNotFoundError:
        return
    before = project.lightcraft
    record_step3(project, prep, read_back=False)
    if project.lightcraft != before:
        save(project_dir, project)


def restore_base(folder: Path) -> None:
    """A `base.json.before` that a killed run left (`rebuilt_base`): the old file comes back when
    there is no `base.json`; when the new one was made it is whole (written by a rename) and the
    old one goes."""
    aside = folder / (BASE_FILE + ".before")
    if aside.exists():
        if (folder / BASE_FILE).exists():
            delete(aside)
        else:
            move(aside, folder / BASE_FILE)


def rebuilt_base(folder: Path, make: Callable[[], dict]) -> dict:
    """The camera defaults made by another LightCraft version or lens database are made again by
    ``make``. The old `base.json` is put aside and comes back when the new one cannot be made."""
    base, aside = folder / BASE_FILE, folder / (BASE_FILE + ".before")
    if not base.exists():
        return make()
    move(base, aside)
    try:
        result = make()
    except BaseException:
        if base.exists():
            delete(base)
        move(aside, base)
        raise
    delete(aside)
    return result


def prepare_step3(
    project_dir: Path,
    footage: Path,
    *,
    names: Sequence[str],
    models: Sequence[str | None],
    first: int,
    last: int,
    keyframes: Sequence[str],
    fixed_look: bool = True,
    rebuild_look: bool = False,
    info: LightCraftInfo | None = None,
    runner: Callable[..., Any] = guard.run,
    cancelled: Callable[[], bool] = lambda: False,
    phase: Callable[[str, int, int | None], None] | None = None,
    read_runner: Callable[..., Any] | None = None,
    on_graded: Callable[[int], None] | None = None,
) -> Step3Prep:
    """Do 1 to 6 of the module text. ``names`` and ``models`` are the file name and camera model of
    every frame of the sequence by position, ``first`` and ``last`` the clip range, ``keyframes``
    the file names of the key frames inside it. ``phase(name, done, total)`` gets `migrate`
    (`(0, None)`, when the migration commands are about to run) and `look` (the generation of the
    profile); ``info`` is a `read_info` already made. ``read_runner`` (default ``runner``) is used
    for the calls that read the key frames' grading and ``on_graded(count)`` says how many that
    will be (a window counts them for its progress). Raises `LightCraftNotConfigured`,
    `LightCraftUnsupported`, `LibraryBusyError`, `LibraryMigrationError`, `LookError` or the errors
    of the LightCraft calls."""
    config = lightcraft_config()
    if config.cli is None:
        raise LightCraftNotConfigured(config.status)
    info = info or read_info(project_dir, runner)
    assert info is not None
    if info.code == "unsupported":
        raise LightCraftUnsupported(info.message)
    version = info.version or UNKNOWN_VERSION
    library = project_dir / KEYFRAME_LIBRARY
    record = None
    try:
        record = read_project(project_dir).lightcraft
    except FileNotFoundError:
        pass
    verified = record is not None and record.verified == version
    migration: Migration | None = None
    gradings: dict[str, Grading] = {}
    make_dir(library, parents=True, exist_ok=True)
    in_library = catalog_names(library, project_dir, runner=runner)  # free, or "already open"
    graded = [name for name in keyframes if name_key(name) in in_library]
    reader = read_runner or runner
    if on_graded is not None:
        on_graded(len(graded))
    if graded:
        migration = migrate_keyframe_library(
            project_dir,
            library,
            footage,
            graded,
            version=version,
            verified_process=record.process if verified and record is not None else None,
            verified_scale=record.scale if verified and record is not None else None,
            runner=reader,
            on_migrate=phase and (lambda: phase("migrate", 0, None)),
        )
        gradings = dict(migration.gradings)
    stale = lightcraft_staleness(project_dir, info.version, info.lenses)
    base_exists = (project_dir / BASE_FILE).exists()
    rebuilding = stale.stale and base_exists

    def make() -> dict:
        return ensure_base(project_dir, footage / names[0], runner=runner)

    old_base = read_base(project_dir) if rebuilding else None
    base = rebuilt_base(project_dir, make) if rebuilding else make()
    catalog = in_library
    if rebuilding or not base_exists:  # `ensure_base` imported the first frame: read it back too
        now = catalog = catalog_names(library, project_dir, runner=runner)
        more = [n for n in keyframes if name_key(n) in now and n not in graded]
        if more:
            gradings.update(read_back(library, more, project_dir, runner=reader).gradings)
            graded = [n for n in keyframes if n in graded or n in more]
    prepared: PreparedLook | None = None
    if fixed_look:
        prepared = prepare_look(
            project_dir,
            footage,
            names,
            models,
            first,
            last,
            version=version,
            runner=runner,
            cancelled=cancelled,
            progress=phase and (lambda done, total: phase("look", done, total)),
            rebuild=rebuild_look,
        )
    lost: list[str] = []
    reapply: list[str] = []
    if prepared is not None and graded:
        by_key = {name_key(file): model for file, model in prepared.look.models.items()}
        wanted = {by_key[name_key(n)]: prepared.look.files[by_key[name_key(n)]] for n in graded}
        ids = ensure_profiles(runner, config.cli, library, project_dir, wanted, cancelled)
        expected = {n: ids[by_key[name_key(n)]] for n in graded}
        got = {n: gradings[n].result["profile"].get("id") for n in graded}
        reapply = overridden(got, expected)
        # only a key frame that was opened in step 3 (it has a star) can have lost the profile
        # (Reset, a changed profile); the first frame `ensure_base` imported never had one
        lost = [n for n in reapply if catalog.get(name_key(n))]
    after = None
    if prepared is not None:
        after = keyframe_applier(runner, library, project_dir, prepared.look, reapply=reapply)
    warning = info.message if info.code in ("newer", "unreadable") else None
    result = Step3Result(
        version_state=info.code,
        version=info.version,
        warning=warning,
        lenses=info.lenses,
        lens_database_downloading=info.downloading,
        library_migrated=tuple(migration.migrated) if migration else (),
        backup=migration.backup if migration else None,
        base_rebuilt=rebuilding,
        look=None
        if prepared is None
        else {
            "changed": False,
            "profiles": [
                {"model": p.model, "source": p.source, "file": p.file}
                for p in prepared.record.profiles
            ],
        },
        look_generated=bool(prepared and prepared.generated),
        look_overridden=tuple(lost),
        notes=tuple(prepared.lines) if prepared else (),
    )
    return Step3Prep(
        result, info, library, graded, gradings, migration, base, catalog, old_base, prepared, after
    )


__all__ = [
    "LightCraftInfo",
    "Step3Prep",
    "Step3Result",
    "prepare_step3",
    "read_info",
    "record_in_project",
    "record_step3",
    "rebuilt_base",
    "restore_base",
]
