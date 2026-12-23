"""The `[profile]` lines of LightCraft's stderr with `LIGHTCRAFT_PROFILE=1` (spec 12 §1.3, LC-R17
item 3, LC-R20 item 3). Pure.

One line per photo has the shape (numbers shortened here)
`[profile] Arw camera look: [[3.81,-2.74,-0.07],[…],[…]], CameraTone { knots: [[0.0019,0.0012],…],
chroma: [8 numbers] }, hue/sat table true, camera profile available true, DRO tone replaced false`.
Only the line with `CameraTone` is the fit; every other line, even one with `camera look:` in it
(clipped pixels, refitted or refused matrices: attempts, not results), is information and skipped.
A photo whose fit is only partial has a `camera look partial (tone, chroma) …` line before the fit
line, and then an identity matrix and `hue/sat table false`. A photo with no embedded JPEG, or one
that already has a profile applied, has no fit line at all.
"""

import re
from dataclasses import dataclass

from lapse.lightcraft import LightCraftFormatError

LOOK_STDERR_SHAPE = "[profile]: camera look: 这一行的结构不认识"
LOOK_STDERR_LONG = "[profile]: camera look: 这一行有 {count} 个字符，比拟合行可能的长度长得多"
LOOK_STDERR_MATRIX = "[profile]: 矩阵不是 3×3（{count} 个数）"
LOOK_STDERR_KNOTS = "[profile]: 影调结点不是成对的（{count} 个数）"

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
MAX_LINE = 8192  # a real fit line is about 1 KB; a longer one is not matched at all
_ROW = r"\[[^\[\]]*\]"
# brackets cannot nest inside a row and every gap between two rows can be matched only one way
# (white space, then at most one comma with its white space), so a failed match does not try
# splits of the same text: the cost grows with the length of the line, not with its power
_LINE = re.compile(
    rf"camera look:\s*(?P<matrix>\[{_ROW}(?:\s*,\s*{_ROW})*\])\s*,\s*CameraTone\s*\{{\s*knots:\s*"
    rf"(?P<knots>\[\s*(?:{_ROW}\s*(?:,\s*)?)*\])\s*,\s*chroma:\s*(?P<chroma>{_ROW})\s*\}}\s*,"
    r"\s*hue/sat table\s*(?P<hue>true|false)\s*,"
    r"\s*camera profile available\s*(?P<available>true|false)\s*,"
    r"\s*DRO tone replaced\s*(?P<dro>true|false)"
)


@dataclass(frozen=True)
class LookLine:
    """What the fit of one photo said."""

    matrix: tuple[tuple[float, float, float], ...]
    knots: tuple[tuple[float, float], ...]
    chroma: tuple[float, ...]
    hue_sat_table: bool
    profile_available: bool  # a camera profile exists for this model (built in, or the user's)
    dro_replaced: bool
    partial: bool  # a `camera look partial` line came before

    @property
    def complete(self) -> bool:
        return not self.partial and self.hue_sat_table


def _numbers(text: str, what: str) -> list[float]:
    return [float(n) for n in _NUMBER.findall(text)]


def parse_profile_stderr(text: str) -> list[LookLine]:
    """The fit lines of ``text`` in order; an empty list when there is none (no embedded JPEG, or
    a profile already applied). Raises `LightCraftFormatError` naming the field for a line that has
    the shape but not the structure (LC-R8), never guesses."""
    lines: list[LookLine] = []
    partial = False
    for raw in text.splitlines():
        if "camera look partial" in raw:
            partial = True
            continue
        if "CameraTone" not in raw:
            continue
        if len(raw) > MAX_LINE:
            raise LightCraftFormatError(LOOK_STDERR_LONG.format(count=len(raw)))
        start = raw.find("camera look:")
        found = _LINE.search(raw, start) if start >= 0 else None
        if found is None:
            raise LightCraftFormatError(LOOK_STDERR_SHAPE)
        matrix = _numbers(found["matrix"], "matrix")
        if len(matrix) != 9:
            raise LightCraftFormatError(LOOK_STDERR_MATRIX.format(count=len(matrix)))
        knots = _numbers(found["knots"], "knots")
        if not knots or len(knots) % 2:
            raise LightCraftFormatError(LOOK_STDERR_KNOTS.format(count=len(knots)))
        lines.append(
            LookLine(
                tuple(tuple(matrix[i : i + 3]) for i in range(0, 9, 3)),
                tuple((knots[i], knots[i + 1]) for i in range(0, len(knots), 2)),
                tuple(_numbers(found["chroma"], "chroma")),
                found["hue"] == "true",
                found["available"] == "true",
                found["dro"] == "true",
                partial,
            )
        )
        partial = False
    return lines
