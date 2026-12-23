"""What a LightCraft read-back changed (LC-AC6, LC-AC13): plain data, no Qt, no I/O.

`diff_params` compares two `develop.get` results, `param_label` names a changed parameter in the
current language (UI-R7: never the dotted path) and `grade_summary` is the one sentence shown by
the command line and the window.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lapse.core.text import text

LABELS = frozenset(
    {
        "light.exposure",
        "light.contrast",
        "light.highlights",
        "light.shadows",
        "light.whites",
        "light.blacks",
        "wb.temp",
        "wb.tint",
        "wb.mode",
        "color.saturation",
        "color.vibrance",
        "effects.clarity",
        "effects.texture",
        "effects.dehaze",
        "masks",
    }
)

GROUPS = frozenset(
    {
        "light",
        "wb",
        "color",
        "effects",
        "curve",
        "mixer",
        "bw_mix",
        "calibration",
        "grading",
        "detail",
        "optics",
        "geometry",
        "crop",
        "vignette",
        "grain",
        "lens_blur",
        "enhance",
        "profile",
        "point_colors",
        "red_eye",
        "spots",
        "masks",
        "treatment",
        "process",
        "version",
        "orientation",
        "disabled_sections",
    }
)


def diff_params(old: dict[str, Any], new: dict[str, Any], prefix: str = "") -> list[str]:
    """The sorted dotted paths of the leaves that differ; a list or other non-dict is one leaf."""
    paths = []
    for key in sorted(old.keys() | new.keys()):
        path = f"{prefix}{key}"
        if key not in old or key not in new:
            paths.append(path)
        elif isinstance(old[key], dict) and isinstance(new[key], dict):
            paths.extend(diff_params(old[key], new[key], f"{path}."))
        elif old[key] != new[key]:
            paths.append(path)
    return paths


def param_label(path: str) -> str:
    """The display name of a parameter path in the current language."""
    if path in LABELS:
        return text(f"grade.label.{path.replace('.', '_')}")
    group = path.split(".")[0]
    return text(f"grade.group.{group}" if group in GROUPS else "grade.other")


@dataclass(frozen=True)
class GradeChange:
    keyframe: str
    params: tuple[str, ...]


def grade_summary(changes: list[GradeChange], *, frames: int = 2, labels: int = 3) -> str:
    """One sentence: the first ``frames`` key frames with at most ``labels`` names each."""
    if not changes:
        return text("grade.none")
    parts = []
    for change in changes[:frames]:
        names = list(dict.fromkeys(param_label(p) for p in sorted(change.params)))
        line = text(
            "grade.item",
            name=Path(change.keyframe).stem,
            labels=text("grade.label_sep").join(names[:labels]),
        )
        if len(names) > labels:
            line += text("grade.more", count=len(names) - labels)
        parts.append(line)
    if len(changes) > frames:
        parts.append(
            text(
                "grade.frames_changed." + ("one" if len(changes) == 1 else "other"),
                count=len(changes),
            )
        )
    return text("grade.part_sep").join(parts)
