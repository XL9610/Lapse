"""LightCraft paths and version check (spec 12 LC-R1, LC-R2).

The paths come from `LAPSE_LIGHTCRAFT_CLI` and `LAPSE_LIGHTCRAFT_APP` (spec 92 §1); an unset or
empty variable counts as not configured and is reported as "未配置" with its name (LC-R2), never
as an error. `check_version` runs `lightcraft-cli --version` through `lapse.guard` and returns ok,
warning or not configured as data: a different version or a CLI that can't be run gives a
warning and Lapse carries on (LC-R1).

Read-back (LC-R5, LC-R8): `read_back` finds each keyframe's photo id by `fileName` through
`catalog.query`, then reads its grading with `develop.get {"id": N}`. Only known JSON structures
are accepted; anything else raises `LightCraftFormatError` naming the command and the field.
`compare_read_backs` reports which keyframes and parameters changed between two read-backs.

Import (LC-R10 to LC-R12): `set_autowrite_off` turns off XMP write-back for a new library and
refuses it unless the read-back confirms `false`. `import_frames` runs `library.import` (add
mode), then one `develop.reset` on the `imported` ids only, which drops any XMP the import read.
Footage folders are only listed for `.xmp` files; no sidecar-writing command is ever called.
"""

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lapse import guard
from lapse.guard import PathArg

CLI_VAR = "LAPSE_LIGHTCRAFT_CLI"
APP_VAR = "LAPSE_LIGHTCRAFT_APP"
EXPECTED_VERSION = "0.21.1"

_VERSION_LINE = re.compile(r"lightcraft-cli\s+(\S+)")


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
            return "未配置：" + "、".join(self.missing)
        return "已配置"


class LightCraftFormatError(ValueError):
    """LightCraft output that is not a known structure (LC-R8) or a failed command."""


@dataclass(frozen=True)
class VersionCheck:
    state: str  # "ok", "warning" or "not_configured"
    version: str | None
    message: str


def lightcraft_config() -> LightCraftConfig:
    """The LightCraft paths from the environment, read on every call. Never raises."""
    cli = os.environ.get(CLI_VAR, "")
    app = os.environ.get(APP_VAR, "")
    missing = tuple(name for name, value in ((CLI_VAR, cli), (APP_VAR, app)) if not value)
    return LightCraftConfig(
        cli=Path(cli) if cli else None, app=Path(app) if app else None, missing=missing
    )


def _warning(reason: str, version: str | None) -> VersionCheck:
    found = f"检测到的版本是 {version}," if version is not None else ""
    return VersionCheck(
        "warning",
        version,
        f"LightCraft 版本检查:{reason}。{found}Lapse 需要 lightcraft-cli {EXPECTED_VERSION}。"
        "Lapse 仍可继续使用,但 LightCraft 步骤可能出错。",
    )


def check_version(cwd: PathArg, *, runner: Callable[..., Any] = guard.run) -> VersionCheck:
    """Run `lightcraft-cli --version` in `cwd` and compare it with `EXPECTED_VERSION` (LC-R1).

    Never raises: a missing CLI path gives "not_configured"; a different version, unreadable
    output, a non-zero exit or a CLI that can't be started gives "warning".
    """
    config = lightcraft_config()
    if config.cli is None:
        return VersionCheck("not_configured", None, config.status)
    try:
        result = runner([config.cli, "--version"], outputs=[], cwd=cwd)
    except OSError as error:
        return _warning(f"无法运行 {config.cli}({error})", None)
    text = result.stdout.decode("utf-8", errors="replace").strip()
    match = _VERSION_LINE.fullmatch(text)
    version = match.group(1) if match else None
    if result.returncode != 0:
        return _warning(f"lightcraft-cli --version 退出码为 {result.returncode}", version)
    if version is None:
        return _warning(f"无法识别 lightcraft-cli --version 的输出 {text!r}", None)
    if version != EXPECTED_VERSION:
        return _warning("版本不符", version)
    return VersionCheck("ok", version, "")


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
        raise LightCraftFormatError(f"{command}: {path} 的类型不符 ({type(value).__name__})")


def _check_fields(
    command: str, prefix: str, obj: dict[str, Any], known: set[str], optional: set[str]
) -> None:
    for name in sorted(known - obj.keys()):
        raise LightCraftFormatError(f"{command}: {prefix}{name} 缺失")
    for name in sorted(obj.keys() - known - optional):
        raise LightCraftFormatError(f"{command}: {prefix}{name} 是未知字段")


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
    if result.returncode != 0:
        raise LightCraftFormatError(f"{command}: 退出码为 {result.returncode}")
    lines = [
        ln for ln in result.stdout.decode("utf-8", errors="replace").splitlines() if ln.strip()
    ]
    try:
        envelope = json.loads(lines[-1])
    except (IndexError, ValueError) as error:
        raise LightCraftFormatError(f"{command}: 输出不是 JSON") from error
    if not isinstance(envelope, dict):
        raise LightCraftFormatError(f"{command}: 输出不是 JSON 对象")
    if envelope.get("ok") is not True:
        raise LightCraftFormatError(f"{command}: ok 不为 true ({envelope.get('error')!r})")
    if "result" not in envelope:
        raise LightCraftFormatError(f"{command}: result 缺失")
    return envelope["result"]


def _parse_catalog(result: Any) -> list[tuple[int, str]]:
    command = "catalog.query"
    _expect(command, "result", result, dict)
    if "photos" not in result:
        raise LightCraftFormatError(f"{command}: result.photos 缺失")
    photos = result["photos"]
    _expect(command, "result.photos", photos, list)
    parsed = []
    for index, photo in enumerate(photos):
        _expect(command, f"photos[{index}]", photo, dict)
        for name, kind in (("id", int), ("fileName", str)):
            if name not in photo:
                raise LightCraftFormatError(f"{command}: photos[{index}].{name} 缺失")
            _expect(command, f"photos[{index}].{name}", photo[name], kind)
        parsed.append((photo["id"], photo["fileName"]))
    return parsed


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
    for photo_id, name in _parse_catalog(_call(runner, config.cli, library, cwd, "catalog.query")):
        ids.setdefault(name, []).append(photo_id)
    for name in file_names:
        if len(ids.get(name, [])) > 1:
            raise LightCraftFormatError(f"catalog.query: 文件名 {name} 在图库中出现多次")
        if name not in ids:
            raise LightCraftFormatError(f"catalog.query: 图库中没有关键帧 {name}")
    gradings = {}
    for name in file_names:
        photo_id = ids[name][0]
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
    for name, grading in new.gradings.items():
        old = previous.gradings.get(name)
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
            return f"素材文件夹里有 {self.xmp_count} 个 XMP，已忽略"
        return None


_IMPORT_FIELDS = {
    "imported": list,
    "duplicates": list,
    "failed": list,
    "scanned": int,
    "sidecars": int,
}


def _parse_import(result: Any) -> tuple[list[int], list[int], list[dict[str, Any]]]:
    command = "library.import"
    _expect(command, "result", result, dict)
    _check_fields(command, "result.", result, set(_IMPORT_FIELDS), {"warnings"})
    for name, kind in _IMPORT_FIELDS.items():
        _expect(command, f"result.{name}", result[name], kind)
    for name in ("imported", "duplicates"):
        for index, value in enumerate(result[name]):
            _expect(command, f"result.{name}[{index}]", value, int)
    warnings = result.get("warnings", [])
    _expect(command, "result.warnings", warnings, list)
    for index, warning in enumerate(warnings):
        _expect(command, f"result.warnings[{index}]", warning, dict)
        if "code" not in warning:
            raise LightCraftFormatError(f"{command}: result.warnings[{index}].code 缺失")
        _expect(command, f"result.warnings[{index}].code", warning["code"], str)
    return result["imported"], result["duplicates"], warnings


def _count_xmp(paths: list[PathArg]) -> int:
    """`.xmp` files (any case) directly in the folders of the file `paths`; only lists, never writes."""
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
            f"{command}: 读回的 autoWrite 不是 false ({result.get('autoWrite')!r})，拒绝使用该图库"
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

    Raises `LightCraftFormatError` for an unknown structure or a failed command. A missing CLI
    path is returned as "not_configured" without any call.
    """
    config = lightcraft_config()
    if config.cli is None:
        return ImportResult("not_configured", config.status, (), (), (), 0)
    arg = json.dumps({"paths": [str(p) for p in paths], "mode": "add"}, ensure_ascii=False)
    imported, duplicates, warnings = _parse_import(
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
    return ImportResult(
        "ok", "", tuple(imported), tuple(duplicates), tuple(warnings), _count_xmp(paths)
    )
