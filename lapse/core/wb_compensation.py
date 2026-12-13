"""Compensation of camera white balance changes on relative-scale cameras (LC-R15). Pure, no Qt,
no LightCraft, no I/O.

The colour formulas follow LightCraft 0.21.1 (Apache-2.0): the white balance matrix of
`crates/pipeline/src/local.rs` (`wb_matrix_for`) and the temperature and tint conversion of
`crates/color/src/cct.rs`. Temperature and tint give a white point: the Planckian locus of
Kim et al. 2002 (cubic, 1667 to 25000 K, extended linearly in mired outside it) in CIE 1960 (u, v),
moved along the locus normal that points to increasing v by ``tint / 3000`` (Duv). On the relative
scale the white balance is the Bradford adaptation from the set white to D65 composed with the
inverse of the same adaptation for 6500 K / tint 0, in linear Rec.2020; two such adaptations
multiply component-wise in the Bradford cone responses, which is how a measured compensation is
carried to later frames (`apply_ratio`).

`chroma_difference` is the measurement of a trial render pair and `solve_white` the search for the
temperature and tint that cancel a measured shift; both take numbers and arrays and call nothing.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np

TEMP_RANGE = (2000.0, 50000.0)  # LightCraft 0.21.1 slider limits (crates/develop/src/controls.rs)
TINT_RANGE = (-150.0, 150.0)
TINT_PER_DUV = 3000.0
TARGET = 0.01  # |Δrg| and |Δbg| to reach
MIN_USABLE = 0.2  # share of pixels that must take part in a measurement
LOW, HIGH = 0.02, 0.98
MIRED_STEP = 10.0
TINT_STEP = 5.0
CORRECTIONS = 3

_BRADFORD = np.array(
    [[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]]
)
_BRADFORD_INVERSE = np.linalg.inv(_BRADFORD)
_REC2020_TO_XYZ = np.array(
    [[0.636958, 0.144617, 0.168881], [0.262700, 0.677998, 0.059302], [0.0, 0.028073, 1.060985]]
)
_XYZ_TO_REC2020 = np.linalg.inv(_REC2020_TO_XYZ)
_KIM_LOW, _KIM_HIGH = 1667.0, 25000.0
_MIRED_SEARCH = (1.0, 1500.0)  # the inverse looks for the locus point in this mired interval


def _kim_xy(temp: float) -> tuple[float, float]:
    t = temp
    if t <= 4000:
        x = -0.2661239e9 / t**3 - 0.2343589e6 / t**2 + 0.8776956e3 / t + 0.179910
    else:
        x = -3.0258469e9 / t**3 + 2.1070379e6 / t**2 + 0.2226347e3 / t + 0.240390
    if t <= 2222:
        y = -1.1063814 * x**3 - 1.34811020 * x**2 + 2.18555832 * x - 0.20219683
    elif t <= 4000:
        y = -0.9549476 * x**3 - 1.37418593 * x**2 + 2.09137015 * x - 0.16748867
    else:
        y = 3.0817580 * x**3 - 5.87338670 * x**2 + 3.75112997 * x - 0.37001483
    return x, y


def _uv(x: float, y: float) -> tuple[float, float]:
    d = -2 * x + 12 * y + 3
    return 4 * x / d, 6 * y / d


def _xy(u: float, v: float) -> tuple[float, float]:
    d = 2 * u - 8 * v + 4
    return 3 * u / d, 2 * v / d


def _locus_in_range(mired: float) -> tuple[float, float]:
    return _uv(*_kim_xy(1e6 / mired))


def locus(mired: float) -> tuple[float, float]:
    """The (u, v) of the Planckian locus at ``mired``; linear in mired outside 1667 to 25000 K."""
    low, high = 1e6 / _KIM_HIGH, 1e6 / _KIM_LOW
    if low <= mired <= high:
        return _locus_in_range(mired)
    edge = low if mired < low else high
    inner = edge + 1.0 if mired < low else edge - 1.0
    (u0, v0), (u1, v1) = _locus_in_range(edge), _locus_in_range(inner)
    k = (mired - edge) / (inner - edge)
    return u0 + k * (u1 - u0), v0 + k * (v1 - v0)


def _tangent(mired: float) -> tuple[float, float]:
    """The unit tangent of the locus at ``mired`` (towards increasing mired)."""
    (u0, v0), (u1, v1) = locus(mired - 0.5), locus(mired + 0.5)
    length = math.hypot(u1 - u0, v1 - v0)
    return (u1 - u0) / length, (v1 - v0) / length


def _normal(mired: float) -> tuple[float, float]:
    """The unit normal of the locus that points to increasing v."""
    tu, tv = _tangent(mired)
    nu, nv = -tv, tu
    return (nu, nv) if nv >= 0 else (-nu, -nv)


def to_uv(temp: float, tint: float) -> tuple[float, float]:
    """Chromaticity (CIE 1960 u, v) of the white of ``temp`` K and ``tint``."""
    mired = 1e6 / temp
    u, v = locus(mired)
    nu, nv = _normal(mired)
    duv = tint / TINT_PER_DUV
    return u + duv * nu, v + duv * nv


def from_uv(u: float, v: float) -> tuple[float, float]:
    """The ``(temp, tint)`` whose white is the chromaticity (u, v): the nearest locus point (by
    bisection on the tangent component of the offset) and the signed offset along the normal."""
    low, high = _MIRED_SEARCH

    def along(mired: float) -> float:
        lu, lv = locus(mired)
        tu, tv = _tangent(mired)
        return (u - lu) * tu + (v - lv) * tv

    for _ in range(80):
        middle = (low + high) / 2
        if along(middle) > 0:
            low = middle
        else:
            high = middle
    mired = (low + high) / 2
    lu, lv = locus(mired)
    nu, nv = _normal(mired)
    return 1e6 / mired, ((u - lu) * nu + (v - lv) * nv) * TINT_PER_DUV


def _white_xyz(temp: float, tint: float) -> np.ndarray:
    x, y = _xy(*to_uv(temp, tint))
    return np.array([x / y, 1.0, (1 - x - y) / y])


def cone(temp: float, tint: float) -> np.ndarray:
    """The Bradford cone responses of the white of ``temp`` and ``tint`` (luminance 1)."""
    return _BRADFORD @ _white_xyz(temp, tint)


def white_ratio(before: tuple[float, float], after: tuple[float, float]) -> np.ndarray:
    """Cone responses of the ``after`` white over those of the ``before`` white, per component."""
    return cone(*after) / cone(*before)


def clamp(temp: float, tint: float) -> tuple[float, float]:
    """``temp`` and ``tint`` inside the slider range."""
    return (
        min(max(temp, TEMP_RANGE[0]), TEMP_RANGE[1]),
        min(max(tint, TINT_RANGE[0]), TINT_RANGE[1]),
    )


def apply_ratio(temp: float, tint: float, ratio: np.ndarray) -> tuple[float, float]:
    """The ``(temp, tint)`` of the white of ``temp`` and ``tint`` after ``ratio`` is multiplied
    onto its cone responses, clamped to the slider range; a ratio of 1 changes nothing."""
    if np.all(ratio == 1.0):
        return temp, tint
    xyz = _BRADFORD_INVERSE @ (cone(temp, tint) * ratio)
    x, y = xyz[0] / xyz.sum(), xyz[1] / xyz.sum()
    return clamp(*(float(v) for v in from_uv(*_uv(x, y))))


def spread(
    positions: Sequence[int], ratios: Mapping[int, np.ndarray], keys: Sequence[int]
) -> list[np.ndarray]:
    """``G(t)`` for each of ``positions`` (ascending, one per frame): the ratio to multiply onto
    the white point of that frame, per cone component (LC-R15 item 6). ``ratios`` are the places'
    ratios by position, ``keys`` the positions of the key frames inside the clip. ``C(t)`` is the
    product of the ratios at positions up to ``t``; ``G = 1`` on every key frame, before the first
    and after the last key frame ``G = C(t) / C(key)``, between two the change between them is
    spread linearly by frame position. Without key frames ``G = C(t)``."""
    c: list[np.ndarray] = []
    current = np.ones(3)
    for t in positions:
        if t in ratios:
            current = current * ratios[t]
        c.append(current)
    at = dict(zip(positions, c, strict=True))
    ks = sorted(set(keys) & set(at))
    result = []
    for t, ct in zip(positions, c, strict=True):
        if not ks:
            g = ct
        elif t in ks:
            g = np.ones(3)
        elif t < ks[0]:
            g = ct / at[ks[0]]
        elif t > ks[-1]:
            g = ct / at[ks[-1]]
        else:
            low = max(k for k in ks if k < t)
            high = min(k for k in ks if k > t)
            w = (t - low) / (high - low)
            g = ct / at[low] * (at[low] / at[high]) ** w
        result.append(g)
    return result


def grey_response(temp: float, tint: float) -> tuple[float, float]:
    """``(Δrg, Δbg)`` of a neutral grey at ``temp`` and ``tint`` against 6500 K / tint 0 (the
    white balance matrix applied to linear Rec.2020 (1, 1, 1))."""
    ratio = cone(6500.0, 0.0) / cone(temp, tint)
    grey = _BRADFORD @ (_REC2020_TO_XYZ @ np.ones(3))
    r, g, b = _XYZ_TO_REC2020 @ (_BRADFORD_INVERSE @ (grey * ratio))
    return math.log2(r / g), math.log2(b / g)


def _linear(values: np.ndarray) -> np.ndarray:
    return np.where(values <= 0.04045, values / 12.92, ((values + 0.055) / 1.055) ** 2.4)


def chroma_difference(first: np.ndarray, second: np.ndarray) -> tuple[float, float, float] | None:
    """``(Δrg, Δbg, share)`` of two renders of the same size, ``second`` against ``first``: the
    pixels whose three channels are above 0.02 and below 0.98 in both take part (8-bit integer
    images count 0 to 255, float images 0 to 1); their sRGB values become linear, each channel is
    averaged, ``rg = log2(R/G)`` and ``bg = log2(B/G)``. None when fewer than 20% take part."""
    images = []
    for image in (first, second):
        array = np.asarray(image)
        images.append(array / 255.0 if array.dtype.kind in "ui" else array.astype(np.float64))
    a, b = images
    ok = ((a > LOW) & (a < HIGH)).all(axis=-1) & ((b > LOW) & (b < HIGH)).all(axis=-1)
    share = float(ok.mean())
    if share < MIN_USABLE:
        return None
    pairs = []
    for image in (a, b):
        r, g, bl = _linear(image[ok]).mean(axis=0)
        pairs.append((math.log2(r / g), math.log2(bl / g)))
    return pairs[1][0] - pairs[0][0], pairs[1][1] - pairs[0][1], share


@dataclass(frozen=True)
class Solution:
    temp: float
    tint: float
    residual: tuple[float, float]  # of that temp and tint against the reference
    reached: bool  # both |Δ| within `TARGET`
    changed: bool  # a better value than the start was found
    response: np.ndarray | None = None  # the measured 2x2 response, per (mired, tint)


def _worst(residual: tuple[float, float]) -> float:
    return max(abs(residual[0]), abs(residual[1]))


def corrected(
    temp: float, tint: float, response: np.ndarray, residual: tuple[float, float]
) -> tuple[float, float]:
    """The ``(temp, tint)`` near ``temp`` and ``tint`` that the 2x2 ``response`` (per mired and
    tint) predicts to remove ``residual``, clamped to the slider range."""
    step = np.linalg.solve(response, -np.asarray(residual))
    return clamp(1e6 / (1e6 / temp + step[0]), tint + step[1])


def solve_white(
    start: tuple[float, float],
    measure: Callable[[float, float], tuple[float, float] | None],
) -> Solution | None:
    """The temperature and tint near ``start`` that bring ``measure(temp, tint)``, the
    ``(Δrg, Δbg)`` against the reference, within `TARGET` (LC-R15 item 5).

    Two trial values (mired +10, tint +5) give the 2x2 response, which solves the first guess and
    at most `CORRECTIONS` corrections; every guess is clamped to the slider range and checked by
    ``measure``. Without a solution within the target the attempt with the smallest residual (the
    start included) is returned. None when ``measure`` finds too few usable pixels."""
    temp0, tint0 = start
    first = measure(temp0, tint0)
    if first is None:
        return None
    best = Solution(temp0, tint0, first, _worst(first) <= TARGET, False)
    if best.reached:
        return best
    mired0 = 1e6 / temp0
    d_mired = MIRED_STEP if 1e6 / (mired0 + MIRED_STEP) >= TEMP_RANGE[0] else -MIRED_STEP
    d_tint = TINT_STEP if tint0 + TINT_STEP <= TINT_RANGE[1] else -TINT_STEP
    by_mired = measure(1e6 / (mired0 + d_mired), tint0)
    by_tint = measure(temp0, tint0 + d_tint)
    if by_mired is None or by_tint is None:
        return None
    response = np.array(
        [
            [(by_mired[0] - first[0]) / d_mired, (by_tint[0] - first[0]) / d_tint],
            [(by_mired[1] - first[1]) / d_mired, (by_tint[1] - first[1]) / d_tint],
        ]
    )
    if abs(np.linalg.det(response)) < 1e-12:
        return best
    best = replace(best, response=response)
    mired, tint, residual = mired0, tint0, first
    for _ in range(1 + CORRECTIONS):
        temp, tint = corrected(1e6 / mired, tint, response, residual)
        mired = 1e6 / temp
        found = measure(temp, tint)
        if found is None:
            return None
        residual = found
        if _worst(found) < _worst(best.residual):
            best = Solution(temp, tint, found, _worst(found) <= TARGET, True, response)
        if best.reached:
            break
    return best
