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
