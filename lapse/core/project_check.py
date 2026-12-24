"""Check the values read from project.json (PRJ-R11) and give the safe values that repair them.

`check_data` lists every invalid item of the decoded JSON; `safe_data` returns the data with each
invalid item replaced by its safe value. No Qt, no disk I/O: `lapse.project` reads the files.
"""

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from lapse.core.crop import ASPECTS
from lapse.core.export_settings import (
    CRF_HIGH_QUALITY,
    CRF_LOW_QUALITY,
    ENGINES,
    FRAME_RATES,
    RESOLUTIONS,
    is_crop_position,
)
from lapse.core.project import (
    DeflickerSettings,
    ExportSettings,
    LevelSettings,
    Project,
    _decode,
)
from lapse.core.text import text as _text
from lapse.core.visual import RADIUS_MIN, STRENGTH_MAX, STRENGTH_MIN

TEXT_LIMIT = 60
WHOLE_FILE = "project.json"  # the key of the one item of a file that is no JSON object

_SECTIONS = (
    ("export", "check.name.export", ExportSettings),
    ("level", "check.name.level", LevelSettings),
    ("deflicker", "check.name.deflicker", DeflickerSettings),
)


def _jsonable(value: Any) -> Any:
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value


def value_text(value: Any) -> str:
    """Compact JSON of ``value``, cut to `TEXT_LIMIT` characters and then `…`."""
    text = json.dumps(_jsonable(value), ensure_ascii=False, separators=(",", ":"))
    return text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT] + "…"


@dataclass(frozen=True)
class InvalidItem:
    """One invalid value: ``key`` is stable (`export.fps`), ``value`` the value read as JSON."""

    key: str
    name: str
    value: Any
    value_text: str
    reason: str

    @property
    def message(self) -> str:
        if self.key == WHOLE_FILE:
            return _text("check.message_file", name=self.name, reason=self.reason)
        return _text("check.message", name=self.name, value=self.value_text, reason=self.reason)

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "value": self.value,
            "value_text": self.value_text,
            "reason": self.reason,
            "message": self.message,
        }


class ProjectDamaged(ValueError):
    """project.json holds invalid values (PRJ-R11); ``str(error)`` is one message per line.

    ``project`` is built from the file with each invalid item replaced by its safe value, in
    memory only, or `None` when that cannot be built. Only what does not depend on an invalid item
    may be read from it: `footage`, `cache/` and the frames table. Every checked field of
    ``project`` is a stand-in, not the user's value: it must not be shown as a setting, run on,
    exported with or saved.
    """

    def __init__(self, items: Sequence[InvalidItem], project_dir: Path, project: Project | None):
        super().__init__("\n".join(item.message for item in items))
        self.items = list(items)
        self.project_dir = Path(project_dir)
        self.project = project


def _item(key: str, name: str, value: Any, reason: str) -> InvalidItem:
    value = _jsonable(value)
    return InvalidItem(key, name, value, value_text(value), reason)


def unreadable_item() -> InvalidItem:
    """The item of a project.json that is no JSON object, for example empty or all zeros."""
    return InvalidItem(WHOLE_FILE, WHOLE_FILE, None, "", _text("check.reason.unreadable"))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _or(values: Sequence[Any]) -> str:
    texts = [str(value) for value in values]
    return _text("check.or", head=_text("check.list_sep").join(texts[:-1]), last=texts[-1])


def _resolution_text() -> str:
    return _or([f"{w}×{h}" for w, h in RESOLUTIONS])


def _bool_reason(value: Any) -> str | None:
    return None if isinstance(value, bool) else _text("check.reason.bool")


def _percent_reason(value: Any) -> str | None:
    ok = _is_number(value) and STRENGTH_MIN <= value <= STRENGTH_MAX
    return None if ok else _text("check.reason.percent", low=STRENGTH_MIN, high=STRENGTH_MAX)


# (section, field, name id, check returning the reason or None): the table of PRJ-R11, in order
_FIELDS: tuple[tuple[str, str, str, Any], ...] = (
    (
        "export",
        "size",
        "check.name.export_size",
        lambda v: (
            None
            if isinstance(v, tuple) and v in RESOLUTIONS
            else _text("check.reason.only", choices=_resolution_text())
        ),
    ),
    (
        "export",
        "fps",
        "check.name.export_fps",
        lambda v: (
            None
            if _is_int(v) and v in FRAME_RATES
            else _text("check.reason.only", choices=_or(FRAME_RATES))
        ),
    ),
    (
        "export",
        "crf",
        "check.name.export_crf",
        lambda v: (
            None
            if _is_int(v) and CRF_HIGH_QUALITY <= v <= CRF_LOW_QUALITY
            else _text("check.reason.crf", low=CRF_HIGH_QUALITY, high=CRF_LOW_QUALITY)
        ),
    ),
    (
        "export",
        "engine",
        "check.name.export_engine",
        lambda v: (
            None
            if isinstance(v, str) and v in ENGINES
            else _text("check.reason.only", choices=_or(ENGINES))
        ),
    ),
    ("export", "apply_deflicker", "check.name.export_deflicker", _bool_reason),
    (
        "export",
        "aspect",
        "check.name.export_aspect",
        lambda v: (
            None
            if isinstance(v, str) and v in ASPECTS
            else _text("check.reason.only", choices=_or(ASPECTS))
        ),
    ),
    (
        "export",
        "crop_position",
        "check.name.export_crop_position",
        lambda v: None if is_crop_position(v) else _text("check.reason.percent", low=0, high=1),
    ),
    ("level", "enabled", "check.name.level_enabled", _bool_reason),
    ("level", "strength", "check.name.level_strength", _percent_reason),
    (
        "deflicker",
        "threshold",
        "check.name.deflicker_threshold",
        lambda v: None if _is_number(v) else _text("check.reason.finite"),
    ),
    (
        "deflicker",
        "radius",
        "check.name.deflicker_radius",
        lambda v: (
            None
            if _is_int(v) and v >= RADIUS_MIN
            else _text("check.reason.radius", minimum=RADIUS_MIN)
        ),
    ),
    ("deflicker", "strength", "check.name.deflicker_strength", _percent_reason),
)


def _clip_reason(value: Any, count: int | None) -> str | None:
    if value is None:
        return None
    if not (
        isinstance(value, (list, tuple))
        and len(value) == 2
        and all(_is_int(v) for v in value)
        and 0 <= value[0] <= value[1]
    ):
        return _text("check.reason.clip_range")
    if count is not None and value[1] >= count:
        return _text("check.reason.clip_end." + ("one" if count == 1 else "other"), count=count)
    return None


def _region_reason(value: Any) -> str | None:
    if value is None:
        return None
    ok = (
        isinstance(value, (list, tuple))
        and len(value) == 4
        and all(_is_number(v) and 0 <= v <= 1 for v in value)
        and value[0] < value[2]
        and value[1] < value[3]
    )
    return None if ok else _text("check.reason.region")


def _keyframe_entries(
    keyframes: Mapping[str, Any], frame_names: Sequence[str] | None, duplicates: Sequence[str]
) -> list[tuple[str, list[str], bool]]:
    """(name, reasons, remove) of each keyframe entry that has a problem. A name given twice is
    a problem that keeps the entry (its first one); every other problem removes it."""
    from lapse.sequence_cache import name_key

    known = None if frame_names is None else {name_key(name) for name in frame_names}
    owner: dict[str, str] = {}
    found = []
    for name, value in keyframes.items():
        reasons, remove = [], False
        if not isinstance(value, dict):
            reasons.append(_text("check.reason.object"))
            remove = True
        if known is not None and name_key(name) not in known:
            reasons.append(_text("check.reason.not_a_frame"))
            remove = True
        if name in duplicates:
            reasons.append(_text("check.reason.duplicate"))
        first = owner.setdefault(name_key(name), name)
        if first != name:
            reasons.append(_text("check.reason.same_name", first=first))
            remove = True
        if reasons:
            found.append((name, reasons, remove))
    return found


def check_data(
    data: dict,
    frame_names: Sequence[str] | None = None,
    *,
    duplicate_keyframes: Sequence[str] = (),
) -> list[InvalidItem]:
    """Every invalid item of the raw decoded project.json ``data``, in table order.

    ``frame_names`` is the file column of `cache/frames.csv` when it is known; without it only
    the structure of `clip_range` and `keyframes.*` is checked. A missing or unknown field, the
    schema version and the other keys are not checked. Never raises for a wrong type.
    """
    data = _decode(data)
    count = None if frame_names is None else len(frame_names)
    items = []
    for section, name, _ in _SECTIONS:
        if section in data and not isinstance(data[section], dict):
            items.append(_item(section, _text(name), data[section], _text("check.reason.object")))
    for section, field, name, check in _FIELDS:
        values = data.get(section)
        if isinstance(values, dict) and field in values:
            reason = check(values[field])
            if reason is not None:
                items.append(_item(f"{section}.{field}", _text(name), values[field], reason))
    if "clip_range" in data:
        reason = _clip_reason(data["clip_range"], count)
        if reason is not None:
            items.append(
                _item("clip_range", _text("check.name.clip_range"), data["clip_range"], reason)
            )
    if "keyframes" in data:
        keyframes = data["keyframes"]
        if not isinstance(keyframes, dict):
            items.append(
                _item(
                    "keyframes",
                    _text("check.name.keyframes"),
                    keyframes,
                    _text("check.reason.object"),
                )
            )
        else:
            for name, reasons, _ in _keyframe_entries(keyframes, frame_names, duplicate_keyframes):
                items.append(
                    _item(
                        f"keyframes.{name}",
                        _text("check.name.keyframe", name=value_text(name)),
                        keyframes[name],
                        _text("check.reason_sep").join(reasons),
                    )
                )
    if "region" in data:
        reason = _region_reason(data["region"])
        if reason is not None:
            items.append(_item("region", _text("check.name.region"), data["region"], reason))
    if "mask_transition" in data and not isinstance(data["mask_transition"], bool):
        items.append(
            _item(
                "mask_transition",
                _text("check.name.mask_transition"),
                data["mask_transition"],
                _text("check.reason.bool"),
            )
        )
    return items


def safe_data(
    data: dict,
    items: Sequence[InvalidItem],
    frame_names: Sequence[str] | None = None,
    first_keyframes: Mapping[str, Any] | None = None,
) -> tuple[dict, dict[str, Any]]:
    """A copy of ``data`` with each item of ``items`` replaced by its safe value (PRJ-R11), and the
    new value of each by key (`None` for a keyframe entry that is removed).

    ``first_keyframes`` holds the raw first entry of each keyframe name that is given twice.
    """
    data = _decode(data)
    keys = {item.key for item in items}
    new: dict[str, Any] = {}
    for section, _, default in _SECTIONS:
        defaults = asdict(default())
        if section in keys:
            data[section] = defaults
            new[section] = _jsonable(defaults)
            continue
        for field, value in defaults.items():
            if f"{section}.{field}" in keys:
                data[section][field] = value
                new[f"{section}.{field}"] = _jsonable(value)
    if "clip_range" in keys:
        safe = (0, len(frame_names) - 1) if frame_names else None
        data["clip_range"], data["range_chosen"] = safe, False
        new["clip_range"] = _jsonable(safe)
    if "region" in keys:
        data["region"] = None
        new["region"] = None
    if "mask_transition" in keys:
        data["mask_transition"] = False
        new["mask_transition"] = False
    if "keyframes" in keys:
        data["keyframes"] = {}
        new["keyframes"] = {}
    elif any(key.startswith("keyframes.") for key in keys):
        keyframes = dict(data["keyframes"])
        for name, value in (first_keyframes or {}).items():
            if name in keyframes:
                keyframes[name] = _decode(value)
        for name, _, remove in _keyframe_entries(keyframes, frame_names, ()):
            if remove:
                del keyframes[name]
                new[f"keyframes.{name}"] = None
        for name in first_keyframes or {}:
            if name in keyframes:
                new[f"keyframes.{name}"] = _jsonable(keyframes[name])
        data["keyframes"] = keyframes
    return data, new
