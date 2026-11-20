"""Produce the artifact for one [人工] acceptance item (spec/00-overview.md §6 rule 3).

    uv run python tools/review.py <acceptance id>     e.g. VIS-AC7

Run on Windows after `gh pr checkout <PR>`. Each ticket that owns a [人工]
item registers a function in RECIPES that writes its video or screenshot and
returns the output path.
"""

import sys
from collections.abc import Callable
from pathlib import Path

RECIPES: dict[str, Callable[[], Path]] = {}


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    key = argv[0].upper()
    recipe = RECIPES.get(key)
    if recipe is None:
        known = ", ".join(sorted(RECIPES)) or "none yet"
        print(f"No review recipe for {key}. Registered: {known}.")
        return 1
    print(f"{key}: {recipe()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
