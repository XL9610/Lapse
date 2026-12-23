"""ARW folder listing, per-frame EXIF, sort order and camera exposure E (SEQ-R1, SEQ-R2).

No Qt, no disk writes.
"""

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import exifread

_DATETIME_RE = re.compile(r"^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})$")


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


def _raw_exposure(f: FrameMeta) -> float:
    """log2(shutter_s * iso / aperture**2) as a sum of logs; NaN on any failure or non-finite."""
    try:
        e = math.log2(f.shutter_s) + math.log2(f.iso) - 2 * math.log2(f.aperture)
    except Exception:
        return math.nan
    return e if math.isfinite(e) else math.nan


def camera_exposure(frames: Sequence[FrameMeta]) -> list[float]:
    """E per frame relative to the first frame with shutter, aperture and ISO and a finite E."""
    raw = [_raw_exposure(f) for f in frames]
    ref = next(
        (
            e
            for f, e in zip(frames, raw, strict=True)
            if None not in (f.shutter_s, f.aperture, f.iso) and math.isfinite(e)
        ),
        math.nan,
    )
    return [e - ref for e in raw]


def _load_frame(path: Path, reader: Callable[[Path], Mapping[str, str]]) -> FrameMeta:
    """One frame; any exception or non-finite E flags only this frame as metadata missing."""
    try:
        meta = parse_tags(path, reader(path))
        if not math.isfinite(_raw_exposure(meta)):
            meta = replace(meta, metadata_missing=True)
        return meta
    except Exception:
        return parse_tags(path, {})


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
