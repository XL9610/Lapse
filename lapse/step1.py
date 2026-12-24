"""Step 1 in three phases (SEQ-R5): info of all frames, metering with progress, gap detection.

Qt-free. The callbacks are plain functions; a task binds them to ``ctx.publish`` and
``ctx.cancelled``. ``on_frame(index, lum)`` is called from a worker thread for each metered frame
(cached or decoded), e.g. to show its brightness while step 1 still runs. Writes only what
`meter_frames` writes, nothing with ``store`` false.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from lapse.core.frames import (
    FrameMeta,
    LoadCancelled,
    LoadedSequence,
    LoadSummary,
    load_folder,
    read_tags,
)
from lapse.core.meter import decode_frame
from lapse.core.sequence import FrameExposure, detect_gaps
from lapse.sequence_cache import MeterProgress, MeterResult, meter_frames

STAGE_INFO = "info"
STAGE_METER = "meter"
STAGE_GAPS = "gaps"


@dataclass
class Step1Result:
    loaded: LoadedSequence
    metered: MeterResult
    cancelled: bool = False
    gaps: list = field(default_factory=list)
    stray: list = field(default_factory=list)
    suggested: tuple[int, int] | None = None
    # False when a frame lacks its shooting time: no detection, suggested is all frames
    complete_data: bool = True

    @property
    def damaged(self) -> list[dict]:
        """The photos that are cut short or whose brightness could not be read (SEQ-R1)."""
        return [
            {"frame": i, "file": f.path.name}
            for i, f in enumerate(self.loaded.frames)
            if not math.isfinite(self.metered.lum.get(i, math.nan))
        ]


def detect_step1(metas: list[FrameMeta]) -> tuple[list, list, tuple[int, int] | None, bool]:
    """Gaps, stray frames, suggested range and whether all frames had the data to detect."""
    if any(m.capture_time is None for m in metas):  # the detection uses nothing else
        return [], [], (0, len(metas) - 1) if metas else None, False
    report = detect_gaps(
        [FrameExposure(m.capture_time, m.shutter_s, m.aperture, m.iso) for m in metas]
    )
    return report.gaps, report.stray, report.suggested, True


def run_step1(
    footage: Path,
    project_dir: Path,
    *,
    reader=read_tags,
    decoder=decode_frame,
    locked_wb=None,
    cancelled: Callable[[], bool] = lambda: False,
    on_info: Callable[[LoadedSequence], None] | None = None,
    on_progress: Callable[[MeterProgress], None] | None = None,
    on_frame: Callable[[int, float], None] | None = None,
    on_stage: Callable[[str], None] | None = None,
    remeter: bool = False,
    store: bool = True,
) -> Step1Result:
    def stage(name: str) -> None:
        if on_stage:
            on_stage(name)

    stage(STAGE_INFO)
    try:
        loaded = load_folder(footage, reader, cancelled)
    except LoadCancelled:  # nothing was read through: no info, no metering, nothing written
        return Step1Result(LoadedSequence([], LoadSummary(0, "", 0)), MeterResult(), cancelled=True)
    if on_info:
        on_info(loaded)
    if cancelled():  # stopped by the info consumer: not even the cache folders are made
        return Step1Result(loaded, MeterResult(), cancelled=True)
    stage(STAGE_METER)
    metered = meter_frames(
        project_dir,
        loaded.frames,
        locked_wb,
        decoder,
        cancelled,
        on_progress=on_progress,
        progress=on_frame,
        remeter=remeter,
        store=store,
    )
    if cancelled():
        return Step1Result(loaded, metered, cancelled=True)
    stage(STAGE_GAPS)
    gaps, stray, suggested, complete = detect_step1(loaded.frames)
    return Step1Result(loaded, metered, False, gaps, stray, suggested, complete)
