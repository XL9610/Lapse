"""LC-AC19 and the measurement, solver and text of LC-R15 (camera white balance compensation):
the pure functions of `lapse.core.wb_compensation` and `lapse.wb_compensate.compensation_line`."""

import ast
from pathlib import Path

import numpy as np
import pytest

from lapse.core import wb_compensation as wbc
from lapse.wb_compensate import NOT_ENOUGH, RENDER_FAILED, compensation_line

SOURCE = Path(wbc.__file__)


def test_temp_tint_round_trip_over_the_grid():
    for temp in range(2500, 15001, 250):
        for tint in range(-60, 61, 10):
            back_temp, back_tint = wbc.from_uv(*wbc.to_uv(temp, tint))
            assert abs(back_temp - temp) <= 1
            assert abs(back_tint - tint) <= 0.05


def test_a_ratio_of_one_changes_nothing():
    for temp, tint in [(4800.0, 0.0), (6500.0, 0.0), (3100.5, -33.0), (49000.0, 120.0)]:
        assert wbc.apply_ratio(temp, tint, np.ones(3)) == (temp, tint)


def test_the_ratio_6500_to_7400_applied_to_6500_gives_7400():
    ratio = wbc.white_ratio((6500.0, 0.0), (7400.0, 15.0))
    temp, tint = wbc.apply_ratio(6500.0, 0.0, ratio)
    assert temp == pytest.approx(7400, abs=1)
    assert tint == pytest.approx(15, abs=0.05)


def test_two_ratios_in_turn_equal_their_product():
    first = wbc.white_ratio((5000.0, 0.0), (5600.0, -8.0))
    second = wbc.white_ratio((6500.0, 0.0), (6100.0, 12.0))
    for start in [(4800.0, 0.0), (7000.0, 20.0)]:
        in_turn = wbc.apply_ratio(*wbc.apply_ratio(*start, first), second)
        together = wbc.apply_ratio(*start, first * second)
        assert in_turn[0] == pytest.approx(together[0], abs=1)
        assert in_turn[1] == pytest.approx(together[1], abs=0.05)


def test_the_result_is_clamped_to_the_slider_range():
    huge = wbc.white_ratio((6500.0, 0.0), (2500.0, 100.0)) ** 4
    temp, tint = wbc.apply_ratio(2500.0, 100.0, huge)
    assert wbc.TEMP_RANGE[0] <= temp <= wbc.TEMP_RANGE[1]
    assert wbc.TINT_RANGE[0] <= tint <= wbc.TINT_RANGE[1]


def test_the_neutral_grey_response_matches_the_measured_table():
    measured = {5500: 0.233, 6000: 0.108, 6500: 0.0, 7000: -0.089, 7500: -0.170}
    for temp, expected in measured.items():
        assert wbc.grey_response(temp, 0.0)[1] == pytest.approx(expected, abs=0.015)


def test_the_module_is_pure_and_names_its_source():
    tree = ast.parse(SOURCE.read_text("utf-8"))
    imported = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [None])
    }
    assert not any("PySide6" in str(name) or "lightcraft" in str(name) for name in imported)
    doc = ast.get_docstring(tree)
    for text in ("LightCraft 0.21.1", "Apache-2.0", "crates/pipeline/src/local.rs", "cct.rs"):
        assert text in doc


def image(red, green, blue, shape=(8, 10)):
    """A flat 8-bit image of the given sRGB levels (0 to 255)."""
    return np.broadcast_to(np.array([red, green, blue], np.uint8), (*shape, 3)).copy()


def test_the_statistics_of_two_flat_images():
    shift = wbc.chroma_difference(image(100, 100, 100), image(130, 100, 80))
    assert shift is not None
    drg, dbg, share = shift
    assert share == 1.0
    linear = lambda v: ((v / 255 + 0.055) / 1.055) ** 2.4  # noqa: E731
    assert drg == pytest.approx(np.log2(linear(130) / linear(100)))
    assert dbg == pytest.approx(np.log2(linear(80) / linear(100)))


def test_pixels_at_or_beyond_the_limits_are_left_out():
    first, second = image(100, 100, 100), image(100, 100, 100)
    second[:4, :, 0] = 250  # 250 / 255 > 0.98: the top half of the second image is out
    first[:, :2, 1] = 5  # 5 / 255 < 0.02: two columns of the first are out
    drg, dbg, share = wbc.chroma_difference(first, second)
    assert share == pytest.approx(0.5 * 0.8)
    assert drg == 0 and dbg == 0  # the pixels that take part are the same grey
    edge = image(100, 100, 100)
    edge[..., 2] = 0.02 * 255  # 5.1 rounds to 5: at or below the limit
    assert wbc.chroma_difference(edge, image(100, 100, 100)) is None


def test_fewer_than_a_fifth_of_the_pixels_is_not_enough():
    plain = image(100, 100, 100, shape=(10, 10))
    most = plain.copy()
    most[:8] = 250  # 2 of 10 rows are usable: 20%
    assert wbc.chroma_difference(most, plain)[2] == pytest.approx(0.2)
    most[:9] = 250  # 10%
    assert wbc.chroma_difference(most, plain) is None


# A fixed, slightly non-linear response of (Δrg, Δbg) to mired and tint, and a shift to cancel.
SHIFT = (-0.25, 0.07)
START = (5000.0, 0.0)


def response(temp, tint):
    mired = 1e6 / temp - 1e6 / START[0]
    return (
        SHIFT[0] - 0.0010 * mired + 0.0030 * tint + 0.000002 * mired**2,
        SHIFT[1] + 0.0008 * mired + 0.0006 * tint - 0.000001 * tint * mired,
    )


def small(residual):
    return all(abs(x) <= wbc.TARGET for x in residual)


def test_a_linear_response_is_solved_by_the_first_guess():
    calls = []

    def measure(temp, tint):
        calls.append((temp, tint))
        mired = 1e6 / temp - 1e6 / START[0]
        return (SHIFT[0] - 0.0010 * mired + 0.0030 * tint, SHIFT[1] + 0.0008 * mired)

    solution = wbc.solve_white(START, measure)
    assert solution.reached and solution.changed and small(solution.residual)
    assert len(calls) == 4  # the start, the two trial values and the check of the first guess


def test_a_curved_response_needs_a_correction():
    calls = []

    def measure(temp, tint):
        calls.append((temp, tint))
        return response(temp, tint)

    solution = wbc.solve_white(START, measure)
    assert solution.reached and small(solution.residual)
    assert len(calls) > 4


def test_a_shift_that_is_already_small_is_left_alone():
    solution = wbc.solve_white(START, lambda temp, tint: (0.004, -0.009))
    assert solution == wbc.Solution(START[0], START[1], (0.004, -0.009), True, False)


def test_a_solution_outside_the_slider_range_is_clamped_and_the_residual_reported():
    def measure(temp, tint):
        return (-0.3 + 0.001 * tint, 0.0002 * tint - 0.0004 * (1e6 / temp - 1e6 / START[0]))

    solution = wbc.solve_white(START, measure)
    assert not solution.reached
    assert wbc.TINT_RANGE[0] <= solution.tint <= wbc.TINT_RANGE[1]
    assert solution.changed and not small(solution.residual)
    assert abs(solution.residual[0]) < 0.3


def test_not_enough_pixels_gives_no_solution():
    assert wbc.solve_white(START, lambda temp, tint: None) is None
    seen = []

    def late(temp, tint):
        seen.append(1)
        return (0.2, 0.2) if len(seen) < 3 else None

    assert wbc.solve_white(START, late) is None


def item(frame, residual=(0.004, -0.002), applied=True):
    return {
        "frame": frame,
        "file": f"DSC{frame:04d}.ARW",
        "delta": 0.1,
        "residual": residual,
        "applied": applied,
    }


def test_the_line_lists_the_places_and_what_fell_short():
    items = [item(10), item(20, [0.021, -0.013]), item(30, None, False), item(40, None, False)]
    line = compensation_line(items, {30: NOT_ENOUGH, 40: RENDER_FAILED})
    assert line == (
        "已补偿 4 处相机白平衡变化（第 10 帧 DSC0010.ARW、第 20 帧 DSC0020.ARW、"
        "第 30 帧 DSC0030.ARW、第 40 帧 DSC0040.ARW）。"
        "其中 3 处没有完全补偿：第 20 帧 残差 R/G +0.021、B/G -0.013；"
        "第 30 帧 可用像素不足；第 40 帧 试渲染失败。"
    )
    assert (
        compensation_line([item(10)], {}) == "已补偿 1 处相机白平衡变化（第 10 帧 DSC0010.ARW）。"
    )


def test_more_than_five_places_list_five_and_the_total():
    line = compensation_line([item(10 * n) for n in range(1, 8)], {})
    assert line.startswith("已补偿 7 处相机白平衡变化（")
    assert line.count("第 ") == 5 and "第 60 帧" not in line and "第 50 帧" in line


def ratio_of(temp, tint=0.0):
    return wbc.white_ratio((6500.0, 0.0), (temp, tint))


def spread_of(frames, ratios, keys):
    return dict(zip(frames, wbc.spread(frames, ratios, keys), strict=True))


FRAMES = list(range(10, 41))
RATIOS = {18: ratio_of(7000.0, 5.0), 30: ratio_of(6100.0, -9.0)}
LAYOUTS = {
    "before": [11, 14],
    "between": [10, 24, 40],
    "after": [34, 38],
    "around": [12, 20, 36],
    "one": [24],
    "on a place": [18, 30],
}


def cumulative(t):
    out = np.ones(3)
    for place, ratio in RATIOS.items():
        if place <= t:
            out = out * ratio
    return out


@pytest.mark.parametrize("layout", list(LAYOUTS))
def test_spread_is_one_on_every_key_frame(layout):
    keys = LAYOUTS[layout]
    g = spread_of(FRAMES, RATIOS, keys)
    for key in keys:
        assert g[key] == pytest.approx(np.ones(3), abs=1e-9)


@pytest.mark.parametrize("layout", list(LAYOUTS))
def test_spread_cancels_each_place_where_it_is(layout):
    """G of the frame before and at a place differ by the place's ratio times one frame's share."""
    keys = sorted(LAYOUTS[layout])
    g = spread_of(FRAMES, RATIOS, keys)
    for place, ratio in RATIOS.items():
        inside = keys[0] <= place - 1 and place <= keys[-1]
        if not inside:  # outside the keys nothing is spread: exactly the place's ratio
            assert g[place] / g[place - 1] == pytest.approx(ratio, rel=1e-12)
            continue
        low = max(k for k in keys if k <= place - 1)
        high = min(k for k in keys if k >= place)
        if low == place - 1 and high == place:  # the two frames are both key frames
            continue
        share = (cumulative(low) / cumulative(high)) ** (1 / (high - low))
        assert g[place] / g[place - 1] == pytest.approx(ratio * share, rel=1e-9)


@pytest.mark.parametrize("layout", ["between", "around", "one"])
def test_spread_inside_a_segment_without_a_place_is_geometric(layout):
    keys = sorted(LAYOUTS[layout])
    g = spread_of(FRAMES, RATIOS, keys)
    for low, high in zip(keys, keys[1:], strict=False):
        steps = [
            np.log(g[t + 1] / g[t])
            for t in range(low, high)
            if t + 1 not in RATIOS and t + 1 <= high
        ]
        for step in steps:
            assert step == pytest.approx(steps[0], abs=1e-9)


def test_spread_before_the_first_and_after_the_last_key_frame_is_only_cancelling():
    g = spread_of(FRAMES, RATIOS, [22, 26])
    for t in (10, 17, 21):  # no place in 19..21: the frames are one
        assert g[t] == pytest.approx(cumulative(t) / cumulative(22), rel=1e-12)
    assert np.array_equal(g[19], g[20]) and np.array_equal(g[20], g[21])
    for t in (27, 30, 40):
        assert g[t] == pytest.approx(cumulative(t) / cumulative(26), rel=1e-12)


def test_spread_with_one_key_frame_anchors_on_it():
    g = spread_of(FRAMES, RATIOS, [24])
    for t in FRAMES:
        assert g[t] == pytest.approx(cumulative(t) / cumulative(24), rel=1e-12)


def test_spread_without_a_key_frame_anchors_on_the_first_frame():
    g = spread_of(FRAMES, RATIOS, [])
    for t in FRAMES:
        assert g[t] == pytest.approx(cumulative(t), rel=1e-12)
    assert g[10] == pytest.approx(np.ones(3))


def test_spread_without_places_changes_nothing():
    g = spread_of(FRAMES, {}, [12, 30])
    assert all(np.all(v == 1.0) for v in g.values())


def test_spread_weight_is_linear_in_the_frame_position():
    g = spread_of(FRAMES, {18: ratio_of(7000.0)}, [10, 40])
    total = np.log(ratio_of(7000.0))
    # before the place: -w * total, after: (1 - w) * total
    assert np.log(g[25]) == pytest.approx(total - total * 15 / 30, abs=1e-12)
    assert np.log(g[14]) == pytest.approx(-total * 4 / 30, abs=1e-12)


def test_the_grey_response_matches_the_measured_table():
    """The 2026-12-11 table: Δbg of the grey at 5500 to 7500 K against 6500 K."""
    measured = {5500: 0.233, 6000: 0.108, 6500: 0.0, 7000: -0.089, 7500: -0.170}
    for temp, delta in measured.items():
        assert wbc.grey_response(temp, 0.0)[1] == pytest.approx(delta, abs=0.015)
