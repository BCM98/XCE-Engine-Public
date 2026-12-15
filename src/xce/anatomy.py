"""Geometric preflight on evaluated MPFB joints. No aesthetic or clinical judgment."""

import itertools
from math import dist, isfinite

DIGITS = ("thumb", "index", "middle", "ring", "pinky")


def evaluate(record, limits):
    bones = record["bones"]
    lo, hi = record["bounds"]
    height = hi[2] - lo[2]
    span = hi[0] - lo[0]
    if height <= 0:
        raise ValueError("invalid height")
    ratios = limits["span_height"]

    def point(name, end="head"):
        return bones[name][end]

    checks = {
        "span_height": ratios[0] <= span / height <= ratios[1],
        "feet_level": abs(point("ball_l")[2] - point("ball_r")[2]) <= limits["foot_delta_m"],
        "feet_separate": point("foot_l")[0] > 0 > point("foot_r")[0],
        "landmarks": all(
            isfinite(v) for b in bones.values() for part in ["head", "tail"] for v in b[part]
        ),
    }
    for side in ("l", "r"):
        shoulder = point("upperarm_" + side)
        wrist = point("hand_" + side)
        checks["arm_" + side] = abs(wrist[2] - shoulder[2]) < limits["arm_slope"] * abs(
            wrist[0] - shoulder[0]
        )
        checks["foot_" + side] = (
            bones["ball_" + side]["parent"] == "foot_" + side
            and record["weighted"]["ball_" + side] > 0
            and record["weighted"]["foot_" + side] > 0
        )
        for digit in DIGITS:
            chain = ["hand_" + side] + [f"{digit}_0{i}_{side}" for i in range(1, 4)]
            checks[digit + "_" + side] = all(
                bones[b]["parent"] == a
                and dist(point(b), point(b, "tail")) > 0.001
                and record["weighted"][b] > 0
                for a, b in itertools.pairwise(chain)
            )
    return {
        "height_m": height,
        "span_m": span,
        "span_height": span / height,
        "checks": checks,
        "technical": "TECH_PASS" if all(checks.values()) else "TECH_FAIL",
        "art": "ART_REVIEW_REQUIRED",
    }
