"""Step state and stale propagation for the seven steps (WF-R2 to WF-R5). No Qt, no disk I/O.

Step 6 marked 不需要 (`mark_not_needed`) records what it was judged on and goes stale by the same
rules as a finished step (WF-R5).
Besides the WF-R3 table there are two more stale rules (WF-R3). A cancelled re-run puts step S back
to 可用 (`reset_to_available`) and marks every finished later step in `StepRecord.upstream`; the
mark is cleared when S or the marked step is completed again (a mark of step 1 on steps 4 to 6 only
when they are: their photos changed, SEQ-R12). Step 7 records the run token of
steps 4, 5 and 6 (6 only when it was done) it exported from (`Workflow.exported`); it is stale
when one of them is stale, no longer done, or was completed again (`export_cause`). Without a
record (never exported, or an older project) the second rule does not apply.
A fallback film (EXP-R8, `complete(7, engine="fallback")`) records only step 1's run token and the
clip range, level and region as its basis, and `film_engine` names its engine. It is also stale
when `film_engine` differs from `chosen_engine()` (the engine in the export settings), and
`upstream_causes(7)` counts only step 1 for it, so steps 4 to 6 never make it stale.
"""

import copy
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from lapse.core.text import text

STEPS = range(1, 8)


class Change(Enum):
    """The WF-R3 change kinds; each value is a stable code, `label` the source label of the owning
    step or setting in the current language (`change.<code>`)."""

    CLIP_RANGE = "clip_range"
    KEYFRAMES = "keyframes"
    LC_GRADES = "lc_grades"
    LEVEL = "level"
    CURVE = "curve"
    MASK_TRANSITION = "mask_transition"
    REGION = "region"
    DEFLICKER_PARAMS = "deflicker_params"
    EXPORT_SETTINGS = "export_settings"

    @property
    def label(self) -> str:
        return text(f"change.{self._value_}")


class Status(Enum):
    """The state of a step; `code` is stable, `value` its display text in the current language."""

    NOT_DONE = "not_done"
    DONE = "done"
    NOT_NEEDED = "not_needed"

    @property
    def code(self) -> str:
        return self._value_

    @property
    def value(self) -> str:  # type: ignore[override]
        return text(f"status.{self._value_}")


# WF-R3: each change kind and the steps it makes stale. Step dependencies derive from this.
STALE_TABLE: dict[Change, frozenset[int]] = {
    Change.CLIP_RANGE: frozenset({4, 5, 6}),
    Change.KEYFRAMES: frozenset({4, 5, 6}),
    Change.LC_GRADES: frozenset({4, 5, 6}),
    Change.LEVEL: frozenset({4, 5, 6}),
    Change.CURVE: frozenset({4, 5, 6}),
    Change.MASK_TRANSITION: frozenset({4, 5, 6}),
    Change.REGION: frozenset({4, 5, 6}),
    Change.DEFLICKER_PARAMS: frozenset({6}),
    Change.EXPORT_SETTINGS: frozenset(),
}


FALLBACK_FILM_INPUTS = (Change.CLIP_RANGE, Change.LEVEL, Change.REGION)
ENGINE_INDEX = 4  # the engine in the EXPORT_SETTINGS tuple, `astuple(ExportSettings)`


def dependencies(step: int) -> tuple[Change, ...]:
    """The inputs a step's result is built from, in enum order."""
    return tuple(c for c in Change if step in STALE_TABLE[c])


def same_value(a: Any, b: Any) -> bool:
    """Equal by value, ignoring spelling: 100 and 100.0, a tuple and a list with equal items."""
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b, strict=True))
    return a == b


def _part_used(change: Change, value: Any, status: Status) -> Any:
    """What a step with ``status`` took from an input. Of the deflicker parameters `(threshold,
    radius, strength)` a finished step 6 used the last two (WF-R3), and 不需要 was judged on the
    first two (WF-R5). An older record may be `(radius, strength)`. Of the key frames it is which
    ones there are and whether each takes part (KF-R6): their gradings are LC_GRADES, and the copy
    here is out of date after the next read-back."""
    if change is Change.KEYFRAMES and isinstance(value, dict):
        return {name: bool(params) for name, params in value.items()}
    if change is Change.DEFLICKER_PARAMS and isinstance(value, (tuple, list)) and len(value) == 3:
        return value[:2] if status is Status.NOT_NEEDED else value[1:]
    return value


@dataclass
class StepRecord:
    status: Status = Status.NOT_DONE
    basis: dict[Change, Any] = field(default_factory=dict)
    upstream: tuple[int, ...] = ()  # earlier steps cancelled in a re-run; 3: LightCraft was open


@dataclass
class Workflow:
    inputs: dict[Change, Any] = field(default_factory=lambda: dict.fromkeys(Change))
    steps: dict[int, StepRecord] = field(default_factory=lambda: {s: StepRecord() for s in STEPS})
    runs: dict[int, int] = field(default_factory=dict)  # per-step count of completions
    exported: dict[int, int] = field(default_factory=dict)  # step -> run token at the export
    film_engine: str = "lightcraft"  # the engine that made the step 7 film

    def set_input(self, change: Change, value: Any) -> None:
        self.inputs[change] = copy.deepcopy(value)

    def adopt_unrecorded(self, change: Change, value: Any) -> None:
        """Fill a never-recorded input and the `None` basis of finished steps with `value`.

        An input never set means no finished step shows a stale reason for it, so `value` (the
        setting before a change) is what they were built from. An input already set leaves
        everything alone: a `None` basis there is a step that is stale and stays so.
        """
        if self.inputs[change] is not None:
            return
        self.inputs[change] = copy.deepcopy(value)
        for record in self.steps.values():
            if record.basis.get(change, 0) is None:
                record.basis[change] = copy.deepcopy(value)

    def chosen_engine(self) -> str:
        """The engine now set in the EXPORT_SETTINGS input; unset means lightcraft."""
        settings = self.inputs[Change.EXPORT_SETTINGS]
        if isinstance(settings, (tuple, list)) and len(settings) > ENGINE_INDEX:
            return settings[ENGINE_INDEX]
        return "lightcraft"

    def complete(self, step: int, engine: str = "lightcraft") -> None:
        fallback_film = step == 7 and engine == "fallback"
        changes = FALLBACK_FILM_INPUTS if fallback_film else dependencies(step)
        self.steps[step] = StepRecord(Status.DONE, self._basis(changes))
        self.runs[step] = self.runs.get(step, 0) + 1
        for number, record in self.steps.items():
            if step == 1 and number in (4, 5, 6):
                continue  # made from photos that changed since (SEQ-R12): stale until they run
            record.upstream = tuple(s for s in record.upstream if s != step)
        if fallback_film:
            self.exported = {1: self.runs.get(1, 0)}
            self.film_engine = "fallback"
        elif step == 7:
            self.film_engine = "lightcraft"
            self.exported = {
                s: self.runs.get(s, 0)
                for s in (4, 5, 6)
                if s != 6 or self.steps[6].status is Status.DONE
            }

    def _basis(self, changes: Iterable[Change]) -> dict[Change, Any]:
        return {c: copy.deepcopy(self.inputs[c]) for c in changes}

    def reset_to_available(self, step: int) -> None:
        """A cancelled re-run: `step` goes back to 可用 and the finished later steps go stale."""
        self.steps[step] = StepRecord(upstream=self.steps[step].upstream)
        self.outdate_after(step)

    def outdate_after(self, step: int) -> None:
        """The later steps are stale when finished, until `step` or they are completed again. The
        window calls it with 3 when LightCraft opens: what the user changes there is not read back
        before step 3 of `run_headless` completes (`unread_grading`)."""
        for later in range(step + 1, max(STEPS) + 1):
            record = self.steps[later]
            if step not in record.upstream:
                record.upstream = (*record.upstream, step)

    def mark_stale_from(self, step: int) -> None:
        """`step` and every finished later step (a step 6 judged 不需要 too, WF-R5) go stale in
        `StepRecord.upstream`, `step` itself staying done (LightCraft changed, LC-R16 item 2);
        completing `step` again clears it."""
        for later in range(step, max(STEPS) + 1):
            record = self.steps[later]
            if record.status in (Status.DONE, Status.NOT_NEEDED) and step not in record.upstream:
                record.upstream = (*record.upstream, step)

    def unread_grading(self) -> bool:
        """Whether LightCraft was open since the last read-back, also when step 4 is not done."""
        return 3 in self.steps[4].upstream

    def mark_not_needed(self, step: int) -> None:
        """WF-R5: judged on the current inputs, so it goes stale like a finished step."""
        self.steps[step] = StepRecord(Status.NOT_NEEDED, self._basis(dependencies(step)))

    def status(self, step: int) -> Status:
        return self.steps[step].status

    def stale_causes(self, step: int) -> list[Change]:
        """Changes whose current value differs from the step's recorded basis (WF-R2)."""
        record = self.steps[step]
        if record.status is Status.NOT_DONE:
            return []
        causes = [
            c
            for c in Change
            if c in record.basis
            and not same_value(
                _part_used(c, record.basis[c], record.status),
                _part_used(c, self.inputs[c], record.status),
            )
        ]
        if (
            step == 7
            and self.film_engine != self.chosen_engine()
            and Change.EXPORT_SETTINGS not in causes
        ):
            causes.append(Change.EXPORT_SETTINGS)
        return causes

    def upstream_causes(self, step: int) -> list[int]:
        """Earlier steps that made a finished `step` stale: a cancelled re-run, or step 3 when
        LightCraft was open since the last read-back."""
        record = self.steps[step]
        if record.status is Status.NOT_DONE:
            return []
        if step == 7 and self.film_engine == "fallback":
            return [s for s in sorted(record.upstream) if s in self.exported]
        return sorted(record.upstream)

    def export_cause(self) -> tuple[int, str] | None:
        """Why the export of step 7 is out of date: the earliest of steps 4 to 6 it was built
        from that is "stale", "unfinished" or "rerun" since; None without a record or when fine."""
        if self.steps[7].status is not Status.DONE:
            return None
        for step, token in sorted(self.exported.items()):
            if self.status(step) is not Status.DONE:
                return step, "unfinished"
            if self.is_stale(step):
                return step, "stale"
            if self.runs.get(step, 0) != token:
                return step, "rerun"
        return None

    def is_stale(self, step: int) -> bool:
        return (
            bool(self.stale_causes(step))
            or bool(self.upstream_causes(step))
            or (step == 7 and self.export_cause() is not None)
        )

    def stale_steps(self) -> set[int]:
        return {s for s in STEPS if self.is_stale(s)}

    def ever_done(self, step: int) -> bool:
        """Whether the step was completed at least once, also when it is stale or unfinished now."""
        return self.status(step) is Status.DONE or self.runs.get(step, 0) > 0

    def run_word(self, steps: Iterable[int]) -> str:
        """UI-R15, WF-R4: `rerun` when every one of ``steps`` was completed before, else `run`,
        which is also true for a mix. The text ids are spelled with these words."""
        return "rerun" if all(self.ever_done(step) for step in steps) else "run"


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
        return ExportCheck(
            ready=True, rerun=(), offer_rerun_and_export=False, message=text("export_check.ready")
        )
    steps = [str(s) for s in rerun]
    if len(steps) > 1:
        steps = [text("export_check.steps_sep").join(steps[:-1]), steps[-1]]
    steps = text("export_check.steps_last_sep").join(steps)
    return ExportCheck(
        ready=False,
        rerun=rerun,
        offer_rerun_and_export=True,
        message=text(
            f"export_check.{workflow.run_word(rerun)}." + ("one" if len(rerun) == 1 else "other"),
            steps=steps,
        ),
    )
