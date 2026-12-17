"""Optional bounded motion for the weighted two-joint finger rig."""

from math import isfinite

import numpy as np
from scipy.spatial.transform import Rotation


def apply_walk_hand_curl(ch, strength):
    """Add a subtle reusable grip release over the Walk cycle, before GLB export.

    Digits follow their own flex curves; base walk transforms are not modified.
    These are authored secondary poses, not grasping, collision solving or mocap.
    """
    if type(strength) not in (float, int) or not isfinite(strength) or not 0.05 <= strength <= 1:
        raise ValueError("finger curl strength must be 0.05–1")
    clip = ch.clips.get("Walk")
    names = [(side, digit, part) for side in "LR" for digit in range(5)
             for part in ("Base", "Tip")]
    if clip is None or any(f"Finger{side}{digit}{part}" not in ch.joints
                           for side, digit, part in names):
        raise ValueError("Walk finger curl requires a weighted 56–256 joint humanoid")
    phase = np.asarray(clip["time"], dtype=float)
    phase = 2 * np.pi * phase / phase[-1]
    channels = {}
    for side, digit, part in names:
        offset = np.pi if side == "R" else 0.0
        pressure = 0.35 + 0.65 * (0.5 - 0.5 * np.cos(phase + offset + 0.18 * digit))
        angle = strength * pressure * ((8 + digit) if part == "Base" else (12 + 1.4 * digit))
        key = Rotation.from_euler("x", angle, degrees=True).as_quat().astype(np.float32)
        key[-1] = key[0]
        channels[f"Finger{side}{digit}{part}"] = key
    if set(channels) & clip["channels"].keys():
        raise ValueError("Walk already authors finger curves")
    clip["channels"].update(channels)
    return len(channels)
