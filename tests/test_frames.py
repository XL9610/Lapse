"""SEQ-R1/SEQ-R2 folder listing, EXIF parsing, sort order and camera exposure E on stub tags."""

import csv
import math
import os
import struct
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from lapse.core.frames import (
    FrameMeta,
    camera_exposure,
    is_cut_short,
    list_arw,
    load_folder,
    natural_key,
    parse_tags,
    read_tags,
    sort_frames,
)

FULL = {
    "EXIF DateTimeOriginal": "2026:10:10 15:55:21",
    "EXIF SubSecTimeOriginal": "611",
    "EXIF ExposureTime": "1/250",
    "EXIF FNumber": "28/5",
    "EXIF ISOSpeedRatings": "100",
    "EXIF ExposureProgram": "Aperture Priority",
    "Image Model": "ILCE-7M5",
}
REQUIRED = (
    "EXIF DateTimeOriginal",
    "EXIF ExposureTime",
    "EXIF FNumber",
    "EXIF ISOSpeedRatings",
    "EXIF ExposureProgram",
    "Image Model",
)


def _folder(tmp_path, tags_by_name):
    for name in tags_by_name:
        (tmp_path / name).write_bytes(b"")
    return tmp_path


def _stub(tags_by_name):
    return lambda path: tags_by_name[path.name]


def _tags(time=None, sub=None, **extra):
    tags = {
        k: v
        for k, v in FULL.items()
        if k not in ("EXIF DateTimeOriginal", "EXIF SubSecTimeOriginal")
    }
    if time is not None:
        tags["EXIF DateTimeOriginal"] = time
    if sub is not None:
        tags["EXIF SubSecTimeOriginal"] = sub
    tags.update(extra)
    return tags


def _names(loaded):
    return [f.path.name for f in loaded.frames]


def _exposure(shutter, iso, aperture):
    missing = None in (shutter, iso, aperture)
    when = datetime(2026, 1, 1)
    return FrameMeta(Path("x.ARW"), when, shutter, aperture, iso, "M", "ILCE", missing, math.nan)


def tiny_arw(order="<", tiles=True):
    """A TIFF laid out like an ARW: the picture data, 100 bytes in two tiles or one strip, belongs
    to the SubIFD and ends the file."""
    sub = 8 + 2 + 12 + 4
    arrays = sub + 2 + 2 * 12 + 4
    data = arrays + 16
    values = [(data + 40, data), (60, 40)] if tiles else [(data,), (100,)]
    tags = (0x0144, 0x0145) if tiles else (0x0111, 0x0117)

    def entry(tag, *value, at=0):
        inline = value[0] if len(value) == 1 else at
        return struct.pack(order + "HHLL", tag, 4, len(value), inline)

    return b"".join(
        [
            b"II*\0" if order == "<" else b"MM\0*",
            struct.pack(order + "LH", 8, 1) + entry(0x014A, sub) + bytes(4),
            struct.pack(order + "H", 2),
            entry(tags[0], *values[0], at=arrays) + entry(tags[1], *values[1], at=arrays + 8),
            bytes(4),
            struct.pack(order + "4L", *values[0], *values[1]) if tiles else bytes(16),
            b"x" * 100,
        ]
    )


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize("tiles", [True, False])
def test_seq_r1_a_photo_is_cut_short_when_its_data_ends_past_the_file(tmp_path, order, tiles):
    whole = tiny_arw(order, tiles)
    file = tmp_path / "DSC1.ARW"
    file.write_bytes(whole)
    assert not is_cut_short(file)
    assert not load_folder(tmp_path).frames[0].cut_short
    file.write_bytes(whole[:-1])
    assert is_cut_short(file)
    assert load_folder(tmp_path).frames[0].cut_short


@pytest.mark.parametrize(
    "content", [b"", b"raw 1", b"II*\0", tiny_arw()[:40], b"II*\0" + b"\xff" * 90]
)
def test_a_file_without_readable_directories_is_left_to_the_decoder(tmp_path, content):
    file = tmp_path / "DSC1.ARW"
    file.write_bytes(content)
    assert not is_cut_short(file)
    assert not is_cut_short(tmp_path / "gone.ARW")


def test_seq_ac4_sort_by_capture_time(tmp_path):
    """SEQ-AC4: time order, with one pair differing only in sub-seconds."""
    tags = {
        "DSC3.ARW": _tags("2026:10:10 12:00:00", "100"),
        "DSC1.ARW": _tags("2026:10:10 12:00:00", "900"),
        "DSC2.ARW": _tags("2026:10:10 11:59:59", "500"),
    }
    loaded = load_folder(_folder(tmp_path, tags), reader=_stub(tags))
    assert _names(loaded) == ["DSC2.ARW", "DSC3.ARW", "DSC1.ARW"]
    assert loaded.summary.sort_basis == "capture_time"


def test_seq_ac4_natural_order_without_times(tmp_path):
    """SEQ-AC4: natural filename order when there are no capture times."""
    tags = {"DSC10.ARW": _tags(), "DSC9.ARW": _tags(), "DSC100.ARW": _tags()}
    loaded = load_folder(_folder(tmp_path, tags), reader=_stub(tags))
    assert _names(loaded) == ["DSC9.ARW", "DSC10.ARW", "DSC100.ARW"]
    assert loaded.summary.sort_basis == "filename"


def test_equal_times_fall_back_to_natural_name(tmp_path):
    tags = {
        "DSC10.ARW": _tags("2026:10:10 12:00:00", "500"),
        "DSC9.ARW": _tags("2026:10:10 12:00:00", "500"),
    }
    loaded = load_folder(_folder(tmp_path, tags), reader=_stub(tags))
    assert _names(loaded) == ["DSC9.ARW", "DSC10.ARW"]
    assert loaded.summary.sort_basis == "capture_time"


def test_natural_key_is_case_insensitive():
    assert natural_key("dsc9.arw") < natural_key("DSC10.ARW")
    assert natural_key("DSC9.ARW") == natural_key("dsc9.arw")


def test_natural_key_non_decimal_digit_characters():
    """``²`` passes ``isdigit`` but not ``int``; it must stay a text chunk, not raise."""
    assert natural_key("DSC1\u00b22.ARW") == ["dsc", 1, "\u00b2", 2, ".arw"]
    assert natural_key("DSC1\u00b22.ARW") < natural_key("DSC2.ARW")


def test_list_arw_scan_scope(tmp_path):
    for name in ("a.ARW", "b.arw", "c.jpg"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "d.ARW").write_bytes(b"")
    (tmp_path / "e.ARW").mkdir()
    assert sorted(p.name for p in list_arw(tmp_path)) == ["a.ARW", "b.arw"]


def test_parse_tags_full_metadata():
    meta = parse_tags(Path("DSC1.ARW"), FULL)
    assert meta.capture_time == datetime(2026, 10, 10, 15, 55, 21, 611000)
    assert meta.capture_time.tzinfo is None
    assert meta.shutter_s == 0.004
    assert meta.aperture == 5.6
    assert meta.iso == 100
    assert meta.exposure_mode == "Aperture Priority"
    assert meta.camera_model == "ILCE-7M5"
    assert meta.metadata_missing is False
    assert math.isnan(meta.camera_ev)


@pytest.mark.parametrize("dropped", REQUIRED)
def test_dropping_a_required_tag_flags_missing(dropped):
    tags = {k: v for k, v in FULL.items() if k != dropped}
    assert parse_tags(Path("DSC1.ARW"), tags).metadata_missing is True


def test_missing_subseconds_is_not_missing_metadata():
    tags = {k: v for k, v in FULL.items() if k != "EXIF SubSecTimeOriginal"}
    meta = parse_tags(Path("DSC1.ARW"), tags)
    assert meta.metadata_missing is False
    assert meta.capture_time == datetime(2026, 10, 10, 15, 55, 21)


@pytest.mark.parametrize(
    ("tag", "value", "field", "expected"),
    [
        (
            "EXIF SubSecTimeOriginal",
            "6",
            "capture_time",
            datetime(2026, 10, 10, 15, 55, 21, 600000),
        ),
        ("EXIF SubSecTimeOriginal", "x", "capture_time", datetime(2026, 10, 10, 15, 55, 21)),
        ("EXIF SubSecTimeOriginal", "\u00b2", "capture_time", datetime(2026, 10, 10, 15, 55, 21)),
        ("EXIF SubSecTimeOriginal", "\u00b2", "metadata_missing", False),
        ("EXIF ExposureTime", "0.5s", "shutter_s", 0.5),
        ("EXIF ExposureTime", "30", "shutter_s", 30.0),
        ("EXIF ExposureTime", "1/0", "shutter_s", None),
        ("EXIF ExposureTime", "0", "shutter_s", None),
        ("EXIF FNumber", "8", "aperture", 8.0),
        ("EXIF FNumber", "abc", "aperture", None),
        ("EXIF ISOSpeedRatings", "[100, 0]", "iso", 100),
        ("EXIF ISOSpeedRatings", "0", "iso", None),
        ("EXIF ISOSpeedRatings", "-100", "iso", None),
        ("EXIF ISOSpeedRatings", "abc100", "iso", None),
        ("EXIF ISOSpeedRatings", "", "iso", None),
        ("EXIF ISOSpeedRatings", "100.5", "iso", 100),
        ("EXIF ISOSpeedRatings", "9" * 400, "iso", None),
        ("EXIF DateTimeOriginal", "2026:13:40 99:00:00", "capture_time", None),
        ("EXIF DateTimeOriginal", "garbage", "capture_time", None),
        ("EXIF ExposureProgram", "  ", "exposure_mode", None),
        ("Image Model", " ILCE-7M5 ", "camera_model", "ILCE-7M5"),
    ],
)
def test_parse_tags_values(tag, value, field, expected):
    meta = parse_tags(Path("DSC1.ARW"), {**FULL, tag: value})
    assert getattr(meta, field) == expected


def test_bad_files_do_not_stop_the_load(tmp_path):
    tags = {"DSC1.ARW": FULL, "DSC2.ARW": {}, "DSC3.ARW": None}

    def reader(path):
        if tags[path.name] is None:
            raise OSError("unreadable")
        return tags[path.name]

    loaded = load_folder(_folder(tmp_path, tags), reader=reader)
    assert _names(loaded) == ["DSC1.ARW", "DSC2.ARW", "DSC3.ARW"]
    assert [f.metadata_missing for f in loaded.frames] == [False, True, True]
    assert loaded.summary.missing_metadata == 2


def test_read_tags_on_non_raw_file(tmp_path):
    path = tmp_path / "DSC1.ARW"
    path.write_bytes(b"not a raw")
    assert isinstance(read_tags(path), dict)


def test_camera_exposure_relative_to_first_frame():
    frames = [_exposure(1 / 100, 100, 8), _exposure(1 / 50, 100, 8), _exposure(1 / 100, 400, 8)]
    assert camera_exposure(frames) == pytest.approx([0.0, 1.0, 2.0], abs=1e-9)


def test_camera_exposure_nan_frame_leaves_others_alone():
    frames = [_exposure(1 / 100, 100, 8), _exposure(None, 100, 8), _exposure(1 / 100, 400, 8)]
    e = camera_exposure(frames)
    assert e[0] == pytest.approx(0.0, abs=1e-9)
    assert math.isnan(e[1])
    assert e[2] == pytest.approx(2.0, abs=1e-9)


def test_camera_exposure_reference_skips_frames_without_values():
    frames = [_exposure(None, 100, 8), _exposure(1 / 50, 100, 8), _exposure(1 / 100, 400, 8)]
    e = camera_exposure(frames)
    assert math.isnan(e[0])
    assert e[1] == 0.0
    assert e[2] == pytest.approx(1.0, abs=1e-9)


def test_camera_exposure_non_finite_or_raising_frame_is_nan():
    """Zero shutter makes log2 raise and inf aperture is non-finite; only that frame goes NaN."""
    frames = [_exposure(0.0, 100, 8), _exposure(1 / 100, 100, math.inf), _exposure(1 / 50, 100, 8)]
    e = camera_exposure(frames)
    assert math.isnan(e[0])
    assert math.isnan(e[1])
    assert e[2] == 0.0


def test_seq_r2_without_any_aperture_shutter_and_iso_give_the_exposure():
    """SEQ-R2: a lens without contacts records no aperture; a step of the shutter is still seen."""
    lens = [
        _exposure(1 / 100, 100, None),
        _exposure(1 / 50, 100, None),
        _exposure(1 / 50, 400, None),
    ]
    assert camera_exposure(lens) == pytest.approx([0.0, 1.0, 3.0], abs=1e-9)
    assert math.isnan(camera_exposure([*lens, _exposure(1 / 100, 100, 8)])[0])  # only some lack it
    assert all(math.isnan(e) for e in camera_exposure([_exposure(None, 100, None)] * 2))


def test_camera_exposure_reference_needs_only_shutter_aperture_iso():
    """SEQ-R2: a frame missing only its model is still the E reference."""
    first = replace(_exposure(1 / 100, 100, 8), camera_model=None, metadata_missing=True)
    e = camera_exposure([first, _exposure(1 / 50, 100, 8)])
    assert e == pytest.approx([0.0, 1.0], abs=1e-9)


@pytest.mark.parametrize("dropped", ["Image Model", "EXIF ExposureProgram"])
def test_load_reference_frame_may_lack_model_or_program(tmp_path, dropped):
    first = _tags("2026:10:10 12:00:00", "0", **{"EXIF ExposureTime": "1/100"})
    del first[dropped]
    tags = {
        "DSC2.ARW": first,
        "DSC1.ARW": _tags("2026:10:10 12:00:01", "0", **{"EXIF ExposureTime": "1/50"}),
    }
    loaded = load_folder(_folder(tmp_path, tags), reader=_stub(tags))
    ref, other = loaded.frames
    assert ref.path.name == "DSC2.ARW"
    assert ref.camera_ev == 0.0 and ref.metadata_missing is True
    assert other.metadata_missing is False
    assert other.camera_ev == pytest.approx(1.0, abs=1e-9)
    assert loaded.summary.missing_metadata == 1


def test_camera_exposure_all_nan():
    assert all(math.isnan(e) for e in camera_exposure([_exposure(None, None, None)] * 2))


def test_load_fills_camera_ev(tmp_path):
    tags = {
        "DSC1.ARW": _tags("2026:10:10 12:00:00", "0", **{"EXIF ExposureTime": "1/100"}),
        "DSC2.ARW": _tags("2026:10:10 12:00:01", "0", **{"EXIF ExposureTime": "1/50"}),
    }
    loaded = load_folder(_folder(tmp_path, tags), reader=_stub(tags))
    assert [f.camera_ev for f in loaded.frames] == pytest.approx([0.0, 1.0], abs=1e-9)


def test_summary_with_one_frame_missing_time(tmp_path):
    tags = {
        "DSC1.ARW": _tags("2026:10:10 12:00:03", "0"),
        "DSC2.ARW": _tags("2026:10:10 12:00:02", "0"),
        "DSC3.ARW": _tags(),
        "DSC4.ARW": _tags("2026:10:10 12:00:01", "0"),
    }
    loaded = load_folder(_folder(tmp_path, tags), reader=_stub(tags))
    assert loaded.summary.frame_count == 4
    assert loaded.summary.sort_basis == "filename"
    assert loaded.summary.missing_metadata == 1
    assert _names(loaded) == ["DSC1.ARW", "DSC2.ARW", "DSC3.ARW", "DSC4.ARW"]


def test_sort_frames_empty():
    assert sort_frames([]) == ([], "filename")


def test_load_empty_folder(tmp_path):
    loaded = load_folder(tmp_path)
    assert loaded.frames == []
    assert loaded.summary.frame_count == 0


def test_huge_fnumber_loads_with_finite_exposure(tmp_path):
    """Sum of logs: aperture 1e200 gives a finite E instead of overflowing aperture**2."""
    tags = {
        "DSC1.ARW": _tags("2026:10:10 12:00:00", "0"),
        "DSC2.ARW": _tags("2026:10:10 12:00:01", "0", **{"EXIF FNumber": "1e200"}),
    }
    loaded = load_folder(_folder(tmp_path, tags), reader=_stub(tags))
    assert loaded.frames[0].camera_ev == 0.0
    assert math.isfinite(loaded.frames[1].camera_ev)
    assert loaded.summary.missing_metadata == 0


def test_non_finite_iso_flags_only_that_frame(tmp_path):
    tags = {
        "DSC1.ARW": _tags("2026:10:10 12:00:00", "0", **{"EXIF ISOSpeedRatings": "9" * 400}),
        "DSC2.ARW": _tags("2026:10:10 12:00:01", "0"),
        "DSC3.ARW": _tags("2026:10:10 12:00:02", "0", **{"EXIF ExposureTime": "1/125"}),
    }
    loaded = load_folder(_folder(tmp_path, tags), reader=_stub(tags))
    first, second, third = loaded.frames
    assert first.iso is None and first.metadata_missing is True and math.isnan(first.camera_ev)
    assert second.metadata_missing is False and second.camera_ev == 0.0
    assert third.metadata_missing is False and third.camera_ev == pytest.approx(1.0, abs=1e-9)
    assert loaded.summary.missing_metadata == 1


class _Boom(Exception):
    pass


@pytest.mark.parametrize("error", [_Boom("any"), KeyError("x"), MemoryError(), RuntimeError()])
def test_reader_raising_flags_only_that_frame(tmp_path, error):
    tags = {
        name: _tags(f"2026:10:10 12:00:0{i}", "0")
        for i, name in enumerate(["A1.ARW", "A2.ARW", "A3.ARW"])
    }

    def reader(path):
        if path.name == "A1.ARW":
            raise error
        return tags[path.name]

    loaded = load_folder(_folder(tmp_path, tags), reader=reader)
    assert _names(loaded) == ["A1.ARW", "A2.ARW", "A3.ARW"]
    assert [f.metadata_missing for f in loaded.frames] == [True, False, False]
    assert math.isnan(loaded.frames[0].camera_ev)
    assert [f.camera_ev for f in loaded.frames[1:]] == [0.0, 0.0]
    assert loaded.summary.missing_metadata == 1
    assert loaded.summary.sort_basis == "filename"


# Spec 92 §3: fixture ``index`` ranges (inclusive) of the 30-frame footage subsets.
SUBSETS = {
    "fuji_sunset": ("LAPSE_FOOTAGE_FUJI_SUNSET", 500, 529),
    "skytree_sunrise": ("LAPSE_FOOTAGE_SKYTREE_SUNRISE", 268, 297),
    "fuji_moonset": ("LAPSE_FOOTAGE_FUJI_MOONSET", 230, 259),
}


@pytest.mark.footage
@pytest.mark.parametrize("name", list(SUBSETS))
def test_seq_ac15_real_arw_matches_fixture(fixtures_dir, name):
    """SEQ-AC15: time, shutter, aperture, ISO and sort order of real ARWs match frames.csv."""
    var, lo, hi = SUBSETS[name]
    folder = Path(os.environ[var])
    with open(fixtures_dir / "footage" / name / "frames.csv", encoding="utf-8") as f:
        rows = [row for row in csv.DictReader(f) if lo <= int(row["index"]) <= hi]
    assert len(rows) == 30
    frames = []
    for row in rows:
        path = folder / row["file"]
        meta = parse_tags(path, read_tags(path))
        assert meta.capture_time == datetime.fromisoformat(row["capture_time"]), row["file"]
        assert meta.shutter_s == float(row["shutter_s"]), row["file"]
        assert meta.aperture == float(row["aperture"]), row["file"]
        assert meta.iso == float(row["iso"]), row["file"]
        frames.append(meta)
    ordered, basis = sort_frames(frames[::-1])
    assert basis == "capture_time"
    assert [f.path.name for f in ordered] == [row["file"] for row in rows]
