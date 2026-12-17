"""Build humanoid walking cycles with explicit support feet."""

from math import isfinite

import numpy as np
from scipy.spatial.transform import Rotation

from .locomotion import forward_targets, travel_distance
from .retarget import align, solve


def _number(value, minimum, maximum, field):
    if type(value) not in (int, float) or not isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"invalid gait {field}")
    return float(value)


def _bind(ch, name, expected_parent):
    joint = ch.joints.get(name)
    if joint is None or joint[0] != expected_parent:
        raise ValueError("gait requires XCE's pelvis and aligned two-joint humanoid legs")
    p = np.asarray(joint[1], dtype=np.float64)
    if p.shape != (3,) or not np.isfinite(p).all():
        raise ValueError("invalid gait bind position")
    return p


def _put(track, index, rotation):
    q = rotation.as_quat()
    if index and np.dot(track[index - 1], q) < 0:
        q = -q
    track[index] = q


def humanoid_walk(
    ch, *, fps=24, period=1.0, stance_ratio=0.60, stride=1.0, lift=1.0, pelvis_sway=1.0,
    motion="in_place", travel_m=None,
):
    """Return a new Walk clip for a Y-up, +Z-forward XCE bind rig.

    No character preset, mesh, or incoming animation is modified. Period is
    seconds; fps is a target sample rate. Stride, lift and pelvis sway are
    unitless multipliers. Each ground foot stays at the same model-space ankle
    transform throughout its stance. The default is in-place; explicit travel
    advances +Z by travel_m per cycle. A constant vertical pelvis offset leaves
    room for knee flexion.
    """
    if type(fps) is not int or not 12 <= fps <= 60:
        raise ValueError("invalid gait fps")
    period = _number(period, 0.65, 3.0, "period")
    duty = _number(stance_ratio, 0.50, 0.80, "stance ratio")
    stride = _number(stride, 0.50, 1.25, "stride")
    lift = _number(lift, 0.50, 1.25, "lift")
    sway = _number(pelvis_sway, 0, 1.25, "pelvis sway")
    distance = travel_distance(motion, travel_m)
    height = float(ch.height)
    if not isfinite(height) or height <= 0:
        raise ValueError("invalid gait height")

    pelvis = _bind(ch, "Pelvis", None)
    frames = round(fps * period)
    time = np.linspace(0, period, frames + 1, dtype=np.float32)
    unwrapped = np.arange(frames + 1) / frames
    if distance:
        # Reserve exact lift-off and touchdown phases, avoiding a low-rate
        # interpolation from the stationary foot through to a swing-only key.
        knots = {np.float32(p * period): p for p in unwrapped}
        for p in (duty, 0.5, duty - 0.5):
            knots[np.float32(p * period)] = p
        time = np.array(sorted(knots), dtype=np.float32)
        unwrapped = np.array([knots[t] for t in time])
        frames = len(time) - 1
    phase = unwrapped.copy()
    phase[-1] = 0.0  # Duplicate the boundary pose relative to the root.
    spin = 2 * np.pi * phase
    root_rotation = Rotation.from_euler(
        "xyz",
        sway * np.stack((0.65 * np.sin(2 * spin), 2.0 * np.sin(spin), 1.1 * np.cos(spin)), axis=1),
        degrees=True,
    )
    root_delta = np.zeros((frames + 1, 3), np.float32)
    root_delta[:, 1] = -0.0065 * height
    if distance:
        root_delta[:, 2] = unwrapped * distance
    channels = {"Pelvis": np.float32(root_rotation.as_quat())}
    stance = {}

    for side, offset in (("L", 0.0), ("R", 0.5)):
        upper, hinge, sole = (name + side for name in ("Thigh", "Knee", "Foot"))
        hip = _bind(ch, upper, "Pelvis")
        knee = _bind(ch, hinge, upper)
        ankle = _bind(ch, sole, hinge)
        upper_bind, lower_bind = knee - hip, ankle - knee
        a, b = np.linalg.norm(upper_bind), np.linalg.norm(lower_bind)
        if min(a, b) < 1e-6:
            raise ValueError("degenerate humanoid leg")
        cycle = (phase + offset) % 1.0
        planted = cycle <= duty
        stance[side] = planted
        swing = np.maximum(0.0, (cycle - duty) / (1 - duty))
        bump = np.sin(np.pi * swing) ** 3
        sweep = -np.sin(2 * np.pi * swing) * bump
        # The in-place swing is unchanged. Travel moves the support anchor
        # only during swing, then solves the leg against the fixed world foot.
        targets = np.broadcast_to(ankle, (frames + 1, 3)).copy()
        targets[:, 1] += height * 0.028 * lift * bump
        targets[:, 2] += height * 0.105 * stride * sweep
        if distance:
            _, advance = forward_targets(unwrapped, offset, duty, distance)
            targets[:, 2] += advance
        world_feet = Rotation.from_euler("x", 10.0 * min(1.0, lift) * sweep, degrees=True)

        for key in (upper, hinge, sole):
            channels[key] = np.empty((frames + 1, 4), np.float32)
        for i, root in enumerate(root_rotation):
            origin = pelvis + root.apply(hip - pelvis) + root_delta[i]
            pole = origin + root.apply([0.0, 0.0, a + b])
            mid, end = solve(origin, targets[i], pole, a, b)
            if planted[i] and np.linalg.norm(end - targets[i]) > 1e-6:
                raise ValueError("humanoid leg cannot reach the requested stance")
            thigh_world = align(upper_bind, mid - origin)
            knee_world = align(lower_bind, end - mid)
            _put(channels[upper], i, root.inv() * thigh_world)
            _put(channels[hinge], i, thigh_world.inv() * knee_world)
            _put(channels[sole], i, knee_world.inv() * world_feet[i])

    return {
        "time": time, "channels": channels, "root_delta": root_delta, "stance": stance,
        **({"travel_m": distance} if distance else {}),
    }
