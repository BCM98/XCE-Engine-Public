"""Transfer baked motion between compatible, aligned XCE humanoid rigs only."""

from copy import copy

import numpy as np
from scipy.spatial.transform import Rotation

from .mesh import Character

MOTION_RETARGET_PROFILES = frozenset(("male", "variant", "real-male", "real-female"))
CHAINS = tuple(
    (parent, *(name + side for name in chain))
    for side in "LR"
    for parent, chain in (
        ("Chest", ("Arm", "Elbow", "Hand")),
        ("Pelvis", ("Thigh", "Knee", "Foot")),
    )
)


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


def _rest_positions(character):
    """Check the ordered joints of a Character's translation-only bind."""
    seen = {}
    for name, (parent, point) in character.joints.items():
        point = np.asarray(point)
        if (
            (parent is not None and parent not in seen)
            or point.shape != (3,)
            or point.dtype.kind not in "fiu"
            or not np.isfinite(point).all()
        ):
            raise ValueError("invalid or unordered XCE bind pose")
        seen[name] = point.astype(float)
    return seen


def validate_joint_map(source, target, joint_map=None):
    """Validate a full JSON donor-to-target name map for aligned XCE Characters.

    Donor IK roles use canonical XCE joint names. Target names can be aliases;
    topology, handedness and Y-up, metre bind semantics cannot be changed.
    """
    if not isinstance(source, Character) or not isinstance(target, Character):
        raise ValueError("motion transfer requires XCE Characters")
    if not 1 <= len(source.joints) == len(target.joints) <= 256:
        raise ValueError("motion transfer requires equal XCE skeleton sizes")
    if joint_map is None:
        joint_map = {name: name for name in source.joints}
    if (
        type(joint_map) is not dict
        or any(type(k) is not str or type(v) is not str for k, v in joint_map.items())
        or joint_map.keys() != source.joints.keys()
        or set(joint_map.values()) != target.joints.keys()
    ):
        raise ValueError("joint map must name every source and target joint exactly once")
    mapping = dict(joint_map)

    parents = {name: value[0] for name, value in source.joints.items()}
    if {name for name, parent in parents.items() if parent is None} != {"Pelvis"}:
        raise ValueError("expected one canonical XCE Pelvis root")
    for parent, upper, middle, end in CHAINS:
        if (parents.get(upper), parents.get(middle), parents.get(end)) != (parent, upper, middle):
            raise ValueError("incompatible canonical XCE limb chain")
    a, b = _rest_positions(source), _rest_positions(target)
    for name, parent in parents.items():
        dest = mapping[name]
        if target.joints[dest][0] != (mapping[parent] if parent is not None else None):
            raise ValueError("joint map must preserve the parent hierarchy")
        if parent is None:
            continue
        before, after = a[name] - a[parent], b[dest] - b[mapping[parent]]
        norm_a, norm_b = np.linalg.norm(before), np.linalg.norm(after)
        if min(norm_a, norm_b) < 1e-8:
            if max(norm_a, norm_b) >= 1e-8:
                raise ValueError("incompatible XCE bind length")
        elif before @ after <= 0.5 * norm_a * norm_b:
            raise ValueError("incompatible XCE bind direction")
    for kind in ("Arm", "Hand", "Thigh", "Foot"):
        left, right = kind + "L", kind + "R"
        if a[left][0] <= a[right][0] or b[mapping[left]][0] <= b[mapping[right]][0]:
            raise ValueError("joint map must preserve XCE left and right")
    return mapping


def _copy_clip(clip, mapping, scale):
    """Copy baked tracks; donor contact/QA annotations do not describe the result."""
    time = np.asarray(clip["time"])
    if time.ndim != 1 or not 2 <= len(time) <= 4097 or time.dtype.kind not in "fiu":
        raise ValueError("invalid baked motion sample times")
    with np.errstate(over="ignore", invalid="ignore"):
        time = time.astype(np.float32)
    if not np.isfinite(time).all() or time[0] != 0 or np.any(time[1:] <= time[:-1]):
        raise ValueError("invalid baked motion sample times")
    incoming = clip["channels"]
    if type(incoming) is not dict or not incoming or not incoming.keys() <= mapping.keys():
        raise ValueError("invalid or unknown donor motion tracks")
    channels = {}
    for name, values in incoming.items():
        quat = np.asarray(values)
        if (
            quat.shape != (len(time), 4)
            or quat.dtype.kind not in "fiu"
            or not np.isfinite(quat).all()
            or not np.allclose(np.linalg.norm(quat, axis=1), 1, rtol=0, atol=1e-4)
        ):
            raise ValueError("invalid donor quaternion track")
        channels[mapping[name]] = quat.astype(np.float32, copy=True)
    result = {"time": time, "channels": channels}
    if "root_delta" in clip:
        delta = np.asarray(clip["root_delta"])
        if (
            delta.shape != (len(time), 3)
            or delta.dtype.kind not in "fiu"
            or not np.isfinite(delta).all()
        ):
            raise ValueError("invalid donor root motion")
        with np.errstate(over="ignore", invalid="ignore"):
            translated = (delta * scale).astype(np.float32)
        if not np.isfinite(translated).all():
            raise ValueError("invalid scaled root motion")
        result["root_delta"] = translated
    return result


def transfer(source, target, *, joint_map=None):
    """Retarget baked XCE tracks with two-link limb IK, publishing only on success.

    Use canonical base rigs before optional export-tier expansion. Root motion
    scales by the height ratio; unreachable limb targets are clamped, not hidden.
    Report target endpoint residuals in metres. Does not import external rigs.
    """
    mapping = validate_joint_map(source, target, joint_map)
    if source is target or target.clips:
        raise ValueError("expected a distinct, empty target")
    if not source.clips:
        raise ValueError("missing motion")
    heights = (source.height, target.height)
    if not np.isfinite(heights).all() or min(heights) <= 0:
        raise ValueError("invalid character height")
    scale = target.height / source.height
    if not np.isfinite(scale):
        raise ValueError("invalid retarget scale")
    src = {name: i for i, name in enumerate(source.joints)}
    dst = {name: i for i, name in enumerate(target.joints)}

    def center(ch, indices, pose, joint):
        return (pose[indices[joint]] @ np.r_[ch.joints[joint][1], 1.0])[:3]

    staged = copy(target)
    staged.clips = {}
    report = {}
    for name, clip in source.clips.items():
        if (
            not isinstance(name, str)
            or not name
            or type(clip) is not dict
            or not {"time", "channels"} <= clip.keys()
        ):
            raise ValueError("invalid donor clip")
        result = staged.clips[name] = _copy_clip(clip, mapping, scale)
        times, channels = result["time"], result["channels"]
        errors = {}
        poses = [source.matrices(name, i) for i in range(len(times))]
        initial = [staged.matrices(name, i) for i in range(len(times))]
        for src_parent, src_u, src_m, src_e in CHAINS:
            parent, u, m, e = (mapping[key] for key in (src_parent, src_u, src_m, src_e))
            p, q, r = [np.asarray(staged.joints[key][1], dtype=float) for key in (u, m, e)]
            for key in (u, m, e):
                channels.setdefault(key, np.tile(np.float32([0, 0, 0, 1]), (len(times), 1)))
            goals, before = [], []
            for i, pose in enumerate(initial):
                start = center(staged, dst, pose, u)
                goal = start + scale * (
                    center(source, src, poses[i], src_e) - center(source, src, poses[i], src_u)
                )
                goals.append(goal)
                before.append(np.linalg.norm(goal - center(staged, dst, pose, e)))
                pole = center(staged, dst, pose, m)
                hinge, tip = solve(start, goal, pole, np.linalg.norm(q - p), np.linalg.norm(r - q))

                def world(key):
                    return Rotation.from_matrix(pose[dst[key], :3, :3])

                upper = align(world(u).apply(q - p), hinge - start) * world(u)
                lower = align(world(m).apply(r - q), tip - hinge) * world(m)
                channels[u][i] = (world(parent).inv() * upper).as_quat()
                channels[m][i] = (upper.inv() * lower).as_quat()
                channels[e][i] = (lower.inv() * world(e)).as_quat()
            for key in (u, m, e):
                for i in range(1, len(times)):
                    if channels[key][i - 1] @ channels[key][i] < 0:
                        channels[key][i] *= -1
            after = [
                np.linalg.norm(goal - center(staged, dst, staged.matrices(name, i), e))
                for i, goal in enumerate(goals)
            ]
            errors[e] = {"before_max_m": float(max(before)), "after_max_m": float(max(after))}
        report[name] = errors
    target.clips.update(staged.clips)
    return report
