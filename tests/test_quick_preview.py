"""SEQ-AC21: the quick preview from the embedded JPEG, read-only and without RAW decode."""

import builtins
import io
import os

import numpy as np
from PIL import Image

from lapse import guard
from lapse.quick_preview import read_quick_preview


def jpeg(width, height, orientation=None):
    image = Image.new("RGB", (width, height), (200, 100, 50))
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    out = io.BytesIO()
    image.save(out, "JPEG", exif=exif)
    return out.getvalue()


def test_orientation_6_rotates_to_portrait_and_shrinks(tmp_path):
    arw = tmp_path / "A.ARW"
    arw.write_bytes(b"")
    pic = read_quick_preview(arw, thumb_reader=lambda p: jpeg(3000, 2000, 6))
    h, w = pic.shape[:2]
    assert h > w
    assert h == 1600


def test_small_preview_not_enlarged(tmp_path):
    arw = tmp_path / "A.ARW"
    arw.write_bytes(b"")
    pic = read_quick_preview(arw, thumb_reader=lambda p: jpeg(800, 600))
    assert pic.shape[:2] == (600, 800)


def test_orientation_direction_matches_pillow():
    from PIL import ImageOps

    image = Image.new("RGB", (120, 60))
    for x in range(120):
        for y in range(60):
            image.putpixel((x, y), (x * 2, y * 4, 0))
    out = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6
    image.save(out, "JPEG", quality=100, subsampling=0, exif=exif)
    expected = np.asarray(ImageOps.exif_transpose(Image.open(io.BytesIO(out.getvalue()))))
    got = read_quick_preview("x.ARW", thumb_reader=lambda p: out.getvalue())
    assert np.array_equal(got, expected)


def test_arw_orientation_used_when_jpeg_has_none(monkeypatch):
    monkeypatch.setattr(
        "lapse.quick_preview.read_tags", lambda p: {"Image Orientation": "Rotated 90 CW"}
    )
    pic = read_quick_preview("x.ARW", thumb_reader=lambda p: jpeg(300, 200))
    assert pic.shape[:2] == (300, 200)


def test_never_decodes_raw(monkeypatch, tmp_path):
    import rawpy

    def boom(*a, **k):
        raise AssertionError("RAW decode")

    monkeypatch.setattr("lapse.core.meter.decode_frame", boom)
    monkeypatch.setattr(rawpy, "imread", boom)  # RawPy itself is immutable
    arw = tmp_path / "A.ARW"
    arw.write_bytes(b"")
    assert read_quick_preview(arw, thumb_reader=lambda p: jpeg(300, 200)) is not None


def test_default_reader_does_no_raw_decode(monkeypatch, tmp_path):
    import rawpy

    class Thumb:
        format = rawpy.ThumbFormat.JPEG
        data = jpeg(300, 200)

    class FakeRaw:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def postprocess(self, *a, **k):
            raise AssertionError("RAW decode")

        def extract_thumb(self):
            return Thumb()

    monkeypatch.setattr(rawpy, "imread", lambda path: FakeRaw())
    arw = tmp_path / "A.ARW"
    arw.write_bytes(b"")
    pic = read_quick_preview(arw)
    assert pic is not None and pic.shape[:2] == (200, 300)


def test_writes_nothing(monkeypatch, tmp_path):
    guard.reset()
    arw = tmp_path / "A.ARW"
    arw.write_bytes(b"")

    def snapshot():
        return sorted((str(p), p.stat().st_mtime_ns) for p in tmp_path.rglob("*"))

    before = snapshot()
    real_open = builtins.open

    def guarded_open(file, mode="r", *a, **k):
        if any(c in mode for c in "wax+"):
            raise AssertionError("write open")
        return real_open(file, mode, *a, **k)

    def boom(*a, **k):
        raise AssertionError("guard write")

    monkeypatch.setattr(builtins, "open", guarded_open)
    for name in ("write_bytes", "write_text", "save_image", "save_npy", "make_dir", "replace"):
        monkeypatch.setattr(guard, name, boom)
    assert read_quick_preview(arw, thumb_reader=lambda p: jpeg(300, 200, 6)) is not None
    monkeypatch.undo()
    assert snapshot() == before


def test_no_preview_or_error_gives_none():
    def raising(path):
        raise OSError("unreadable")

    assert read_quick_preview("x.ARW", thumb_reader=lambda p: None) is None
    assert read_quick_preview("x.ARW", thumb_reader=raising) is None
    assert read_quick_preview("x.ARW", thumb_reader=lambda p: b"not a jpeg") is None


def test_browse_file_wins(tmp_path):
    browse = tmp_path / "b.jpg"
    Image.new("RGB", (64, 48), (10, 20, 30)).save(browse, "PNG")
    browse = browse.rename(tmp_path / "browse.jpg")

    def never(path):
        raise AssertionError("thumb_reader called")

    pic = read_quick_preview("x.ARW", browse, thumb_reader=never)
    assert pic.shape == (48, 64, 3)
    assert np.array_equal(pic, np.asarray(Image.open(browse).convert("RGB")))
    assert os.path.exists(browse)
