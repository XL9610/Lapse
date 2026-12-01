"""The SEQ-R12 item 5 photo reconcile rule: the one copy that `lapse run` from step 1 and the UI's
load share (no UI, no Qt, no headless import)."""

from collections.abc import Sequence
from typing import Any

from lapse.core.clip import set_clip_range
from lapse.core.frames import FrameMeta
from lapse.core.project import Project
from lapse.core.workflow import Change
from lapse.sequence_cache import CacheDiff, name_key
from lapse.step1 import detect_step1

Notice = dict[str, Any]


def _notice(title: str, text: str) -> Notice:
    """A UI-R11 notice: a short title and one sentence that says what happened and what to do."""
    return {"title": title, "text": text}


KEY_NAMES_SHOWN = 5


def changed_notice(
    diff: CacheDiff,
    new_range: tuple[int, int] | None,
    dropped: Sequence[str],
) -> Notice:
    """The SEQ-R12 item 5 notice: the counts, the replaced range (``new_range``, else None) and
    the dropped key frames (file names, already in the old frame order, then by name)."""
    counts = f"多了 {len(diff.added)} 张，少了 {len(diff.removed)} 张"
    if diff.replaced:
        counts += f"，换了 {len(diff.replaced)} 张"
    sentences = [f"这个文件夹里的照片和上次不一样了：{counts}"]
    if new_range is not None:
        sentences.append(
            f"原来的剪辑范围有一端的照片不在了，已改为建议范围 {new_range[0]}–{new_range[1]}"
        )
    if dropped:
        if len(dropped) > KEY_NAMES_SHOWN:
            names = f"{'、'.join(dropped[:KEY_NAMES_SHOWN])} 等共 {len(dropped)} 个"
            sentences.append(f"关键帧 {names}的照片不在了，已移除")
        else:
            sentences.append(f"关键帧 {'、'.join(dropped)} 的照片不在了，已移除")
    return _notice("照片有变化", "。".join(sentences) + "。")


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
