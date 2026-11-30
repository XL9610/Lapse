"""Reading the `preview/` images back: the VIS-R2 brightness curve and the VIS-R6 frame lists.

Reads only, except `fit_and_recheck`, which writes the LUTs through `lapse.deflicker`.

Memory: a 960x540 uint8 frame is about 1.6 MB. `score_previews` and `fit_and_recheck` keep only
the current window of `2 * radius + 1` previews (plus the 480 px luma of every frame, about
0.5 MB each), so they suit any length of sequence. `load_previews` returns every frame at once, and
`fit_luts` and `recheck` hold all frames too: for the 298 frames of the skytree range the loaded
list, `fit_luts`' stacked copies and `recheck`'s corrected list peak at roughly 1.5 GB, and the
1045 frames of fuji sunset need over 5 GB, so they must not be passed whole at that length.
`preview_curve` reads one frame at a time and is not affected.
"""

from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import numpy as np
from PIL import Image

from lapse.core.transition_frames import FrameResult
from lapse.core.visual import (
    RADIUS,
    apply_lut,
    brightness_curve,
    fit_lut,
    luma,
    luma_scores,
    window_bounds,
)
from lapse.deflicker import load_lut, save_lut
from lapse.guard import PathArg


def _path(project_dir: PathArg, frame: FrameResult) -> Path:
    return Path(project_dir) / "preview" / f"{Path(frame.file).stem}.jpg"


def _open(path: Path) -> np.ndarray:
    with Image.open(fp=path) as im:
        return np.asarray(im.convert("RGB"), np.uint8)


def preview_curve(
    project_dir: PathArg,
    frames: Sequence[FrameResult],
    region: tuple[float, float, float, float] | None = None,
) -> np.ndarray:
    """Mean log brightness of each frame's preview (inside ``region``, SEQ-R9, when given); NaN
    for a missing or undecodable file."""

    def each() -> Iterator[np.ndarray | None]:
        for frame in frames:
            try:
                yield _open(_path(project_dir, frame))
            except (OSError, ValueError):
                yield None

    return brightness_curve(each(), region)


def load_previews(project_dir: PathArg, frames: Sequence[FrameResult]) -> list[np.ndarray]:
    """The previews as RGB uint8 arrays in clip-range order, all held in memory.

    About 1.6 MB per 960x540 frame: 298 frames peak at roughly 1.5 GB together with `fit_luts`
    and `recheck` copies; 1045 frames would be over 5 GB (see the module docstring).
    Raises `FileNotFoundError` naming the frame when a preview is missing.
    """
    images = []
    for frame in frames:
        path = _path(project_dir, frame)
        if not path.exists():
            raise FileNotFoundError(f"preview of {frame.file} is missing: {path}")
        images.append(_open(path))
    return images


def _load(project_dir: PathArg, frame: FrameResult) -> np.ndarray:
    path = _path(project_dir, frame)
    if not path.exists():
        raise FileNotFoundError(f"preview of {frame.file} is missing: {path}")
    return _open(path)


def score_previews(
    project_dir: PathArg,
    frames: Sequence[FrameResult],
    radius: int = RADIUS,
    progress: Callable[[int, int], None] | None = None,
) -> np.ndarray:
    """The VIS-R3 score of each frame, equal to `band_scores` on `load_previews`.

    Reads one preview at a time and keeps only each frame's luma. `progress(done, total)` is
    called with 0 before the first preview and after each one read.
    """
    lumas = []
    if progress:
        progress(0, len(frames))
    for f in frames:
        lumas.append(luma(_load(project_dir, f)))
        if progress:
            progress(len(lumas), len(frames))
    return luma_scores(lumas, radius).score


def fit_and_recheck(
    project_dir: PathArg,
    frames: Sequence[FrameResult],
    folder: Path,
    radius: int = RADIUS,
    strength: float = 100.0,
    progress: Callable[[int, int], None] | None = None,
) -> np.ndarray:
    """Fit each frame's LUT, save it as ``folder/<position>.npy``, and return the scores after it.
    `progress(done, total)` is called with 0 before the first frame and after each LUT is saved.

    Equal to `fit_luts` then `recheck`'s second scores, but only the current window of previews
    is held: frame i's LUT is fitted from its window, and the preview passed through that LUT
    is reduced to its luma for scoring.
    """
    if not len(frames):
        raise ValueError("frames must not be empty")
    n = len(frames)
    window: dict[int, np.ndarray] = {}
    lumas = []
    if progress:
        progress(0, n)
    for i, frame in enumerate(frames):
        lo, hi = window_bounds(i, n, radius)
        for j in [j for j in window if j < lo]:
            del window[j]
        for j in range(lo, hi):
            if j not in window:
                window[j] = _load(project_dir, frames[j])
        lut = fit_lut([window[j] for j in range(lo, hi)], i - lo, strength)
        save_lut(folder, frame.position, lut)
        lumas.append(luma(apply_lut(window[i], lut)))
        if progress:
            progress(i + 1, n)
    return luma_scores(lumas, radius).score


def score_with_stored_luts(
    project_dir: PathArg,
    frames: Sequence[FrameResult],
    folder: Path,
    radius: int = RADIUS,
) -> np.ndarray:
    """The VIS-R3 scores after the LUTs already stored in ``folder``; writes nothing.

    Equal to the scores `fit_and_recheck` returns for the same LUTs. Reads one preview at a time
    and raises `FileNotFoundError` when a preview or a LUT is missing.
    """
    lumas = [luma(apply_lut(_load(project_dir, f), load_lut(folder, f.position))) for f in frames]
    return luma_scores(lumas, radius).score
