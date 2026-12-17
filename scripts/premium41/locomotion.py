"""Conservative forward travel for the authored XCE stance cycle.

The rig faces +Z. Feet stay in world space during each support interval; the
body travels between intervals. The final pose repeats relative to the root,
so raw engine looping without accumulating root motion would snap backward.
"""
from math import isfinite

import numpy as np


MIN_TRAVEL_M = 0.02
MAX_TRAVEL_M = 0.20


def travel_distance(motion, travel_m):
    if motion == "in_place" and travel_m is None:
        return 0.0
    if (
        motion != "travel"
        or type(travel_m) not in (float, int)
        or not isfinite(travel_m)
        or not MIN_TRAVEL_M <= travel_m <= MAX_TRAVEL_M
    ):
        raise ValueError("travel requires 0.02–0.20 m per cycle; in_place takes no distance")
    return float(travel_m)


def forward_targets(phase, offset, duty, distance):
    """Return root Z and ankle target Z offsets across one unwrapped cycle."""
    p = np.asarray(phase, dtype=np.float64)
    shifted = p + offset
    cycle = np.floor(shifted)
    foot_phase = shifted - cycle
    swing = np.clip((foot_phase - duty) / (1.0 - duty), 0.0, 1.0)
    # An anchored support lasts through duty. During swing, transfer smoothly
    # to the next world anchor with zero forward speed at both ends.
    ease = swing * swing * (3.0 - 2.0 * swing)
    anchor = cycle - offset + duty * 0.5
    return distance * p, distance * (anchor + ease)


def root_relative_loop_error(matrices, clip):
    """Check the seam in the correct space and report its actual root offset."""
    diff = np.asarray(matrices[-1], dtype=np.float64) - matrices[0]
    absolute = float(np.max(abs(diff)))
    if "travel_m" not in clip:
        return absolute, {}

    requested = travel_distance("travel", clip["travel_m"])
    motion = np.asarray(clip["root_delta"], dtype=np.float64)
    if motion.shape != (len(matrices), 3) or not np.isfinite(motion).all():
        raise ValueError("invalid traveling root keys")
    offset = motion[-1] - motion[0]
    if not np.allclose(offset, (0.0, 0.0, requested), rtol=0, atol=1e-6):
        raise ValueError("traveling root offset does not match the preset")
    # A uniform translation is expected in every joint/skinning matrix.
    diff[:, :3, 3] -= offset
    return float(np.max(abs(diff))), {
        "loop_space": "root_relative",
        "absolute_matrix_loop_max": absolute,
        "net_root_offset_m": offset.tolist(),
    }
