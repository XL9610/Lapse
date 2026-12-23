"""Masks between keyframes (TR-R10): which masks match, how their numbers move, which do not.
Pure functions, no Qt, no disk I/O. The numbers go through `transition.interpolator`, the same
routine the other parameters use (linear or smooth)."""

import copy
import itertools
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from lapse.core.transition import CURVES, _is_num, interpolator

REASONS = ("missing", "different", "unsupported")

# The numbers of a shape that move, by `shape.kind`; `adjust` moves every number it holds.
SHAPE_NUMBERS: dict[str, tuple[tuple[str, ...], ...]] = {
    "linear": (("start", "x"), ("start", "y"), ("end", "x"), ("end", "y")),
    "radial": (("center", "x"), ("center", "y"), ("rx",), ("ry",), ("angle",), ("feather",)),
}


def _get(node: Any, path: Sequence[Any]) -> Any:
    for part in path:
        if isinstance(node, Mapping):
            node = node.get(part)
        elif isinstance(node, Sequence) and not isinstance(node, str) and isinstance(part, int):
            node = node[part] if part < len(node) else None
        else:
            return None
    return node


def _paths(mask: Mapping) -> list[tuple[Any, ...]]:
    """The places in ``mask`` that hold a number which moves."""
    found: list[tuple[Any, ...]] = [("adjust", k) for k, v in mask["adjust"].items() if _is_num(v)]
    for i, component in enumerate(mask["components"]):
        for part in SHAPE_NUMBERS.get(component["shape"]["kind"], ()):
            if _is_num(_get(component["shape"], part)):
                found.append(("components", i, "shape", *part))
    return found


def _numbers(mask: Mapping) -> dict:
    """The moving numbers of ``mask`` as nested dicts, the shape `transition.interpolator` takes."""
    out: dict = {}
    for path in _paths(mask):
        node = out
        for part in path[:-1]:
            node = node.setdefault(str(part), {})
        node[str(path[-1])] = _get(mask, path)
    return out


def _with_numbers(mask: Mapping, numbers: Mapping) -> dict:
    """A copy of ``mask`` whose moving numbers are taken from ``numbers`` where it has them."""
    out = copy.deepcopy(dict(mask))
    for path in _paths(mask):
        value = _get(numbers, [str(part) for part in path])
        if value is not None:
            node = out
            for part in path[:-1]:
                node = node[part]
            node[path[-1]] = value
    return out


def _unwrap_angles(numbers: Sequence[dict]) -> None:
    """Turn each component's `angle` along a run of keyframes by the shorter way (TR-R10 item 2):
    an ellipse is the same after 180 degrees, so each angle becomes the stored one plus a multiple
    of 180 that lies nearest the one before (exactly 90 apart: the adding direction)."""
    for i in numbers[0].get("components", {}):
        previous = None
        for item in numbers:
            shape = item["components"][i]["shape"]
            if "angle" not in shape:
                continue
            if previous is not None:
                step = 90 - ((90 - (shape["angle"] - previous)) % 180)
                if step != shape["angle"] - previous:
                    shape["angle"] = previous + step
            previous = shape["angle"]


def mismatch(a: Mapping, b: Mapping) -> str | None:
    """None when masks ``a`` and ``b`` (same `id`, in two keyframes) match (TR-R10 item 1), else
    the reason code: "unsupported" (a component is not a linear or radial gradient) or
    "different" (anything else that differs)."""
    parts = [*a["components"], *b["components"]]
    if any(c["shape"]["kind"] not in SHAPE_NUMBERS for c in parts):
        return "unsupported"
    if len(a["components"]) != len(b["components"]) or a["invert"] != b["invert"]:
        return "different"
    for x, y in zip(a["components"], b["components"], strict=True):
        if (
            x["op"] != y["op"]
            or x["invert"] != y["invert"]
            or x["shape"]["kind"] != y["shape"]["kind"]
            or x["shape"].get("invert") != y["shape"].get("invert")
        ):
            return "different"
    return None


def _by_id(masks: Sequence[Mapping]) -> dict[Any, Mapping]:
    found: dict[Any, Mapping] = {}
    for mask in masks:
        found.setdefault(mask["id"], mask)
    return found


def _pair_reasons(a: Sequence[Mapping], b: Sequence[Mapping]) -> list[tuple[Mapping, str | None]]:
    """Each mask of ``a``, then each only in ``b``, with the reason it does not move or None."""
    in_a, in_b = _by_id(a), _by_id(b)
    pairs = [(m, "missing" if m["id"] not in in_b else mismatch(m, in_b[m["id"]])) for m in a]
    return pairs + [(m, "missing") for m in b if m["id"] not in in_a]


def mask_notes(keys: Sequence[tuple[int, Mapping]], names: Sequence[str]) -> list[dict]:
    """Every mask that does not move between two neighbouring keyframes (TR-R10 item 5), in
    keyframe order: ``{"from", "to", "mask_id", "name", "reason"}``, files named by ``names``."""
    notes = []
    for (pa, a), (pb, b) in itertools.pairwise(keys):
        for mask, reason in _pair_reasons(a["masks"], b["masks"]):
            if reason is not None:
                notes.append(
                    {
                        "from": names[pa],
                        "to": names[pb],
                        "mask_id": mask["id"],
                        "name": mask["name"],
                        "reason": reason,
                    }
                )
    return notes


def mask_interpolator(
    keys: Sequence[tuple[int, Mapping]], curve: str = "linear"
) -> Callable[[int], list[dict]]:
    """A function giving the masks at a position from ``(position, params)`` keyframes (TR-R10).

    Keyframes are ascending. On a keyframe the masks are its own; outside them the nearest one's.
    Between two, the masks of the first keyframe in its order, each one that matches its partner
    in the second with its numbers moved, the others unchanged. ``curve`` is as in
    `transition.interpolator`; smooth runs over the keyframes in a row where the mask matches.
    Every result is a fresh copy.
    """
    if curve not in CURVES:
        raise ValueError(f"curve must be one of {CURVES}, got {curve!r}")
    if not keys:
        raise ValueError("keys must not be empty")
    positions = [p for p, _ in keys]
    if any(p0 >= p1 for p0, p1 in itertools.pairwise(positions)):
        raise ValueError("keyframe positions must be strictly ascending")
    masks = [_by_id(p["masks"]) for _, p in keys]
    moving = [
        {mask["id"] for mask, reason in _pair_reasons(a["masks"], b["masks"]) if reason is None}
        for (_, a), (_, b) in itertools.pairwise(keys)
    ]
    runs: dict[tuple[int, int, Any], Callable[[int], dict]] = {}

    def run_at(segment: int, mask_id: Any) -> Callable[[int], dict]:
        first = segment
        while first > 0 and mask_id in moving[first - 1]:
            first -= 1
        last = segment + 1
        while last < len(positions) - 1 and mask_id in moving[last]:
            last += 1
        if (first, last, mask_id) not in runs:
            numbers = [_numbers(masks[j][mask_id]) for j in range(first, last + 1)]
            _unwrap_angles(numbers)
            runs[first, last, mask_id] = interpolator(
                list(zip(positions[first : last + 1], numbers, strict=True)), curve
            )
        return runs[first, last, mask_id]

    def at(position: int) -> list[dict]:
        if position <= positions[0]:
            return copy.deepcopy(list(keys[0][1]["masks"]))
        if position >= positions[-1]:
            return copy.deepcopy(list(keys[-1][1]["masks"]))
        segment = max(i for i, p in enumerate(positions) if p <= position)
        if position == positions[segment]:
            return copy.deepcopy(list(keys[segment][1]["masks"]))
        return [
            _with_numbers(m, run_at(segment, m["id"])(position))
            if m["id"] in moving[segment]
            else copy.deepcopy(dict(m))
            for m in keys[segment][1]["masks"]
        ]

    return at
