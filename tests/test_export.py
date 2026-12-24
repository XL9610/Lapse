"""Export encode: EXP-AC1 ffprobe, EXP-AC2 centre crop, EXP-AC3 cancel, finding ffmpeg (EXP-R9)
and EXP-AC4 render clean-up.

ffmpeg and ffprobe must be installed (CI installs them); these tests fail, not skip, without them.
"""

import json
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image

from lapse import export, guard
from lapse.export import (
    ExportCancelled,
    ExportError,
    FfmpegNotFoundError,
    clean_render,
    encode_mp4,
    find_ffmpeg,
    output_size,
)


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def project(tmp_path):
    """A project folder, with the guard initialised against a footage folder next to it."""
    footage = tmp_path / "footage"
    project = tmp_path / "project"
    footage.mkdir()
    project.mkdir()
    guard.init([footage])
    return project


@pytest.fixture
def started(monkeypatch):
    """Every process `subprocess.Popen` starts, recorded in order."""
    processes = []
    real_popen = guard.subprocess.Popen

    def recording_popen(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(guard.subprocess, "Popen", recording_popen)
    return processes


@pytest.fixture
def no_launch(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("a program was started")

    monkeypatch.setattr(guard.subprocess, "run", fail)
    monkeypatch.setattr(guard.subprocess, "Popen", fail)


def _snapshot(folder):
    return {
        p.relative_to(folder).as_posix(): (p.read_bytes() if p.is_file() else None)
        for p in folder.rglob("*")
    }


def _gradient_frames(folder, count, size=(1600, 1200)):
    folder.mkdir()
    width, height = size
    x = np.linspace(0, 255, width, dtype=np.float32)[None, :]
    y = np.linspace(0, 255, height, dtype=np.float32)[:, None]
    paths = []
    for i in range(count):
        rgb = np.stack(
            [
                np.broadcast_to(x, (height, width)),
                np.broadcast_to(y, (height, width)),
                np.full((height, width), i * 255 / max(count - 1, 1), np.float32),
            ],
            axis=-1,
        )
        path = folder / f"frame_{i:03d}.jpg"
        Image.fromarray(rgb.astype(np.uint8)).save(path, quality=90)
        paths.append(path)
    return paths


def _ffprobe(path):
    ffprobe = shutil.which("ffprobe")
    assert ffprobe, "ffprobe is not on PATH"
    out = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-count_frames",
            "-show_entries",
            "stream=codec_name,pix_fmt,bits_per_raw_sample,color_space,color_primaries,"
            "color_transfer,nb_read_frames,width,height",
            "-of",
            "json",
            path,
        ],
        capture_output=True,
        check=True,
    )
    return json.loads(out.stdout)["streams"][0]


def _first_frame_rgb(path, width, height):
    out = subprocess.run(
        [
            str(find_ffmpeg()),
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            path,
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    return np.frombuffer(out.stdout, np.uint8).reshape(height, width, 3)


# EXP-AC1


def test_ac1_encode_is_h264_bt709_1080p(project, tmp_path):
    frames = _gradient_frames(tmp_path / "frames", 20)
    target = project / "out.mp4"
    result = encode_mp4(frames, target, width=1920, height=1080, fps=25, crf=18)
    assert result == target.resolve()
    stream = _ffprobe(target)
    assert stream["codec_name"] == "h264"
    assert stream["pix_fmt"] == "yuv420p"
    assert stream["bits_per_raw_sample"] == "8"
    assert stream["color_space"] == "bt709"
    film = target.read_bytes()
    assert film.index(b"moov") < film.index(b"mdat")  # EXP-R5: a browser can start before the end
    assert stream["color_primaries"] == "bt709"
    assert stream["color_transfer"] == "bt709"
    assert stream["nb_read_frames"] == "20"
    assert (stream["width"], stream["height"]) == (1920, 1080)
    assert sorted(p.name for p in project.iterdir()) == ["out.mp4"]


# EXP-AC2

MARKER_COLOURS = {
    "red": (255, 0, 0),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "magenta": (255, 0, 255),
}

# (source size, marker side, kept markers, cut markers); a marker is (colour, centre x, centre y).
CROP_CASES = {
    # 4:3 wide: scaled x1.2 to 1920x1440, cropped 180 px top and bottom.
    "wide": (
        (1600, 1200),
        60,
        [("red", 400, 600), ("green", 1200, 300), ("blue", 800, 900)],
        [("yellow", 800, 60), ("magenta", 800, 1140)],
    ),
    # 3:4 tall: scaled x1.6 to 1920x2560, cropped 740 px top and bottom.
    "tall": (
        (1200, 1600),
        40,
        [("red", 300, 600), ("green", 900, 800), ("blue", 600, 1000)],
        [("yellow", 600, 200), ("magenta", 600, 1400)],
    ),
    # 8:3 ultra-wide: scaled x1.2 to 2880x1080, cropped 480 px left and right.
    "ultrawide": (
        (2400, 900),
        60,
        [("red", 600, 450), ("green", 1200, 200), ("blue", 1800, 700)],
        [("yellow", 150, 450), ("magenta", 2250, 450)],
    ),
}


def _predicted(size, x, y, width=1920, height=1080):
    """Where source point (x, y) lands after scaling to cover width x height and centre crop."""
    scale = max(width / size[0], height / size[1])
    return (
        x * scale - (size[0] * scale - width) / 2,
        y * scale - (size[1] * scale - height) / 2,
    )


def _mask(rgb, colour):
    distance = np.abs(rgb.astype(np.int16) - np.array(colour, np.int16)).max(axis=-1)
    return distance < 70


@pytest.mark.parametrize("case", list(CROP_CASES))
def test_ac2_centre_crop_keeps_markers_in_place(project, tmp_path, case):
    size, side, kept, cut = CROP_CASES[case]
    image = Image.new("RGB", size, (128, 128, 128))
    for colour, cx, cy in kept + cut:
        box = (cx - side // 2, cy - side // 2, cx + side // 2 - 1, cy + side // 2 - 1)
        image.paste(MARKER_COLOURS[colour], box)
    (tmp_path / "frames").mkdir()
    frame = tmp_path / "frames" / "marker.jpg"
    image.save(frame, quality=95)
    target = project / "out.mp4"
    encode_mp4([frame, frame], target, width=1920, height=1080, fps=25, crf=12)

    rgb = _first_frame_rgb(target, 1920, 1080)
    expected_side = side * max(1920 / size[0], 1080 / size[1])
    for colour, cx, cy in kept:
        ys, xs = np.nonzero(_mask(rgb, MARKER_COLOURS[colour]))
        assert xs.size, f"{colour} marker missing"
        px, py = _predicted(size, cx, cy)
        assert abs(xs.mean() - px) <= 6, colour
        assert abs(ys.mean() - py) <= 6, colour
        marker_width = xs.max() - xs.min() + 1
        marker_height = ys.max() - ys.min() + 1
        assert abs(marker_width - marker_height) <= 2, colour
        assert abs(marker_width - expected_side) <= 4, colour
    for colour, _, _ in cut:
        assert not _mask(rgb, MARKER_COLOURS[colour]).any(), f"{colour} band was not cut"


# EXP-AC11


def _marker_frame(path, size, side, markers):
    image = Image.new("RGB", size, (128, 128, 128))
    for colour, cx, cy in markers:
        box = (cx - side // 2, cy - side // 2, cx + side // 2 - 1, cy + side // 2 - 1)
        image.paste(MARKER_COLOURS[colour], box)
    path.parent.mkdir(exist_ok=True)
    image.save(path, quality=95)
    return path


def test_ac11_landscape_3_2_gives_1080p(project, tmp_path):
    frames = _gradient_frames(tmp_path / "frames", 3, size=(1500, 1000))
    target = project / "out.mp4"
    encode_mp4(frames, target, width=1920, height=1080, fps=25, crf=18)
    stream = _ffprobe(target)
    assert (stream["width"], stream["height"]) == (1920, 1080)
    assert stream["nb_read_frames"] == "3"


@pytest.mark.parametrize("preset", [(1920, 1080), (3840, 2160)])
def test_ac11_portrait_2_3_swaps_the_size(project, tmp_path, preset):
    frames = _gradient_frames(tmp_path / "frames", 3, size=(1000, 1500))
    size = output_size(frames[0], preset)
    assert size == (preset[1], preset[0])
    target = project / "out.mp4"
    encode_mp4(frames, target, width=size[0], height=size[1], fps=25, crf=18)
    stream = _ffprobe(target)
    assert (stream["width"], stream["height"]) == size


def test_ac11_landscape_3_2_centre_crop(project, tmp_path):
    # 3:2 scaled x1.28 to 1920x1280, cropped 100 px top and bottom (source y < 78 or > 922).
    size = (1500, 1000)
    kept = [("red", 750, 500), ("green", 300, 300)]
    cut = [("yellow", 750, 40), ("magenta", 750, 960)]
    frame = _marker_frame(tmp_path / "frames" / "m.jpg", size, 40, kept + cut)
    target = project / "out.mp4"
    encode_mp4([frame, frame], target, width=1920, height=1080, fps=25, crf=12)
    rgb = _first_frame_rgb(target, 1920, 1080)
    ys, xs = np.nonzero(_mask(rgb, MARKER_COLOURS["red"]))
    assert abs(xs.mean() - 960) <= 6 and abs(ys.mean() - 540) <= 6
    ys, xs = np.nonzero(_mask(rgb, MARKER_COLOURS["green"]))
    px, py = _predicted(size, 300, 300)
    assert abs(xs.mean() - px) <= 6 and abs(ys.mean() - py) <= 6
    for colour, _, _ in cut:
        assert not _mask(rgb, MARKER_COLOURS[colour]).any(), colour


def test_ac11_portrait_2_3_centre_crop(project, tmp_path):
    # 2:3 scaled x1.28 to 1280x1920, cropped 100 px left and right (source x < 78 or > 922).
    size = (1000, 1500)
    kept = [("red", 500, 750), ("green", 300, 500)]
    cut = [("yellow", 20, 750), ("magenta", 980, 750)]
    frame = _marker_frame(tmp_path / "frames" / "m.jpg", size, 30, kept + cut)
    target = project / "out.mp4"
    encode_mp4([frame, frame], target, width=1080, height=1920, fps=25, crf=12)
    rgb = _first_frame_rgb(target, 1080, 1920)
    ys, xs = np.nonzero(_mask(rgb, MARKER_COLOURS["red"]))
    assert abs(xs.mean() - 540) <= 6 and abs(ys.mean() - 960) <= 6
    ys, xs = np.nonzero(_mask(rgb, MARKER_COLOURS["green"]))
    px, py = _predicted(size, 300, 500, 1080, 1920)
    assert abs(xs.mean() - px) <= 6 and abs(ys.mean() - py) <= 6
    assert (xs.max() - xs.min() + 1) - (ys.max() - ys.min() + 1) <= 2
    for colour, _, _ in cut:
        assert not _mask(rgb, MARKER_COLOURS[colour]).any(), colour


def test_ac11_portrait_crop_cuts_side_bands(project, tmp_path):
    # 4:5 portrait into 9:16: scaled x1.92 to 1536x1920, cropped 228 px left and right.
    size = (800, 1000)
    kept = [("red", 400, 500)]
    cut = [("yellow", 20, 500), ("magenta", 780, 500)]
    frame = _marker_frame(tmp_path / "frames" / "m.jpg", size, 30, kept + cut)
    target = project / "out.mp4"
    encode_mp4([frame, frame], target, width=1080, height=1920, fps=25, crf=12)
    rgb = _first_frame_rgb(target, 1080, 1920)
    assert _mask(rgb, MARKER_COLOURS["red"]).any()
    for colour, _, _ in cut:
        assert not _mask(rgb, MARKER_COLOURS[colour]).any(), colour


def test_ac11_output_size_uses_first_frame_only(tmp_path):
    (tmp_path / "f").mkdir()
    shapes = {"tall": (400, 600), "square": (500, 500), "wide": (600, 400)}
    paths = {}
    for name, size in shapes.items():
        paths[name] = tmp_path / "f" / f"{name}.jpg"
        Image.new("RGB", size).save(paths[name])
    assert output_size(paths["tall"], (1920, 1080)) == (1080, 1920)
    assert output_size(paths["tall"], (3840, 2160)) == (2160, 3840)
    assert output_size(paths["square"], (1920, 1080)) == (1920, 1080)
    assert output_size(paths["wide"], (3840, 2160)) == (3840, 2160)
    frames = [paths["wide"], paths["tall"]]
    assert output_size(frames[0], (1920, 1080)) == (1920, 1080)


def test_ac11_encode_accepts_both_orientations_only(project, tmp_path, no_launch):
    frames = _gradient_frames(tmp_path / "frames", 1)
    for width, height in ((1280, 720), (1920, 1920)):
        with pytest.raises(ValueError, match="1920x1080"):
            encode_mp4(frames, project / "out.mp4", width=width, height=height, fps=25, crf=18)


# EXP-AC3


def test_ac3_cancel_during_encode_leaves_nothing(project, tmp_path, started):
    frames = _gradient_frames(tmp_path / "frames", 20)
    before = _snapshot(project)
    with pytest.raises(ExportCancelled):
        encode_mp4(
            frames,
            project / "out.mp4",
            width=1920,
            height=1080,
            fps=25,
            crf=18,
            cancelled=lambda: bool(started),
        )
    assert len(started) == 1
    assert started[0].returncode is not None
    assert _snapshot(project) == before


def test_ac3_cancel_during_encode_keeps_existing_target(project, tmp_path, started):
    frames = _gradient_frames(tmp_path / "frames", 20)
    target = project / "out.mp4"
    target.write_bytes(b"the previous export")
    before = _snapshot(project)
    with pytest.raises(ExportCancelled):
        encode_mp4(
            frames,
            target,
            width=1920,
            height=1080,
            fps=25,
            crf=18,
            cancelled=lambda: bool(started),
        )
    assert len(started) == 1
    assert started[0].returncode is not None
    assert _snapshot(project) == before
    assert target.read_bytes() == b"the previous export"


def test_cancel_from_start_starts_nothing(project, tmp_path, no_launch):
    frames = _gradient_frames(tmp_path / "frames", 3)
    before = _snapshot(project)
    with pytest.raises(ExportCancelled):
        encode_mp4(
            frames,
            project / "out.mp4",
            width=1920,
            height=1080,
            fps=25,
            crf=18,
            cancelled=lambda: True,
        )
    assert _snapshot(project) == before


def test_cancel_before_ffmpeg_starts_leaves_nothing(project, tmp_path, no_launch):
    frames = _gradient_frames(tmp_path / "frames", 3)
    before = _snapshot(tmp_path)
    calls = []

    def cancel_after_the_first_check():
        calls.append(None)
        return len(calls) > 1

    with pytest.raises(ExportCancelled):
        encode_mp4(
            frames,
            project / "out.mp4",
            width=1920,
            height=1080,
            fps=25,
            crf=18,
            cancelled=cancel_after_the_first_check,
        )
    assert _snapshot(tmp_path) == before


def test_encode_replaces_existing_target(project, tmp_path):
    frames = _gradient_frames(tmp_path / "frames", 3)
    target = project / "out.mp4"
    target.write_bytes(b"old")
    encode_mp4(frames, target, width=1920, height=1080, fps=25, crf=18, cancelled=lambda: False)
    assert _ffprobe(target)["nb_read_frames"] == "3"
    assert sorted(p.name for p in project.iterdir()) == ["out.mp4"]


def test_what_a_killed_run_left_for_this_target_goes(project, tmp_path):
    """EXP-R6: only this target's temporary files, by their exact name."""
    frames = _gradient_frames(tmp_path / "frames", 2)
    token = "0123456789abcdef"
    kept = {f".other.mp4.{token}.part", ".out.mp4.mine.part", f"out.mp4.{token}.part", "a.part"}
    for name in kept | {f".out.mp4.{token}.part"}:
        (project / name).write_bytes(b"half a film")
    encode_mp4(frames, project / "out.mp4", width=1920, height=1080, fps=25, crf=18)
    assert {p.name for p in project.iterdir()} == kept | {"out.mp4"}


def test_odd_characters_in_target_folder_and_frame_names(tmp_path):
    footage = tmp_path / "footage"
    project = tmp_path / "50% project %d"
    footage.mkdir()
    project.mkdir()
    guard.init([footage])
    frames = _gradient_frames(tmp_path / "it's 100% 山 %d", 3)
    frames[0] = frames[0].rename(frames[0].with_name("it's 5% 山 %d.jpg"))
    frames[1] = frames[1].rename(frames[1].with_name("#SC0004.jpg"))
    kept = _snapshot(frames[0].parent)
    target = project / "100% a%%b%d.mp4"
    encode_mp4(frames, target, width=1920, height=1080, fps=25, crf=18)
    assert _ffprobe(target)["nb_read_frames"] == "3"
    assert [p.name for p in project.iterdir()] == [target.name]
    assert _snapshot(frames[0].parent) == kept


@pytest.mark.parametrize("content", [None, b"", b"not a jpeg", "half"])
def test_a_frame_that_cannot_be_read_is_an_error_not_a_shorter_film(project, tmp_path, content):
    """EXP-R5: ffmpeg itself ends the film there, or encodes half a frame as it is, and reports
    success."""
    frames = _gradient_frames(tmp_path / "frames", 6)
    if content == "half":
        content = frames[3].read_bytes()[: frames[3].stat().st_size // 2]
    frames[3].unlink() if content is None else frames[3].write_bytes(content)
    with pytest.raises(ExportError):
        encode_mp4(frames, project / "out.mp4", width=1920, height=1080, fps=25, crf=18)
    assert _snapshot(project) == {}


def test_frames_that_are_not_jpegs_are_refused(project, tmp_path):
    """EXP-R5: ffmpeg must not guess the format from the content: a playlist among the frames of a
    downloaded project would make it open the files it names."""
    frames = _gradient_frames(tmp_path / "frames", 2)
    for frame in frames:
        with Image.open(frame) as image:
            image.load()
            image.save(frame, "PNG")
    with pytest.raises(ExportError):
        encode_mp4(frames, project / "out.mp4", width=1920, height=1080, fps=25, crf=18)
    assert _snapshot(project) == {}


def test_the_frames_are_not_copied(project, tmp_path, monkeypatch):
    """EXP-R3: the frames are counted once in the space the export needs."""
    frames = _gradient_frames(tmp_path / "frames", 3)
    seen = []
    real = export.run

    def looking(args, **kwargs):
        seen.extend(p.suffix for p in tmp_path.rglob("*") if p.is_file())
        return real(args, **kwargs)

    monkeypatch.setattr(export, "run", looking)
    encode_mp4(frames, project / "out.mp4", width=1920, height=1080, fps=25, crf=18)
    assert sorted(seen) == [".jpg"] * 3 + [".txt"]


def test_ffmpeg_failure_raises_and_leaves_nothing(project, tmp_path):
    (tmp_path / "frames").mkdir()
    frames = [tmp_path / "frames" / f"{i}.jpg" for i in range(3)]
    for frame in frames:
        frame.write_bytes(b"not a jpeg")
    target = project / "out.mp4"
    target.write_bytes(b"old")
    before = _snapshot(project)
    with pytest.raises(ExportError) as error:
        encode_mp4(frames, target, width=1920, height=1080, fps=25, crf=18)
    assert error.value.returncode != 0
    assert error.value.stderr_tail
    assert len(error.value.stderr_tail) <= 500
    assert _snapshot(project) == before


# EXP-R9


def test_find_ffmpeg_uses_configured_file(tmp_path, monkeypatch):
    program = tmp_path / "my-ffmpeg"
    program.write_bytes(b"")
    monkeypatch.setenv("LAPSE_FFMPEG", str(program))
    monkeypatch.setattr(export.shutil, "which", lambda name: pytest.fail("looked on PATH"))
    assert find_ffmpeg() == program


def test_find_ffmpeg_refuses_missing_configured_file(tmp_path, monkeypatch):
    missing = tmp_path / "missing-ffmpeg"
    monkeypatch.setenv("LAPSE_FFMPEG", str(missing))
    monkeypatch.setattr(export.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    with pytest.raises(FfmpegNotFoundError) as error:
        find_ffmpeg()
    assert "LAPSE_FFMPEG" in str(error.value)
    assert str(missing) in str(error.value)


@pytest.mark.parametrize("value", [None, ""])
def test_find_ffmpeg_reports_nothing_on_path(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("LAPSE_FFMPEG", raising=False)
    else:
        monkeypatch.setenv("LAPSE_FFMPEG", value)
    monkeypatch.setattr(export.shutil, "which", lambda name: None)
    with pytest.raises(FfmpegNotFoundError) as error:
        find_ffmpeg()
    assert "LAPSE_FFMPEG" in str(error.value)
    assert "PATH" in str(error.value)


def test_find_ffmpeg_uses_path_and_never_the_current_folder(tmp_path, monkeypatch):
    """A program that lies in the current folder may have come with downloaded photos."""
    monkeypatch.delenv("LAPSE_FFMPEG", raising=False)
    # with it Windows leaves the current folder out by itself; users do not have it
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    downloaded, installed = tmp_path / "downloaded", tmp_path / "installed"
    for folder in (downloaded, installed):
        folder.mkdir()
        (folder / name).write_bytes(b"program")
        (folder / name).chmod(0o755)
    monkeypatch.chdir(downloaded)
    monkeypatch.setenv("PATH", os.pathsep.join(["", ".", str(installed)]))
    assert os.path.normcase(find_ffmpeg()) == os.path.normcase(installed / name)
    monkeypatch.setenv("PATH", os.pathsep.join(["", "."]))
    with pytest.raises(FfmpegNotFoundError):
        find_ffmpeg()


def test_encode_refuses_bad_arguments(project, tmp_path, no_launch):
    frames = _gradient_frames(tmp_path / "frames", 2)
    (project / "folder.mp4").mkdir()
    before = _snapshot(tmp_path)
    bad = [
        ([], project / "out.mp4", 1920, 1080),
        (frames, project / "out.mp4", 1280, 720),
        (frames, project / "out.mp4", 1920, 1920),
        (frames, project / "missing" / "out.mp4", 1920, 1080),
        (frames, project / "folder.mp4", 1920, 1080),
    ]
    for frame_list, target, width, height in bad:
        with pytest.raises(ValueError):
            encode_mp4(frame_list, target, width=width, height=height, fps=25, crf=18)
    assert _snapshot(tmp_path) == before


# EXP-AC4 / EXP-R7


def _fill(folder, files):
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)


def _render_project(project):
    _fill(
        project / "render",
        {"000001.tif": b"a" * 100, "000002.tif": b"b" * 250, "sub/deeper/000003.tif": b"c" * 7},
    )
    (project / "render" / "empty").mkdir()
    _fill(project / "preview", {"000001.jpg": b"p" * 30, "sub/000002.jpg": b"q" * 40})
    _fill(project / "deflicker", {"curve.npy": b"d" * 50})
    (project / "project.json").write_text("{}")


def _symlink(src, link, directory=False):
    try:
        os.symlink(src, link, target_is_directory=directory)
    except OSError:
        if directory and sys.platform == "win32":
            r = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(src)], capture_output=True
            )
            if r.returncode == 0:
                return
        pytest.skip("cannot create symlinks or junctions here")


def test_clean_render_removes_render_and_keeps_preview_and_deflicker(project):
    _render_project(project)
    preview, deflicker = _snapshot(project / "preview"), _snapshot(project / "deflicker")
    expected = sum(p.stat().st_size for p in (project / "render").rglob("*") if p.is_file())
    assert clean_render(project) == expected == 357
    assert not (project / "render").exists()
    assert _snapshot(project / "preview") == preview
    assert _snapshot(project / "deflicker") == deflicker
    assert (project / "project.json").read_text() == "{}"


def test_clean_render_without_render_changes_nothing(project):
    _fill(project / "preview", {"000001.jpg": b"p"})
    before = _snapshot(project)
    assert clean_render(project) == 0
    assert _snapshot(project) == before


def test_clean_render_removes_links_without_following_them(project):
    _render_project(project)
    _symlink(project / "project.json", project / "render" / "file_link")
    _symlink(project / "preview", project / "render" / "dir_link", directory=True)
    preview = _snapshot(project / "preview")
    assert clean_render(project) == 357
    assert not (project / "render").exists()
    assert (project / "project.json").read_text() == "{}"
    assert _snapshot(project / "preview") == preview


def test_clean_render_when_render_is_a_link(project, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    _fill(elsewhere, {"000001.tif": b"a" * 100, "sub/000002.tif": b"b"})
    before = _snapshot(elsewhere)
    _symlink(elsewhere, project / "render", directory=True)
    assert clean_render(project) == 0
    assert not os.path.lexists(project / "render")
    assert _snapshot(elsewhere) == before


def test_clean_render_refused_when_guard_uninitialised(project):
    _render_project(project)
    before = _snapshot(project)
    guard.reset()
    with pytest.raises(guard.GuardNotInitialisedError):
        clean_render(project)
    assert _snapshot(project) == before
