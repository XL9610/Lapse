"""The fixed camera profile of a sequence (spec 12 LC-R17, LC-R18 items 1 to 3, LC-R21).

One DNG camera profile (DCP) per camera model is made once from photos of the clip range and applied
to every frame, so LightCraft no longer fits colour and tone to each photo's embedded JPEG. The
files live in `<project>/look/` (`lapse-<hash>.dcp`, `look.json`); a work folder `cache/look/` holds
the probe renders and is removed afterwards. Everything written goes through `lapse.guard`; the
programs only read the photos.

The decisions that need no program are pure: `frames_by_model`, `pick_samples`, `pick_probes`,
`choose_reference`, `look_check` (reads the project's files only), `look_staleness`. `generate_look`
is the one phase that runs LightCraft: it makes the profile of every model in the clip range and
writes `look/` all at once or not at all (a cancel or a failure removes what it wrote).
`ensure_profiles` imports a profile file into a library and returns the id LightCraft gave it,
matched by file name (never built from a pattern).
"""

import hashlib
import json
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lapse.core.workflow import Status
from lapse.dng import DngError, Tag, build_dcp, profile_name, read_tags
from lapse.guard import (
    PathArg,
    RunCancelled,
    delete,
    make_dir,
    remove_tree,
    replace,
    write_bytes,
    write_text,
)
from lapse.i18n import t
from lapse.lightcraft import (
    LightCraftFormatError,
    LightCraftNotConfigured,
    _call,
    lightcraft_config,
    query_catalog,
)
from lapse.look_stderr import LookLine, parse_profile_stderr
from lapse.look_tone import merge_curves
from lapse.project import open_project
from lapse.sequence_cache import name_key

LOOK_DIR = "look"
LOOK_FILE = "look.json"
WORK_DIR = "look"  # below `cache/`
SAMPLE_COUNT = 30
PROBE_STEP = 3
PROBE_SIZE = 320  # the fit line is the same as at 960 (spec 12 §1.3), at a third of the time
PROBE_QUALITY = 90
LOOK_ENVIRONMENT = "LIGHTCRAFT_CAMERA_PROFILES"
PROFILE_ENVIRONMENT = "LIGHTCRAFT_PROFILE"
BUILTIN, CALIBRATED, SINGLE = "builtin", "calibrated", "single"
PROFILE_AMOUNT = 100.0


class LookError(LightCraftFormatError):
    """The profile cannot be made or a frame cannot use it; the text says what, and the switch."""


@dataclass(frozen=True)
class LookProfile:
    model: str
    file: str  # the DCP's name in `look/`
    sha256: str  # of the file as written
    source: str  # "builtin", "calibrated" or "single"
    samples: tuple[str, ...]
    reference: str
    curves: int


@dataclass(frozen=True)
class LookRecord:
    version: str
    profiles: tuple[LookProfile, ...]

    def profile(self, model: str) -> LookProfile | None:
        return next((p for p in self.profiles if p.model == model), None)


@dataclass(frozen=True)
class LookCheck:
    """`usable` False says why in `reason`: "rebuild", "missing", "version", "model" or "file"."""

    usable: bool
    reason: str | None
    record: LookRecord | None


@dataclass(frozen=True)
class LookStaleness:
    """`stale` with its `reason`: "no_record" (made before the profile existed), "switch" (the
    option changed) or "content" (the profile files changed)."""

    stale: bool
    reason: str | None = None


@dataclass(frozen=True)
class RenderLook:
    """What the render functions need of the fixed look: each frame file's camera model and each
    model's profile file and its SHA-256 (`render_frames(look=...)`)."""

    models: Mapping[str, str]  # frame file name -> camera model
    files: Mapping[str, Path]  # camera model -> profile file in `look/`
    sha: Mapping[str, str]  # camera model -> SHA-256 of that file

    def model_of(self, file: str) -> str:
        return self.models[file]

    def sha_of(self, file: str) -> str:
        return self.sha[self.models[file]]


@dataclass
class LookResult:
    record: LookRecord
    lines: list[str]  # the notes for the text output


# --- pure ------------------------------------------------------------------------------------


def frames_by_model(
    names: Sequence[str], models: Sequence[str | None], first: int, last: int
) -> dict[str, list[tuple[int, str]]]:
    """The clip range's frames `(position, file name)` by camera model, in order (LC-R17 item 1).
    A frame whose model cannot be read raises `LookError` naming the file."""
    by_model: dict[str, list[tuple[int, str]]] = {}
    for position in range(first, last + 1):
        model = models[position]
        if not model:
            raise LookError(t("look.no_model", file=names[position]))
        by_model.setdefault(model, []).append((position, names[position]))
    return by_model


def pick_samples(items: Sequence[Any], count: int = SAMPLE_COUNT) -> list[Any]:
    """`count` items spread evenly (the first and the last included, duplicates dropped), all of
    them when there are fewer (LC-R17 item 3)."""
    if len(items) <= count:
        return list(items)
    indexes = sorted({int(i * (len(items) - 1) / (count - 1)) for i in range(count)})
    return [items[i] for i in indexes]


def pick_probes(samples: Sequence[Any]) -> list[Any]:
    """Every third sample (about ten of thirty)."""
    return list(samples[::PROBE_STEP])


def choose_reference(
    probes: Sequence[tuple[int, str]],
    fits: Mapping[str, Sequence[LookLine]],
    first: int,
    last: int,
) -> tuple[int, str] | None:
    """The probe nearest the middle of the clip range whose fit is complete: it has a `camera look:`
    line, no `camera look partial` and no refusal (LC-R17 item 3). None when there is none."""
    middle = (first + last) / 2
    for position, name in sorted(probes, key=lambda p: (abs(p[0] - middle), p[0])):
        lines = fits.get(name, ())
        if lines and lines[0].complete:
            return position, name
    return None


def choose_fit_reference(
    probes: Sequence[tuple[int, str]],
    fits: Mapping[str, Sequence[LookLine]],
    first: int,
    last: int,
) -> tuple[int, str] | None:
    """The probe nearest the middle of the clip range that has a fit line, complete or not: the
    reference when the photos are too dark for any complete fit (LC-R17 item 8). None when no
    probe has a fit line."""
    middle = (first + last) / 2
    for position, name in sorted(probes, key=lambda p: (abs(p[0] - middle), p[0])):
        if fits.get(name):
            return position, name
    return None


def curves_of(
    fits: Mapping[str, Sequence[LookLine]], source: str, every_fit: bool = False
) -> list[tuple[tuple[float, float], ...]]:
    """The tone curves to merge: built in or calibrated, every fit's (also a partial one); single,
    only complete fits (each curve was fitted with its own matrix), unless ``every_fit`` (photos
    too dark for a complete fit: the colours come from one photo, the tone from all). A photo with
    no line is skipped."""
    out = []
    for lines in fits.values():
        for line in lines:
            if line.knots and (source != SINGLE or line.complete or every_fit):
                out.append(line.knots)
    return out


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_look(project_dir: PathArg) -> LookRecord | None:
    """`look/look.json`, or None when it is missing or not in the shape this writes."""
    path = Path(project_dir) / LOOK_DIR / LOOK_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        profiles = tuple(
            LookProfile(
                p["model"],
                p["file"],
                p["sha256"],
                p["source"],
                tuple(p["samples"]),
                p["reference"],
                p["curves"],
            )
            for p in data["profiles"]
        )
        if not isinstance(data["version"], str) or not profiles:
            return None
        return LookRecord(data["version"], profiles)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def look_check(
    project_dir: PathArg, version: str | None, models: Sequence[str], rebuild: bool = False
) -> LookCheck:
    """Whether the profile in `look/` can be used as it is (LC-R17 item 5). Reads project files
    only. Not usable: ``rebuild`` asked for, `look.json` or a listed file missing or its SHA-256
    different, another LightCraft version, or a model in the clip range the record lacks."""
    if rebuild:
        return LookCheck(False, "rebuild", None)
    record = read_look(project_dir)
    if record is None:
        return LookCheck(False, "missing", None)
    if version is not None and record.version != version:
        return LookCheck(False, "version", record)
    if any(record.profile(model) is None for model in models):
        return LookCheck(False, "model", record)
    for profile in record.profiles:
        path = Path(project_dir) / LOOK_DIR / profile.file
        try:
            if file_sha256(path) != profile.sha256:
                return LookCheck(False, "file", record)
        except OSError:
            return LookCheck(False, "file", record)
    return LookCheck(True, None, record)


def look_value(record: LookRecord | None) -> list[dict[str, str]] | None:
    """What step 4 records as its profile input: the model and SHA-256 of each file, by model."""
    if record is None:
        return None
    return sorted(
        ({"model": p.model, "sha256": p.sha256} for p in record.profiles), key=lambda v: v["model"]
    )


def look_staleness(project_dir: PathArg, fixed_look: bool) -> LookStaleness:
    """Whether step 4 of the project is out of date because of the profile (LC-R21 items 1 to 3).
    Reads project files only; `run_headless` uses it at its start and a window uses it when it
    loads a project.

    Step 4 recorded the profile it was built with (`Project.look_basis`; no record: made without
    the profile). Stale when the option now differs from that (``switch``), when the project has no
    record and the profile is on (``no_record``: the next run makes it and redoes step 4), or when
    the files in `look/` give another value (``content``). A profile that is not usable yet is not
    known to differ: regenerating the same content is no change.
    """
    try:
        project = open_project(Path(project_dir)).project
    except FileNotFoundError:
        return LookStaleness(False)
    if project.workflow.status(4) is not Status.DONE:
        return LookStaleness(False)
    recorded = project.look_basis
    if not fixed_look:
        return LookStaleness(recorded is not None, "switch" if recorded is not None else None)
    if recorded is None:
        return LookStaleness(True, "switch" if project.look_recorded else "no_record")
    current = look_check(project_dir, None, [m["model"] for m in recorded])
    if current.usable and look_value(current.record) != recorded:
        return LookStaleness(True, "content")
    return LookStaleness(False)


def dcp_paths(project_dir: PathArg, record: LookRecord) -> dict[str, Path]:
    """The profile file of each model."""
    return {p.model: Path(project_dir) / LOOK_DIR / p.file for p in record.profiles}


# --- profile ids in a library ----------------------------------------------------------------


def _profile_list(result: Any) -> list[dict[str, str]]:
    command = "profiles.camera"
    if not isinstance(result, dict) or not isinstance(result.get("profiles"), list):
        raise LightCraftFormatError(t("look.profiles_shape", where=f"{command}: result.profiles"))
    for index, item in enumerate(result["profiles"]):
        if not isinstance(item, dict):
            raise LightCraftFormatError(
                t("look.profiles_shape", where=f"{command}: profiles[{index}]")
            )
        for name in ("id", "file"):
            if not isinstance(item.get(name), str):
                raise LightCraftFormatError(
                    t("look.profiles_shape", where=f"{command}: profiles[{index}].{name}")
                )
    return result["profiles"]


def ensure_profiles(
    runner: Callable[..., Any],
    cli: Path,
    library: Path,
    cwd: Path,
    wanted: Mapping[str, Path],
    cancelled: Callable[[], bool] | None = None,
) -> dict[str, str]:
    """The profile id of each model in ``wanted`` (model -> DCP file) in ``library``: a profile not
    listed by `profiles.camera` is imported with `profile.import` and the list read again; one that
    is still missing raises `LightCraftFormatError` (LC-R20 item 1). LightCraft renames the file on
    import (`Profiles\\lapse-lapse-<hash>.dcp`), so a profile is found by its `name`, the
    `ProfileName` written into the file (`dng.profile_name`), never by the file name."""

    def named(model: str, path: Path) -> str:
        return profile_name(model, path.stem.removeprefix("lapse-"))

    def listed() -> dict[str, str]:
        found = _profile_list(_call(runner, cli, library, cwd, "profiles.camera"))
        return {item.get("name"): item["id"] for item in found}

    ids = listed()
    missing = sorted({path for model, path in wanted.items() if named(model, path) not in ids})
    if missing:
        paths = json.dumps({"paths": [str(path) for path in missing]}, ensure_ascii=False)
        result = _call(runner, cli, library, cwd, "profile.import", paths, outputs=[library])
        if isinstance(result, dict) and result.get("failed"):
            raise LightCraftFormatError(t("look.import_failed", file=missing[0].name))
        ids = listed()
    out = {}
    for model, path in wanted.items():
        if named(model, path) not in ids:
            raise LightCraftFormatError(t("look.profile_missing", library=library, file=path.name))
        out[model] = ids[named(model, path)]
    return out


def apply_profiles(
    runner: Callable[..., Any],
    cli: Path,
    library: Path,
    cwd: Path,
    targets: Mapping[int, str],
) -> None:
    """Give each photo id its profile (LC-R18 item 2): select it and merge settings holding only
    `profile`, so the key frame's other grading and its white balance stay as they are."""
    for photo_id, profile_id in targets.items():
        _call(
            runner,
            cli,
            library,
            cwd,
            "library.select",
            json.dumps({"ids": [photo_id]}),
            outputs=[library],
        )
        settings = {"settings": {"profile": {"id": profile_id, "amount": PROFILE_AMOUNT}}}
        _call(runner, cli, library, cwd, "develop.merge", json.dumps(settings), outputs=[library])


def overridden(profile_ids: Mapping[str, str], expected: Mapping[str, str | None]) -> list[str]:
    """The key frames (file name -> the `profile.id` read back) whose profile is not the id
    expected for them (LC-R18 item 3); ``expected`` is file name -> the Lapse profile id."""
    return sorted(
        name for name, got in profile_ids.items() if expected.get(name) not in (None, got)
    )


def keyframe_applier(
    runner: Callable[..., Any],
    library: Path,
    cwd: Path,
    look: RenderLook,
    reapply: Sequence[str] = (),
) -> Callable[[Any], None]:
    """The ``after_import`` of `lightcraft.edit_in_lightcraft` (LC-R18 items 2 and 3): the profile
    of its camera model goes on each newly imported key frame (not on `duplicates`, whose grading
    is the user's) and on the ``reapply`` key frames whose profile was changed in LightCraft; only
    `profile` is written, the white balance and the rest of the grading stay."""

    def apply(imported: Any) -> None:
        cli = lightcraft_config().cli
        assert cli is not None
        photos = {p["id"]: p["fileName"] for p in query_catalog(runner, cli, library, cwd)}
        again = {name_key(name) for name in reapply}
        ids = [i for i in imported.imported if i in photos] + [
            i
            for i, name in photos.items()
            if name_key(name) in again and i not in imported.imported
        ]
        models = {name_key(file): model for file, model in look.models.items()}
        wanted = {
            models[name_key(photos[i])]: look.files[models[name_key(photos[i])]]
            for i in ids
            if name_key(photos[i]) in models
        }
        by_model = ensure_profiles(runner, cli, library, cwd, wanted)
        targets = {
            i: by_model[models[name_key(photos[i])]] for i in ids if name_key(photos[i]) in models
        }
        apply_profiles(runner, cli, library, cwd, targets)

    return apply


@dataclass
class PreparedLook:
    """The profile a run or step 3 uses: the record, what the renders need, the notes to print and
    whether it was made now."""

    record: LookRecord
    look: RenderLook
    lines: list[str]
    generated: bool


def prepare_look(
    project_dir: PathArg,
    footage: Path,
    names: Sequence[str],
    models: Sequence[str | None],
    first: int,
    last: int,
    *,
    version: str,
    runner: Callable[..., Any],
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int, int], None] | None = None,
    rebuild: bool = False,
) -> PreparedLook:
    """The fixed profile of the clip range ``first``..``last`` (LC-R17 items 2 and 5): the one in
    `look/` when `look_check` says it can be used, else made now (`generate_look`). ``names`` and
    ``models`` are the file name and camera model of every frame of the sequence by position.
    This is what step 3 (before it imports the key frames) and step 4 (before the read-back) call;
    `LookError` for a frame whose model cannot be read or a profile that cannot be made."""
    by_model = frames_by_model(names, models, first, last)
    check = look_check(project_dir, version, list(by_model), rebuild)
    lines: list[str] = []
    record = check.record
    if not check.usable:
        made = generate_look(
            project_dir,
            footage,
            by_model,
            first,
            last,
            version=version,
            runner=runner,
            cancelled=cancelled,
            progress=progress,
        )
        record, lines = made.record, made.lines
    assert record is not None
    look = RenderLook(
        {names[p]: model for model, items in by_model.items() for p, _ in items},
        dcp_paths(project_dir, record),
        {p.model: p.sha256 for p in record.profiles},
    )
    return PreparedLook(record, look, lines, not check.usable)


# --- generation ------------------------------------------------------------------------------


def _fits(
    runner,
    cli,
    cwd,
    footage: Path,
    names: Sequence[str],
    work: Path,
    env: Mapping[str, str],
    cancelled,
    model,
    tick,
) -> dict[str, list[LookLine]]:
    """Render each of ``names`` small with the fit printed, `MAX_PARALLEL` at a time, and parse the
    stderr of each. ``tick`` is called in this thread once per finished probe. After an error or a
    cancel no further probe starts and the ones running are stopped (the first error in the order
    of ``names`` is raised; a cancel raises `RunCancelled`); no probe image is left."""
    from lapse.render import MAX_PARALLEL

    stop = threading.Event()

    def halted() -> bool:
        return stop.is_set() or cancelled()

    def probe(index: int, name: str):
        out = work / f"probe-{index}.jpg"
        try:
            if halted():
                return None
            result = runner(
                [
                    cli,
                    "render",
                    footage / name,
                    "-o",
                    out,
                    "--size",
                    str(PROBE_SIZE),
                    "--quality",
                    str(PROBE_QUALITY),
                ],
                outputs=[out],
                cwd=cwd,
                cancelled=halted,
                env=dict(env),
            )
        except BaseException:
            stop.set()
            raise
        finally:
            if out.exists():
                delete(out)
        if result.returncode != 0:
            stop.set()
            raise LookError(t("look.probe_failed", model=model, file=name, code=result.returncode))
        try:
            return parse_profile_stderr(result.stderr.decode("utf-8", errors="replace"))
        except LightCraftFormatError as error:
            stop.set()
            raise LookError(t("look.probe_format", model=model, file=name, detail=error)) from error

    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        futures = [pool.submit(probe, index, name) for index, name in enumerate(names)]
        for future in as_completed(futures):
            if future.exception() is None and future.result() is not None:
                tick()
    fits: dict[str, list[LookLine]] = {}
    for future in futures:
        error = future.exception()
        if error is not None and not isinstance(error, RunCancelled):
            raise error
    if cancelled():
        raise RunCancelled("cancelled")
    for name, future in zip(names, futures, strict=True):
        error = future.exception()
        if error is not None:
            raise error
        fits[name] = future.result()
    return fits


def generate_look(
    project_dir: PathArg,
    footage: Path,
    models: Mapping[str, Sequence[tuple[int, str]]],
    first: int,
    last: int,
    *,
    version: str,
    runner: Callable[..., Any],
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int, int], None] | None = None,
) -> LookResult:
    """Make the profile of every model in ``models`` (model -> its frames of the clip range) and
    write `look/` (LC-R17 items 3, 5, 6 and 8). Raises `LookError` naming model, item and file, and
    `guard.RunCancelled` on a cancel; either way `look/` is as it was and the work folder is gone.
    """
    project_dir = Path(project_dir)
    config = lightcraft_config()
    if config.cli is None:
        raise LightCraftNotConfigured(config.status)
    cli = config.cli
    work = project_dir / "cache" / WORK_DIR
    if work.exists() or work.is_symlink():
        remove_tree(work, project_dir / "cache")
    empty = work / "empty"
    make_dir(empty, parents=True)
    look_dir = project_dir / LOOK_DIR
    written: list[Path] = []
    steps = [0, sum(2 * len(pick_probes(pick_samples(items))) + 2 for items in models.values())]

    def tick() -> None:
        steps[0] += 1
        if progress is not None:
            progress(steps[0], steps[1])

    if progress is not None:
        progress(0, steps[1])
    try:
        profiles: list[LookProfile] = []
        lines: list[str] = []
        files: dict[str, bytes] = {}
        for index, (model, items) in enumerate(sorted(models.items())):
            samples = pick_samples(items)
            probes = pick_probes(samples)
            where = work / f"model-{index}"
            make_dir(where)
            plain = {PROFILE_ENVIRONMENT: "1", LOOK_ENVIRONMENT: str(empty)}
            fits = plain_fits = _fits(
                runner,
                cli,
                project_dir,
                footage,
                [n for _, n in probes],
                where,
                plain,
                cancelled,
                model,
                tick,
            )
            without = sum(1 for lines_ in fits.values() if not lines_)
            if without:
                lines.append(t("look.no_jpeg_line", model=model, count=without))
            reference = choose_reference(probes, fits, first, last)
            builtin = any(line.profile_available for lines_ in fits.values() for line in lines_)
            tuned_fits = None
            dark = False  # no complete fit anywhere: the colours come from one partial fit
            source, env_dir = BUILTIN, empty
            if not builtin:
                calibrated = where / "calibrated"
                make_dir(calibrated)
                runner(
                    [cli, "calibrate", "--out", calibrated, *[footage / n for _, n in samples]],
                    outputs=[calibrated],
                    cwd=project_dir,
                    cancelled=cancelled,
                )
                tick()
                if (calibrated / f"{model}.json").exists():
                    source, env_dir = CALIBRATED, calibrated
                    if reference is None:
                        # no photo fits completely alone; under the merged colours one may (LC-R17
                        # item 3). These are the probes of the tuned pass, so none is added.
                        tuned_fits = _fits(
                            runner,
                            cli,
                            project_dir,
                            footage,
                            [n for _, n in probes],
                            where,
                            {PROFILE_ENVIRONMENT: "1", LOOK_ENVIRONMENT: str(env_dir)},
                            cancelled,
                            model,
                            tick,
                        )
                        reference = choose_reference(probes, tuned_fits, first, last)
                        dark = reference is None
                else:
                    source = SINGLE
                    dark = reference is None
                    if not dark:
                        lines.append(t("look.single_line", model=model, file=reference[1]))
            else:
                steps[1] -= 1  # nothing to calibrate
                dark = reference is None
            if dark:
                reference = choose_fit_reference(probes, plain_fits, first, last)
                if reference is None:
                    raise LookError(t("look.no_reference", model=model))
                source, env_dir = SINGLE, empty
                lines.append(t("look.dark_line", model=model, file=reference[1]))
            dng_path = where / "reference.dng"
            result = runner(
                [cli, "render", footage / reference[1], "-o", dng_path],
                outputs=[dng_path],
                cwd=project_dir,
                cancelled=cancelled,
                env={LOOK_ENVIRONMENT: str(env_dir)},
            )
            if result.returncode != 0 or not dng_path.exists():
                raise LookError(t("look.no_dng", model=model, file=reference[1]))
            try:
                with dng_path.open("rb") as handle:
                    tags: dict[int, Tag] = read_tags(handle)
            except DngError as error:
                raise LookError(
                    t("look.tag_missing", model=model, file=reference[1], detail=str(error))
                ) from error
            finally:
                if dng_path.exists():
                    delete(dng_path)
            tick()
            if dark:
                fits = plain_fits
                if tuned_fits is None:
                    steps[1] -= len(probes)
            elif tuned_fits is not None:
                fits = tuned_fits
            elif source == CALIBRATED:
                tuned = {PROFILE_ENVIRONMENT: "1", LOOK_ENVIRONMENT: str(env_dir)}
                fits = _fits(
                    runner,
                    cli,
                    project_dir,
                    footage,
                    [n for _, n in probes],
                    where,
                    tuned,
                    cancelled,
                    model,
                    tick,
                )
            else:
                steps[1] -= len(probes)
            curves = curves_of(fits, source, every_fit=dark)
            if not curves:
                raise LookError(t("look.no_curve", model=model))
            try:
                dcp = build_dcp(model, tags, merge_curves(curves), hue_sat_optional=dark)
            except DngError as error:
                raise LookError(
                    t("look.tag_missing", model=model, file=reference[1], detail=str(error))
                ) from error
            files[dcp.name] = dcp.data
            profiles.append(
                LookProfile(
                    model,
                    dcp.name,
                    dcp.sha256,
                    source,
                    tuple(n for _, n in samples),
                    reference[1],
                    len(curves),
                )
            )
        record = LookRecord(version, tuple(profiles))
        make_dir(look_dir, parents=True, exist_ok=True)
        for name, data in files.items():
            target = look_dir / name
            if not (target.exists() and file_sha256(target) == hashlib.sha256(data).hexdigest()):
                part = look_dir / (name + ".part")
                write_bytes(part, data)
                replace(part, target)
                written.append(target)
        text = json.dumps(
            {"version": version, "profiles": [_as_dict(p) for p in profiles]},
            ensure_ascii=False,
            indent=1,
        )
        part = look_dir / (LOOK_FILE + ".part")
        write_text(part, text + "\n")
        replace(part, look_dir / LOOK_FILE)
        written.clear()  # committed
        for entry in sorted(look_dir.iterdir()):  # files of an earlier profile or a half write
            if entry.name != LOOK_FILE and entry.name not in files:
                delete(entry)
        return LookResult(record, lines)
    finally:
        for path in written:
            if path.exists():
                delete(path)
        if work.exists():
            remove_tree(work, project_dir / "cache")


def _as_dict(profile: LookProfile) -> dict[str, Any]:
    return {
        "model": profile.model,
        "file": profile.file,
        "sha256": profile.sha256,
        "source": profile.source,
        "samples": list(profile.samples),
        "reference": profile.reference,
        "curves": profile.curves,
    }
