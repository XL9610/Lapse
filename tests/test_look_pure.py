"""LC-AC30 (the tone curve merge), LC-AC31 (the DCP file) and LC-AC32 (the stderr lines): the pure
functions of the fixed camera profile (spec 12 LC-R17 items 3, 4 and 6, §1.3)."""

import io
import math
import struct
from pathlib import Path

import pytest

from lapse import dng
from lapse.lightcraft import LightCraftFormatError
from lapse.look_stderr import parse_profile_stderr
from lapse.look_tone import CEILING, evaluate, flatten, grid, merge_curves
from tests.lc_libraries import dng_tags, fit_line

# --- LC-AC30 ---------------------------------------------------------------------------------

CURVE = [(0.002, 0.001), (0.01, 0.01), (0.05, 0.08), (0.2, 0.4), (0.5, 0.75), (0.9, 0.93)]


def test_three_equal_curves_give_the_curve():
    merged = merge_curves([CURVE, CURVE, CURVE])
    assert len(merged) == 129 and merged[0] == (0.0, 0.0)
    for x, y in merged[1:]:
        if x <= 0.9:  # the last knot; above it nothing is measured
            assert y == pytest.approx(min(evaluate(CURVE, x), CEILING), abs=1e-6)


def test_the_grid_is_128_points_of_two_to_the_t():
    xs = grid()
    assert len(xs) == 128 and xs[0] == pytest.approx(2.0**-12) and xs[-1] == pytest.approx(1.0)
    ratios = [math.log2(b / a) for a, b in zip(xs, xs[1:], strict=False)]
    assert ratios == pytest.approx([12 / 127] * 127)


def test_a_curve_outside_its_range_does_not_take_part():
    others = [CURVE, CURVE]
    reference = dict(merge_curves(others))
    far = [x for x in grid() if x < 0.05 or x > 0.3]
    assert far
    for dark in ([(0.058, 0.02), (0.267, 0.2)], [(0.058, 0.9), (0.267, 0.95)]):
        merged = dict(merge_curves([*others, dark]))  # valid only between 0.058 and 0.267
        assert all(merged[x] == pytest.approx(reference[x]) for x in far)


def test_where_no_curve_is_valid_all_of_them_are_used():
    low = [(0.5, 0.4), (0.9, 0.8)]
    high = [(0.6, 0.5), (0.95, 0.9)]
    merged = dict(merge_curves([low, high]))
    x = grid()[0]  # below both curves' first knots
    expected = 2 ** ((math.log2(evaluate(low, x)) + math.log2(evaluate(high, x))) / 2)
    assert merged[x] == pytest.approx(expected)


def _photo(gain: float, end: float) -> list[tuple[float, float]]:
    """A curve like the ones fitted to one clip: the same shape, another brightness, 32 knots up to
    the brightest part of that photo."""
    xs = [0.002 * (end / 0.002) ** (i / 31) for i in range(32)]
    return [(x, gain * (1 - math.exp(-3 * x))) for x in xs]


def test_a_curve_that_ends_makes_no_step():
    # as in the Dawn clip: eight photos before sunrise and two darker ones with the sun, which
    # reach further; the merged curve stood still at the end of the eight and then jumped
    ends = [0.24, 0.26, 0.28, 0.30, 0.31, 0.33, 0.34, 0.345]
    merged = merge_curves([_photo(1.0, e) for e in ends] + [_photo(0.85, e) for e in (0.335, 0.36)])
    slopes = [
        math.log(y1 / y0) / math.log(x1 / x0)
        for (x0, y0), (x1, y1) in zip(merged[1:], merged[2:], strict=False)
        if x0 > 0.1
    ]
    assert min(slopes) > 0.2  # nowhere flat
    assert max(slopes) < 1.0  # nowhere steeper than the photos' own curves


def test_above_the_photos_only_the_brightest_becomes_white():
    ends = [0.13, 0.14, 0.15]
    merged = merge_curves([_photo(1.0, e) for e in ends])
    x0, y0 = next(point for point in reversed(merged) if point[0] <= 0.14)
    for x, y in merged:
        if x > 0.14:  # half of the curves have ended: a power curve from there to (1, 1)
            assert y == pytest.approx(min(x ** (math.log(y0) / math.log(x0)), CEILING))
    assert merged[-1] == (1.0, CEILING)


def test_the_result_never_falls_stays_under_the_ceiling_and_has_129_points():
    wavy = [(0.01, 0.2), (0.1, 0.1), (0.5, 0.99999), (0.9, 0.9999)]
    merged = merge_curves([wavy])
    ys = [y for _, y in merged]
    assert ys == sorted(ys) and max(ys) <= CEILING and merged[0] == (0.0, 0.0)
    assert len(merged) == 129 and len(flatten(merged)) == 258


@pytest.mark.parametrize(
    ("knots", "slope"),
    [([(0.5, 0.5), (0.6, 0.5)], 0.1), ([(0.1, 0.1), (0.15, 0.95)], 16.0)],
)
def test_the_tail_after_the_last_knot_clamps_the_slope(knots, slope):
    xn, yn = knots[-1]
    x = xn + 0.2
    expected = 1 - (1 - yn) * math.exp(-(x - xn) * slope / max(1 - yn, 0.01))
    assert evaluate(knots, x) == pytest.approx(expected, abs=1e-9)


def test_no_curve_is_an_error():
    with pytest.raises(ValueError):
        merge_curves([])


# --- LC-AC31 ---------------------------------------------------------------------------------


def tone():
    return [(0.0, 0.0), *[(2.0 ** (-12 + i / 10), min(0.99, 0.01 * (i + 1))) for i in range(128)]]


def read_back(data):
    return dng.read_tags(io.BytesIO(data))


def test_a_dng_is_read_through_the_same_function():
    data = dng.assemble(dng_tags(second=True), b"II*\x00")
    tags = read_back(data)
    assert tags[dng.CALIBRATION_ILLUMINANT_2].values() == [17]
    assert tags[dng.PROFILE_HUE_SAT_MAP_DIMS].values() == [72, 5, 5]
    assert tags[dng.COLOR_MATRIX_1].values() == pytest.approx([0.1 * i for i in range(9)])


def test_the_dcp_has_the_header_ordered_entries_types_and_even_offsets():
    profile = dng.build_dcp("ILCE-7M5", dng_tags(), tone())
    data = profile.data
    assert data[:4] == b"IIRC" and struct.unpack("<I", data[4:8]) == (8,)
    (count,) = struct.unpack("<H", data[8:10])
    entries = [struct.unpack("<HHI4s", data[10 + 12 * i : 22 + 12 * i]) for i in range(count)]
    assert [e[0] for e in entries] == sorted(e[0] for e in entries)
    for tag, kind, number, value in entries:
        if dng._size(kind, number) > 4:
            assert struct.unpack("<I", value)[0] % 2 == 0, tag
    tags = read_back(data)
    assert tags[dng.UNIQUE_CAMERA_MODEL].values() == ["Lapse"]
    assert tags[dng.PROFILE_NAME].values() == [f"Lapse ILCE-7M5 {profile.content_hash[:8]}"]
    curve = tags[dng.PROFILE_TONE_CURVE]
    assert (curve.type, curve.count) == (dng.FLOAT, 258)
    written = dng.float_tag([v for point in tone() for v in point]).values()
    assert curve.values() == written  # one by one the same 258 floats
    assert tags[dng.COLOR_MATRIX_1].values() == pytest.approx([0.1 * i for i in range(9)], abs=1e-6)
    assert tags[dng.BASELINE_EXPOSURE_OFFSET].values() == pytest.approx([0.25])


def test_the_second_matrix_set_is_written_only_when_the_reference_has_it():
    absent = read_back(dng.build_dcp("A", dng_tags(), tone()).data)
    present = read_back(dng.build_dcp("A", dng_tags(second=True), tone()).data)
    second = {dng.COLOR_MATRIX_2, dng.CALIBRATION_ILLUMINANT_2, dng.FORWARD_MATRIX_2}
    assert not second & absent.keys() and second <= present.keys()


def test_the_same_content_gives_the_same_bytes_and_name_another_matrix_another_name():
    one = dng.build_dcp("A", dng_tags(), tone())
    two = dng.build_dcp("A", dng_tags(), tone())
    assert (one.data, one.name) == (two.data, two.name)
    assert one.name == f"lapse-{one.content_hash[:12]}.dcp"
    changed = dng_tags()
    values = [0.1 * i + (0.5 if i == 4 else 0) for i in range(9)]
    flat = [n for v in values for n in (round(v * 10000), 10000)]
    changed[dng.COLOR_MATRIX_1] = dng.Tag(dng.SRATIONAL, 9, struct.pack("<18i", *flat))
    assert dng.build_dcp("A", changed, tone()).name != one.name
    # the profile name carries the model but the hash leaves it out
    assert dng.build_dcp("B", dng_tags(), tone()).name == one.name


def test_a_missing_required_tag_is_named():
    tags = dng_tags()
    del tags[dng.FORWARD_MATRIX_1]
    with pytest.raises(dng.DngError, match=r"ForwardMatrix1 \(50964\)"):
        dng.build_dcp("A", tags, tone())


def test_a_file_that_is_not_a_little_endian_tiff_is_refused():
    with pytest.raises(dng.DngError):
        read_back(b"MM\x00*" + bytes(12))


# --- LC-AC32 ---------------------------------------------------------------------------------


def test_a_fit_line_gives_the_matrix_the_knots_and_availability():
    (line,) = parse_profile_stderr(fit_line(1, available=True))
    assert line.matrix[0] == (3.81, -2.74, -0.07) and len(line.matrix) == 3
    assert len(line.knots) == 32 and len(line.chroma) == 8
    assert line.profile_available is True and line.dro_replaced is False and line.hue_sat_table
    assert line.complete
    (other,) = parse_profile_stderr(fit_line(1, available=False))
    assert other.profile_available is False


REAL = Path(__file__).parent / "fixtures" / "lightcraft" / "look"


def real(name):
    return parse_profile_stderr((REAL / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("name", "complete"),
    [
        ("dawn-plain-00.stderr.txt", True),
        ("sunset-plain-00.stderr.txt", True),  # a refused attempt, then a complete fit
        ("sunset-plain-04.stderr.txt", False),
        ("moonset-plain-00.stderr.txt", False),
        ("sunset-calibrated-00.stderr.txt", True),
        ("moonset-calibrated-00.stderr.txt", True),
    ],
)
def test_the_recorded_stderr_has_exactly_one_fit_line_each(name, complete):
    (line,) = real(name)  # the information lines with `camera look:` are skipped
    assert line.complete is complete
    assert line.partial is (not complete) and line.hue_sat_table is complete
    assert len(line.matrix) == 3 and len(line.knots) >= 2


def test_a_partial_line_belongs_to_the_next_fit_line_only():
    partial = "[profile] camera look partial (tone, chroma) holdout RMS 0.1 -> 0.01 (6 channels)\n"
    first, second = parse_profile_stderr(partial + fit_line(1, complete=False) + fit_line(2))
    assert not first.complete and first.partial
    assert second.complete


def test_no_fit_line_gives_an_empty_list():
    assert parse_profile_stderr("calibrate: noise\n[profile] something else\n") == []
    assert parse_profile_stderr("") == []


@pytest.mark.parametrize(
    "text",
    [
        fit_line(1).replace("knots: [", "knots: [[0.5],", 1),
        fit_line(1).replace(
            "[[3.81,-2.74,-0.07],[-0.5,2.1,-0.6],[0.01,-0.9,1.89]]", "[[1,2,3],[4,5,6]]"
        ),
        "[profile] Arw camera look: CameraTone something else entirely\n",
    ],
)
def test_a_line_with_another_structure_is_an_explicit_error(text):
    with pytest.raises(LightCraftFormatError, match=r"\[profile\]"):
        parse_profile_stderr(text)


# --- the cost of a line (a crafted line must not take minutes) ----------------------------------


def test_a_hostile_line_is_matched_in_linear_time_and_a_huge_one_is_refused():
    import time

    hostile = "camera look: [[1]], CameraTone { knots: [1], chroma: [1] }, " * 100  # 6 KB
    start = time.monotonic()
    with pytest.raises(LightCraftFormatError, match=r"\[profile\]"):
        parse_profile_stderr(hostile + "\n")
    assert time.monotonic() - start < 2
    start = time.monotonic()
    with pytest.raises(LightCraftFormatError, match="字符"):
        parse_profile_stderr("camera look: CameraTone" + "[" * 200_000 + "\n")
    spaced = "camera look: [[" + " " * 6000 + "CameraTone x"
    with pytest.raises(LightCraftFormatError):
        parse_profile_stderr(spaced + "\n")
    assert time.monotonic() - start < 2
    assert parse_profile_stderr(fit_line(1))  # a real line is still read


# --- hostile and truncated DNG files -----------------------------------------------------------


def tiff(entries: bytes, count: int, offset: int = 8) -> bytes:
    return b"II*\x00" + struct.pack("<IH", offset, count) + entries + b"\0\0\0\0"


def test_a_huge_count_in_a_small_file_is_refused_without_allocating_it():
    import tracemalloc

    entry = struct.pack("<HHI4s", 50721, dng.DOUBLE, 0x10000000, struct.pack("<I", 100))
    data = tiff(entry, 1)
    assert len(data) < 40
    tracemalloc.start()
    with pytest.raises(dng.DngError, match="outside the file"):
        read_back(data)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 10_000_000


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"II*\x00",
        b"II*\x00" + struct.pack("<I", 1000),  # the directory is beyond the end
        b"II*\x00" + struct.pack("<IH", 8, 500),  # more entries than the file has room for
        tiff(struct.pack("<HHI4s", 1, 99, 1, bytes(4)), 1),  # an unknown field type
        tiff(struct.pack("<HHI4s", 1, dng.LONG, 5, struct.pack("<I", 4000)), 1),  # value outside
    ],
)
def test_a_truncated_or_hostile_file_raises_dng_error(data):
    with pytest.raises(dng.DngError):
        read_back(data)


def test_a_valid_file_cut_at_every_length_raises_only_dng_error():
    data = dng.build_dcp("A", dng_tags(), tone()).data
    for length in range(0, len(data), 7):
        try:
            read_back(data[:length])
        except dng.DngError:
            pass  # never a struct.error or an allocation error


@pytest.mark.parametrize(
    ("tag", "entry", "name"),
    [
        (dng.COLOR_MATRIX_1, dng.Tag(dng.SRATIONAL, 8, bytes(64)), "ColorMatrix1"),
        (dng.FORWARD_MATRIX_1, dng.Tag(dng.FLOAT, 9, bytes(36)), "ForwardMatrix1"),
        (dng.CALIBRATION_ILLUMINANT_1, dng.Tag(dng.SHORT, 2, bytes(4)), "CalibrationIlluminant1"),
        (dng.PROFILE_HUE_SAT_MAP_DIMS, dng.Tag(dng.LONG, 2, bytes(8)), "ProfileHueSatMapDims"),
        (dng.PROFILE_HUE_SAT_MAP_DATA_1, dng.Tag(dng.FLOAT, 4, bytes(16)), "ProfileHueSatMapData1"),
        (dng.BASELINE_EXPOSURE, dng.Tag(dng.LONG, 1, bytes(4)), "BaselineExposure"),
    ],
)
def test_a_copied_tag_of_another_type_or_count_is_refused_by_name(tag, entry, name):
    tags = dng_tags()
    tags[tag] = entry
    with pytest.raises(dng.DngError, match=name):
        dng.build_dcp("A", tags, tone())


def test_the_crafted_line_that_was_exponential_is_parsed_in_linear_time():
    import time

    for gap in (" ", ", ", ""):
        line = "camera look: [[1]], CameraTone { knots: [" + ("[1]" + gap) * 1500 + "X\n"
        assert len(line) < 8192  # within the cap, so it is the pattern that is tested
        start = time.monotonic()
        with pytest.raises(LightCraftFormatError):
            parse_profile_stderr(line)
        assert time.monotonic() - start < 1, gap
    # a long but well formed knot list is still read
    knots = ", ".join("[0.1, 0.2]" for _ in range(300))
    ok = (
        "[profile] Arw camera look: [[1, 0, 0], [0, 1, 0], [0, 0, 1]], CameraTone { knots: "
        f"[{knots}], chroma: [1, 2] }}, hue/sat table true, camera profile available false, "
        "DRO tone replaced false\n"
    )
    (line,) = parse_profile_stderr(ok)
    assert len(line.knots) == 300


def test_a_camera_tone_line_without_camera_look_is_a_format_error_not_a_value_error():
    with pytest.raises(LightCraftFormatError, match=r"\[profile\]"):
        parse_profile_stderr("[profile] pooled CameraTone { knots: [[1,2]] }\n")
