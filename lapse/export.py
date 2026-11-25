"""MP4 export (spec 15): orientation-following centre crop (EXP-R4), H.264 encode (EXP-R5), atomic
publish (EXP-R6), cleaning the project's render/ folder of intermediate frames (EXP-R7) and
finding ffmpeg (EXP-R9).
The one module that calls ffmpeg (OV-R3).

The output is landscape when the first frame is at least as wide as it is tall, otherwise portrait
with the preset's width and height swapped (`output_size`); every frame is scaled to cover that
size and cropped from the centre.

The frames are staged as `000001.jpg`, `000002.jpg`, ... in a staging folder next to the target,
so gaps in the source numbering don't matter. ffmpeg writes a temporary file next to the target,
which is renamed onto the target only when ffmpeg succeeded and nobody cancelled. Every exit path
removes the staged frames, the staging folder and the temporary file. Every filesystem change and
the ffmpeg start go through `lapse.guard`.
"""

import os
import secrets
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path

from PIL import Image

from lapse.guard import (
    PathArg,
    RunCancelled,
    delete,
    make_dir,
    remove_dir,
    remove_link,
    replace,
    run,
    write_bytes,
)

SIZES = ((1920, 1080), (3840, 2160))
_ACCEPTED = SIZES + tuple((h, w) for w, h in SIZES)


def output_size(first_frame: PathArg, size: tuple[int, int]) -> tuple[int, int]:
    """The landscape preset `size` when the frame is at least as wide as tall, else swapped."""
    with Image.open(fp=first_frame) as image:
        width, height = image.size
    return size if width >= height else (size[1], size[0])


class FfmpegNotFoundError(RuntimeError):
    """ffmpeg is neither at `LAPSE_FFMPEG` nor on PATH (EXP-R9)."""


class ExportError(RuntimeError):
    """ffmpeg exited with a non-zero code; carries the code and the tail of its stderr."""

    def __init__(self, returncode: int, stderr_tail: str):
        super().__init__(f"ffmpeg failed with exit code {returncode}: {stderr_tail}")
        self.returncode = returncode
        self.stderr_tail = stderr_tail


class ExportCancelled(Exception):
    """The export was cancelled; the target is left as it was."""


def find_ffmpeg() -> Path:
    """The ffmpeg named by `LAPSE_FFMPEG` when set, otherwise the one on PATH (spec 92 §1)."""
    configured = os.environ.get("LAPSE_FFMPEG", "")
    if configured:
        if Path(configured).is_file():
            return Path(configured)
        raise FfmpegNotFoundError(
            f"找不到 ffmpeg:环境变量 LAPSE_FFMPEG 指向的文件 {configured} 不存在。"
            "请把 LAPSE_FFMPEG 改为 ffmpeg 的路径,或删掉它并把 ffmpeg 加入 PATH。"
        )
    found = shutil.which("ffmpeg")
    if found is None:
        raise FfmpegNotFoundError(
            "找不到 ffmpeg:环境变量 LAPSE_FFMPEG 未设置,PATH 中也没有 ffmpeg。"
            "请安装 ffmpeg 并加入 PATH,或把 LAPSE_FFMPEG 设为 ffmpeg 的路径。"
        )
    return Path(found)


def _raise_if_cancelled(cancelled: Callable[[], bool] | None, when: str) -> None:
    if cancelled is not None and cancelled():
        raise ExportCancelled(f"export cancelled {when}")


def encode_mp4(
    frames: Sequence[PathArg],
    target: PathArg,
    *,
    width: int,
    height: int,
    fps: int,
    crf: int,
    cancelled: Callable[[], bool] | None = None,
) -> Path:
    """Encode the JPEG `frames`, in list order, to an H.264 MP4 at `target` and return it.

    `width`x`height` is a preset from `SIZES` in either orientation; the caller picks it with
    `output_size`. Each frame is scaled to cover it and cropped to it from the centre, so it is
    never stretched. Raises `ExportCancelled` when `cancelled` turns true and `ExportError` when
    ffmpeg fails; either way the target is left as it was.
    """
    frames = [Path(frame) for frame in frames]
    if not frames:
        raise ValueError("encode_mp4 needs at least one frame")
    if (width, height) not in _ACCEPTED:
        raise ValueError(
            f"unsupported resolution {width}x{height}; use 1920x1080, 1080x1920, "
            "3840x2160 or 2160x3840"
        )
    target = Path(target).resolve()
    if not target.parent.is_dir():
        raise ValueError(f"the folder {target.parent} does not exist")
    if target.is_dir():
        raise ValueError(f"{target} is a folder")
    ffmpeg = find_ffmpeg()

    token = secrets.token_hex(8)
    staging = target.parent / f".{target.name}.{token}.staging"
    part = target.parent / f".{target.name}.{token}.part"
    make_dir(staging)
    try:
        for number, frame in enumerate(frames, start=1):
            _raise_if_cancelled(cancelled, "while staging frames")
            write_bytes(staging / f"{number:06d}.jpg", frame.read_bytes())
        _raise_if_cancelled(cancelled, "before starting ffmpeg")
        # Newer ffmpeg takes the stream's colour tags from the frames, so setparams tags them too.
        video_filter = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase"
            ":out_color_matrix=bt709:out_range=tv,"
            f"crop={width}:{height},setsar=1,"
            "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709"
        )
        args = [
            ffmpeg,
            "-nostdin",
            "-loglevel",
            "error",
            "-framerate",
            str(fps),
            "-i",
            # Relative to cwd=staging: ffmpeg reads every % in the input as pattern syntax.
            "%06d.jpg",
            "-frames:v",
            str(len(frames)),
            "-vf",
            video_filter,
            "-c:v",
            "libx264",
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            part,
        ]
        try:
            result = run(args, outputs=[part, staging], cwd=staging, cancelled=cancelled)
        except RunCancelled as cancel:
            raise ExportCancelled("export cancelled while encoding") from cancel
        if result.returncode != 0:
            tail = result.stderr.decode("utf-8", "replace").strip()[-500:]
            raise ExportError(result.returncode, tail)
        _raise_if_cancelled(cancelled, "before publishing")
        return replace(part, target)
    finally:
        for staged in staging.iterdir():
            delete(staged)
        remove_dir(staging)
        if part.exists():
            delete(part)


def _is_link(entry: os.DirEntry[str] | Path) -> bool:
    return entry.is_symlink() or entry.is_junction()


def _clear_folder(folder: PathArg) -> int:
    """Remove everything inside `folder`, deepest first, and return the bytes of files deleted.

    Links are removed as links and never followed; they, their targets and folders count 0.
    """
    freed = 0
    with os.scandir(folder) as scan:
        entries = list(scan)
    for entry in entries:
        if _is_link(entry):
            remove_link(entry.path)
        elif entry.is_dir(follow_symlinks=False):
            freed += _clear_folder(entry.path)
            remove_dir(entry.path)
        else:
            size = entry.stat(follow_symlinks=False).st_size
            delete(entry.path)
            freed += size
    return freed


def clean_render(project: PathArg) -> int:
    """Remove `<project>/render` and everything in it (EXP-R7) and return the bytes freed.

    Leaves `preview/`, `deflicker/` and the rest of the project alone. If `render` is a link, only
    the link is removed and 0 is returned; if it does not exist, nothing changes and 0 is returned.
    """
    render = Path(project) / "render"
    if _is_link(render):
        remove_link(render)
        return 0
    if not render.exists():
        return 0
    freed = _clear_folder(render)
    remove_dir(render)
    return freed
