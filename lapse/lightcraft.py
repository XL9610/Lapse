"""LightCraft paths and version check (spec 12 LC-R1, LC-R2).

The paths come from `LAPSE_LIGHTCRAFT_CLI` and `LAPSE_LIGHTCRAFT_APP` or the user's settings
(`lapse.env.setting`); one that is not set is reported as "未配置" with its name (LC-R2), never
as an error. `find_lightcraft` looks where LightCraft's installer puts it; what it finds is only a
proposal until the user confirms it on the settings page. `check_version` runs
`lightcraft-cli --version` through `lapse.guard` and returns ok, warning, unsupported or not
configured as data (LC-R1): a newer version or a CLI that can't be run gives a warning and Lapse
carries on; an older version is "unsupported" (the LightCraft steps are unavailable, as when not
configured). `lens_database_status` reads `lens.databaseStatus` (LC-R16); `lapse.lc_version` and
`lapse.lc_migrate` do the rest of LC-R16.

Read-back (LC-R5, LC-R8): `read_back` finds each keyframe's photo id by `fileName` through
`catalog.query` (file names meet by `sequence_cache.name_key`, SEQ-R12), then reads its grading
with `develop.get {"id": N}`. Only known JSON structures are accepted;
anything else raises `LightCraftFormatError` naming the command and the field.
`compare_read_backs` reports which keyframes and parameters changed between two read-backs.

Import (LC-R10 to LC-R12): `set_autowrite_off` turns off XMP write-back for a new library and
refuses it unless the read-back confirms `false`. `import_frames` runs `library.import` (add
mode), then one `develop.reset` on the `imported` ids only, which drops any XMP the import read.
Footage folders are only listed for `.xmp` files; no sidecar-writing command is ever called.

Rating (LC-R13): `rate_keyframes` gives the in-range keyframes (`imported` and `duplicates`) 4 stars
with one `photo.rate`, and every other library photo 0 stars (found by `catalog.query`); it is
library-only, no XMP, no `develop.reset`.

Edit in LightCraft (LC-R4): `edit_in_lightcraft` confirms autowrite off, imports the in-range
keyframes in add mode, rates them (a rating failure is returned as `rating_error`, LightCraft
still opens), then launches `lightcraft.exe --library <library> <files>` through
`guard.run`, which blocks until LightCraft is closed.

As-shot white balance (LC-R6): the read-back's `wb.temp` and `wb.tint` of an "asShot" keyframe
are its effective values, `wb.scale` kept; nothing is solved or rendered (see `lapse.render`).
"""

import json
import os
import re
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from lapse import guard
from lapse.env import setting
from lapse.guard import PathArg
from lapse.i18n import t, tn
from lapse.sequence_cache import name_key

CLI_VAR = "LAPSE_LIGHTCRAFT_CLI"
APP_VAR = "LAPSE_LIGHTCRAFT_APP"
EXPECTED_VERSION = "0.23.0"
UNKNOWN_VERSION = "unknown"  # recorded in project.json when `--version` could not be read
DOWNLOAD_PAGE = (
    f"https://github.com/storytold/lightcraft/releases/tag/v{EXPECTED_VERSION}"  # the supported one
)
_SUFFIX = ".exe" if sys.platform == "win32" else ""
PROGRAM_NAMES = ("lightcraft-cli" + _SUFFIX, "lightcraft" + _SUFFIX)  # command line, window

KEYFRAME_LIBRARY = "lightcraft-library"  # the folder name of the key frame library (LC-R18)

_ALREADY_OPEN = re.compile(r"already open in (.+?)\.? Close it there first", re.S)
_VERSION_LINE = re.compile(r"lightcraft-cli\s+(\S+)")
VERSION_CHARS = re.compile(r"[0-9A-Za-z.+-]+")  # a version may only have these (it names a folder)
_NUMERIC_VERSION = re.compile(r"\d+(?:\.\d+)*")


@dataclass(frozen=True)
class LightCraftConfig:
    cli: Path | None
    app: Path | None
    missing: tuple[str, ...]

    @property
    def configured(self) -> bool:
        return not self.missing

    @property
    def status(self) -> str:
        if self.missing:
            return t("lc.not_configured", missing=t("lc.list_sep").join(self.missing))
        return t("lc.configured")


class LightCraftFormatError(ValueError):
    """LightCraft output that is not a known structure (LC-R8) or a failed command."""


class PhotoNotImported(LightCraftFormatError):
    """LightCraft cannot open a photo (an empty or cut file); the message names it."""


class LightCraftCommandError(LightCraftFormatError):
    """A LightCraft command exited non-zero or answered `ok` false, or the temporary library of
    `ensure_base`'s recovery could not be removed: a re-run may work (the program may be open)."""


class LibraryBusyError(LightCraftCommandError):
    """The library is open in another process (LC-R18 item 5); never retried, never bypassed."""


class BaseRecoveryError(LightCraftFormatError):
    """The camera defaults of a first frame already in the project library could not be read
    through the temporary library; the stored grading cannot be kept and re-running won't help."""


@dataclass(frozen=True)
class VersionCheck:
    state: str  # "ok", "warning", "unsupported" (older than expected) or "not_configured"
    version: str | None
    message: str
    kind: str = (
        ""  # "ok", "newer", "unreadable", "unsupported" or "not_configured" (a code, no text)
    )


def lightcraft_config() -> LightCraftConfig:
    """The LightCraft paths (`lapse.env.setting`), read on every call. Never raises."""
    cli, app = setting(CLI_VAR)[0], setting(APP_VAR)[0]
    missing = tuple(name for name, value in ((CLI_VAR, cli), (APP_VAR, app)) if not value)
    return LightCraftConfig(
        cli=Path(cli) if cli else None, app=Path(app) if app else None, missing=missing
    )


def programs_in(folder: PathArg) -> tuple[Path, Path] | None:
    """The command-line and the window program in `folder`, or None unless both are there."""
    cli, app = (Path(folder) / name for name in PROGRAM_NAMES)
    return (cli, app) if os.path.isfile(cli) and os.path.isfile(app) else None


def _registry_folders() -> Iterator[Path]:
    """The folders LightCraft's installer writes to the registry, this user's first. Read only.

    Its entry in the list of installed programs has no `InstallLocation` (0.21.1 and 0.23.0), so
    that list is not read.
    """
    if sys.platform != "win32":
        return
    import winreg

    app_paths = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{PROGRAM_NAMES[1]}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for key, name in ((r"Software\LightCraft", "InstallFolder"), (app_paths, "")):
            try:
                with winreg.OpenKey(root, key) as handle:
                    value = str(winreg.QueryValueEx(handle, name)[0]).strip().strip('"')
            except OSError:
                continue
            if value:
                yield Path(value) if name else Path(value).parent


def _install_folders() -> Iterator[Path]:
    """Where LightCraft may be: the registry, the installer's default folders, PATH. No disk is
    searched."""
    yield from _registry_folders()
    for var, inner in (("LOCALAPPDATA", "Programs/ArtCraft"), ("ProgramFiles", "ArtCraft")):
        if os.environ.get(var):
            yield Path(os.environ[var]) / inner / "LightCraft"
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if entry.strip('" '):
            yield Path(entry.strip('" '))


def find_lightcraft(*first: Path) -> tuple[Path, Path] | None:
    """The two programs in the first folder that has both: `first`, then `_install_folders`."""
    folders = (*first, *_install_folders())
    return next((pair for folder in folders if (pair := programs_in(folder))), None)


def lens_count(cli: PathArg, cwd: PathArg, *, runner: Callable[..., Any] = guard.run) -> int | None:
    """How many lenses LightCraft's lens database holds (0: not installed, so no lens correction),
    or None when it can't be read."""
    try:
        result = runner([cli, "run", "--demo", "lens.databaseStatus"], outputs=[], cwd=cwd)
        lenses = json.loads(result.stdout.decode("utf-8").splitlines()[-1])["result"]["lenses"]
    except (OSError, guard.RunCancelled, ValueError, LookupError, TypeError):
        return None
    return lenses if type(lenses) is int else None


def _warning(reason: str, version: str | None) -> VersionCheck:
    found = t("lc.version_found", version=version) if version is not None else ""
    return VersionCheck(
        "warning",
        version,
        t("lc.version_warning", reason=reason, found=found, expected=EXPECTED_VERSION),
        "unreadable",
    )


def parse_version(text: str) -> tuple[int, ...] | None:
    """The numeric part of a dotted version (`0.24.0-beta.1` gives (0, 24, 0)), else None."""
    match = _NUMERIC_VERSION.match(text)
    return tuple(int(part) for part in match.group(0).split(".")) if match else None


def compare_versions(version: str, other: str) -> int:
    """-1, 0 or 1: `version` against `other`, segment by segment as numbers (LC-R1).

    A missing segment counts as 0. Raises `ValueError` for text without a leading number.
    """
    left, right = parse_version(version), parse_version(other)
    if left is None or right is None:
        raise ValueError(f"not a version: {version!r} or {other!r}")
    size = max(len(left), len(right))
    left, right = left + (0,) * (size - len(left)), right + (0,) * (size - len(right))
    return (left > right) - (left < right)


def check_version(
    cwd: PathArg, *, runner: Callable[..., Any] = guard.run, cli: Path | None = None
) -> VersionCheck:
    """Run `lightcraft-cli --version` in `cwd` and compare it with `EXPECTED_VERSION` (LC-R1).

    The one place that judges a version. `cli` is a program that is not configured yet (the
    settings page); without it the configured one is checked.

    Never raises: a missing CLI path gives "not_configured"; a newer version, unreadable
    output, a non-zero exit or a CLI that can't be started gives "warning"; an older version
    gives "unsupported" (the LightCraft steps are unavailable, like "not_configured").
    """
    if cli is None:
        config = lightcraft_config()
        if config.cli is None:
            return VersionCheck("not_configured", None, config.status, "not_configured")
        cli = config.cli
    try:
        result = runner([cli, "--version"], outputs=[], cwd=cwd)
    except (OSError, guard.RunCancelled) as error:
        return _warning(t("lc.cannot_run", cli=cli, error=error), None)
    text = result.stdout.decode("utf-8", errors="replace").strip()
    match = _VERSION_LINE.fullmatch(text)
    version = None
    if match and VERSION_CHARS.fullmatch(match.group(1)) and parse_version(match.group(1)):
        version = match.group(1)
    if result.returncode != 0:
        return _warning(t("lc.version_exit", code=result.returncode), version)
    if version is None:
        return _warning(t("lc.version_unreadable", output=repr(text)), None)
    order = compare_versions(version, EXPECTED_VERSION)
    texts = {"version": version, "expected": EXPECTED_VERSION}
    if order < 0:
        return VersionCheck("unsupported", version, t("lc.version_too_old", **texts), "unsupported")
    if order > 0:
        return VersionCheck("warning", version, t("lc.version_newer", **texts), "newer")
    return VersionCheck("ok", version, "", "ok")


@dataclass(frozen=True)
class LensDatabase:
    """`lens.databaseStatus` (LC-R16): `lenses` is the count; `dir` is never kept."""

    lenses: int
    downloading: bool  # `download.state` is not "idle": the count may still change


def parse_lens_database(result: Any) -> LensDatabase:
    command = "lens.databaseStatus"
    _expect(command, "result", result, dict)
    _check_fields(command, "result.", result, {"dir", "download", "lenses"}, set())
    if result["dir"] is not None:
        _expect(command, "result.dir", result["dir"], str)
    download = result["download"]
    _expect(command, "result.download", download, dict)
    if "state" not in download:
        raise LightCraftFormatError(t("lc.missing", command=command, path="result.download.state"))
    _expect(command, "result.download.state", download["state"], str)
    _expect(command, "result.lenses", result["lenses"], int)
    return LensDatabase(result["lenses"], download["state"] != "idle")


def lens_database_status(
    cwd: PathArg, *, runner: Callable[..., Any] = guard.run
) -> LensDatabase | None:
    """Run `lightcraft-cli run --demo lens.databaseStatus` (no library). None when the CLI path
    is not configured; `LightCraftFormatError` for a failed command or an unknown structure."""
    config = lightcraft_config()
    if config.cli is None:
        return None
    command = "lens.databaseStatus"
    result = runner([config.cli, "run", "--demo", command], outputs=[], cwd=cwd)
    return parse_lens_database(_result_of(command, result))


@dataclass(frozen=True)
class WhiteBalance:
    mode: str
    temp: float
    tint: float
    scale: Any = None  # only present in some LightCraft versions (spec 12 §1)


@dataclass(frozen=True)
class Grading:
    """One keyframe's `develop.get` result, kept whole in `result` (LC-R7)."""

    id: int
    file_name: str
    exposure: float
    contrast: float
    wb: WhiteBalance
    result: dict[str, Any]


@dataclass(frozen=True)
class ReadBack:
    state: str  # "ok" or "not_configured"
    message: str
    gradings: dict[str, Grading]  # by keyframe file name


@dataclass(frozen=True)
class ReadBackChanges:
    """Changed keyframes, each with its changed parameters as dotted paths."""

    changes: dict[str, tuple[str, ...]]

    def __bool__(self) -> bool:
        return bool(self.changes)


_NUMBER = (int, float)
_DEVELOP_FIELDS: dict[str, type | tuple[type, ...]] = {
    "bw_mix": dict,
    "calibration": dict,
    "color": dict,
    "crop": dict,
    "curve": dict,
    "detail": dict,
    "disabled_sections": list,
    "effects": dict,
    "enhance": dict,
    "geometry": dict,
    "grading": dict,
    "grain": dict,
    "lens_blur": dict,
    "light": dict,
    "masks": list,
    "mixer": dict,
    "optics": dict,
    "orientation": str,
    "point_colors": list,
    "process": int,
    "profile": dict,
    "red_eye": list,
    "spots": list,
    "treatment": str,
    "version": int,
    "vignette": dict,
    "wb": dict,
}
_OPTIONAL_TOP = {"warnings"}
_LIGHT_FIELDS = ("blacks", "contrast", "exposure", "highlights", "shadows", "whites")


def _is(value: Any, kind: type | tuple[type, ...]) -> bool:
    if isinstance(value, bool):
        return kind is bool
    return isinstance(value, kind)


def _expect(command: str, path: str, value: Any, kind: type | tuple[type, ...]) -> None:
    if not _is(value, kind):
        raise LightCraftFormatError(
            t("lc.wrong_type", command=command, path=path, type=type(value).__name__)
        )


def _check_fields(
    command: str, prefix: str, obj: dict[str, Any], known: set[str], optional: set[str]
) -> None:
    for name in sorted(known - obj.keys()):
        raise LightCraftFormatError(t("lc.missing", command=command, path=f"{prefix}{name}"))
    for name in sorted(obj.keys() - known - optional):
        raise LightCraftFormatError(t("lc.unknown_field", command=command, path=f"{prefix}{name}"))


def check_library_busy(result: Any, library: PathArg) -> None:
    """Raise `LibraryBusyError` when the failed `run` process says the library is already open:
    the program and process number are those of the original message (LC-R18 item 5)."""
    if result.returncode == 0:
        return
    first = result.stderr.decode("utf-8", errors="replace").splitlines()[
        :1
    ]  # a second line follows
    found = _ALREADY_OPEN.search(first[0]) if first else None
    if found:
        key = (
            "lc.library_busy_keyframes"
            if Path(library).name == KEYFRAME_LIBRARY
            else "lc.library_busy"
        )
        raise LibraryBusyError(t(key, library=library, holder=found.group(1)))


def _result_of(command: str, result: Any, library: PathArg | None = None) -> Any:
    """The `result` of the last JSON line of a finished `run` process (LC-R8)."""
    if library is not None:
        check_library_busy(result, library)
    if result.returncode != 0:
        raise LightCraftCommandError(t("lc.exit_code", command=command, code=result.returncode))
    lines = [
        ln for ln in result.stdout.decode("utf-8", errors="replace").splitlines() if ln.strip()
    ]
    try:
        envelope = json.loads(lines[-1])
    except (IndexError, ValueError) as error:
        raise LightCraftFormatError(t("lc.not_json", command=command)) from error
    if not isinstance(envelope, dict):
        raise LightCraftFormatError(t("lc.not_json_object", command=command))
    if envelope.get("ok") is not True:
        raise LightCraftCommandError(
            t("lc.ok_not_true", command=command, error=repr(envelope.get("error")))
        )
    if "result" not in envelope:
        raise LightCraftFormatError(t("lc.missing", command=command, path="result"))
    return envelope["result"]


def _call(
    runner: Callable[..., Any],
    cli: Path,
    library: PathArg,
    cwd: PathArg,
    *args: str,
    outputs: list[PathArg] | None = None,
):
    """Run one command and return its parsed `result` (the last JSON line of stdout).

    Commands that write the library pass `outputs=[library]` so the guard checks it (LC-R10).
    """
    command = args[0]
    result = runner([cli, "run", "--library", library, *args], outputs=outputs or [], cwd=cwd)
    return _result_of(command, result, library)


CATALOG_COMMAND = "catalog.query"  # the one place its name is written (`query_catalog`)
CATALOG_LIMIT = 1_000_000  # 0.23.0 returns 200 photos without `limit`; this and more are accepted


def _catalog_photos(result: Any) -> list[dict[str, Any]]:
    command = CATALOG_COMMAND
    _expect(command, "result", result, dict)
    if "photos" not in result:
        raise LightCraftFormatError(t("lc.missing", command=command, path="result.photos"))
    photos = result["photos"]
    _expect(command, "result.photos", photos, list)
    for index, photo in enumerate(photos):
        _expect(command, f"photos[{index}]", photo, dict)
        for name, kind in (("id", int), ("fileName", str)):
            if name not in photo:
                raise LightCraftFormatError(
                    t("lc.missing", command=command, path=f"photos[{index}].{name}")
                )
            _expect(command, f"photos[{index}].{name}", photo[name], kind)
        if "path" in photo:  # 0.23.0 adds the full path; neither kept nor shown (spec 12 §1.2)
            _expect(command, f"photos[{index}].path", photo["path"], str)
    if "total" not in result:
        raise LightCraftFormatError(t("lc.missing", command=command, path="result.total"))
    _expect(command, "result.total", result["total"], int)
    if result["total"] != len(photos):  # never silently fewer photos (LC-R8)
        raise LightCraftFormatError(
            t("lc.catalog_cut", command=command, total=result["total"], count=len(photos))
        )
    return photos


def query_catalog(
    runner: Callable[..., Any], cli: Path, library: PathArg, cwd: PathArg
) -> list[dict[str, Any]]:
    """Every photo of ``library``, the one place that asks (LC-R5, LC-R8). Two limits of the
    command are asked away: without `limit` it returns 200 photos (the answer's `total` says
    how many there are), and without `filter` it lists the library's "current view", which
    survives in `view.json` when the user switched the source in LightCraft (0.23.0 and 0.21.1).
    So it always sends `{"filter": {}, "limit": CATALOG_LIMIT}` and fails when `total` is not
    the number of photos returned."""
    arg = json.dumps({"filter": {}, "limit": CATALOG_LIMIT})
    return _catalog_photos(_call(runner, cli, library, cwd, CATALOG_COMMAND, arg))


def _parse_catalog(result: Any) -> list[tuple[int, str]]:
    return [(photo["id"], photo["fileName"]) for photo in _catalog_photos(result)]


def _parse_develop(result: Any, photo_id: int, file_name: str) -> Grading:
    command = "develop.get"
    _expect(command, "result", result, dict)
    _check_fields(command, "", result, set(_DEVELOP_FIELDS), _OPTIONAL_TOP)
    for name, kind in _DEVELOP_FIELDS.items():
        _expect(command, name, result[name], kind)
    light = result["light"]
    _check_fields(command, "light.", light, set(_LIGHT_FIELDS), set())
    for name in _LIGHT_FIELDS:
        _expect(command, f"light.{name}", light[name], _NUMBER)
    wb = result["wb"]
    _check_fields(command, "wb.", wb, {"mode", "temp", "tint"}, {"scale"})
    _expect(command, "wb.mode", wb["mode"], str)
    _expect(command, "wb.temp", wb["temp"], _NUMBER)
    _expect(command, "wb.tint", wb["tint"], _NUMBER)
    return Grading(
        photo_id,
        file_name,
        light["exposure"],
        light["contrast"],
        WhiteBalance(wb["mode"], wb["temp"], wb["tint"], wb.get("scale")),
        result,
    )


def catalog_names(
    library: PathArg, cwd: PathArg, *, runner: Callable[..., Any] = guard.run
) -> dict[str, bool]:
    """The `name_key` of each catalog file name, with no LightCraft window opened (LC-R5), and
    whether the photo has a star: step 3 of the window rates every key frame it opens (LC-R13),
    `ensure_base` imports the first frame without one.

    Raises `LightCraftNotConfigured` when the CLI path is unset, and `LightCraftFormatError`
    for a failed command or an unknown structure.
    """
    config = lightcraft_config()
    if config.cli is None:
        raise LightCraftNotConfigured(config.status)
    photos = query_catalog(runner, config.cli, library, cwd)
    return {name_key(photo["fileName"]): bool(photo.get("rating")) for photo in photos}


def read_back(
    library: PathArg,
    file_names: list[str],
    cwd: PathArg,
    *,
    runner: Callable[..., Any] = guard.run,
) -> ReadBack:
    """Read the grading of each keyframe from the library (LC-R5).

    Raises `LightCraftFormatError` for an unknown structure, a failed command, a duplicate
    file name in the catalog or a keyframe that is not in the library. A missing CLI path is
    returned as "not_configured" without any call.
    """
    config = lightcraft_config()
    if config.cli is None:
        return ReadBack("not_configured", config.status, {})
    ids: dict[str, list[int]] = {}
    for photo in query_catalog(runner, config.cli, library, cwd):
        ids.setdefault(name_key(photo["fileName"]), []).append(photo["id"])
    for name in file_names:
        if len(ids.get(name_key(name), [])) > 1:
            raise LightCraftFormatError(t("lc.name_twice", name=name))
        if name_key(name) not in ids:
            raise LightCraftFormatError(t("lc.keyframe_missing", name=name))
    gradings = {}
    for name in file_names:
        photo_id = ids[name_key(name)][0]
        result = _call(
            runner, config.cli, library, cwd, "develop.get", json.dumps({"id": photo_id})
        )
        gradings[name] = _parse_develop(result, photo_id, name)
    return ReadBack("ok", "", gradings)


def _diff(old: Any, new: Any, prefix: str, out: list[str]) -> None:
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(old.keys() | new.keys()):
            path = f"{prefix}.{key}" if prefix else key
            if key not in old or key not in new:
                out.append(path)
            else:
                _diff(old[key], new[key], path, out)
    elif old != new or type(old) is not type(new):
        out.append(prefix)


def compare_read_backs(previous: ReadBack | None, new: ReadBack) -> ReadBackChanges:
    """Which keyframes and parameters (dotted paths) differ from the previous read-back.

    No previous read-back is no baseline: nothing is reported. Keyframes only in one of the two
    read-backs are skipped. This is not wired to stale-marking (WF-R3).
    """
    if previous is None:
        return ReadBackChanges({})
    changes = {}
    before = {name_key(name): grading for name, grading in previous.gradings.items()}
    for name, grading in new.gradings.items():
        old = before.get(name_key(name))
        if old is None:
            continue
        paths: list[str] = []
        _diff(old.result, grading.result, "", paths)
        if paths:
            changes[name] = tuple(paths)
    return ReadBackChanges(changes)


@dataclass(frozen=True)
class AutowriteResult:
    state: str  # "ok" or "not_configured"
    message: str


@dataclass(frozen=True)
class ImportResult:
    state: str  # "ok" or "not_configured"
    message: str
    imported: tuple[int, ...]
    duplicates: tuple[int, ...]
    warnings: tuple[dict[str, Any], ...]
    xmp_count: int

    @property
    def xmp_notice(self) -> str | None:
        """The load-summary line about XMP files in the footage folder, or None (LC-R11)."""
        if self.xmp_count > 0 or any(w["code"] == "unmappedXmp" for w in self.warnings):
            return tn("lc.xmp_notice", self.xmp_count)
        return None


_IMPORT_FIELDS = {
    "imported": list,
    "duplicates": list,
    "failed": list,
    "scanned": int,
    "sidecars": int,
}


def _parse_import(result: Any) -> tuple[list[int], list[int], list[dict[str, Any]], list[str]]:
    command = "library.import"
    _expect(command, "result", result, dict)
    _check_fields(command, "result.", result, set(_IMPORT_FIELDS), {"warnings", "skipped"})
    for name, kind in _IMPORT_FIELDS.items():
        _expect(command, f"result.{name}", result[name], kind)
    if "skipped" in result:  # 0.23.0: {"unreadable": n, "unsupported": n}
        skipped = result["skipped"]
        _expect(command, "result.skipped", skipped, dict)
        _check_fields(command, "result.skipped.", skipped, {"unreadable", "unsupported"}, set())
        for name in ("unreadable", "unsupported"):
            _expect(command, f"result.skipped.{name}", skipped[name], int)
    for index, value in enumerate(result["imported"]):
        _expect(command, f"result.imported[{index}]", value, int)
    existing_ids = []
    for index, item in enumerate(result["duplicates"]):
        prefix = f"result.duplicates[{index}]"
        _expect(command, prefix, item, dict)
        for name, kind in (("existing", int), ("path", str), ("reason", str)):
            if name not in item:
                raise LightCraftFormatError(
                    t("lc.missing", command=command, path=f"{prefix}.{name}")
                )
            _expect(command, f"{prefix}.{name}", item[name], kind)
        existing_ids.append(item["existing"])
    failed = []
    for index, item in enumerate(result["failed"]):  # pairs of a path and LightCraft's reason
        _expect(command, f"result.failed[{index}]", item, list)
        _expect(command, f"result.failed[{index}][0]", next(iter(item), None), str)
        failed.append(item[0])
    warnings = result.get("warnings", [])
    _expect(command, "result.warnings", warnings, list)
    for index, warning in enumerate(warnings):
        _expect(command, f"result.warnings[{index}]", warning, dict)
        if "code" not in warning:
            raise LightCraftFormatError(
                t("lc.missing", command=command, path=f"result.warnings[{index}].code")
            )
        _expect(command, f"result.warnings[{index}].code", warning["code"], str)
    return result["imported"], existing_ids, warnings, failed


def _count_xmp(paths: list[PathArg]) -> int:
    """`.xmp` files (any case) directly in the folders of the file `paths`; lists only."""
    count = 0
    for folder in {Path(p).parent for p in paths}:
        count += sum(
            1 for entry in folder.iterdir() if entry.is_file() and entry.suffix.lower() == ".xmp"
        )
    return count


def set_autowrite_off(
    library: PathArg, cwd: PathArg, *, runner: Callable[..., Any] = guard.run
) -> AutowriteResult:
    """Turn XMP write-back off for a new library and confirm it by reading it back (LC-R12).

    Raises `LightCraftFormatError` when the read-back `autoWrite` is not exactly `false`: the
    library is refused. A missing CLI path is returned as "not_configured" without any call.
    """
    config = lightcraft_config()
    if config.cli is None:
        return AutowriteResult("not_configured", config.status)
    command = "library.xmpPreferences"
    _call(
        runner,
        config.cli,
        library,
        cwd,
        command,
        json.dumps({"autoWrite": False}),
        outputs=[library],
    )
    result = _call(runner, config.cli, library, cwd, command)
    _expect(command, "result", result, dict)
    if result.get("autoWrite") is not False:
        raise LightCraftFormatError(
            t("lc.autowrite_on", command=command, value=repr(result.get("autoWrite")))
        )
    return AutowriteResult("ok", "")


def import_frames(
    library: PathArg,
    paths: list[PathArg],
    cwd: PathArg,
    *,
    runner: Callable[..., Any] = guard.run,
) -> ImportResult:
    """Import `paths` in add mode, then reset only the newly imported photos (LC-R10, LC-R11).

    Raises `LightCraftFormatError` for an unknown structure or a failed command, and
    `PhotoNotImported` when LightCraft could not open a photo. A missing CLI path is returned as
    "not_configured" without any call.
    """
    config = lightcraft_config()
    if config.cli is None:
        return ImportResult("not_configured", config.status, (), (), (), 0)
    arg = json.dumps({"paths": [str(p) for p in paths], "mode": "add"}, ensure_ascii=False)
    imported, duplicates, warnings, failed = _parse_import(
        _call(runner, config.cli, library, cwd, "library.import", arg, outputs=[library])
    )
    if imported:
        _call(
            runner,
            config.cli,
            library,
            cwd,
            "develop.reset",
            json.dumps({"ids": imported}),
            outputs=[library],
        )
        # the reset keeps a star rating the import read from a photo's XMP; a star means "opened
        # in step 3" (KF-R6, LC-R13), so the newly imported ones start with none
        _call(
            runner,
            config.cli,
            library,
            cwd,
            "photo.rate",
            json.dumps({"rating": 0, "ids": imported}),
            outputs=[library],
        )
    if failed:  # after the reset: the next import finds the others as duplicates
        names = t("lc.list_sep").join(PureWindowsPath(path).name for path in failed)
        raise PhotoNotImported(tn("lc.not_imported", len(failed), names=names))
    return ImportResult(
        "ok", "", tuple(imported), tuple(duplicates), tuple(warnings), _count_xmp(paths)
    )


def rate_keyframes(
    library: PathArg,
    keyframe_ids: list[int] | tuple[int, ...],
    cwd: PathArg,
    *,
    runner: Callable[..., Any] = guard.run,
) -> None:
    """Rate the keyframes 4 stars and every other library photo 0 stars (LC-R13).

    Library-only: `photo.rate` writes no XMP (LC-R12). Raises `LightCraftFormatError` for a
    failed command or an unknown structure. Without the CLI path it makes no call.
    """
    config = lightcraft_config()
    if config.cli is None:
        return
    ids = sorted(set(keyframe_ids))
    if ids:
        arg = json.dumps({"rating": 4, "ids": ids})
        _call(runner, config.cli, library, cwd, "photo.rate", arg, outputs=[library])
    catalog = query_catalog(runner, config.cli, library, cwd)
    others = sorted({photo["id"] for photo in catalog} - set(ids))
    if others:
        arg = json.dumps({"rating": 0, "ids": others})
        _call(runner, config.cli, library, cwd, "photo.rate", arg, outputs=[library])


@dataclass(frozen=True)
class EditResult:
    state: str  # "ok" or "not_configured"
    message: str
    imported: ImportResult | None
    returncode: int | None  # the LightCraft exit code; not treated as an error
    rating_error: str | None = None  # why the 4 stars were not set; LightCraft still opened


def edit_in_lightcraft(
    library: PathArg,
    files: list[PathArg],
    cwd: PathArg,
    *,
    runner: Callable[..., Any] = guard.run,
    after_import: Callable[[ImportResult], None] | None = None,
) -> EditResult:
    """Import `files` and open them in LightCraft (LC-R4). Blocks until LightCraft is closed.

    `files` are the in-range keyframes, chosen by the caller. Every call first turns autowrite
    off and confirms it (LC-R12), then imports (add mode), then launches
    `[app, "--library", library, *files]`; if the confirmation or the import fails, nothing
    further is imported or launched. `guard.run` waits for the program, so the caller runs this
    on a background thread (`lapse.tasks`, not the heavy lane). When it returns, LightCraft has
    closed and "读回并过渡" can be offered. A non-zero exit code is reported, not raised.
    ``after_import(import result)`` runs after the rating and before LightCraft opens: the fixed
    profile is applied there (`fixed_look.keyframe_applier`). Raises `LightCraftFormatError`; a
    program that can't be started raises `OSError`.
    Without both `LAPSE_LIGHTCRAFT_CLI` and `LAPSE_LIGHTCRAFT_APP` it returns "not_configured"
    and calls no program.
    """
    config = lightcraft_config()
    if not config.configured:
        return EditResult("not_configured", config.status, None, None)
    set_autowrite_off(library, cwd, runner=runner)
    imported = import_frames(library, files, cwd, runner=runner)
    if imported.state != "ok":
        return EditResult(imported.state, imported.message, imported, None)
    rating_error = None
    try:
        rate_keyframes(library, [*imported.imported, *imported.duplicates], cwd, runner=runner)
    except LightCraftFormatError as error:
        rating_error = str(error)
    if after_import is not None:  # the fixed profile goes on the newly imported key frames (LC-R18)
        after_import(imported)
    result = runner([config.app, "--library", library, *files], outputs=[library], cwd=cwd)
    return EditResult("ok", "", imported, result.returncode, rating_error)


class LightCraftNotConfigured(RuntimeError):
    """`LAPSE_LIGHTCRAFT_CLI` is not set, so nothing can be rendered (LC-R2)."""


class LightCraftRenderError(RuntimeError):
    """A render exited with a non-zero code."""


class LightCraftUnsupported(LightCraftNotConfigured):
    """The LightCraft found is older than `EXPECTED_VERSION`: handled like "not configured"."""
