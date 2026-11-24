"""LightCraft paths and version check (spec 12 LC-R1, LC-R2).

The paths come from `LAPSE_LIGHTCRAFT_CLI` and `LAPSE_LIGHTCRAFT_APP` (spec 92 §1); an unset or
empty variable counts as not configured and is reported as "未配置" with its name (LC-R2), never
as an error. `check_version` runs `lightcraft-cli --version` through `lapse.guard` and returns ok,
warning or not configured as data: a different version or a CLI that can't be run gives a
warning and Lapse carries on (LC-R1).
"""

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
