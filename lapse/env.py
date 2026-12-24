"""The one `.env.local` loader (spec 92 §1), used by the program and by pytest at start, and the
lookup of the four paths a user can also set on the settings page (`setting`, UI-R26).

`.env.local` sits at the repo root and holds `KEY=VALUE` lines. A variable already in the system
environment wins, even when its value is empty. The loader only reads; it writes no files.
An installed copy has no repo and reads no such file (INS-R4).
"""

import os
import sys
from pathlib import Path

from lapse.guard import PathArg
from lapse.i18n import read_settings

ENV_LOCAL = Path(__file__).resolve().parent.parent / ".env.local"

# the variable of each path and its key in `~/.lapse/settings.json`
SETTINGS = {
    "LAPSE_LIGHTCRAFT_CLI": "lightcraft_cli",
    "LAPSE_LIGHTCRAFT_APP": "lightcraft_app",
    "LAPSE_FFMPEG": "ffmpeg",
    "LAPSE_PHOTOS_DIR": "photos_dir",
}


def setting(var: str) -> tuple[str, str]:
    """The path `var` names and where it comes from: "env" (the environment, which `.env.local`
    was loaded into), else "settings" (the user's file; a path that does not exist now counts as
    not set, and stays in the file), else ("", ""). An empty variable counts as not set.

    `os.path` and not `pathlib` looks at the paths stored in `~/.lapse`: `Path.exists` and the like
    raise for a network share that refuses the login or is out of reach, `os.path` says no."""
    value = os.environ.get(var, "")
    if value:
        return value, "env"
    stored = read_settings().get(SETTINGS[var])
    if isinstance(stored, str) and stored and os.path.exists(stored):
        return stored, "settings"
    return "", ""


def load_env_local(path: PathArg | None = None) -> None:
    """Put the `KEY=VALUE` lines of `path` (default: the repo's `.env.local`) into `os.environ`.

    Blank lines, `#` comments and lines without `=` are skipped. Keys already in the environment
    keep their value. A missing file is not an error. An installed copy (`sys.frozen`, set by
    PyInstaller) reads no default file.
    """
    if path is None and getattr(sys, "frozen", False):
        return
    file = ENV_LOCAL if path is None else Path(path)
    if not file.is_file():
        return
    for line in file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, value = stripped.partition("=")
        if not sep:
            continue
        key = key.strip()
        if key not in os.environ:
            os.environ[key] = value.strip()
