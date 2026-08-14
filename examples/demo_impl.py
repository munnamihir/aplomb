"""A from-scratch RSS implementation you can deliberately break.

    APLOMB_DEFECT=none        python3 -m aplomb.cli run ... --formula same_direction
    APLOMB_DEFECT=no_creep    ...
    APLOMB_DEFECT=half_rho_sq ...
    APLOMB_DEFECT=no_clamp    ...
    APLOMB_DEFECT=ignore_bmax ...
    APLOMB_DEFECT=conservative ...

Why this exists
---------------
Running Aplomb against av-guard shows it finding two *real* defects, which is
convincing but not controlled: you did not choose those defects, so you cannot
tell what the tool would have missed.

This module implements the same-direction formula from the RSS paper directly,
and lets you inject one specific error at a time. You know exactly what is
wrong, so you can check that Aplomb says exactly that --- and, just as
importantly, that it stays silent when nothing is wrong.

A tool that finds problems is easy. A tool whose silence means something is the
hard part, and ``APLOMB_DEFECT=none`` is how you verify it.

Only ``same_direction`` is implemented. That is deliberate: it is the one
formula independently confirmed to match the reference to 5.7e-14, so a clean
run is a genuine PASS rather than a coincidence. Run with
``--formula same_direction``.
"""

from __future__ import annotations

import os

DEFECT = os.environ.get("APLOMB_DEFECT", "none")

DEFECTS = {
    "none": "correct implementation; expect PASS",
    "no_creep": "drops the 0.5*a*rho^2 term (D-STATIONARY, D-RESPONSE-SQ)",
    "half_rho_sq": "uses a*rho^2 instead of 0.5*a*rho^2",
    "no_clamp": "returns negative distances instead of clamping at zero "
                "(D-LEAD-FASTER)",
    "ignore_bmax": "ignores the lead's braking capability (D-BMAX-INERT)",
    "conservative": "adds a 0.5 m safety pad everywhere; wasteful, not unsafe",
}


def same_direction(v_rear: float, v_front: float, p: dict) -> float:
    """RSS same-direction safe distance, straight from the paper.

        d = v_r*rho + 0.5*a_max*rho^2
            + (v_r + rho*a_max)^2 / (2*b_min)
            - v_f^2 / (2*b_max)

    clamped at zero.
    """
    rho = p["response_time"]
    a_max = p["max_accel_long"]
    b_min = p["min_brake_long"]
    b_max = p["max_brake_long"]

    v_r = max(0.0, v_rear)
    v_f = max(0.0, v_front)

    # --- phase 1: still accelerating through the response window ---------
    if DEFECT == "no_creep":
        creep = 0.0                       # the acceleration term, dropped
    elif DEFECT == "half_rho_sq":
        creep = a_max * rho ** 2          # factor of 1/2 lost
    else:
        creep = 0.5 * a_max * rho ** 2

    v_rho = v_r + rho * a_max

    # --- phase 2: braking -------------------------------------------------
    lead_term = 0.0 if DEFECT == "ignore_bmax" else v_f ** 2 / (2.0 * b_max)

    d = v_r * rho + creep + v_rho ** 2 / (2.0 * b_min) - lead_term

    if DEFECT == "conservative":
        return max(0.0, d) + 0.5
    if DEFECT == "no_clamp":
        return d                          # may be negative
    return max(0.0, d)


if __name__ == "__main__":
    print(f"APLOMB_DEFECT={DEFECT}  --  {DEFECTS.get(DEFECT, 'UNKNOWN DEFECT')}")
    print()
    print("Available:")
    for k, v in DEFECTS.items():
        print(f"  {k:<14}{v}")
