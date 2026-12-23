"""DNG tags and the DNG camera profile (DCP) file (spec 12 LC-R17 items 3 and 6, §1.3). Pure
functions on bytes and file objects; no dependency, no writes.

`read_tags` reads the entries of the first IFD of a TIFF/DNG/DCP file (little endian only, as
LightCraft writes it); the header magic is 42 for TIFF and DNG or `RC` for a DCP. `build_dcp` makes
the DCP of one camera model from the tags of the reference DNG and the merged tone curve.
"""

import hashlib
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import BinaryIO

BYTE, ASCII, SHORT, LONG, RATIONAL = 1, 2, 3, 4, 5
SBYTE, UNDEFINED, SSHORT, SLONG, SRATIONAL, FLOAT, DOUBLE = 6, 7, 8, 9, 10, 11, 12
_SIZES = {
    BYTE: 1,
    ASCII: 1,
    SHORT: 2,
    LONG: 4,
    RATIONAL: 8,
    SBYTE: 1,
    UNDEFINED: 1,
    SSHORT: 2,
    SLONG: 4,
    SRATIONAL: 8,
    FLOAT: 4,
    DOUBLE: 8,
}
_FORMATS = {
    BYTE: "B",
    SHORT: "H",
    LONG: "I",
    SBYTE: "b",
    SSHORT: "h",
    SLONG: "i",
    FLOAT: "f",
    DOUBLE: "d",
}

COLOR_MATRIX_1, COLOR_MATRIX_2 = 50721, 50722
BASELINE_EXPOSURE = 50730
UNIQUE_CAMERA_MODEL = 50708
PROFILE_NAME = 50936
PROFILE_HUE_SAT_MAP_DIMS = 50937
PROFILE_HUE_SAT_MAP_DATA_1 = 50938
PROFILE_TONE_CURVE = 50940
CALIBRATION_ILLUMINANT_1, CALIBRATION_ILLUMINANT_2 = 50778, 50779
FORWARD_MATRIX_1, FORWARD_MATRIX_2 = 50964, 50965
PROFILE_HUE_SAT_MAP_ENCODING = 51107
BASELINE_EXPOSURE_OFFSET = 51109

# copied from the reference DNG; a missing one is an error naming the tag
REQUIRED_COPIES = (
    COLOR_MATRIX_1,
    CALIBRATION_ILLUMINANT_1,
    FORWARD_MATRIX_1,
    PROFILE_HUE_SAT_MAP_DIMS,
    PROFILE_HUE_SAT_MAP_DATA_1,
    PROFILE_HUE_SAT_MAP_ENCODING,
)
# copied only when the reference has them (a second illuminant, e.g. A7R V, not A7 V)
OPTIONAL_COPIES = (COLOR_MATRIX_2, CALIBRATION_ILLUMINANT_2, FORWARD_MATRIX_2)
TAG_NAMES = {
    COLOR_MATRIX_1: "ColorMatrix1",
    COLOR_MATRIX_2: "ColorMatrix2",
    CALIBRATION_ILLUMINANT_1: "CalibrationIlluminant1",
    CALIBRATION_ILLUMINANT_2: "CalibrationIlluminant2",
    FORWARD_MATRIX_1: "ForwardMatrix1",
    FORWARD_MATRIX_2: "ForwardMatrix2",
    PROFILE_HUE_SAT_MAP_DIMS: "ProfileHueSatMapDims",
    PROFILE_HUE_SAT_MAP_DATA_1: "ProfileHueSatMapData1",
    PROFILE_HUE_SAT_MAP_ENCODING: "ProfileHueSatMapEncoding",
    BASELINE_EXPOSURE: "BaselineExposure",
}
CAMERA_MODEL_NAME = "Lapse"
TONE_CURVE_FLOATS = 258


class DngError(ValueError):
    """A TIFF/DNG/DCP structure that is not understood, or a tag the profile needs is missing."""


@dataclass(frozen=True)
class Tag:
    type: int
    count: int
    data: bytes  # the value bytes, little endian

    def values(self) -> list:
        """The decoded values: numbers, (numerator, denominator) tuples as floats, or the text."""
        if self.type == ASCII:
            return [self.data.rstrip(b"\0").decode("ascii", errors="replace")]
        if self.type in (RATIONAL, SRATIONAL):
            kind = "I" if self.type == RATIONAL else "i"
            numbers = struct.unpack(f"<{2 * self.count}{kind}", self.data)
            return [n / d if d else 0.0 for n, d in zip(numbers[::2], numbers[1::2], strict=True)]
        if self.type == UNDEFINED:
            return list(self.data)
        return list(struct.unpack(f"<{self.count}{_FORMATS[self.type]}", self.data))


def _size(kind: int, count: int) -> int:
    if kind not in _SIZES:
        raise DngError(f"unknown field type {kind}")
    return _SIZES[kind] * count


def read_tags(source: BinaryIO) -> dict[int, Tag]:
    """The tags of the first IFD of ``source`` by tag number."""
    head = source.read(8)
    if len(head) < 8 or head[:2] != b"II":
        raise DngError("not a little endian TIFF, DNG or DCP file")
    magic, offset = struct.unpack("<HI", head[2:])
    if magic not in (42, 0x4352):
        raise DngError(f"unknown header magic {magic}")
    source.seek(offset)
    (count,) = struct.unpack("<H", source.read(2))
    entries = source.read(12 * count)
    if len(entries) != 12 * count:
        raise DngError("the directory is cut short")
    tags: dict[int, Tag] = {}
    for index in range(count):
        tag, kind, number, value = struct.unpack("<HHI4s", entries[12 * index : 12 * index + 12])
        length = _size(kind, number)
        if length <= 4:
            data = value[:length]
        else:
            (position,) = struct.unpack("<I", value)
            source.seek(position)
            data = source.read(length)
            if len(data) != length:
                raise DngError(f"the value of tag {tag} is cut short")
        tags[tag] = Tag(kind, number, data)
    return tags


def assemble(entries: Mapping[int, Tag], magic: bytes = b"IIRC") -> bytes:
    """``magic`` (`IIRC` for a DCP, a TIFF header for a DNG), 8, one IFD with its entries by tag
    number, then the values over 4 bytes (even offsets) after it."""
    ordered = sorted(entries.items())
    values_at = 8 + 2 + 12 * len(ordered) + 4
    table, area = bytearray(), bytearray()
    for tag, entry in ordered:
        if len(entry.data) <= 4:
            field = entry.data.ljust(4, b"\0")
        else:
            if (values_at + len(area)) % 2:
                area.append(0)
            field = struct.pack("<I", values_at + len(area))
            area += entry.data
        table += struct.pack("<HHI", tag, entry.type, entry.count) + field
    return magic + struct.pack("<IH", 8, len(ordered)) + bytes(table) + b"\0\0\0\0" + bytes(area)


def ascii_tag(text: str) -> Tag:
    data = text.encode("ascii") + b"\0"
    return Tag(ASCII, len(data), data)


def float_tag(values: Sequence[float]) -> Tag:
    return Tag(FLOAT, len(values), struct.pack(f"<{len(values)}f", *values))


@dataclass(frozen=True)
class Dcp:
    data: bytes
    content_hash: str  # SHA-256 of everything but ProfileName, hex
    name: str  # `lapse-<first 12 of the content hash>.dcp`

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


def build_dcp(
    model: str, reference: Mapping[int, Tag], curve: Sequence[tuple[float, float]]
) -> Dcp:
    """The DCP of ``model`` from the reference DNG's tags and the merged tone curve (LC-R17 item 6).

    Raises `DngError` naming the tag when a tag that must be copied is missing. The same input
    gives the same bytes and the same name; another matrix element gives another name.
    """
    entries: dict[int, Tag] = {}
    for tag in REQUIRED_COPIES:
        if tag not in reference:
            raise DngError(f"{TAG_NAMES[tag]} ({tag}) is missing in the reference DNG")
        entries[tag] = reference[tag]
    for tag in OPTIONAL_COPIES:
        if tag in reference:
            entries[tag] = reference[tag]
    if BASELINE_EXPOSURE in reference:
        entries[BASELINE_EXPOSURE_OFFSET] = reference[BASELINE_EXPOSURE]
    entries[UNIQUE_CAMERA_MODEL] = ascii_tag(CAMERA_MODEL_NAME)
    entries[PROFILE_TONE_CURVE] = float_tag([v for point in curve for v in point])
    content_hash = hashlib.sha256(assemble(entries)).hexdigest()
    entries[PROFILE_NAME] = ascii_tag(f"Lapse {model} {content_hash[:8]}")
    return Dcp(assemble(entries), content_hash, f"lapse-{content_hash[:12]}.dcp")
