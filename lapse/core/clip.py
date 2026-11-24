"""Clip range (SEQ-R6): an inclusive in/out index pair over the sorted sequence.

No Qt, no disk I/O.
"""

from collections.abc import Sequence

from lapse.core.project import Project
from lapse.core.workflow import Change


def clip_frames[T](frames: Sequence[T], clip_range: tuple[int, int] | None) -> list[T]:
    """The frames with index in ``[in, out]`` inclusive, in order; ``None`` keeps all.

    Raises ValueError for a range that does not fit the sequence; nothing is clamped.
    """
    if clip_range is None:
        return list(frames)
    first, last = clip_range
    if first < 0 or first > last or last >= len(frames):
        raise ValueError(f"clip range {clip_range} does not fit the {len(frames)} frames")
    return list(frames[first : last + 1])


def set_clip_range(project: Project, clip_range: tuple[int, int] | None, frame_count: int) -> None:
    """Validate and store the range, then tell the workflow (steps 4, 5, 6 go stale on a change).

    Raises ValueError, changing nothing, when in > out or an index lies outside the sequence.
    """
    if clip_range is not None:
        first, last = clip_range
        if first > last:
            raise ValueError(f"clip in-point {first} is after out-point {last}")
        if first < 0 or last >= frame_count:
            raise ValueError(f"clip range {clip_range} is outside the {frame_count} frames")
        clip_range = (first, last)
    project.clip_range = clip_range
    project.workflow.set_input(Change.CLIP_RANGE, clip_range)
