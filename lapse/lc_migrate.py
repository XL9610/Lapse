"""Migrate the key frames of an older LightCraft library to the current version (spec 12 LC-R16
item 4).

A library made by an older LightCraft opens in the current one, but the photos already in it keep
their old white balance scale and `process` (spec 12 §1.2). `migrate_keyframe_library` is called
before step 3 launches LightCraft and before step 4's read-back (a UI session calls it too). It
backs the whole library up to `<project>/lightcraft-library.before-<version>/` (`-2`, `-3` when
the name is taken: every migration makes its own, none is overwritten), then runs
`photo.reload`, the white balance commands and `develop.updateProcess` in one `run --script`
call in that order, and checks every key frame again, as-shot ones against a fresh temporary
library `<project>/lightcraft-migrate-tmp`. The script file, the temporary library and the backup
are written through `lapse.guard`; a failed check raises `LibraryMigrationError` naming the key
frame and the backup, and nothing is read back.

The pure parts are `needs_migration`, `migration_script` and `check_migrated`.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lapse import guard
from lapse.guard import PathArg, delete, make_dir, move, remove_tree, write_bytes, write_text
from lapse.lightcraft import (
    VERSION_CHARS,
    Grading,
    LightCraftFormatError,
    _call,
    _parse_catalog,
    _parse_develop,
    check_library_busy,
    import_frames,
    lightcraft_config,
    read_back,
    set_autowrite_off,
)
from lapse.sequence_cache import name_key

LC_MIGRATION_COMMAND_FAILED = (
    "关键帧资料库迁移：命令 {command} 没有成功。迁移前的资料库备份在 {backup}，没有继续读回。"
)
LC_MIGRATION_SCRIPT_FAILED = (
    "关键帧资料库迁移：迁移脚本没有正常结束或输出读不懂。迁移前的资料库备份在 {backup}，"
    "没有继续读回。"
)
LC_MIGRATION_LINK_FOUND = (
    "关键帧资料库里有符号链接或 junction（{path}），备份不跟随它们，迁移没有进行。"
)
LC_MIGRATION_BACKUP_NAMES_TAKEN = (
    "迁移前的备份名字 {name} 到 {last} 都已经被占用，迁移没有进行。请先整理项目文件夹里的旧备份。"
)
LC_MIGRATION_BAD_VERSION = (
    "LightCraft 的版本号 {version} 里有不能用在文件夹名里的字符，迁移没有进行。"
)
LC_MIGRATION_SCALE_WRONG = (
    "关键帧 {file} 迁移后白平衡的 scale 不是 kelvin。迁移前的资料库备份在 {backup}，没有继续读回。"
)
LC_MIGRATION_PROCESS_WRONG = (
    "关键帧 {file} 迁移后 process 不是 {expected}。迁移前的资料库备份在 {backup}，没有继续读回。"
)
LC_MIGRATION_WB_WRONG = (
    "关键帧 {file} 迁移后原相机白平衡的色温和色调和新导入的不同。迁移前的资料库备份在 "
    "{backup}，没有继续读回。"
)

LC_MIGRATION_SCALE_WRONG_NO_BACKUP = "关键帧 {file} 白平衡的 scale 不是 kelvin，没有继续读回。"
LC_MIGRATION_PROCESS_WRONG_NO_BACKUP = "关键帧 {file} 的 process 不是 {expected}，没有继续读回。"
LC_MIGRATION_WB_WRONG_NO_BACKUP = (
    "关键帧 {file} 原相机白平衡的色温和色调和新导入的不同，没有继续读回。"
)
LC_MIGRATION_PROBE_FAILED = (
    "关键帧 {file} 没有导入临时图库，读不出新版本导入的照片是什么样，没有继续读回。"
)

SCRIPT_FILE = "lightcraft-migrate-script.jsonl"
TEMP_LIBRARY = "lightcraft-migrate-tmp"


class LibraryMigrationError(LightCraftFormatError):
    """A migration command failed or a key frame is wrong after it (`backup` is where the library
    was copied before)."""


@dataclass(frozen=True)
class Migration:
    migrated: tuple[str, ...]  # file names of the key frames that were migrated
    backup: Path | None  # None when nothing needed migrating
    gradings: dict[str, Grading]  # the key frames' `develop.get` now (after the migration)
    process: int | None = None  # `process` of a fresh import by this LightCraft; None: no frames
    verified: bool = False  # the check passed: the caller records "verified under this version"
    scale: str | None = None  # "kelvin", or "" (none) as the fresh import has it: recorded too


def needs_migration(result: Mapping[str, Any], fresh: Grading) -> bool:
    """A key frame whose `develop.get` differs from the same photo newly imported into a fresh
    library by the running LightCraft (``fresh``; nothing is fixed in the code): another `process`,
    or a white balance scale that is not the fresh one (the fresh photo has `scale: kelvin` and the
    key frame none: half migrated; neither has one: a camera that stays relative, nothing to do)."""
    return (
        result["process"] != fresh.result["process"] or result["wb"].get("scale") != fresh.wb.scale
    )


def _backup_names(project_dir: PathArg, version: str) -> list[Path]:
    """`before-<version>`, `before-<version>-2`, `-3` ... in the order they are made."""
    if not VERSION_CHARS.fullmatch(version):
        raise LibraryMigrationError(LC_MIGRATION_BAD_VERSION.format(version=version))
    base = Path(project_dir) / f"lightcraft-library.before-{version}"
    return [base] + [base.with_name(f"{base.name}-{n}") for n in range(2, 1000)]


def new_backup_folder(project_dir: PathArg, version: str) -> Path:
    """The first name not taken: an earlier backup is never overwritten (LC-R16 item 4)."""
    names = _backup_names(project_dir, version)
    for path in names:
        if not (path.exists() or path.is_symlink()):
            return path
    raise LibraryMigrationError(
        LC_MIGRATION_BACKUP_NAMES_TAKEN.format(name=names[0].name, last=names[-1].name)
    )


def latest_backup(project_dir: PathArg, version: str) -> Path | None:
    """The newest backup under ``version`` (the one a check that fails later points to), None when
    no backup was ever made."""
    made = [path for path in _backup_names(project_dir, version) if path.exists()]
    return made[-1] if made else None


def migration_script(
    entries: Sequence[tuple[int, Mapping[str, Any]]],
    needing: Sequence[int],
    old_process: Sequence[int],
) -> list[dict[str, Any]]:
    """The commands in the order LC-R16 item 4 gives; ``entries`` are the (id, develop.get result)
    of all key frames in the library, ``needing`` the ids that need the migration and
    ``old_process`` those among them whose `process` is old. A key frame that needs it and has no
    `scale` gets `develop.wb` (as shot) or `develop.adjust` of `wb.temp` by 0 (custom);
    `develop.updateProcess` names the old ones (left out when there is none)."""
    commands: list[dict[str, Any]] = [
        {"command": "photo.reload", "params": {"ids": [i for i, _ in entries], "wait": True}}
    ]
    for photo_id, result in entries:
        wb = result["wb"]
        if photo_id not in needing or "scale" in wb:
            continue
        commands.append({"command": "library.select", "params": {"ids": [photo_id]}})
        if wb["mode"] == "asShot":
            commands.append({"command": "develop.wb", "params": {"mode": "asShot"}})
        else:
            commands.append(
                {"command": "develop.adjust", "params": {"control": "wb.temp", "delta": 0}}
            )
    if old_process:
        commands.append({"command": "develop.updateProcess", "params": {"ids": list(old_process)}})
    return commands


def check_migrated(grading: Grading, fresh: Grading, fresh_process: int) -> str | None:
    """The first thing wrong with a migrated key frame: "scale", "process" or "wb", else None.

    ``fresh`` is the same photo imported into a new library: the white balance scale must be the
    one it has (`kelvin`, or none for a camera that stays relative: no `scale` is only right when
    the fresh photo has none either), and an as-shot key frame must have its temp and tint."""
    wb = grading.wb
    if wb.scale != fresh.wb.scale:
        return "scale"
    if grading.result["process"] != fresh_process:
        return "process"
    if wb.mode == "asShot" and (wb.temp, wb.tint) != (fresh.wb.temp, fresh.wb.tint):
        return "wb"
    return None


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _copy_tree(source: Path, target: Path) -> None:
    """Copy ``source`` below ``target`` through the guard; a symlink or junction fails."""
    if _is_link(source):
        raise LibraryMigrationError(LC_MIGRATION_LINK_FOUND.format(path=source))
    make_dir(target, parents=True, exist_ok=True)
    for entry in sorted(source.iterdir()):
        if _is_link(entry):
            raise LibraryMigrationError(LC_MIGRATION_LINK_FOUND.format(path=entry))
        if entry.is_dir():
            _copy_tree(entry, target / entry.name)
        else:
            write_bytes(target / entry.name, entry.read_bytes())


def make_backup(library: Path, project_dir: Path, backup: Path) -> None:
    """Copy the whole library to ``backup`` (a name that is free): written under a temporary name
    first and renamed when complete, so the folder under the final name is always whole. A
    temporary folder left by an earlier stop is removed and made again."""
    partial = backup.with_name(backup.name + ".partial")
    if partial.exists() or partial.is_symlink():
        remove_tree(partial, project_dir)
    _copy_tree(library, partial)
    move(partial, backup)


def _run_script(
    commands: list[dict[str, Any]],
    library: PathArg,
    project_dir: Path,
    backup: Path,
    runner: Callable[..., Any],
) -> None:
    cli = lightcraft_config().cli
    script = project_dir / SCRIPT_FILE
    text = "\n".join(json.dumps(c, ensure_ascii=False) for c in commands) + "\n"
    write_text(script, text)
    try:
        done = runner(
            [cli, "run", "--library", library, "--script", script],
            outputs=[library],
            cwd=project_dir,
        )
    finally:
        if script.exists():
            delete(script)
    check_library_busy(done, library)
    if done.returncode != 0:
        raise LibraryMigrationError(LC_MIGRATION_SCRIPT_FAILED.format(backup=backup))
    try:
        lines = [
            json.loads(ln)
            for ln in done.stdout.decode("utf-8", errors="replace").splitlines()
            if ln.strip().startswith("{")
        ]
    except ValueError as error:
        raise LibraryMigrationError(LC_MIGRATION_SCRIPT_FAILED.format(backup=backup)) from error
    for index, command in enumerate(commands):
        reply = lines[index] if index < len(lines) else None
        if not isinstance(reply, dict) or reply.get("ok") is not True:
            raise LibraryMigrationError(
                LC_MIGRATION_COMMAND_FAILED.format(command=command["command"], backup=backup)
            )


def _probe(
    project_dir: Path, footage: Path, names: Sequence[str], runner: Callable[..., Any]
) -> dict[str, Grading]:
    """The names imported into a new library inside the project folder and read; removed again.
    This is how a photo looks when this LightCraft imports it (`process`, as-shot white balance)."""
    cli = lightcraft_config().cli
    temp = project_dir / TEMP_LIBRARY
    if temp.exists():
        remove_tree(temp, project_dir)
    try:
        make_dir(temp)
        set_autowrite_off(temp, project_dir, runner=runner)
        import_frames(temp, [footage / name for name in names], project_dir, runner=runner)
        catalog = _parse_catalog(_call(runner, cli, temp, project_dir, "catalog.query"))
        ids = {name_key(name): photo_id for photo_id, name in catalog}
        for name in names:
            if name_key(name) not in ids:
                raise LibraryMigrationError(LC_MIGRATION_PROBE_FAILED.format(file=name))
        ids = {name: ids[name_key(name)] for name in names}
        return {
            name: _parse_develop(
                _call(runner, cli, temp, project_dir, "develop.get", json.dumps({"id": ids[name]})),
                ids[name],
                name,
            )
            for name in names
        }
    finally:
        if temp.exists():
            remove_tree(temp, project_dir)


def migrate_keyframe_library(
    project_dir: PathArg,
    library: PathArg,
    footage: PathArg,
    names: Sequence[str],
    *,
    version: str,
    verified_process: int | None = None,
    verified_scale: str | None = None,
    runner: Callable[..., Any] = guard.run,
    on_migrate: Callable[[], None] | None = None,
) -> Migration:
    """Migrate the key frames ``names`` of ``library`` when one of them is old, and check them
    (LC-R16 item 4). The caller records "verified under ``version``" only when this returns.

    A key frame is old when its `process` is not that of a photo freshly imported by the running
    LightCraft, read by importing the key frames into a temporary library. The check (every key
    frame has `scale` `kelvin` when it has one, the fresh `process`, and an as-shot white balance
    equal to the fresh import's) is done whenever the library is not yet verified under
    ``version``, whether or not a migration command was needed. ``verified_process`` is the
    `process` recorded when it was verified under this version (None otherwise): when every key
    frame still has it, nothing but the read of the grading is called, which is returned in
    `Migration.gradings` for the read-back to use. Raises `LibraryMigrationError` (backup
    location in the message) or the errors of `read_back`.
    """
    project_dir = Path(project_dir)
    if lightcraft_config().cli is None or not names:
        return Migration((), None, {})
    before = read_back(library, list(names), project_dir, runner=runner).gradings
    if (
        verified_process is not None
        and verified_scale is not None
        and all(
            g.result["process"] == verified_process and (g.wb.scale or "") == verified_scale
            for g in before.values()
        )
    ):  # every key frame is as the library was when it was verified: no fresh import needed
        return Migration((), None, before, verified_process, True, verified_scale)
    fresh = _probe(project_dir, Path(footage), list(names), runner)
    fresh_process = fresh[names[0]].result["process"]
    fresh_scale = fresh[names[0]].wb.scale or ""
    old = [name for name in names if needs_migration(before[name].result, fresh[name])]
    after = before
    backup = latest_backup(project_dir, version)  # what a failed check points to
    if old:
        backup = new_backup_folder(project_dir, version)  # this call's own backup
        make_backup(Path(library), project_dir, backup)
        if on_migrate is not None:  # the migration commands are about to run
            on_migrate()
        entries = [(before[name].id, before[name].result) for name in names]
        needing = [before[name].id for name in old]
        old_process = [
            before[name].id
            for name in old
            if before[name].result["process"] != fresh[name].result["process"]
        ]
        script = migration_script(entries, needing, old_process)
        _run_script(script, library, project_dir, backup, runner)
        after = read_back(library, list(names), project_dir, runner=runner).gradings
    problems = {
        "scale": LC_MIGRATION_SCALE_WRONG,
        "process": LC_MIGRATION_PROCESS_WRONG,
        "wb": LC_MIGRATION_WB_WRONG,
    }
    if backup is None:  # no migration ever ran here: there is no backup to name
        problems = {
            "scale": LC_MIGRATION_SCALE_WRONG_NO_BACKUP,
            "process": LC_MIGRATION_PROCESS_WRONG_NO_BACKUP,
            "wb": LC_MIGRATION_WB_WRONG_NO_BACKUP,
        }
    for name in names:
        wrong = check_migrated(after[name], fresh[name], fresh_process)
        if wrong:
            raise LibraryMigrationError(
                problems[wrong].format(file=name, backup=backup, expected=fresh_process)
            )
    return Migration(tuple(old), backup if old else None, after, fresh_process, True, fresh_scale)
