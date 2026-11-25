"""OV-AC5: the comparison video (spec 00 §6 rule 9) and the TR-AC7 recipe registration.

ffmpeg and ffprobe must be installed (CI installs them); these tests fail, not skip, without them.
"""

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from lapse import guard
from lapse.export import COMPARISON_LOOPS, LABEL_BAND, ExportError, encode_comparison

ROOT = Path(__file__).resolve().parent.parent
COLOURS = [(200, 40, 40), (40, 200, 40), (40, 40, 200)]
NAMES = ["修正前", "修正后", "third"]


@pytest.fixture(autouse=True)
def _reset_guard():
    yield
    guard.reset()


@pytest.fixture
def out_dir(tmp_path):
    footage = tmp_path / "footage"
    out = tmp_path / "out"
    footage.mkdir()
    out.mkdir()
    guard.init([footage])
    return out


def _frames(folder, colour, count, size):
    folder.mkdir(parents=True)
    paths = []
    for i in range(count):
        path = folder / f"f{i:03d}.png"
        Image.new("RGB", size, colour).save(path)
        paths.append(path)
    return paths


def _versions(tmp_path, columns, count=3, size=(160, 120)):
    return [
        (NAMES[c], _frames(tmp_path / f"v{c}", COLOURS[c], count, size)) for c in range(columns)
    ]


def _probe(path):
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
            "stream=width,height,nb_read_frames,r_frame_rate,avg_frame_rate",
            "-of",
            "json",
            path,
        ],
        capture_output=True,
        check=True,
    )
    return json.loads(out.stdout)["streams"][0]


def _decode(path, index):
    info = _probe(path)
    width, height = info["width"], info["height"]
    out = subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-v",
            "error",
            "-i",
            path,
            "-vf",
            f"select=eq(n\\,{index})",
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
    return np.frombuffer(out.stdout, np.uint8).reshape(height, width, 3).astype(int)


def _near(pixel, colour, tolerance=12):
    return all(abs(int(a) - b) <= tolerance for a, b in zip(pixel, colour, strict=True))


def _rate(text):
    num, _, den = text.partition("/")
    return float(num) / float(den or 1)


@pytest.mark.parametrize("columns", [2, 3])
def test_full_video_count_rate_and_columns(tmp_path, out_dir, columns):
    versions = _versions(tmp_path, columns)
    files = encode_comparison(versions, fps=25, out_dir=out_dir)
    info = _probe(files["full"])
    assert int(info["nb_read_frames"]) == COMPARISON_LOOPS * 3
    assert _rate(info["r_frame_rate"]) == 25
    assert _rate(info["avg_frame_rate"]) == 25
    assert info["width"] == columns * 160
    assert info["height"] == LABEL_BAND + 120
    frame = _decode(files["full"], 0)
    for column in range(columns):
        centre = frame[LABEL_BAND + 60, column * 160 + 80]
        assert _near(centre, COLOURS[column]), (column, centre)


def test_crop_is_native_size_and_odd_size_is_padded(tmp_path, out_dir):
    size = (160, 120)
    folder = tmp_path / "gradient"
    folder.mkdir()
    ramp = np.zeros((size[1], size[0], 3), np.uint8)
    ramp[:, :, 0] = np.arange(size[0])[None, :] * 255 // (size[0] - 1)
    ramp[:, :, 1] = np.arange(size[1])[:, None] * 255 // (size[1] - 1)
    paths = []
    for i in range(2):
        paths.append(folder / f"{i}.png")
        Image.fromarray(ramp).save(paths[-1])
    versions = [("a", paths), ("b", paths)]
    crop = (20, 10, 51, 33)
    files = encode_comparison(versions, fps=24, out_dir=out_dir, crop=crop)
    info = _probe(files["crop"])
    assert info["width"] == 102  # 51 * 2 columns, even already
    assert info["height"] == LABEL_BAND + 34  # 33 padded to even
    frame = _decode(files["crop"], 0)
    # Away from the number box, the picture area is the unscaled region of the ramp.
    x, y, w, h = crop
    expected = ramp[y : y + h, x : x + w].astype(int)
    got = frame[LABEL_BAND : LABEL_BAND + h, :w]
    assert np.abs(got[:, 35:] - expected[:, 35:]).mean() < 6
    assert np.all(frame[LABEL_BAND + h :] < 20)  # the padding row is black


def test_odd_width_is_padded(tmp_path, out_dir):
    versions = _versions(tmp_path, 1, size=(81, 60))
    files = encode_comparison(versions, fps=24, out_dir=out_dir)
    assert _probe(files["full"])["width"] == 82


def test_overlay_marks_label_band_and_frame_number(tmp_path, out_dir):
    versions = _versions(tmp_path, 2)
    files = encode_comparison(versions, fps=24, out_dir=out_dir)
    first, second = _decode(files["full"], 0), _decode(files["full"], 1)
    for column in range(2):
        left = column * 160
        band = first[:LABEL_BAND, left : left + 160]
        assert band.max() > 200  # the name's white glyphs
        number = (slice(LABEL_BAND, LABEL_BAND + 20), slice(left, left + 30))
        # The number's backdrop and digits replace the flat colour of the picture.
        assert not _near(first[number].reshape(-1, 3)[0], COLOURS[column], 30)
        assert not np.array_equal(first[number], second[number])
    # The number restarts with each loop: frame 4 of the video shows the same number as frame 1.
    assert np.abs(_decode(files["full"], 3) - first).mean() < 3


def test_slow_file_has_lower_rate_and_leaves_full_alone(tmp_path, out_dir):
    versions = _versions(tmp_path, 2)
    files = encode_comparison(versions, fps=24, out_dir=out_dir, crop=(0, 0, 40, 40))
    assert set(files) == {"full", "crop", "slow"}
    full, slow = _probe(files["full"]), _probe(files["slow"])
    assert _rate(slow["r_frame_rate"]) == 6
    assert _rate(full["r_frame_rate"]) == 24
    assert full["nb_read_frames"] == slow["nb_read_frames"] == str(COMPARISON_LOOPS * 3)
    without = encode_comparison(versions, fps=24, out_dir=out_dir, slow_factor=None)
    assert set(without) == {"full"}


def test_portrait_frames(tmp_path, out_dir):
    versions = _versions(tmp_path, 3, size=(90, 160))
    files = encode_comparison(versions, fps=30, out_dir=out_dir, crop=(10, 20, 40, 100))
    info = _probe(files["full"])
    assert (info["width"], info["height"]) == (270, LABEL_BAND + 160)
    assert _probe(files["crop"])["width"] == 120
    assert _near(_decode(files["full"], 0)[LABEL_BAND + 100, 90 * 2 + 45], COLOURS[2])


def test_bad_inputs_raise_value_error(tmp_path, out_dir):
    versions = _versions(tmp_path, 2)
    with pytest.raises(ValueError):
        encode_comparison([], fps=24, out_dir=out_dir)
    with pytest.raises(ValueError):
        encode_comparison(
            [versions[0], (versions[1][0], versions[1][1][:2])], fps=24, out_dir=out_dir
        )
    with pytest.raises(ValueError):
        encode_comparison(versions, fps=24, out_dir=out_dir / "missing")
    with pytest.raises(ValueError):
        encode_comparison(versions, fps=24, out_dir=out_dir, crop=(150, 0, 20, 20))
    assert list(out_dir.iterdir()) == []


def test_failure_leaves_no_staging_or_part_files(tmp_path, out_dir, monkeypatch):
    stub = tmp_path / ("stub.cmd" if os.name == "nt" else "stub.sh")
    stub.write_text("@exit /b 3\n" if os.name == "nt" else "#!/bin/sh\nexit 3\n")
    stub.chmod(0o755)
    monkeypatch.setenv("LAPSE_FFMPEG", str(stub))
    with pytest.raises(ExportError):
        encode_comparison(_versions(tmp_path, 2), fps=24, out_dir=out_dir, crop=(0, 0, 40, 40))
    assert list(out_dir.iterdir()) == []


def test_tr_ac7_is_registered_and_needs_the_footage(monkeypatch, tmp_path, capsys):
    spec = importlib.util.spec_from_file_location("review", ROOT / "tools" / "review.py")
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)
    assert "TR-AC7" in review.RECIPES
    monkeypatch.setenv("LAPSE_FOOTAGE_FUJI_SUNSET", "")
    monkeypatch.setattr(tempfile_dir := review.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(SystemExit, match="LAPSE_FOOTAGE_FUJI_SUNSET"):
        review.main(["TR-AC7"])
    assert tempfile_dir.tempdir == str(tmp_path)
    assert list(tmp_path.iterdir()) == []
