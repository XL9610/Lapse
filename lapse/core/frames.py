"""ARW folder listing, per-frame EXIF, sort order and camera exposure E (SEQ-R1, SEQ-R2).

No Qt, no disk writes.
"""

import math
import os
import re
import struct
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import exifread

_DATETIME_RE = re.compile(r"^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})$")
_SUB_IFDS = 0x014A
_DATA_TAGS = {0x0111: 0x0117, 0x0144: 0x0145}  # the offsets of strips, of tiles: their byte counts
_TIFF_KINDS = {3: "H", 4: "L"}


@dataclass(frozen=True)
class FrameMeta:
    path: Path
    capture_time: datetime | None
    shutter_s: float | None
    aperture: float | None
    iso: float | None
    exposure_mode: str | None
    camera_model: str | None
    metadata_missing: bool
    camera_ev: float
    cut_short: bool = False


@dataclass(frozen=True)
class LoadSummary:
    frame_count: int
    sort_basis: str
    missing_metadata: int
    missing_time: int = 0  # any photo without a time sorts them all by file name


@dataclass(frozen=True)
class LoadedSequence:
    frames: list[FrameMeta]
    summary: LoadSummary


def natural_key(name: str) -> list[int | str]:
    """Chunk into ints and lowercase strings so DSC9 < DSC10."""
    return [int(p) if p.isdecimal() else p.lower() for p in re.split(r"(\d+)", name)]


def list_arw(folder) -> list[Path]:
    """Regular files directly inside ``folder`` with a ``.arw`` suffix in any case."""
    return [p for p in Path(folder).iterdir() if p.suffix.lower() == ".arw" and p.is_file()]


def read_tags(path) -> dict[str, str]:
    """EXIF tags as display strings; ``{}`` on any failure."""
    try:
        with open(path, "rb") as f:
            tags = exifread.process_file(f, details=False)
        return {str(k): str(v) for k, v in tags.items()}
    except Exception:
        return {}


def _tiff_directory(f, order: str, at: int, size: int) -> dict[int, tuple[int, ...]]:
    """The whole-number tags of the TIFF directory at ``at``; ``size`` is that of the file."""
    f.seek(at)
    (entries,) = struct.unpack(order + "H", f.read(2))
    found = {}
    for tag, kind, count, value in struct.iter_unpack(order + "HHL4s", f.read(12 * entries)):
        if kind not in _TIFF_KINDS:
            continue
        form = f"{order}{count}{_TIFF_KINDS[kind]}"
        length = struct.calcsize(form)
        if length > len(value):
            f.seek(struct.unpack(order + "L", value)[0])
            value = f.read(min(length, size))
        found[tag] = struct.unpack(form, value[:length])
    return found


def is_cut_short(path) -> bool:
    """Whether the picture data of a photo ends past the end of its file, as after an interrupted
    copy: LibRaw and LightCraft open some of these files and give a wrong picture.

    Reads only the TIFF directories: the strips and tiles of the first one and its SubIFDs. False
    for a file without readable directories (it does not decode at all). Data that is there but
    was filled with zeros is not found: that takes a full decode.
    """
    try:
        with open(path, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            head = f.read(8)
            order = {b"II*\0": "<", b"MM\0*": ">"}[head[:4]]
            first = _tiff_directory(f, order, struct.unpack(order + "L", head[4:])[0], size)
            subs = [_tiff_directory(f, order, at, size) for at in first.get(_SUB_IFDS, ())]
    except (OSError, KeyError, struct.error, OverflowError):
        return False
    return any(
        start + length > size
        for tags in (first, *subs)
        for starts, lengths in _DATA_TAGS.items()
        for start, length in zip(tags.get(starts, ()), tags.get(lengths, ()), strict=False)
    )


def _positive(value: str | None) -> float | None:
    """``"a/b"`` or a decimal (optional trailing ``s``) as a positive float, else None."""
    try:
        t = value.strip()
        if t.endswith("s"):
            t = t[:-1]
        if "/" in t:
            num, den = t.split("/", 1)
            x = float(num) / float(den)
        else:
            x = float(t)
    except (AttributeError, ValueError, ZeroDivisionError):
        return None
    return x if math.isfinite(x) and x > 0 else None


def _iso(value: str | None) -> float | None:
    m = re.match(r"\s*\[?\s*(\d+)", value or "")
    x = float(m.group(1)) if m else 0.0
    return x if math.isfinite(x) and x > 0 else None


def _text(value: str | None) -> str | None:
    t = (value or "").strip()
    return t or None


def _capture_time(tags: Mapping[str, str]) -> datetime | None:
    m = _DATETIME_RE.match((tags.get("EXIF DateTimeOriginal") or "").strip())
    if not m:
        return None
    sub = (tags.get("EXIF SubSecTimeOriginal") or "").strip()
    micro = int((sub + "000000")[:6]) if sub.isdecimal() else 0
    try:
        return datetime(*(int(g) for g in m.groups()), micro)
    except ValueError:
        return None


def parse_tags(path, tags: Mapping[str, str]) -> FrameMeta:
    """Plain values from ``read_tags`` output; ``camera_ev`` is NaN until ``camera_exposure``."""
    try:
        fields = (
            _capture_time(tags),
            _positive(tags.get("EXIF ExposureTime")),
            _positive(tags.get("EXIF FNumber")),
            _iso(tags.get("EXIF ISOSpeedRatings")),
            _text(tags.get("EXIF ExposureProgram")),
            _text(tags.get("Image Model")),
        )
    except Exception:
        fields = (None,) * 6
    return FrameMeta(Path(path), *fields, any(f is None for f in fields), math.nan)


def sort_frames(frames: Sequence[FrameMeta]) -> tuple[list[FrameMeta], str]:
    """By capture time then natural filename when every frame has a time, else filename only."""
    if frames and all(f.capture_time is not None for f in frames):
        ordered = sorted(frames, key=lambda f: (f.capture_time, natural_key(f.path.name)))
        return ordered, "capture_time"
    return sorted(frames, key=lambda f: natural_key(f.path.name)), "filename"


def _raw_exposure(f: FrameMeta, no_aperture: float | None = None) -> float:
    """log2(shutter_s * iso / aperture**2) as a sum of logs; NaN on any failure or non-finite.
    ``no_aperture`` stands in for an aperture that is not known."""
    try:
        aperture = no_aperture if f.aperture is None else f.aperture
        e = math.log2(f.shutter_s) + math.log2(f.iso) - 2 * math.log2(aperture)
    except Exception:
        return math.nan
    return e if math.isfinite(e) else math.nan


def camera_exposure(frames: Sequence[FrameMeta]) -> list[float]:
    """E per frame relative to the first frame with a finite E.

    When no frame has an aperture (a lens without contacts), shutter and ISO alone give E: the
    aperture is taken as one that does not change.
    """
    manual_lens = all(f.aperture is None for f in frames)
    raw = [_raw_exposure(f, 1.0 if manual_lens else None) for f in frames]
    ref = next((e for e in raw if math.isfinite(e)), math.nan)
    return [e - ref for e in raw]


def _load_frame(path: Path, reader: Callable[[Path], Mapping[str, str]]) -> FrameMeta:
    """One frame; any exception or non-finite E flags only this frame as metadata missing."""
    try:
        meta = parse_tags(path, reader(path))
        if not math.isfinite(_raw_exposure(meta)):
            meta = replace(meta, metadata_missing=True)
    except Exception:
        meta = parse_tags(path, {})
    return replace(meta, cut_short=is_cut_short(path))


class LoadCancelled(Exception):
    """`load_folder` stopped reading because its ``cancelled`` check turned true."""


def _no_cancel() -> bool:
    return False


def load_folder(
    folder,
    reader: Callable[[Path], Mapping[str, str]] = read_tags,
    cancelled: Callable[[], bool] = _no_cancel,
) -> LoadedSequence:
    """List, read, parse, sort and compute E for the ARW files in ``folder``.

    ``cancelled`` is tested before each photo's tags are read; once true `LoadCancelled` is raised.
    """
    loaded = []
    for path in list_arw(folder):
        if cancelled():
            raise LoadCancelled
        loaded.append(_load_frame(path, reader))
    ordered, basis = sort_frames(loaded)
    frames = [
        replace(f, camera_ev=e) for f, e in zip(ordered, camera_exposure(ordered), strict=True)
    ]
    summary = LoadSummary(
        frame_count=len(frames),
        sort_basis=basis,
        missing_metadata=sum(f.metadata_missing for f in frames),
        missing_time=sum(f.capture_time is None for f in frames),
    )
    return LoadedSequence(frames=frames, summary=summary)
