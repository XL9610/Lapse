"""The recent photo-folder list (PRJ-R10, UI-R13): plain functions and a per-user JSON file, no Qt.

The default file is `~/.lapse/recent.json`, outside any footage folder. Each entry is
`{"path": <photo folder>, "count": <ARW count>, "loaded": <UTC ISO-8601 time>}`; the list holds at
most 8, newest first. `save` writes only through `lapse.guard`, so it is called after a project has
been opened or a folder loaded (when `guard.init` has run). A missing or corrupt file loads as an
empty list, and so does a file of the old form (a list of folder strings): it is neither read nor
rewritten. `listing` adds whether each folder still exists and has a `.lapse` folder (`found`,
`lapse`) and never removes an entry.
"""

import json
import os
from pathlib import Path
from typing import Any

from lapse.guard import make_dir, write_text

LIMIT = 8

type Entry = dict[str, Any]


def default_file() -> Path:
    """The per-user file, resolved at call time (tests point it at a temp file)."""
    return Path.home() / ".lapse" / "recent.json"


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def push(recent: list[Entry], path: str | Path, count: int, loaded: str) -> list[Entry]:
    """The list with the folder ``path`` first, an older entry of it removed, at most 8 entries."""
    entry = {"path": str(path), "count": count, "loaded": loaded}
    return [entry, *(item for item in recent if not _same(item["path"], entry["path"]))][:LIMIT]


def _valid(item: Any) -> bool:
    return (
        isinstance(item, dict)
        and isinstance(item.get("path"), str)
        and type(item.get("count")) is int
        and isinstance(item.get("loaded"), str)
    )


def load(file: Path | None = None) -> list[Entry]:
    try:
        data = json.loads(
            Path(default_file() if file is None else file).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    entries = [
        {"path": item["path"], "count": item["count"], "loaded": item["loaded"]}
        for item in data
        if _valid(item)
    ]
    return entries[:LIMIT]


def listing(recent: list[Entry]) -> list[Entry]:
    """The entries with a `found` flag (whether the folder exists now) and a `lapse` flag (whether
    it has a `.lapse` folder). Nothing is removed."""
    return [
        {
            **item,
            "found": os.path.isdir(item["path"]),
            "lapse": os.path.isdir(os.path.join(item["path"], ".lapse")),
        }
        for item in recent
    ]


def save(file: Path, recent: list[Entry]) -> None:
    file = Path(file)
    make_dir(file.parent, parents=True, exist_ok=True)
    write_text(file, json.dumps(recent, ensure_ascii=False, indent=2))
