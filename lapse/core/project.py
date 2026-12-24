"""The project model persisted in project.json (PRJ-R2, PRJ-R3) and its JSON codec.

No Qt, no disk I/O. Tuples are stored as ``{"$tuple": [...]}``; a dict whose only key is a tag
is wrapped as ``{"$dict": {...}}`` so it never reads back as a tagged value. Enums are stored by
member name.
"""

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from lapse.core.visual import DEFAULT_STRENGTH, DEFAULT_THRESHOLD, RADIUS
from lapse.core.workflow import Change, Status, StepRecord, Workflow, dependencies

SCHEMA_VERSION = 1

_TUPLE = "$tuple"
_DICT = "$dict"


class NewerSchemaError(ValueError):
    """project.json was written by a newer Lapse with a higher schema version."""


@dataclass
class LevelSettings:
    """TR-R4: level is on by default; strength is a percentage."""

    enabled: bool = True
    strength: float = 100.0


@dataclass
class DeflickerSettings:
    """VIS-R5 threshold T and VIS-R6 window radius and strength."""

    threshold: float = DEFAULT_THRESHOLD
    radius: int = RADIUS
    strength: float = DEFAULT_STRENGTH


@dataclass
class ExportSettings:
    """EXP-R2. ``size`` is (width, height); ``engine`` is "lightcraft" or "fallback"; ``aspect``
    is one of `crop.ASPECTS` and ``crop_position`` 0 to 1 along what is cut (#290)."""

    size: tuple[int, int] = (1920, 1080)
    fps: int = 30
    crf: int = 18
    apply_deflicker: bool = False
    engine: str = "lightcraft"
    output: str | None = None
    aspect: str = "auto"
    crop_position: float = 0.5


@dataclass
class LightCraftRecord:
    """LC-R16: what step 4's read-back saw. `version` is the `--version` number (or "unknown");
    `lenses` is the lens database's lens count, None when it was not recorded; `process` is the
    `develop.get` `process` of a photo this LightCraft imports (the key frames were migrated to
    it), None when not known. `verified` is the version under which the key frame library passed
    the check of LC-R16 item 4 (written only after it passed), None before."""

    version: str
    lenses: int | None = None
    process: int | None = None
    verified: str | None = None
    scale: str | None = None  # the fresh import's white balance scale when verified ("" none)


@dataclass
class Project:
    footage: Path
    clip_range: tuple[int, int] | None = None
    xmp_told: bool = False  # LC-R11: the user was told the XMP files are ignored
    keyframes: dict[str, dict] = field(default_factory=dict)
    level: LevelSettings = field(default_factory=LevelSettings)
    deflicker: DeflickerSettings = field(default_factory=DeflickerSettings)
    export: ExportSettings = field(default_factory=ExportSettings)
    workflow: Workflow = field(default_factory=Workflow)
    curve: str = "linear"  # TR-R9: "linear" or "smooth"
    mask_transition: bool = False  # TR-R10: masks move between key frames
    region: tuple[float, float, float, float] | None = None  # SEQ-R9, grid-aligned, 0..1
    range_chosen: bool = False  # SEQ-R11: the user has settled the clip range; state only
    lightcraft: LightCraftRecord | None = None  # LC-R16; None: made before it was recorded
    # the fixed camera profile step 4 was built with (LC-R21): [{"model", "sha256"}] by model, None
    # when it was built without; `look_recorded` False: made before the profile existed
    look_basis: list[dict[str, str]] | None = None
    look_recorded: bool = False
    # TR-R3, KF-R6: the as-shot white balance [temp, tint] (kelvin scale) of the photo of each key
    # frame that takes part without having been graded, and of the first frame of the clip range
    # when no key frame does; read once in step 3, written only when there is one
    own_wb: dict[str, list[float]] = field(default_factory=dict)


def _encode(value: Any) -> Any:
    """A JSON-ready copy of ``value``; raises TypeError for anything outside the plain types."""
    kind = type(value)
    if value is None or kind in (bool, int, float, str):
        return value
    if kind is list:
        return [_encode(item) for item in value]
    if kind is tuple:
        return {_TUPLE: [_encode(item) for item in value]}
    if kind is dict:
        for key in value:
            if type(key) is not str:
                raise TypeError(f"cannot save a dict key of type {type(key).__name__}: {key!r}")
        encoded = {key: _encode(item) for key, item in value.items()}
        if len(encoded) == 1 and next(iter(encoded)) in (_TUPLE, _DICT):
            return {_DICT: encoded}
        return encoded
    raise TypeError(f"cannot save a value of type {kind.__name__} in project.json")


def _decode(value: Any) -> Any:
    if isinstance(value, list):
        return [_decode(item) for item in value]
    if isinstance(value, dict):
        if len(value) == 1 and _TUPLE in value:
            return tuple(_decode(item) for item in value[_TUPLE])
        if len(value) == 1 and _DICT in value:
            return {key: _decode(item) for key, item in value[_DICT].items()}
        return {key: _decode(item) for key, item in value.items()}
    return value


def _encode_changes(values: dict[Change, Any]) -> dict[str, Any]:
    return {change.name: _encode(value) for change, value in values.items()}


def _decode_changes(data: dict[str, Any]) -> dict[Change, Any]:
    return {Change[name]: _decode(value) for name, value in data.items()}


def _unrecorded(step: int, status: Status, basis: dict[Change, Any]) -> dict[Change, Any]:
    """A finished step of a project saved before a setting existed has no basis for it: record it
    as `None` (never recorded), which `Workflow.adopt_unrecorded` fills in on the first change. An
    old 不需要 has no basis at all: it is stale and judged again once."""
    if status is Status.NOT_DONE:
        return basis
    return dict.fromkeys(dependencies(step)) | basis


def _region(value: Any) -> tuple[float, float, float, float] | None:
    value = _decode(value)
    return None if value is None else tuple(float(v) for v in value)


def to_dict(project: Project, *, with_footage: bool = True) -> dict:
    """``project`` as a JSON-serialisable dict with a top-level ``schema_version``.

    With ``with_footage`` false the ``footage`` key is left out (project data in the photo
    folder's ``.lapse``, PRJ-R1: no absolute path of the photo folder is stored).
    """
    workflow = project.workflow
    data = {
        "schema_version": SCHEMA_VERSION,
        "footage": str(project.footage),
        "clip_range": _encode(project.clip_range),
        "xmp_told": project.xmp_told,
        "keyframes": _encode(project.keyframes),
        "level": _encode(asdict(project.level)),
        "curve": project.curve,
        "mask_transition": project.mask_transition,
        "region": _encode(project.region),
        "range_chosen": project.range_chosen,
        "deflicker": _encode(asdict(project.deflicker)),
        "export": _encode(asdict(project.export)),
        "workflow": {
            "inputs": _encode_changes(workflow.inputs),
            "steps": {
                str(step): {"status": record.status.name, "basis": _encode_changes(record.basis)}
                | ({"upstream": list(record.upstream)} if record.upstream else {})
                for step, record in workflow.steps.items()
            },
            "runs": {str(step): count for step, count in workflow.runs.items()},
            "exported": {str(step): token for step, token in workflow.exported.items()},
        }
        | ({"film_engine": workflow.film_engine} if workflow.film_engine != "lightcraft" else {}),
    }
    if project.lightcraft is not None:
        data["lightcraft"] = asdict(project.lightcraft)
    if project.look_recorded:
        data["look_basis"] = project.look_basis
    if project.own_wb:
        data["own_wb"] = project.own_wb
    if not with_footage:
        del data["footage"]
    return data


def check_schema(data: dict) -> None:
    """Refuse an invalid `schema_version` (`ValueError`) or one newer than `SCHEMA_VERSION`."""
    version = data.get("schema_version")
    if type(version) is not int or version < 1:
        raise ValueError(f"project.json has an invalid schema_version: {version!r}")
    if version > SCHEMA_VERSION:
        raise NewerSchemaError(
            f"project.json has schema version {version}, but this Lapse reads up to version "
            f"{SCHEMA_VERSION}; a newer Lapse is needed to open it"
        )


def from_dict(data: dict, footage: Path | None = None) -> Project:
    """The Project stored in ``data``; refuses a schema newer than ``SCHEMA_VERSION``.

    The footage folder is ``footage`` when given, else ``data["footage"]``; with neither the
    data is refused with `ValueError`.
    """
    check_schema(data)
    if footage is None:
        if "footage" not in data:
            raise ValueError("project.json has no footage folder and none was given")
        footage = data["footage"]
    workflow = data["workflow"]
    record = data.get("lightcraft")
    return Project(
        footage=Path(footage),
        clip_range=_decode(data["clip_range"]),
        xmp_told=data.get("xmp_told", False),
        keyframes=_decode(data["keyframes"]),
        level=LevelSettings(**_decode(data["level"])),
        curve=data.get("curve", "linear"),
        mask_transition=data.get("mask_transition", False),
        region=_region(data.get("region")),
        range_chosen=data.get("range_chosen", data["clip_range"] is not None),
        lightcraft=None if record is None else LightCraftRecord(**record),
        look_basis=data.get("look_basis"),
        look_recorded="look_basis" in data,
        own_wb={name: list(pair) for name, pair in data.get("own_wb", {}).items()},
        deflicker=DeflickerSettings(**_decode(data["deflicker"])),
        export=ExportSettings(**_decode(data["export"])),
        workflow=Workflow(
            inputs=dict.fromkeys(Change) | _decode_changes(workflow["inputs"]),
            steps={
                int(step): StepRecord(
                    Status[record["status"]],
                    _unrecorded(
                        int(step), Status[record["status"]], _decode_changes(record["basis"])
                    ),
                    tuple(record.get("upstream", ())),
                )
                for step, record in workflow["steps"].items()
            },
            runs={int(step): n for step, n in workflow.get("runs", {}).items()},
            exported={int(step): n for step, n in workflow.get("exported", {}).items()},
            film_engine=workflow.get("film_engine", "lightcraft"),
        ),
    )
