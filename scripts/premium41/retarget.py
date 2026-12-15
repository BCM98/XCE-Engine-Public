"""Transfer local rotations between aligned study rigs, correcting distal targets by IK."""

import numpy as np
from scipy.spatial.transform import Rotation


def unit(v):
    length = np.linalg.norm(v)
    if not np.isfinite(length) or length < 1e-8:
        raise ValueError("undefined direction")
    return v / length


def solve(start, end, pole, a, b):
    """Return elbow/knee and reachable endpoint. Clamp to the two-link annulus."""
    if not np.isfinite([a, b]).all() or min(a, b) < 1e-6:
        raise ValueError("invalid limb")
    axis = unit(end - start)
    delta = pole - start
    bend = delta - axis * np.dot(delta, axis)
    if np.linalg.norm(bend) < 1e-7:
        bend = np.cross(axis, np.eye(3)[np.argmin(abs(axis))])
    d = np.clip(np.linalg.norm(end - start), abs(a - b) + 1e-7, a + b)
    x = (a * a - b * b + d * d) / (2 * d)
    return start + x * axis + np.sqrt(max(0, a * a - x * x)) * unit(bend), start + d * axis


def align(v, w):
    u, t = unit(v), unit(w)
    n = np.cross(u, t)
    if np.linalg.norm(n) < 1e-8:
        if u @ t > 0:
            return Rotation.identity()
        return Rotation.from_rotvec(np.pi * unit(np.cross(u, np.eye(3)[np.argmin(abs(u))])))
    return Rotation.from_rotvec(np.arctan2(np.linalg.norm(n), u @ t) * unit(n))


def transfer(source, target):
    """Study bind frames use shared axes. No cross-species or arbitrary GLB support."""

    def parents(ch):
        return {name: value[0] for name, value in ch.joints.items()}

    if (
        parents(source) != parents(target)
        or "HandL" not in source.joints
        or source is target
        or target.clips
    ):
        raise ValueError("expected distinct compatible human rigs and empty target")
    if not source.clips:
        raise ValueError("missing motion")
    scale = target.height / source.height
    src = list(source.joints)
    dst = list(target.joints)

    def center(ch, keys, pose, k):
        return (pose[keys.index(k)] @ np.r_[ch.joints[k][1], 1.0])[:3]

    report = {}
    for name, clip in source.clips.items():
        times = clip["time"].copy()
        channels = {key: q.copy() for key, q in clip["channels"].items()}
        target.clips[name] = {"time": times, "channels": channels}
        if "root_delta" in clip:
            target.clips[name]["root_delta"] = clip["root_delta"] * scale
        errors = {}
        poses = [source.matrices(name, i) for i in range(len(times))]
        initial = [target.matrices(name, i) for i in range(len(times))]
        for side in "LR":
            for chain in (("Arm", "Elbow", "Hand"), ("Thigh", "Knee", "Foot")):
                u, m, e = [k + side for k in chain]
                parent = target.joints[u][0]
                p, q, r = [target.joints[k][1].astype(float) for k in (u, m, e)]
                for k in (u, m, e):
                    channels.setdefault(k, np.tile(np.float32([0, 0, 0, 1]), (len(times), 1)))
                goals = []
                before = []
                for i, pose in enumerate(initial):
                    start = center(target, dst, pose, u)
                    goal = start + scale * (
                        center(source, src, poses[i], e) - center(source, src, poses[i], u)
                    )
                    goals.append(goal)
                    before.append(np.linalg.norm(goal - center(target, dst, pose, e)))
                    pole = center(target, dst, pose, m)
                    hinge, tip = solve(
                        start, goal, pole, np.linalg.norm(q - p), np.linalg.norm(r - q)
                    )

                    def world(k, pose=pose):
                        return Rotation.from_matrix(pose[dst.index(k), :3, :3])

                    upper = align(world(u).apply(q - p), hinge - start) * world(u)
                    lower = align(world(m).apply(r - q), tip - hinge) * world(m)
                    channels[u][i] = (world(parent).inv() * upper).as_quat()
                    channels[m][i] = (upper.inv() * lower).as_quat()
                    channels[e][i] = (lower.inv() * world(e)).as_quat()
                for k in (u, m, e):
                    for i in range(1, len(times)):
                        if channels[k][i - 1] @ channels[k][i] < 0:
                            channels[k][i] *= -1
                after = [
                    np.linalg.norm(goal - center(target, dst, target.matrices(name, i), e))
                    for i, goal in enumerate(goals)
                ]
                errors[e] = {"before_max_m": float(max(before)), "after_max_m": float(max(after))}
        report[name] = errors
    return report
