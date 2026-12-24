"""Rules the footage tests judge by, kept here so that they can be tried on made-up numbers."""


def deflicker_problems(before: float, after: float, ran: bool, not_needed: bool, threshold: float):
    """What is wrong with the step 6 outcome of a run, as sentences (empty: nothing). Above the
    threshold before: deflicker must have run and leave no frame above it. Not above: step 6 is
    "not needed", did not run, and the score after is the one before (step 5's, nothing changed)."""
    if before > threshold:
        problems = []
        if not ran:
            problems.append(
                f"the top score {before:.4f} is above {threshold} but deflicker did not run"
            )
        if after > threshold:
            problems.append(f"a frame is still above {threshold} after deflicker ({after:.4f})")
        return problems
    problems = []
    if ran:
        problems.append(f"deflicker ran with the top score {before:.4f} not above {threshold}")
    if not not_needed:
        problems.append("step 6 is not marked 'not needed'")
    if after != before:
        problems.append(f"the score changed ({before:.4f} to {after:.4f}) with no deflicker")
    return problems


def vis_ac6_problems(before_max: float, after_max: float, still_above: list, threshold: float):
    """VIS-AC6 item 2: after deflicker no frame is above the default threshold; and when the top
    score before is at least twice the threshold, the top score after is no more than half of it."""
    problems = []
    if still_above:
        problems.append(f"frames still above {threshold} after deflicker: {still_above}")
    if before_max >= 2 * threshold and after_max > before_max / 2:
        problems.append(f"top score {after_max:.4f} after is more than half of {before_max:.4f}")
    return problems
