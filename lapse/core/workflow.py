"""Step state and stale propagation for the seven steps (WF-R2 to WF-R5). No Qt, no disk I/O."""

import copy
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

STEPS = range(1, 8)


class Change(Enum):
    """The WF-R3 change kinds; each value is the source label of the owning step or setting."""

    CLIP_RANGE = "步骤 1 剪辑范围 (SEQ-R6)"
    KEYFRAMES = "步骤 2 关键帧 (KF-R2)"
    LC_GRADES = "步骤 3 LightCraft 调色 (LC-R5)"
    LEVEL = "level 设置 (TR-R4)"
    DEFLICKER_PARAMS = "视觉去闪参数 (VIS-R6)"
    EXPORT_SETTINGS = "导出设置 (EXP-R2)"

    @property
    def label(self) -> str:
        return self.value


class Status(Enum):
    NOT_DONE = "未完成"
    DONE = "已完成"
    NOT_NEEDED = "不需要"


# WF-R3: each change kind and the steps it makes stale. Step dependencies derive from this.
STALE_TABLE: dict[Change, frozenset[int]] = {
    Change.CLIP_RANGE: frozenset({4, 5, 6}),
    Change.KEYFRAMES: frozenset({4, 5, 6}),
    Change.LC_GRADES: frozenset({4, 5, 6}),
    Change.LEVEL: frozenset({4, 5, 6}),
    Change.DEFLICKER_PARAMS: frozenset({6}),
    Change.EXPORT_SETTINGS: frozenset(),
}


def dependencies(step: int) -> tuple[Change, ...]:
    """The inputs a step's result is built from, in enum order."""
    return tuple(c for c in Change if step in STALE_TABLE[c])


def same_value(a: Any, b: Any) -> bool:
    """Equal by value, ignoring spelling: 100 and 100.0, a tuple and a list with equal items."""
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b, strict=True))
    return a == b


def _normalise(change: Change, value: Any) -> Any:
    """Drop the threshold from an old `(threshold, radius, strength)` deflicker record (WF-R3)."""
    if change is Change.DEFLICKER_PARAMS and isinstance(value, (tuple, list)) and len(value) == 3:
        return tuple(value[1:])
    return value


@dataclass
class StepRecord:
    status: Status = Status.NOT_DONE
    basis: dict[Change, Any] = field(default_factory=dict)


@dataclass
class Workflow:
    inputs: dict[Change, Any] = field(default_factory=lambda: dict.fromkeys(Change))
    steps: dict[int, StepRecord] = field(default_factory=lambda: {s: StepRecord() for s in STEPS})

    def set_input(self, change: Change, value: Any) -> None:
        self.inputs[change] = _normalise(change, copy.deepcopy(value))

    def adopt_unrecorded(self, change: Change, value: Any) -> None:
        """Fill a never-recorded input and the `None` basis of finished steps with `value`.

        An input never set means no finished step shows a stale reason for it, so `value` (the
        setting before a change) is what they were built from. An input already set leaves
        everything alone: a `None` basis there is a step that is stale and stays so.
        """
        if self.inputs[change] is not None:
            return
        value = _normalise(change, copy.deepcopy(value))
        self.inputs[change] = copy.deepcopy(value)
        for record in self.steps.values():
            if record.status is Status.DONE and record.basis.get(change, 0) is None:
                record.basis[change] = copy.deepcopy(value)

    def complete(self, step: int) -> None:
        basis = {c: copy.deepcopy(self.inputs[c]) for c in dependencies(step)}
        self.steps[step] = StepRecord(Status.DONE, basis)

    def mark_not_needed(self, step: int) -> None:
        self.steps[step] = StepRecord(Status.NOT_NEEDED)

    def status(self, step: int) -> Status:
        return self.steps[step].status

    def stale_causes(self, step: int) -> list[Change]:
        """Changes whose current value differs from the step's recorded basis (WF-R2)."""
        record = self.steps[step]
        if record.status is not Status.DONE:
            return []
        return [
            c
            for c in Change
            if c in record.basis
            and not same_value(_normalise(c, record.basis[c]), _normalise(c, self.inputs[c]))
        ]

    def is_stale(self, step: int) -> bool:
        return bool(self.stale_causes(step))

    def stale_steps(self) -> set[int]:
        return {s for s in STEPS if self.is_stale(s)}


@dataclass(frozen=True)
class ExportCheck:
    ready: bool
    rerun: tuple[int, ...]
    offer_rerun_and_export: bool
    message: str


def export_check(workflow: Workflow, deflicker_enabled: bool) -> ExportCheck:
    """WF-R4 pre-check: lists the steps to re-run before export. Reports only, starts nothing."""
    required = (4, 5, 6) if deflicker_enabled else (4, 5)
    rerun = tuple(
        s for s in required if workflow.status(s) is not Status.DONE or workflow.is_stale(s)
    )
    if not rerun:
        return ExportCheck(ready=True, rerun=(), offer_rerun_and_export=False, message="可以导出")
    steps = "、".join(str(s) for s in rerun)
    return ExportCheck(
        ready=False,
        rerun=rerun,
        offer_rerun_and_export=True,
        message=f"需要先重跑步骤 {steps}，可选择“重跑并导出”",
    )
