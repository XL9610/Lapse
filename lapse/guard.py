"""The single guarded writer (PRJ-R5): every write to disk goes through here.

`check_write` refuses any target that is a footage folder or lies inside one. `write_bytes`
and `write_text` call it first and write only to the path it approved.
"""

import os
import sys
from collections.abc import Iterable
from pathlib import Path

CASE_INSENSITIVE = sys.platform == "win32"

type PathArg = str | os.PathLike[str]


class FootageWriteError(PermissionError):
    """A write was refused because the target is inside a footage folder (PRJ-R5)."""


def _parts(path: Path) -> tuple[str, ...]:
    if CASE_INSENSITIVE:
        return tuple(part.casefold() for part in path.parts)
    return path.parts


def check_write(target: PathArg, footage_dirs: Iterable[PathArg]) -> Path:
    """Resolve `target` and return it, or raise if it is a footage folder or inside one."""
    resolved = Path(target).resolve()
    target_parts = _parts(resolved)
    for footage in footage_dirs:
        folder = Path(footage).resolve()
        folder_parts = _parts(folder)
        if target_parts[: len(folder_parts)] == folder_parts:
            raise FootageWriteError(
                f"refusing to write {resolved}: it is inside the footage folder {folder}"
            )
    return resolved


def write_bytes(target: PathArg, data: bytes, footage_dirs: Iterable[PathArg]) -> Path:
    """Write `data` to `target` after `check_write` approves it. Parents must exist."""
    resolved = check_write(target, footage_dirs)
    resolved.write_bytes(data)
    return resolved


def write_text(
    target: PathArg, text: str, footage_dirs: Iterable[PathArg], encoding: str = "utf-8"
) -> Path:
    """Write `text` to `target` after `check_write` approves it. Parents must exist."""
    resolved = check_write(target, footage_dirs)
    resolved.write_text(text, encoding=encoding)
    return resolved
