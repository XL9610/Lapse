"""FFmpeg MP4 export from a rendered JPEG sequence (E10-03, H.264).

Order = sorted filenames (= Frame.index order from render_sequence). Frames
are renumbered consecutively in a temp dir so image2's %06d pattern works even
when frame indices have gaps; the video itself has no holes. Requires ffmpeg
on PATH (checked loudly).

B5 export options live HERE too — one definition shared by the payload
registry, the bridge validation and the worker (same rule as B2.2's deflicker
settings). Quality reuses the ONE QUALITY_CRF mapping; there is no second CRF
table anywhere.
"""

import glob
import math
import os
import shutil
import subprocess
import tempfile
import time

from .render import RenderCancelled

# quality -> CRF (lower CRF = better quality); own mapping, borrowed idea
QUALITY_CRF = {5: 0, 4: 8, 3: 10, 2: 16, 1: 20, 0: 22}

# ---------------------------------------------------------- B5 export options
# THE single definition of the export controls: the payload registry, the
# bridge validation and the worker ALL read this. 16:9 only — the encoder
# center-crops the camera's native aspect, so a preset is real output geometry.

EXPORT_PRESETS = {
    "1280x720": (1280, 720),
    "1920x1080": (1920, 1080),
    "3840x2160": (3840, 2160),
}
EXPORT_FPS = (24, 25, 30, 60)
EXPORT_DEFAULTS = {"preset": "1920x1080", "fps": 25, "quality": 1}


def export_registry():
    """The export controls as JSON — the frontend derives every option from it."""
    return {
        "presets": [{"id": key, "label": f"{w}×{h}", "width": w, "height": h}
                    for key, (w, h) in EXPORT_PRESETS.items()],
        "fps": list(EXPORT_FPS),
        "quality": [{"value": level, "crf": QUALITY_CRF[level]}
                    for level in sorted(QUALITY_CRF, reverse=True)],
        "defaults": dict(EXPORT_DEFAULTS),
    }


def validate_export_options(payload):
    """Validated export settings -> {path, preset, fps, quality}.

    Raises ValueError with a typed reason. JSON numbers only: bool would
    coerce to 1 through int()/float() and silently commit a value the caller
    never sent.
    """
    path = payload.get("path")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("export path required")
    if os.path.splitext(path)[1].lower() != ".mp4":
        raise ValueError(f"export path must end with .mp4, got {path!r}")
    if os.path.isdir(path):
        raise ValueError(f"export path is a directory: {path!r}")
    preset = payload.get("preset")
    if not isinstance(preset, str) or preset not in EXPORT_PRESETS:
        raise ValueError(f"unknown export preset {preset!r} "
                         f"(expected one of {sorted(EXPORT_PRESETS)})")
    fps = payload.get("fps")
    if isinstance(fps, bool) or not isinstance(fps, (int, float)):
        raise ValueError(f"fps: non-numeric value {fps!r}")
    if not math.isfinite(float(fps)) or float(fps) != int(fps) \
            or int(fps) not in EXPORT_FPS:
        raise ValueError(f"fps {fps!r} not in {list(EXPORT_FPS)}")
    quality = payload.get("quality")
    if isinstance(quality, bool) or not isinstance(quality, int) \
            or quality not in QUALITY_CRF:
        raise ValueError(f"quality {quality!r} not in {sorted(QUALITY_CRF)}")
    return {"path": path, "preset": preset, "fps": int(fps),
            "quality": int(quality)}


def encode_mp4(image_dir, out_mp4, fps=30, crf=None, quality=None, size=None,
               cancel_event=None):
    """Encode every JPEG in `image_dir` to H.264 MP4 (yuv420p).

    crf overrides quality; with neither, quality 1 (CRF 20) is used.
    size: optional (width, height) — the video is scaled and CENTER-CROPPED to
    exactly that frame, so a resolution preset is real output geometry.
    cancel_event: a threading.Event; when set the ffmpeg child is terminated,
    reaped, and RenderCancelled is raised — no orphan process is ever left.
    """
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg not found on PATH (required for MP4 export)")
    if crf is None:
        level = 1 if quality is None else quality
        if level not in QUALITY_CRF:
            raise ValueError(
                f"quality must be one of {sorted(QUALITY_CRF)}, got {level!r}")
        crf = QUALITY_CRF[level]
    jpegs = sorted(glob.glob(os.path.join(image_dir, "*.jpg")))
    if not jpegs:
        raise ValueError(f"no JPEG frames in {image_dir}")
    os.makedirs(os.path.dirname(os.path.abspath(out_mp4)), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lapse_mp4_") as td:
        for n, p in enumerate(jpegs, start=1):
            # staging is real work too (a long sequence means many copies):
            # cancel must stop it, never only the frame rendering before it
            if cancel_event is not None and cancel_event.is_set():
                raise RenderCancelled("MP4 encoding cancelled during staging")
            shutil.copy(p, os.path.join(td, f"{n:06d}.jpg"))
        # and a cancel that lands on the LAST copy must not spawn ffmpeg
        if cancel_event is not None and cancel_event.is_set():
            raise RenderCancelled("MP4 encoding cancelled before ffmpeg")
        cmd = [ffmpeg, "-y", "-loglevel", "error",
               "-framerate", str(fps), "-i", os.path.join(td, "%06d.jpg"),
               "-c:v", "libx264", "-crf", str(crf), "-pix_fmt", "yuv420p"]
        if size is not None:
            w, h = int(size[0]), int(size[1])
            cmd += ["-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,"
                           f"crop={w}:{h}"]
        cmd.append(out_mp4)
        _run_ffmpeg(cmd, cancel_event)


def _run_ffmpeg(cmd, cancel_event):
    """Run ffmpeg with a cancellable, always-reaped child process.

    stderr goes to a TemporaryFile (never a pipe) so a chatty encoder cannot
    deadlock the poll loop. On cancel: terminate -> bounded wait -> kill, and
    the child is reaped before RenderCancelled is raised.
    """
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)
        try:
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(5)
                    raise RenderCancelled("MP4 encoding cancelled")
                time.sleep(0.05)
        finally:
            if proc.poll() is None:  # an exception escaped while encoding
                proc.kill()
                proc.wait(5)
        if proc.returncode != 0:
            err.seek(0)
            tail = err.read().decode("utf-8", "replace").strip()[-500:]
            raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {tail}")
