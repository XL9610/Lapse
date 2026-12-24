"""MP4 export (spec 15): aspect ratio and crop (EXP-R4, `lapse.core.crop`), H.264 encode (EXP-R5),
atomic publish (EXP-R6), cleaning the project's render/ folder of intermediate frames (EXP-R7) and
finding ffmpeg (EXP-R9). `encode_comparison` writes the side-by-side review videos of spec 00 §6
rule 9 (full, crop and slow-motion).
The one module that calls ffmpeg (OV-R3).

By default the output is landscape 16:9 when the first frame is at least as wide as it is tall,
else portrait 9:16 (`output_size`); every frame is scaled to cover the output size and cropped to
it, from the centre unless another crop position is given.

ffmpeg reads the frames where they are, from a list of their names in their folder, and stops at a
frame it cannot read. It writes a temporary file next to the target, which is renamed onto the
target only when ffmpeg succeeded and nobody cancelled. Every exit path removes the list and the
temporary file; one that a killed run left goes at the next export to that target. Every
filesystem change and the ffmpeg start go through `lapse.guard`.

The output path (EXP-R2): `default_file_name` and `default_output_dir` give the default, the last
used folder is stored per user in `~/.lapse/export.json` (`load_last_dir`, `save_last_dir`, the
latter only through `lapse.guard`), and `check_output` refuses a path the film cannot be written
to. The space check (EXP-R3): `estimate_render_bytes` guesses the size of the intermediate frames
and `check_render_space` raises `InsufficientSpaceError` naming the drive, how much is needed and
how much is missing.
"""

import contextlib
import functools
import json
import math
import os
import re
import secrets
import shutil
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from lapse.core.crop import film_size
from lapse.env import setting
from lapse.guard import (
    PathArg,
    RunCancelled,
    delete,
    make_dir,
    remove_dir,
    remove_link,
    replace,
    run,
    save_image,
    write_bytes,
    write_text,
)
from lapse.guard import _within as _inside
from lapse.i18n import t

SIZES = ((1920, 1080), (3840, 2160))
# The scaler's own default (`bicubic`, what ffmpeg uses for this filter when no flags are given)
# with accurate rounding: without it the film is 2 to 4 levels (of 255) darker than the frames.
SCALE_FLAGS = "bicubic+accurate_rnd+full_chroma_int"


def default_export_file() -> Path:
    """The per-user file that stores the last export folder, resolved at call time."""
    return Path.home() / ".lapse" / "export.json"


# A conservative guess of a JPEG quality 95 frame's bytes per pixel (real ones are smaller).
JPEG_Q95_BYTES_PER_PIXEL = 1.0
GB = 1024**3
MB = 1024**2


def output_size(
    first_frame: PathArg, size: tuple[int, int], aspect: str = "auto"
) -> tuple[int, int]:
    """The film's pixel size (`film_size`) for the landscape preset `size` and that first frame."""
    with Image.open(fp=first_frame) as image:
        return film_size(image.size, size, aspect)


def default_file_name(folder_name: str, size: tuple[int, int], fps: int) -> str:
    """`<folder name>_<short side>p<fps>.mp4`; `size` is the size the output will have."""
    return f"{folder_name}_{min(size)}p{fps}.mp4"


def videos_dir() -> Path:
    """The user's Videos folder."""
    return Path.home() / "Videos"


def _usable(folder: Path) -> bool:
    return os.path.isdir(folder) and os.access(folder, os.W_OK)


def default_output_dir(photo_folder: Path, last_used: Path | None, videos: Path) -> Path:
    """The folder of the default output (EXP-R2): the last used one, else the photo folder's
    parent, else `videos`. A folder inside the photo folder, a root parent, or one that is not an
    existing writable folder is skipped."""
    photo = Path(photo_folder).resolve()
    if (
        last_used is not None
        and _usable(last_used)
        and not _inside(Path(last_used).resolve(), photo)
    ):
        return Path(last_used)
    parent = Path(photo_folder).parent
    if parent != parent.parent and _usable(parent):
        return parent
    return Path(videos)


def load_last_dir(file: Path | None = None) -> Path | None:
    """The last used export folder, None for a missing or corrupt file."""
    file = default_export_file() if file is None else file
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    last = data.get("last_dir") if isinstance(data, dict) else None
    return Path(last) if isinstance(last, str) and last else None


def save_last_dir(file: Path, folder: Path) -> None:
    file = Path(file)
    make_dir(file.parent, parents=True, exist_ok=True)
    write_text(file, json.dumps({"last_dir": str(folder)}, ensure_ascii=False, indent=2))


def check_output(output: PathArg, photo_folder: PathArg) -> str | None:
    """None when `output` may be written, else the reason: its folder is in the photo folder or does
    not exist, or `output` is a folder."""
    folder = Path(output).parent.resolve()
    if _inside(folder, Path(photo_folder).resolve()):
        return t("export.output_in_photo_folder")
    if not folder.is_dir():
        return t("export.output_folder_missing", folder=folder)
    if Path(output).is_dir():
        return t("export.output_is_folder", output=output)
    return None


class InsufficientSpaceError(RuntimeError):
    """The drive holding `render/` is too small or full; carries the drive and the byte counts."""

    def __init__(self, message: str, drive: str, needed: int, missing: int):
        super().__init__(message)
        self.drive = drive
        self.needed = needed
        self.missing = missing


def estimate_render_bytes(frame_count: int, size: tuple[int, int]) -> int:
    """The bytes of `frame_count` intermediate frames of pixel size `size` (an estimate)."""
    return math.ceil(frame_count * size[0] * size[1] * JPEG_Q95_BYTES_PER_PIXEL)


def drive_label(path: PathArg) -> str:
    """`F: 盘` for a path with a Windows drive, else its mount point (or top folder) and ` 盘`."""
    path = Path(path).absolute()
    if path.drive:
        return t("export.drive", drive=path.drive)
    top = path
    while not top.is_mount() and top != top.parent:
        top = top.parent
    return t("export.drive", drive=top)


def _size_text(count: int) -> str:
    if count < GB:
        return f"{max(math.ceil(count / MB), 1)} MB"
    return f"{math.ceil(count / GB)} GB"


def check_render_space(
    project_dir: PathArg,
    needed: int,
    *,
    disk_usage: Callable[[PathArg], Any] = shutil.disk_usage,
) -> None:
    """Raise `InsufficientSpaceError` when the drive holding `<project_dir>/render` has less than
    `needed` bytes free."""
    free = disk_usage(project_dir).free
    if free >= needed:
        return
    drive = drive_label(project_dir)
    missing = needed - free
    raise InsufficientSpaceError(
        t("export.no_space", drive=drive, needed=_size_text(needed), missing=_size_text(missing)),
        drive,
        needed,
        missing,
    )


class FfmpegNotFoundError(RuntimeError):
    """ffmpeg is neither at `LAPSE_FFMPEG` nor on PATH (EXP-R9)."""


class ExportError(RuntimeError):
    """ffmpeg exited with a non-zero code; carries the code and the tail of its stderr."""

    def __init__(self, returncode: int, stderr_tail: str):
        super().__init__(f"ffmpeg failed with exit code {returncode}: {stderr_tail}")
        self.returncode = returncode
        self.stderr_tail = stderr_tail


def _tail(stderr: bytes) -> str:
    """The end of ffmpeg's error output, at most 500 characters, cut where a line starts: half a
    path could hold half a user name, which the diagnostics package would not find (DIAG-R3)."""
    text = stderr.decode("utf-8", "replace").strip()
    if len(text) <= 500:
        return text
    return text[-500:].partition("\n")[2] or text.splitlines()[-1][:500]


class ExportCancelled(Exception):
    """The export was cancelled; the target is left as it was."""


def find_ffmpeg() -> Path:
    """The ffmpeg of `LAPSE_FFMPEG` or the user's settings (`lapse.env.setting`), else the one
    the installer put at `ffmpeg/ffmpeg.exe` beside the running program, else the one on PATH."""
    configured, _ = setting("LAPSE_FFMPEG")
    if configured:
        if Path(configured).is_file():
            return Path(configured)
        raise FfmpegNotFoundError(t("export.ffmpeg_file_missing", file=configured))
    bundled = Path(sys.executable).parent / "ffmpeg" / "ffmpeg.exe"
    if bundled.is_file():
        return bundled
    # not `which("ffmpeg")`: on Windows it looks in the current folder first, which may be anybody's
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        if os.path.isabs(folder) and (found := shutil.which(os.path.join(folder, "ffmpeg"))):
            return Path(found)
    raise FfmpegNotFoundError(t("export.ffmpeg_not_found"))


def ffmpeg_version(program: PathArg, cwd: PathArg, *, runner: Callable[..., Any] = run) -> str:
    """The version `ffmpeg -version` prints first, or "" when `program` is not a working ffmpeg."""
    try:
        result = runner([program, "-version"], outputs=[], cwd=cwd)
    except (OSError, RunCancelled):
        return ""
    match = re.match(r"ffmpeg version (\S+)", result.stdout.decode("utf-8", errors="replace"))
    return match.group(1) if match else ""


def _raise_if_cancelled(cancelled: Callable[[], bool] | None, when: str) -> None:
    if cancelled is not None and cancelled():
        raise ExportCancelled(f"export cancelled {when}")


def _list_entry(name: str) -> str:
    """The line of `name` in a file list of ffmpeg's concat reader. Without the `./` a name that
    starts with `#` would be read as a fragment of the list's own name."""
    quoted = name.replace("'", "'\\''")
    # an ffmpeg before 5.0 does not know `option`: only for the names that need it
    return f"file './{quoted}'\n" + ("option pattern_type none\n" if "%" in name else "")


def encode_mp4(
    frames: Sequence[PathArg],
    target: PathArg,
    *,
    width: int,
    height: int,
    fps: int,
    crf: int,
    position: float = 0.5,
    cancelled: Callable[[], bool] | None = None,
) -> Path:
    """Encode the JPEG `frames` of one folder, in list order, to an H.264 MP4 at `target` and
    return it.

    `width`x`height` comes from `output_size`: it fills a preset of `SIZES` in either orientation.
    Each frame is scaled to cover it and cropped to it at `position` (`crop_rect`), so it is never
    stretched. Raises `ExportCancelled` when `cancelled` turns true and `ExportError` when
    ffmpeg fails; either way the target is left as it was.
    """
    frames = [Path(frame) for frame in frames]
    if len({frame.parent for frame in frames}) != 1:
        raise ValueError("encode_mp4 needs at least one frame, all in one folder")
    if all(film_size((width, height), size, "original") != (width, height) for size in SIZES):
        raise ValueError(
            f"unsupported resolution {width}x{height}; it must fill 1920x1080 or 3840x2160, "
            "upright or not"
        )
    target = Path(target).resolve()
    if not target.parent.is_dir():
        raise ValueError(f"the folder {target.parent} does not exist")
    if target.is_dir():
        raise ValueError(f"{target} is a folder")
    ffmpeg = find_ffmpeg()

    token = secrets.token_hex(8)
    folder = frames[0].parent.resolve()
    names = folder / f"{token}.frames.txt"
    part = target.parent / f".{target.name}.{token}.part"
    _raise_if_cancelled(cancelled, "before starting ffmpeg")
    leftover = re.compile(re.escape(f".{target.name}.") + r"[0-9a-f]{16}\.part")
    with contextlib.suppress(OSError):  # one that another run is still writing stays
        for old in list(target.parent.iterdir()):
            if leftover.fullmatch(old.name) and not _is_link(old):
                delete(old)
    try:
        write_text(names, "".join(_list_entry(frame.name) for frame in frames))
        # Newer ffmpeg takes the stream's colour tags from the frames, so setparams tags them too.
        video_filter = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase"
            f":out_color_matrix=bt709:out_range=tv:flags={SCALE_FLAGS},"
            # `crop_rect` in ffmpeg's terms, worked out for every frame: a crop made in LightCraft
            # that changes between key frames gives frames of different sizes.
            f"crop={width}:{height}:(iw-ow)*{position}:(ih-oh)*{position},setsar=1,"
            "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709"
        )
        args = [
            ffmpeg,
            "-nostdin",
            "-loglevel",
            "error",
            "-xerror",  # else a frame it cannot read ends the film early, with exit code 0
            "-err_detect",
            "explode",  # else half a frame is encoded as it is
            "-format_whitelist",
            "concat,image2,jpeg_pipe",  # else a frame that is a playlist opens what it names
            "-f",
            "concat",
            "-safe",
            "0",
            "-r",
            str(fps),
            "-i",
            # A bare name, so are the entries: ffmpeg reads a % in a path as pattern syntax.
            names.name,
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
            result = run(args, outputs=[part], cwd=folder, cancelled=cancelled)
        except RunCancelled as cancel:
            raise ExportCancelled("export cancelled while encoding") from cancel
        if result.returncode != 0:
            raise ExportError(result.returncode, _tail(result.stderr))
        _raise_if_cancelled(cancelled, "before publishing")
        return replace(part, target)
    finally:
        for left in (names, part):
            if left.exists():
                delete(left)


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


# Review videos (spec 00 §6 rule 9).
COMPARISON_LOOPS = 4
COMPARISON_CRF = 18  # near visually lossless: the owner judges flicker, so no encoder artefacts
LABEL_BAND = 48  # height in pixels of the version-name band above each column
_NUMBER_SIZE = 24
_BAND_COLOUR = (32, 32, 32)
_CJK_FONTS = (
    "msyh.ttc",
    "msyh.ttf",
    "simhei.ttf",
    "simsun.ttc",
    "NotoSansCJK-Regular.ttc",
    "NotoSansCJKsc-Regular.otf",
    "NotoSansSC-Regular.otf",
    "wqy-microhei.ttc",
    "PingFang.ttc",
    "DejaVuSans.ttf",
)


@functools.cache
def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """A font found by name through Pillow, preferring CJK ones, else Pillow's default."""
    for name in _CJK_FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _draw_text(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, size: int, **kw) -> None:
    try:
        draw.text(xy, text, font=_font(size), **kw)
    except UnicodeEncodeError:  # Pillow's bitmap font cannot draw these glyphs
        draw.text(xy, text.encode("ascii", "replace").decode(), font=_font(size), **kw)


def _compose(
    images: Sequence[Image.Image],
    names: Sequence[str],
    number: int,
    region: tuple[int, int, int, int],
    canvas_size: tuple[int, int],
) -> Image.Image:
    """One side-by-side picture: name band above each column, frame number on the picture."""
    x, y, w, h = region
    canvas = Image.new("RGB", canvas_size, (0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    for column, (image, name) in enumerate(zip(images, names, strict=True)):
        left = column * w
        canvas.paste(image.convert("RGB").crop((x, y, x + w, y + h)), (left, LABEL_BAND))
        draw.rectangle((left, 0, left + w - 1, LABEL_BAND - 1), fill=_BAND_COLOUR)
        _draw_text(
            draw, (left + w // 2, LABEL_BAND // 2), name, 28, fill=(255, 255, 255), anchor="mm"
        )
        label = str(number)
        box = draw.textbbox((0, 0), label, font=_font(_NUMBER_SIZE))
        pad = 4
        draw.rectangle(
            (left, LABEL_BAND, left + box[2] + 2 * pad, LABEL_BAND + box[3] + 2 * pad),
            fill=(0, 0, 0),
        )
        _draw_text(draw, (left + pad, LABEL_BAND + pad), label, _NUMBER_SIZE, fill=(255, 255, 255))
    return canvas


def _comparison_args(ffmpeg: Path, rate: str, count: int, part: Path) -> list:
    video_filter = (
        f"scale=iw:ih:out_color_matrix=bt709:out_range=tv:flags={SCALE_FLAGS},"
        "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709"
    )
    return [
        ffmpeg,
        "-nostdin",
        "-loglevel",
        "error",
        "-framerate",
        rate,
        "-i",
        "%06d.jpg",
        "-frames:v",
        str(count),
        "-vf",
        video_filter,
        "-c:v",
        "libx264",
        "-crf",
        str(COMPARISON_CRF),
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


def _run_ffmpeg(ffmpeg: Path, rate: str, count: int, staging: Path, part: Path) -> None:
    result = run(_comparison_args(ffmpeg, rate, count, part), outputs=[part, staging], cwd=staging)
    if result.returncode != 0:
        raise ExportError(result.returncode, _tail(result.stderr))


def _stage_comparison(
    sources: Sequence[Sequence[Path]],
    names: Sequence[str],
    region: tuple[int, int, int, int],
    staging: Path,
) -> int:
    """Write the looped composite pictures into `staging` and return how many there are."""
    length = len(sources[0])
    canvas_size = (region[2] * len(sources), LABEL_BAND + region[3])
    canvas_size = (canvas_size[0] + canvas_size[0] % 2, canvas_size[1] + canvas_size[1] % 2)
    for index in range(length):
        images = [Image.open(fp=version[index]) for version in sources]
        try:
            canvas = _compose(images, names, index + 1, region, canvas_size)
        finally:
            for image in images:
                image.close()
        first = staging / f"{index + 1:06d}.jpg"
        save_image(canvas, first, quality=95, subsampling=0)
        data = first.read_bytes()
        for loop in range(1, COMPARISON_LOOPS):
            write_bytes(staging / f"{loop * length + index + 1:06d}.jpg", data)
    return length * COMPARISON_LOOPS


def encode_comparison(
    versions: Sequence[tuple[str, Sequence[PathArg]]],
    *,
    fps: int,
    out_dir: PathArg,
    crop: tuple[int, int, int, int] | None = None,
    slow_factor: int | None = 4,
) -> dict[str, Path]:
    """Write side-by-side comparison videos of the named frame sequences into `out_dir`.

    `versions` is a list of `(name, frame paths)`; every sequence has the same length and every
    frame the same pixel size. One column per version, left to right, with the name in a band of
    `LABEL_BAND` pixels above it and the frame number drawn at the column's top-left on the
    picture. The sequence is looped `COMPARISON_LOOPS` times, so the frame number counts within
    the loop (1 to N) and restarts at each loop. Returns the files written, by key:

    - `"full"` (`comparison.mp4`): whole frames, played at `fps`.
    - `"crop"` (`comparison-crop.mp4`), only when `crop` is `(x, y, w, h)` in frame pixels: that
      region at native size, never scaled.
    - `"slow"` (`comparison-slow.mp4`), unless `slow_factor` is None: the full pictures at
      `fps / slow_factor`.

    An odd canvas size is padded by one black pixel for H.264. Raises `ValueError` for no
    versions, different lengths, differing frame sizes, a bad crop or a missing `out_dir`,
    `ExportError` when ffmpeg fails; staging and temporary files are always removed.
    """
    if not versions:
        raise ValueError("encode_comparison needs at least one version")
    names = [name for name, _ in versions]
    sources = [[Path(frame) for frame in frames] for _, frames in versions]
    length = len(sources[0])
    if length == 0 or any(len(version) != length for version in sources):
        raise ValueError("every version needs the same, non-zero number of frames")
    out_dir = Path(out_dir).resolve()
    if not out_dir.is_dir():
        raise ValueError(f"the folder {out_dir} does not exist")
    sizes = set()
    for version in sources:
        for frame in version:
            with Image.open(fp=frame) as image:
                sizes.add(image.size)
    if len(sizes) != 1:
        raise ValueError("every frame must have the same pixel size")
    width, height = next(iter(sizes))
    if crop is not None:
        x, y, w, h = crop
        if w < 1 or h < 1 or x < 0 or y < 0 or x + w > width or y + h > height:
            raise ValueError(f"crop {crop} is not inside the {width}x{height} frame")
    ffmpeg = find_ffmpeg()

    token = secrets.token_hex(8)
    plan = [("full", "comparison", (0, 0, width, height), f"{fps}")]
    if slow_factor is not None:
        plan.append(("slow", "comparison-slow", (0, 0, width, height), f"{fps}/{slow_factor}"))
    if crop is not None:
        plan.append(("crop", "comparison-crop", crop, f"{fps}"))
    parts: dict[str, Path] = {}
    staged: dict[tuple[int, int, int, int], tuple[Path, int]] = {}
    created: list[Path] = []
    try:
        for key, stem, region, rate in plan:
            if region not in staged:
                staging = out_dir / f".{stem}.{token}.staging"
                make_dir(staging)
                created.append(staging)
                count = _stage_comparison(sources, names, region, staging)
                staged[region] = (staging, count)
            staging, count = staged[region]
            part = out_dir / f".{stem}.mp4.{token}.part"
            parts[key] = part
            _run_ffmpeg(ffmpeg, rate, count, staging, part)
        stems = {key: stem for key, stem, _, _ in plan}
        return {key: replace(part, out_dir / f"{stems[key]}.mp4") for key, part in parts.items()}
    finally:
        for staging in created:
            for entry in staging.iterdir():
                delete(entry)
            remove_dir(staging)
        for part in parts.values():
            if part.exists():
                delete(part)


def __getattr__(name: str) -> str:
    """`OUTPUT_IN_PHOTO_FOLDER`: the reason text in the current language, read at access time."""
    if name == "OUTPUT_IN_PHOTO_FOLDER":
        return t("export.output_in_photo_folder")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
