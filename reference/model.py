"""Core project model shared by import, rendering and the desktop."""

from dataclasses import dataclass, field

CAPTURE_KEY = "capture"   # EXIF capture time, stored in Frame.extra


@dataclass
class Frame:
    """One frame of a sequence.

    lum is measured pre-tone luminance; corr is the single automatic
    correction, both in EV. NaN means not calculated.
    """

    index: int
    path: str
    shutter: str = ""      # e.g. "1/500"
    iso: int = 0           # 0 = unknown (EXIF carries no ISO)
    aperture: float = 0.0
    lum: float = float("nan")
    corr: float = float("nan")
    extra: dict = field(default_factory=dict, repr=False)  # unknown fields preserved on round-trip

    @property
    def capture(self) -> str:
        """ISO 8601 EXIF capture time ("" = unknown), kept in `extra` so old
        recipes round-trip without a schema change. Read it through this
        property — never by poking the `extra` key from other modules."""
        value = self.extra.get(CAPTURE_KEY)
        return value if isinstance(value, str) else ""

    @capture.setter
    def capture(self, value):
        if value:
            self.extra[CAPTURE_KEY] = value
        else:
            self.extra.pop(CAPTURE_KEY, None)


@dataclass
class Keyframe:
    """A user-edited reference frame; `params` maps neutral names (exposure/…), not crs: keys."""

    frame: int
    params: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict, repr=False)  # unknown fields preserved on round-trip


@dataclass
class Sequence:
    """An ordered frame sequence with keyframes."""

    interval: float = 4.0
    frames: list[Frame] = field(default_factory=list)
    keyframes: list[Keyframe] = field(default_factory=list)
    overrides: dict = field(default_factory=dict)
    level_enabled: bool = True
    level_strength: float = 1.0
    trim_in: int = 0
    trim_out: int | None = None
    camera_wb: tuple | None = None  # one normalized LibRaw WB for the sequence
    extra: dict = field(default_factory=dict, repr=False)  # unknown fields preserved on round-trip

@dataclass
class Project:
    """Top-level project. One sequence per project for v1."""

    name: str
    version: int = 1
    sequence: Sequence = field(default_factory=Sequence)
    extra: dict = field(default_factory=dict, repr=False)  # unknown fields preserved on round-trip
