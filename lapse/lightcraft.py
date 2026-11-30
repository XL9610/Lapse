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

Rating (LC-R13): `rate_keyframes` gives the in-range keyframes (`imported` and `duplicates`) 4 stars
with one `photo.rate`, and every other library photo 0 stars (found by `catalog.query`); it is
library-only, no XMP, no `develop.reset`.

Edit in LightCraft (LC-R4): `edit_in_lightcraft` confirms autowrite off, imports the in-range
keyframes in add mode, rates them (a rating failure is returned as `rating_error`, LightCraft
still opens), then launches `lightcraft.exe --library <library> <files>` through
`guard.run`, which blocks until LightCraft is closed.

As-shot white balance (LC-R6, LC-AC12): an "asShot" keyframe only reports the placeholder 6500 / 0
(KI-4). `resolve_white_balance` finds the temp and tint whose 480 px trial render has the same
mean linear channel ratios as the keyframe's as-shot render (log-space bisection for temp, linear
for tint, two alternating passes). The render is an injected callable taking a `RenderRequest`
and returning an RGB array of 0 to 255; `make_render` builds the real one, which runs
`lightcraft-cli render` through `guard.run` with the keyframe's whole `develop.get` result as
`--settings`. Solved values are cached per file in `wb_cache.json` in the work folder, keyed by
file name, size and mtime. Other white balance modes return their own values with no render.
"""

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from lapse import guard
from lapse.guard import PathArg, write_text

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


class LightCraftCommandError(LightCraftFormatError):
    """A LightCraft command exited non-zero or answered `ok` false, or the temporary library of
    `ensure_base`'s recovery could not be removed: a re-run may work (the program may be open)."""


class BaseRecoveryError(LightCraftFormatError):
    """The camera defaults of a first frame already in the project library could not be read
    through the temporary library; the stored grading cannot be kept and re-running won't help."""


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
        raise LightCraftCommandError(f"{command}: 退出码为 {result.returncode}")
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
        raise LightCraftCommandError(f"{command}: ok 不为 true ({envelope.get('error')!r})")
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


def catalog_names(
    library: PathArg, cwd: PathArg, *, runner: Callable[..., Any] = guard.run
) -> set[str]:
    """The file names in the library's catalog, with no LightCraft window opened (LC-R5).

    Raises `LightCraftNotConfigured` when the CLI path is unset, and `LightCraftFormatError`
    for a failed command or an unknown structure.
    """
    config = lightcraft_config()
    if config.cli is None:
        raise LightCraftNotConfigured(config.status)
    return {
        name for _, name in _parse_catalog(_call(runner, config.cli, library, cwd, "catalog.query"))
    }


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
    for index, value in enumerate(result["imported"]):
        _expect(command, f"result.imported[{index}]", value, int)
    existing_ids = []
    for index, item in enumerate(result["duplicates"]):
        prefix = f"result.duplicates[{index}]"
        _expect(command, prefix, item, dict)
        for name, kind in (("existing", int), ("path", str), ("reason", str)):
            if name not in item:
                raise LightCraftFormatError(f"{command}: {prefix}.{name} 缺失")
            _expect(command, f"{prefix}.{name}", item[name], kind)
        existing_ids.append(item["existing"])
    warnings = result.get("warnings", [])
    _expect(command, "result.warnings", warnings, list)
    for index, warning in enumerate(warnings):
        _expect(command, f"result.warnings[{index}]", warning, dict)
        if "code" not in warning:
            raise LightCraftFormatError(f"{command}: result.warnings[{index}].code 缺失")
        _expect(command, f"result.warnings[{index}].code", warning["code"], str)
    return result["imported"], existing_ids, warnings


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
    catalog = _call(runner, config.cli, library, cwd, "catalog.query")
    others = sorted({i for i, _ in _parse_catalog(catalog)} - set(ids))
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
) -> EditResult:
    """Import `files` and open them in LightCraft (LC-R4). Blocks until LightCraft is closed.

    `files` are the in-range keyframes, chosen by the caller. Every call first turns autowrite
    off and confirms it (LC-R12), then imports (add mode), then launches
    `[app, "--library", library, *files]`; if the confirmation or the import fails, nothing
    further is imported or launched. `guard.run` waits for the program, so the caller runs this
    on a background thread (`lapse.tasks`, not the heavy lane). When it returns, LightCraft has
    closed and "读回并过渡" can be offered. A non-zero exit code is reported, not raised.
    Raises `LightCraftFormatError`; a program that can't be started raises `OSError`.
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
    result = runner([config.app, "--library", library, *files], outputs=[library], cwd=cwd)
    return EditResult("ok", "", imported, result.returncode, rating_error)


class LightCraftNotConfigured(RuntimeError):
    """`LAPSE_LIGHTCRAFT_CLI` is not set, so nothing can be rendered (LC-R2).

    Raised by `make_render`; the caller must catch it (`read_back` returns a state instead).
    """


class LightCraftRenderError(RuntimeError):
    """A trial render exited with a non-zero code."""


@dataclass(frozen=True)
class RenderRequest:
    """A trial render of `source`; `temp` and `tint` override the keyframe's white balance."""

    source: Path
    temp: float | None = None
    tint: float | None = None


RenderFn = Callable[[RenderRequest], np.ndarray]

_WB_CACHE = "wb_cache.json"
_PROBE_SIZE = 480
_TEMP_RANGE = (2500.0, 20000.0)
_TINT_RANGE = (-100.0, 100.0)
_TEMP_STEPS = 9
_TINT_STEPS = 7
_PASSES = 2


def make_render(
    grading: Grading, work: PathArg, *, runner: Callable[..., Any] = guard.run
) -> RenderFn:
    """The real render callable for one keyframe: `lightcraft-cli render` into `work`.

    Writes `grading.result` to `work/_wb_settings.json` (through `guard.write_text`) and renders
    with `--settings`; the probe JPEG is declared in `outputs`, read, then deleted through the
    guard. Raises `LightCraftNotConfigured` before writing anything or calling any program.
    """
    config = lightcraft_config()
    if config.cli is None:
        raise LightCraftNotConfigured(config.status)
    cli = config.cli
    work_dir = Path(work)
    settings = work_dir / "_wb_settings.json"
    probe = work_dir / "_wb_probe.jpg"
    guard.make_dir(work_dir, parents=True, exist_ok=True)
    write_text(settings, json.dumps(grading.result))

    def render(request: RenderRequest) -> np.ndarray:
        args: list[PathArg] = [
            cli,
            "render",
            request.source,
            "-o",
            probe,
            "--size",
            str(_PROBE_SIZE),
            "--settings",
            settings,
        ]
        if request.temp is not None:
            args += ["--set", f"wb.temp={request.temp}"]
        if request.tint is not None:
            args += ["--set", f"wb.tint={request.tint}"]
        result = runner(args, outputs=[probe], cwd=work_dir)
        try:
            if result.returncode != 0:
                raise LightCraftRenderError(f"render: 退出码为 {result.returncode}")
            with Image.open(fp=probe) as image:
                return np.asarray(image.convert("RGB"), dtype=float)
        finally:
            if probe.exists():
                guard.delete(probe)

    return render


def _ratios(image: np.ndarray) -> tuple[float, float]:
    """(log2 B/R, log2 G^2/(R*B)) of the mean linear (gamma 2.2) channels."""
    mean = ((np.asarray(image, dtype=float) / 255) ** 2.2).reshape(-1, 3).mean(0)
    return float(np.log2(mean[2] / mean[0])), float(np.log2(mean[1] ** 2 / (mean[0] * mean[2])))


def _bisect(f: Callable[[float], float], lo: float, hi: float, target: float, n: int) -> float:
    flo = f(lo) - target
    for _ in range(n):
        mid = (lo + hi) / 2
        fm = f(mid) - target
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2


def _file_key(file: Path) -> dict[str, Any]:
    stat = file.stat()
    return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _read_cache(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def resolve_white_balance(
    file: PathArg, grading: Grading, render: RenderFn, work: PathArg
) -> WhiteBalance:
    """The effective white balance of a keyframe (LC-R6).

    Any mode other than "asShot" returns the keyframe's own `wb` with no render and no cache
    access. For "asShot", the cached result for `file` (same name, size and mtime) is returned
    when there is one; otherwise temp and tint are solved by trial renders and cached. A corrupt
    or unreadable cache is ignored. The result has mode "custom".
    """
    if grading.wb.mode != "asShot":
        return grading.wb
    source = Path(file)
    key = _file_key(source)
    cache_path = Path(work) / _WB_CACHE
    cache = _read_cache(cache_path)
    entry = cache.get(source.name)
    if (
        isinstance(entry, dict)
        and all(entry.get(k) == v for k, v in key.items())
        and all(isinstance(entry.get(k), _NUMBER) for k in ("temp", "tint"))
    ):
        return WhiteBalance("custom", entry["temp"], entry["tint"], grading.wb.scale)

    def ratios(temp: float, tint: float) -> tuple[float, float]:
        return _ratios(render(RenderRequest(source, temp, tint)))

    ref = _ratios(render(RenderRequest(source)))
    temp, tint = 6500.0, 0.0
    for _ in range(_PASSES):
        temp = float(
            np.exp(
                _bisect(
                    lambda lt, tint=tint: ratios(float(np.exp(lt)), tint)[0],
                    float(np.log(_TEMP_RANGE[0])),
                    float(np.log(_TEMP_RANGE[1])),
                    ref[0],
                    _TEMP_STEPS,
                )
            )
        )
        tint = _bisect(lambda t, temp=temp: ratios(temp, t)[1], *_TINT_RANGE, ref[1], _TINT_STEPS)
    cache[source.name] = {**key, "temp": temp, "tint": tint}
    guard.make_dir(work, parents=True, exist_ok=True)
    write_text(cache_path, json.dumps(cache))
    return WhiteBalance("custom", temp, tint, grading.wb.scale)
