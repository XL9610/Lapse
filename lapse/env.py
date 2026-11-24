"""The one `.env.local` loader (spec 92 §1), used by the program and by pytest at start.

`.env.local` sits at the repo root and holds `KEY=VALUE` lines. A variable already in the system
environment wins, even when its value is empty. The loader only reads; it writes no files.
"""

import os
from pathlib import Path

from lapse.guard import PathArg

ENV_LOCAL = Path(__file__).resolve().parent.parent / ".env.local"


def load_env_local(path: PathArg | None = None) -> None:
    """Put the `KEY=VALUE` lines of `path` (default: the repo's `.env.local`) into `os.environ`.

    Blank lines, `#` comments and lines without `=` are skipped. Keys already in the environment
    keep their value. A missing file is not an error.
    """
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
