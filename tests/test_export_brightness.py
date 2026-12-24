"""EXP-R4: the film is as bright as its frames. ffmpeg's default RGB to YUV conversion in the
`scale` filter rounds down, which made flat grey frames come out 2 to 4 levels (of 255) darker;
`SCALE_FLAGS` (the scaler's default `bicubic` and accurate rounding) takes most of it back. 8 bit
limited range cannot do better than about one level at the dark end, so the bounds are 0.5 at
mid grey and 1.0 at 40 and 230. Through the real encoders and a plain decode."""

import subprocess

import numpy as np
import pytest
from PIL import Image

from lapse import guard
from lapse.export import (
    LABEL_BAND,
    FfmpegNotFoundError,
    encode_comparison,
    encode_mp4,
    find_ffmpeg,
)

try:
    FFMPEG = find_ffmpeg()
except FfmpegNotFoundError:
    FFMPEG = None

pytestmark = pytest.mark.skipif(FFMPEG is None, reason="needs ffmpeg")
LIMITS = {40: 1.0, 128: 0.5, 230: 1.0}


@pytest.fixture(autouse=True)
def _guard(tmp_path):
    guard.init([tmp_path / "footage"])
    yield
    guard.reset()


def frames_of(folder, grey, size, count=2):
    paths = []
    for i in range(count):
        path = folder / f"f{i}.jpg"
        Image.new("RGB", size, (grey,) * 3).save(path, quality=95)
        paths.append(path)
    return paths


def decoded(film, size):
    args = [FFMPEG, "-loglevel", "error", "-i", film, "-frames:v", "1", "-f", "rawvideo"]
    raw = subprocess.run(
        [*args, "-pix_fmt", "rgb24", "-"], capture_output=True, check=True, stdin=subprocess.DEVNULL
    ).stdout
    return np.frombuffer(raw, np.uint8).reshape(size[1], size[0], 3).astype(float)


@pytest.mark.parametrize("grey", sorted(LIMITS))
def test_the_film_is_as_bright_as_the_frames(tmp_path, grey):
    folder = tmp_path / "f"
    folder.mkdir()
    frames = frames_of(folder, grey, (2560, 1440))  # scaled down to 1920 x 1080
    film = encode_mp4(frames, folder / "x.mp4", width=1920, height=1080, fps=25, crf=18)
    assert abs(decoded(film, (1920, 1080)).mean() - grey) <= LIMITS[grey]


@pytest.mark.parametrize("grey", sorted(LIMITS))
def test_the_comparison_film_is_as_bright_as_the_frames(tmp_path, grey):
    folder, out = tmp_path / "f", tmp_path / "out"
    folder.mkdir()
    out.mkdir()
    frames = frames_of(folder, grey, (640, 360))
    full = encode_comparison([("a", frames)], fps=25, out_dir=out)["full"]
    picture = decoded(full, (640, 360 + LABEL_BAND))[LABEL_BAND + 60 :, 320:]  # no label, no number
    assert abs(picture.mean() - grey) <= LIMITS[grey]
