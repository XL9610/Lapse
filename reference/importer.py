"""Sequence import: discover image files, natural-sort, read EXIF.

Only lists files and reads metadata — no image decoding (that's TE-004 thumbnails).
"""

import math
import os
import re

import exifread

from .model import CAPTURE_KEY, Frame, Sequence

RAW_EXTS = {".arw", ".cr2", ".cr3", ".nef", ".dng", ".raf", ".orf", ".rw2"}
IMG_EXTS = {".jpg", ".jpeg", ".tif", ".tiff"}
ALL_EXTS = RAW_EXTS | IMG_EXTS


def shutter_seconds(s: str):
    """Shutter string -> seconds: '1/500' -> 0.002, '0.5' -> 0.5, '30' -> 30.

    Returns None for unparseable values (never a fake 0).
    """
    try:
        t = str(s).strip()
        if t.endswith("s"):
            t = t[:-1]
        if "/" in t:
            num, den = t.split("/", 1)
            return float(num) / float(den)
        return float(t)
    except (ValueError, ZeroDivisionError):
        return None


def exif_delta_ev(prev_shutter, prev_iso, prev_aperture,
                  cur_shutter, cur_iso, cur_aperture):
    """Settings-based exposure delta prev->cur in EV (cur relative to prev).

    +1 EV = the current frame has one stop MORE exposure. The magnitude is
    KNOWN from the camera settings — the borrowed idea that EXIF steps carry
    their own height prior (archive E08 §3), independent of noisy luminance:
      ΔEV = log2(t_cur/t_prev) + log2(ISO_cur/ISO_prev)
            − 2·log2(f_cur/f_prev)
    Returns None when no usable setting actually changed.
    """
    delta = 0.0
    changed = False
    if prev_shutter and cur_shutter and prev_shutter != cur_shutter:
        a, b = shutter_seconds(prev_shutter), shutter_seconds(cur_shutter)
        if a and b:
            delta += math.log2(b / a)
            changed = True
    if prev_iso and cur_iso and prev_iso != cur_iso:
        try:
            a, b = float(prev_iso), float(cur_iso)
            if a > 0 and b > 0:
                delta += math.log2(b / a)
                changed = True
        except (TypeError, ValueError):
            pass
    if prev_aperture and cur_aperture and prev_aperture != cur_aperture:
        try:
            a, b = float(prev_aperture), float(cur_aperture)
            if a > 0 and b > 0:
                delta -= 2.0 * math.log2(b / a)
                changed = True
        except (TypeError, ValueError):
            pass
    return delta if changed else None


def natural_key(name: str) -> list:
    """Chunk into ints/strings so img2 < img10 (natural sort)."""
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name)]


def discover_frames(folder: str) -> list[str]:
    """Image file paths in a folder, natural-sorted by filename."""
    return sorted(
        (os.path.join(folder, n) for n in os.listdir(folder)
         if os.path.splitext(n)[1].lower() in ALL_EXTS),
        key=lambda p: natural_key(os.path.basename(p)),
    )


_DATETIME_RE = re.compile(
    r"^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})")


def read_exif(path: str) -> dict:
    """Return shutter/iso/aperture + the REAL capture time (when present).

    The capture timestamp lives in `extra["capture"]` (ISO 8601) — the model
    keeps unknown fields through recipe round-trips. Missing metadata stays
    missing (no fabricated timestamp, no fake interval).
    """
    # 0 = unknown: a missing ISO tag must never surface as a fabricated 100
    out = {"shutter": "", "iso": 0, "aperture": 0.0, "extra": {}}
    try:
        with open(path, "rb") as f:
            tags = exifread.process_file(f, details=False)
    except Exception:
        return out

    t = tags.get("EXIF ExposureTime")
    if t is not None:
        out["shutter"] = str(t)
    iso = tags.get("EXIF ISOSpeedRatings")
    if iso is not None:
        try:
            out["iso"] = int(iso.values[0])
        except (ValueError, IndexError, AttributeError, TypeError):
            pass
    ap = tags.get("EXIF FNumber")
    if ap is not None:
        try:
            out["aperture"] = float(ap.values[0])
        except (ValueError, IndexError, AttributeError, TypeError):
            pass
    dt = (tags.get("EXIF DateTimeOriginal")
          or tags.get("EXIF DateTimeDigitized")
          or tags.get("Image DateTime"))
    if dt is not None:
        m = _DATETIME_RE.match(str(dt).strip())
        if m:
            y, mo, d, hh, mm, ss = m.groups()
            out["extra"][CAPTURE_KEY] = f"{y}-{mo}-{d}T{hh}:{mm}:{ss}"
    return out


def import_sequence(folder: str) -> Sequence:
    """Build a Sequence from the images in a folder."""
    frames = []
    for i, p in enumerate(discover_frames(folder)):
        exif = read_exif(p)
        extra = exif.pop("extra", {})
        frames.append(Frame(index=i, path=p, extra=extra, **exif))
    # Lock camera WB from the first usable RAW frame once for the whole
    # sequence. JPEG-only projects have no sensor WB to lock.
    from .raw_render import camera_wb_for_frames
    return Sequence(frames=frames, camera_wb=camera_wb_for_frames(frames))


def demo() -> None:
    import tempfile

    names = ["IMG_10.jpg", "IMG_2.jpg", "IMG_1.jpg"]
    assert sorted(names, key=natural_key) == ["IMG_1.jpg", "IMG_2.jpg", "IMG_10.jpg"]

    d = tempfile.mkdtemp()
    for n in ["IMG_10.arw", "IMG_2.arw", "IMG_1.arw"]:
        open(os.path.join(d, n), "w").close()
    seq = import_sequence(d)
    assert [os.path.basename(f.path) for f in seq.frames] == ["IMG_1.arw", "IMG_2.arw", "IMG_10.arw"]
    assert all(f.iso == 0 and f.shutter == "" for f in seq.frames)
    print(f"import OK: {len(seq.frames)} frames natural-sorted, EXIF tolerant")


if __name__ == "__main__":
    demo()
