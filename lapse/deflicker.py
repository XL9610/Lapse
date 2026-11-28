"""Per-frame deflicker LUTs in the project's `deflicker/` folder (VIS-R6, PRJ-R2).

Every write goes through `lapse.guard` (PRJ-R5).
"""

from pathlib import Path

import numpy as np

from lapse import guard


def lut_path(folder: Path, frame: int) -> Path:
    """The file of one frame's LUT in ``folder``."""
    return Path(folder) / f"{frame:06d}.npy"


def save_lut(folder: Path, frame: int, lut: np.ndarray) -> Path:
    """Write one frame's ``(3, 256)`` LUT as float32, creating ``folder`` if it is missing."""
    guard.make_dir(folder, parents=True, exist_ok=True)
    return guard.save_npy(lut_path(folder, frame), np.asarray(lut, np.float32))


def load_lut(folder: Path, frame: int) -> np.ndarray:
    """Read one frame's LUT back; raise ValueError if it is not ``(3, 256)``."""
    lut = np.load(lut_path(folder, frame), allow_pickle=False)
    if lut.shape != (3, 256):
        raise ValueError(f"LUT for frame {frame} has shape {lut.shape}, expected (3, 256)")
    return lut
