"""The SEQ-R12 item 5 photo reconcile rule: the one copy that `lapse run` from step 1 and the UI's
load share (no UI, no Qt, no headless import)."""

from collections.abc import Sequence
from typing import Any

from lapse.core.clip import set_clip_range
from lapse.core.frames import FrameMeta
from lapse.core.project import Project
from lapse.core.workflow import Change
from lapse.i18n import t, tn
from lapse.sequence_cache import CacheDiff, name_key
from lapse.step1 import detect_step1

Notice = dict[str, Any]


def _notice(title: str, text: str) -> Notice:
    """A UI-R11 notice: a short title and one sentence that says what happened and what to do."""
    return {"title": title, "text": text}


KEY_NAMES_SHOWN = 5


def key_names(names: Sequence[str]) -> str:
    """The file names of key frames in a sentence: the first 5, and how many there are."""
    shown = t("reconcile.name_sep").join(names[:KEY_NAMES_SHOWN])
    if len(names) <= KEY_NAMES_SHOWN:
        return shown
    return t("reconcile.names_many", names=shown, count=len(names))


def changed_notice(
    diff: CacheDiff,
    new_range: tuple[int, int] | None,
    dropped: Sequence[str],
) -> Notice:
    """The SEQ-R12 item 5 notice: the counts, the replaced range (``new_range``, else None) and
    the dropped key frames (file names, already in the old frame order, then by name)."""
    counts = t("reconcile.counts", added=len(diff.added), removed=len(diff.removed))
    if diff.replaced:
        counts += t("reconcile.replaced", count=len(diff.replaced))
    sentences = [t("reconcile.differs", counts=counts)]
    if new_range is not None:
        sentences.append(t("reconcile.range_replaced", first=new_range[0], last=new_range[1]))
    if dropped:
        names = key_names(dropped)
        if len(dropped) > KEY_NAMES_SHOWN:
            sentences.append(t("reconcile.dropped_many", names=names))
        else:
            sentences.append(tn("reconcile.dropped", len(dropped), names=names))
    return _notice(
        t("reconcile.title"), t("reconcile.sentence_sep").join(sentences) + t("reconcile.end")
    )


def reconcile_project(project: Project, frames: Sequence[FrameMeta], diff: CacheDiff) -> Notice:
    """Bring the in-memory ``project`` in line with the photos (SEQ-R12 item 5); returns the notice.

    The clip range follows its in and out photos by file name, key frames of photos that are
    gone are dropped, step 1 goes to 未完成 and the finished steps 4-6 stale. Writes nothing.
    ``range_chosen`` is never touched, also when a lost range is replaced by the suggestion.
    """
    suggested = detect_step1(list(frames))[2]
    position = {name_key(f.path.name): i for i, f in enumerate(frames)}
    spelling = {name_key(f.path.name): f.path.name for f in frames}
    new_range, replaced = project.clip_range, False
    if project.clip_range is None:
        new_range = suggested
    else:
        ends = [diff.order.get(i) for i in project.clip_range]
        if all(name is not None and name_key(name) in position for name in ends):
            at = [position[name_key(name)] for name in ends]
            new_range = (min(at), max(at))
        else:
            new_range, replaced = suggested, True
    set_clip_range(project, new_range, len(frames))
    before = project.keyframes
    old_at = {name: i for i, name in diff.order.items()}
    gone = sorted(
        (name for name in before if name_key(name) not in position),
        key=lambda name: (old_at.get(name, len(old_at)), name),
    )
    kept = {spelling[name_key(k)]: v for k, v in before.items() if name_key(k) in position}
    if kept != before:  # photos gone, or a name now spelled in another case (written with it)
        project.workflow.adopt_unrecorded(Change.KEYFRAMES, before)
        project.keyframes = kept
        project.workflow.set_input(Change.KEYFRAMES, project.keyframes)
    project.workflow.reset_to_available(1)
    return changed_notice(diff, new_range if replaced else None, gone)
