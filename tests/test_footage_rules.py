"""`tests/footage_rules.py` on made-up numbers (the footage tests that use it need the footage)."""

from tests.footage_rules import deflicker_problems

T = 0.04


def test_above_the_threshold_deflicker_must_have_run_and_leave_nothing_above_it():
    assert deflicker_problems(0.10, 0.03, True, False, T) == []
    assert deflicker_problems(0.10, 0.05, True, False, T)  # a frame is still above
    assert deflicker_problems(0.10, 0.10, False, False, T)  # it did not run


def test_not_above_the_threshold_step_6_is_not_needed_and_nothing_changes():
    assert deflicker_problems(0.0375, 0.0375, False, True, T) == []
    assert deflicker_problems(0.04, 0.04, False, True, T) == []  # equal is not above
    assert deflicker_problems(0.0375, 0.0375, True, True, T)  # it ran for nothing
    assert deflicker_problems(0.0375, 0.0375, False, False, T)  # not marked
    assert deflicker_problems(0.0375, 0.02, False, True, T)  # the score moved without a run


def test_vis_ac6_item_2_is_no_frame_above_the_threshold_and_half_when_the_input_was_bad():
    from tests.footage_rules import vis_ac6_problems

    # 0.23.0 Dawn: 0.0558 before, 0.0283 after (half is 0.0279) but none above 0.04
    assert vis_ac6_problems(0.0558, 0.0283, [], T) == []  # 0.0558 < 2 * 0.04: no halving asked
    assert vis_ac6_problems(0.101, 0.031, [], T) == []  # 0.21.1: 0.031 <= 0.0505
    assert vis_ac6_problems(0.101, 0.06, [292], T)  # a frame above the threshold after
    assert vis_ac6_problems(0.101, 0.06, [], T)  # a bad input must at least halve
    assert vis_ac6_problems(0.0375, 0.0375, [], T) == []  # nothing to do
