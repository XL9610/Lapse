"""Reading the `preview/` images back: the VIS-R2 brightness curve and the VIS-R6 frame lists.

Reads only; nothing is written. Memory: `load_previews` returns every frame at once, and
`fit_luts` and `recheck` hold all frames too (a 960x540 uint8 frame is about 1.6 MB). For the 298
frames of the skytree range the loaded list, `fit_luts`' stacked copy and `recheck`'s corrected
list peak at roughly 1.5 GB. The 1045 frames of fuji sunset need about 3.5 times that, over 5 GB,
so they must not be passed whole to `fit_luts`/`recheck` until a later change. `preview_curve` reads
one frame at a time and is not affected.
"""

from collections.abc import Iterator, Sequence
from pathlib import Path

import numpy as np
from PIL import Image

from lapse.core.transition_frames import FrameResult
from lapse.core.visual import brightness_curve
from lapse.guard import PathArg


def _path(project_dir: PathArg, frame: FrameResult) -> Path:
    return Path(project_dir) / "preview" / f"{Path(frame.file).stem}.jpg"


def _open(path: Path) -> np.ndarray:
    with Image.open(fp=path) as im:
        return np.asarray(im.convert("RGB"), np.uint8)


def preview_curve(project_dir: PathArg, frames: Sequence[FrameResult]) -> np.ndarray:
    """Mean log brightness of each frame's preview; NaN for a missing or undecodable file."""

    def each() -> Iterator[np.ndarray | None]:
        for frame in frames:
            try:
                yield _open(_path(project_dir, frame))
            except (OSError, ValueError):
                yield None

    return brightness_curve(each())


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
