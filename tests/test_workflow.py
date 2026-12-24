"""WF-R2 to WF-R5 step state, stale propagation and the export pre-check."""

import copy

import pytest

from lapse.core.workflow import (
    STALE_TABLE,
    STEPS,
    Change,
    Status,
    Workflow,
    export_check,
)

INITIAL = {
    Change.CLIP_RANGE: [0, 299],
    Change.KEYFRAMES: [0, 100, 299],
    Change.LC_GRADES: {0: {"exposure": 0.5}, 299: {"exposure": -0.5}},
    Change.LEVEL: {"enabled": True, "strength": 1.0},
    Change.DEFLICKER_PARAMS: {"radius": 5, "strength": 1.0},
    Change.EXPORT_SETTINGS: {"fps": 25, "deflicker": True},
}

CHANGED = {
    Change.CLIP_RANGE: [10, 299],
    Change.KEYFRAMES: [0, 150, 299],
    Change.LC_GRADES: {0: {"exposure": 0.7}, 299: {"exposure": -0.5}},
    Change.LEVEL: {"enabled": False, "strength": 1.0},
    Change.DEFLICKER_PARAMS: {"radius": 7, "strength": 1.0},
    Change.EXPORT_SETTINGS: {"fps": 30, "deflicker": True},
}


def all_done() -> Workflow:
    wf = Workflow()
    for change, value in INITIAL.items():
        wf.set_input(change, value)
    for step in STEPS:
        wf.complete(step)
    return wf


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (Change.CLIP_RANGE, {4, 5, 6}),
        (Change.KEYFRAMES, {4, 5, 6}),
        (Change.LC_GRADES, {4, 5, 6}),
        (Change.LEVEL, {4, 5, 6}),
        (Change.DEFLICKER_PARAMS, {6}),
        (Change.EXPORT_SETTINGS, set()),
    ],
    ids=lambda v: v.name if isinstance(v, Change) else None,
)
def test_wf_ac1_stale_table(change, expected):
    """WF-AC1, WF-AC10: steps 1 to 3 are never stale."""
    wf = all_done()
    assert wf.stale_steps() == set()
    wf.set_input(change, CHANGED[change])
    # step 7 exported from steps 4 to 6, so it is stale too when one of them is
    assert wf.stale_steps() == expected | ({7} if expected else set())
    for step in expected:
        assert wf.stale_causes(step) == [change]


def test_same_value_marks_nothing():
    wf = all_done()
    for change, value in INITIAL.items():
        wf.set_input(change, copy.deepcopy(value))
    wf.set_input(Change.KEYFRAMES, list(INITIAL[Change.KEYFRAMES]))
    assert wf.stale_steps() == set()


def test_rerun_clears_only_own_stale_mark():
    wf = all_done()
    wf.set_input(Change.KEYFRAMES, CHANGED[Change.KEYFRAMES])
    wf.complete(4)
    assert not wf.is_stale(4)
    assert wf.stale_causes(5) == [Change.KEYFRAMES]
    assert wf.stale_causes(6) == [Change.KEYFRAMES]
    wf.complete(5)
    wf.complete(6)
    assert wf.stale_steps() == {7}
    wf.complete(7)
    assert wf.stale_steps() == set()


def test_stale_step_keeps_result_and_names_source():
    wf = all_done()
    basis = copy.deepcopy(wf.steps[4].basis)
    wf.set_input(Change.CLIP_RANGE, CHANGED[Change.CLIP_RANGE])
    assert wf.status(4) is Status.DONE
    assert wf.steps[4].basis == basis
    assert wf.steps[4].basis[Change.CLIP_RANGE] == INITIAL[Change.CLIP_RANGE]
    (cause,) = wf.stale_causes(4)
    assert cause.label == "步骤 1 剪辑范围"


def test_caller_mutation_does_not_change_record():
    wf = Workflow()
    keyframes = [0, 299]
    wf.set_input(Change.KEYFRAMES, keyframes)
    wf.complete(4)
    keyframes.append(150)
    assert wf.steps[4].basis[Change.KEYFRAMES] == [0, 299]
    assert wf.stale_steps() == set()


def test_new_workflow_is_not_done():
    wf = Workflow()
    assert all(wf.status(s) is Status.NOT_DONE for s in STEPS)
    assert all(v is None for v in wf.inputs.values())
    assert set(wf.inputs) == set(Change)
    check = export_check(wf, deflicker_enabled=True)
    assert check.rerun == (4, 5, 6)
    assert not check.ready


def test_not_needed_is_separate():
    wf = all_done()
    wf.mark_not_needed(6)
    assert wf.status(6) is Status.NOT_NEEDED
    assert wf.status(6) != Status.NOT_DONE
    assert Status.NOT_NEEDED.value == "不需要"
    assert Status.NOT_DONE.value == "未完成"
    wf.set_input(Change.DEFLICKER_PARAMS, CHANGED[Change.DEFLICKER_PARAMS])
    wf.set_input(Change.KEYFRAMES, CHANGED[Change.KEYFRAMES])
    wf.complete(4)
    wf.complete(5)
    check = export_check(wf, deflicker_enabled=False)
    assert check.ready
    assert check.rerun == ()
    assert not check.offer_rerun_and_export
    wf.complete(6)
    assert wf.status(6) is Status.DONE


def judged(step=6):
    """WF-R5: a workflow whose step 6 was judged 不需要 on (threshold, radius, strength)."""
    wf = all_done()
    wf.set_input(Change.DEFLICKER_PARAMS, (0.04, 7, 100.0))
    wf.mark_not_needed(step)
    assert not wf.is_stale(step)
    return wf


@pytest.mark.parametrize("change", [c for c, steps in STALE_TABLE.items() if 6 in steps])
def test_wf_ac1_not_needed_goes_stale_with_what_it_was_judged_on(change):
    """WF-AC1, WF-R5: 不需要 expires like a finished step, and comes back with the old value."""
    wf = judged()
    before = copy.deepcopy(wf.inputs[change])
    wf.set_input(change, "changed")
    assert wf.stale_causes(6) == [change]
    wf.complete(4)
    wf.complete(5)
    assert wf.is_stale(6)
    wf.set_input(change, before)
    assert not wf.is_stale(6)
    wf.set_input(change, "changed")
    wf.mark_not_needed(6)
    assert not wf.is_stale(6)


def test_not_needed_was_judged_on_the_threshold_and_not_on_the_strength():
    for value, stale in (
        ((0.03, 7, 100.0), True),
        ((0.04, 8, 100.0), True),
        ((0.04, 7, 80), False),
    ):
        wf = judged()
        wf.set_input(Change.DEFLICKER_PARAMS, value)
        assert wf.is_stale(6) is stale, value


def test_steps_made_from_changed_photos_stay_stale_until_they_run():
    """SEQ-R12 item 5: finding the photos again does not renew what was made from the old ones."""
    wf = judged()
    wf.reset_to_available(1)
    wf.complete(1)
    assert [step for step in STEPS if wf.upstream_causes(step)] == [4, 5, 6]
    wf.complete(4)
    wf.complete(5)
    assert wf.stale_steps() >= {6}
    wf.mark_not_needed(6)
    wf.complete(7)
    assert wf.stale_steps() == set()


def test_wf_ac2_export_lists_stale_step_5():
    """WF-AC2."""
    wf = all_done()
    wf.set_input(Change.LEVEL, CHANGED[Change.LEVEL])
    wf.complete(4)
    assert wf.stale_steps() == {5, 6, 7}
    before = copy.deepcopy(wf)
    check = export_check(wf, deflicker_enabled=False)
    assert not check.ready
    assert check.rerun == (5,)
    assert check.offer_rerun_and_export
    assert "5" in check.message
    assert "需要先重跑步骤 5" in check.message
    assert wf == before


def test_export_check_deflicker():
    wf = all_done()
    wf.set_input(Change.DEFLICKER_PARAMS, CHANGED[Change.DEFLICKER_PARAMS])
    assert wf.stale_steps() == {6, 7}
    on = export_check(wf, deflicker_enabled=True)
    assert not on.ready
    assert on.rerun == (6,)
    assert on.offer_rerun_and_export
    assert "6" in on.message
    off = export_check(wf, deflicker_enabled=False)
    assert off.ready
    assert off.rerun == ()
    assert not off.offer_rerun_and_export


def test_stale_causes_compare_by_value_not_spelling():
    wf = Workflow()
    wf.set_input(Change.DEFLICKER_PARAMS, (0.04, 7, 100))
    wf.complete(6)
    wf.set_input(Change.DEFLICKER_PARAMS, [0.04, 7, 100.0])
    assert wf.stale_causes(6) == []
    for other in ([0.04, 8, 100.0], [0.04, 7, 99.0], [0.04, 7], [7]):
        wf.set_input(Change.DEFLICKER_PARAMS, other)
        assert wf.stale_causes(6) == [Change.DEFLICKER_PARAMS]


def test_none_equals_only_none():
    wf = Workflow()
    wf.complete(6)
    assert wf.stale_causes(6) == []
    wf.set_input(Change.DEFLICKER_PARAMS, (0.04, 7, 100.0))
    assert wf.stale_causes(6) == [Change.DEFLICKER_PARAMS]


def test_adopt_unrecorded_fills_only_none_entries_of_done_steps():
    wf = Workflow()
    wf.complete(4)
    wf.complete(5)
    wf.complete(6)
    wf.steps[5].basis[Change.LEVEL] = (False, 50.0)
    wf.mark_not_needed(7)
    before_not_done = copy.deepcopy(wf.steps[1])
    wf.adopt_unrecorded(Change.LEVEL, (True, 70.0))
    assert wf.inputs[Change.LEVEL] == (True, 70.0)
    assert wf.steps[4].basis[Change.LEVEL] == (True, 70.0)
    assert wf.steps[5].basis[Change.LEVEL] == (False, 50.0)
    assert wf.steps[6].basis[Change.LEVEL] == (True, 70.0)
    assert wf.steps[1] == before_not_done
    assert wf.steps[7].basis == {}
    wf2 = Workflow()
    wf2.complete(6)
    wf2.steps[6].basis[Change.DEFLICKER_PARAMS] = None
    wf2.adopt_unrecorded(Change.DEFLICKER_PARAMS, (0.04, 7, 100.0))
    assert wf2.inputs[Change.DEFLICKER_PARAMS] == (0.04, 7, 100.0)
    assert wf2.steps[6].basis[Change.DEFLICKER_PARAMS] == (0.04, 7, 100.0)


def test_adopt_unrecorded_leaves_a_set_input_with_none_basis_stale():
    wf = Workflow()
    wf.set_input(Change.DEFLICKER_PARAMS, (0.04, 7, 80.0))
    wf.complete(6)
    wf.steps[6].basis[Change.DEFLICKER_PARAMS] = None
    assert wf.stale_causes(6) == [Change.DEFLICKER_PARAMS]
    for value in ((0.04, 7, 80.0), (0.04, 7, 90.0)):
        wf.adopt_unrecorded(Change.DEFLICKER_PARAMS, value)
        wf.set_input(Change.DEFLICKER_PARAMS, (0.04, 7, 90.0))
    wf.adopt_unrecorded(Change.DEFLICKER_PARAMS, (0.04, 7, 90.0))
    wf.set_input(Change.DEFLICKER_PARAMS, (0.04, 7, 80.0))
    assert wf.steps[6].basis[Change.DEFLICKER_PARAMS] is None
    assert wf.stale_causes(6) == [Change.DEFLICKER_PARAMS]


def test_threshold_change_does_not_make_step_six_stale():
    wf = Workflow()
    wf.set_input(Change.DEFLICKER_PARAMS, (0.04, 7, 100.0))
    wf.complete(6)
    wf.set_input(Change.DEFLICKER_PARAMS, (0.09, 7, 100.0))
    assert wf.stale_causes(6) == []
    for other in ((0.04, 8, 100.0), (0.04, 7, 99.0)):
        wf.set_input(Change.DEFLICKER_PARAMS, other)
        assert wf.stale_causes(6) == [Change.DEFLICKER_PARAMS]


def test_a_record_with_and_one_without_the_threshold_compare_equal():
    wf = Workflow()
    wf.inputs[Change.DEFLICKER_PARAMS] = [0.04, 7, 100]
    wf.complete(6)
    for value in ((7, 100.0), (0.09, 7, 100.0), [0.01, 7, 100.0], [7, 100]):
        wf.inputs[Change.DEFLICKER_PARAMS] = value
        assert wf.stale_causes(6) == []
    for value in ((8, 100.0), (7, 99.0), (0.04, 8, 100.0), [0.04, 7]):
        wf.inputs[Change.DEFLICKER_PARAMS] = value
        assert wf.stale_causes(6) == [Change.DEFLICKER_PARAMS]


def cancelled(step: int) -> Workflow:
    wf = all_done()
    wf.reset_to_available(step)
    return wf


def test_cancelled_rerun_marks_finished_downstream_steps():
    wf = cancelled(5)
    assert wf.status(5) is Status.NOT_DONE
    assert wf.upstream_causes(6) == [5]
    assert wf.upstream_causes(7) == [5]
    assert wf.is_stale(6) and wf.is_stale(7)
    assert not wf.is_stale(4)
    assert wf.stale_causes(6) == []


def test_cancelled_rerun_marks_not_needed_too():
    wf = judged()
    wf.reset_to_available(5)
    assert wf.status(6) is Status.NOT_NEEDED
    assert wf.upstream_causes(6) == [5]
    assert wf.is_stale(7)
    wf.complete(5)
    assert not wf.is_stale(6)


def test_completing_again_clears_the_marks():
    wf = cancelled(5)
    wf.complete(5)
    assert wf.upstream_causes(6) == []
    assert not wf.is_stale(6)
    assert wf.export_cause() == (5, "rerun")
    wf.complete(7)
    assert wf.stale_steps() == set()


def test_completing_again_keeps_table_staleness():
    wf = cancelled(5)
    wf.set_input(Change.DEFLICKER_PARAMS, CHANGED[Change.DEFLICKER_PARAMS])
    wf.complete(5)
    assert wf.stale_causes(6) == [Change.DEFLICKER_PARAMS]
    assert wf.is_stale(6)


def test_completing_the_marked_step_clears_its_mark():
    wf = cancelled(4)
    wf.complete(6)
    assert wf.upstream_causes(6) == []
    assert wf.upstream_causes(5) == [4]


def test_export_cause_names_the_earliest_step():
    wf = all_done()
    assert wf.export_cause() is None
    wf.set_input(Change.KEYFRAMES, CHANGED[Change.KEYFRAMES])
    assert wf.export_cause() == (4, "stale")
    wf.complete(4)
    wf.complete(5)
    assert wf.export_cause() == (4, "rerun")
    wf.reset_to_available(5)
    wf.complete(4)
    assert wf.export_cause() == (4, "rerun")
    wf2 = all_done()
    wf2.steps[5] = wf2.steps[5].__class__()
    assert wf2.export_cause() == (5, "unfinished")


def test_step_6_only_counts_when_done_at_export():
    wf = Workflow()
    for step in (1, 2, 3, 4, 5):
        wf.complete(step)
    wf.mark_not_needed(6)
    wf.complete(7)
    assert set(wf.exported) == {4, 5}
    wf.complete(6)
    assert not wf.is_stale(7)
    wf.set_input(Change.DEFLICKER_PARAMS, CHANGED[Change.DEFLICKER_PARAMS])
    assert not wf.is_stale(7)
    on = all_done()
    assert set(on.exported) == {4, 5, 6}
    on.complete(6)
    assert on.export_cause() == (6, "rerun")


def test_no_export_record_leaves_step_7_alone():
    wf = all_done()
    wf.exported = {}
    wf.set_input(Change.KEYFRAMES, CHANGED[Change.KEYFRAMES])
    assert not wf.is_stale(7)
    fresh = Workflow()
    fresh.complete(5)
    fresh.reset_to_available(5)
    assert not fresh.is_stale(7)


def test_mark_stale_from_marks_a_step_6_judged_not_needed_too():
    """LC-R16 item 2 with WF-R5: LightCraft changed, so step 4 and everything after it is stale,
    also a step 6 that was judged 不需要 on the old pictures; completing step 4 clears it."""
    wf = all_done()
    wf.mark_not_needed(6)
    assert not wf.is_stale(6)
    wf.mark_stale_from(4)
    assert wf.status(6) is Status.NOT_NEEDED and wf.is_stale(6)
    assert all(wf.is_stale(step) for step in (4, 5, 7))
    wf.complete(4)
    assert not wf.is_stale(4) and not wf.is_stale(6)
