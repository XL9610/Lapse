"""The recent project list (UI-R13): plain functions and a per-user JSON file, no Qt.

The default file is `~/.lapse/recent.json`, outside any footage folder. `save` writes only through
`lapse.guard`, so it is called after a project has been opened or created (when `guard.init` has
run). A missing or corrupt file loads as an empty list; entries whose folder is gone stay in it.
"""

import json
from pathlib import Path

from lapse.guard import make_dir, write_text

LIMIT = 8
DEFAULT_FILE = Path.home() / ".lapse" / "recent.json"


def push(recent: list[str], path: str | Path) -> list[str]:
    """The list with ``path`` first, duplicates removed and at most 8 entries."""
    entry = str(path)
    return [entry, *(item for item in recent if item != entry)][:LIMIT]


def load(file: Path = DEFAULT_FILE) -> list[str]:
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        return []
    return data[:LIMIT]


def save(file: Path, recent: list[str]) -> None:
    file = Path(file)
    make_dir(file.parent, parents=True, exist_ok=True)
    write_text(file, json.dumps(recent, ensure_ascii=False, indent=2))
