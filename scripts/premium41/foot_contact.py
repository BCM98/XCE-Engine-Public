"""Measure sampled shoe stance and ground clearance; does not modify the pose."""

from collections.abc import Mapping

import numpy as np

from .motion import skin


DEFAULT_FEET = {"L": "SlipperL", "R": "SlipperR"}


def _windows(mask, loop):
    """Return contiguous stance sample indices, unwrapped across a cyclic seam."""
    active = np.flatnonzero(mask)
    if not len(active):
        return []
    groups = list(np.split(active, np.flatnonzero(np.diff(active) != 1) + 1))
    if loop and mask.all():
        return [np.arange(len(mask) + 1)]
    if loop and mask[0] and mask[-1]:
        groups = [*groups[1:-1], np.r_[groups[-1], groups[0] + len(mask)]]
    return groups


def measure_foot_samples(
    time, samples, *, stance=None, root_xyz=None, ground_m=0.0, contact_m=0.001, loop=False
):
    """Measure low-shoe points and a fixed material marker in already skinned samples.

    samples maps a foot ID to (minimum Y per sample, marker XYZ per sample).
    stance, when provided, maps those same IDs to bool arrays at the same times.
    Without it, proximity to the floor is only a stance proxy, not an authored event.
    For loop=True the last key is the repeated endpoint phase, including root travel.
    All lengths are in world meters. Measurements are at keys, not interpolation bounds.
    """
    time = np.asarray(time, dtype=np.float64)
    if time.ndim != 1 or len(time) < 2 or not np.isfinite(time).all() or (np.diff(time) <= 0).any():
        raise ValueError("expected an increasing foot sample timeline")
    time = time - time[0]
    if not np.isfinite(ground_m) or not np.isfinite(contact_m) or contact_m < 0:
        raise ValueError("invalid ground or contact tolerance")
    if not isinstance(samples, Mapping) or not samples or type(loop) is not bool:
        raise ValueError("expected named foot samples and a boolean loop flag")
    if stance is not None and (not isinstance(stance, Mapping) or stance.keys() != samples.keys()):
        raise ValueError("stance and sample foot IDs must match")
    root_delta = np.zeros(3)
    if root_xyz is not None:
        root = np.asarray(root_xyz, dtype=np.float64)
        if root.shape != (len(time), 3) or not np.isfinite(root).all():
            raise ValueError("invalid root trajectory")
        root_delta = root[-1] - root[0]

    feet = {}
    cycle = float(time[-1])
    unique = len(time) - int(loop)
    for key, (height, xyz) in samples.items():
        if not isinstance(key, str) or not key:
            raise ValueError("invalid foot ID")
        height = np.asarray(height, dtype=np.float64) - ground_m
        xyz = np.asarray(xyz, dtype=np.float64)
        if (
            height.shape != time.shape
            or xyz.shape != (len(time), 3)
            or not np.isfinite(height).all()
            or not np.isfinite(xyz).all()
        ):
            raise ValueError("invalid foot sample arrays")
        touch = height <= contact_m
        active = touch if stance is None else np.asarray(stance[key])
        if active.shape != time.shape or active.dtype.kind != "b":
            raise ValueError("stance must be a bool vector matching the timeline")
        windows = []
        for idx in _windows(active[:unique], loop):
            if loop:
                cycles, phase = np.divmod(idx, unique)
                # Use the measured terminal key at the seam, not a reconstructed one.
                track = xyz[phase] + cycles[:, None] * root_delta
                track[idx == unique] = xyz[-1]
                times = time[phase] + cycles * cycle
            else:
                track, times = xyz[idx], time[idx]
            xz = track[:, [0, 2]]
            steps = np.linalg.norm(np.diff(xz, axis=0), axis=1)
            drift = np.linalg.norm(xz - xz[0], axis=1)
            windows.append({
                "start_s": float(times[0]),
                "end_s_unwrapped": float(times[-1]),
                "samples": len(idx),
                "wraps": bool(loop and idx[-1] >= unique),
                "max_drift_m": float(drift.max()) if len(steps) else None,
                "end_drift_m": float(drift[-1]) if len(steps) else None,
                "path_m": float(steps.sum()) if len(steps) else None,
                "max_step_m": float(steps.max()) if len(steps) else None,
            })
        feet[key] = {
            "stance_samples": int(active[:unique].sum()),
            "ground_samples": int(touch[:unique].sum()),
            "missed_contact_samples": (
                int((active[:unique] & ~touch[:unique]).sum()) if stance is not None else None
            ),
            "max_penetration_m": float(max(0.0, -height.min())),
            "min_swing_clearance_m": float(height[~active].min()) if (~active).any() else None,
            "loop_seam_error_m": (
                float(np.linalg.norm(xyz[-1] - xyz[0] - root_delta)) if loop else None
            ),
            "loop_stance_repeats": bool(active[0] == active[-1]) if loop else None,
            "max_stance_drift_m": max(
                (w["max_drift_m"] for w in windows if w["max_drift_m"] is not None), default=None
            ),
            "max_stance_step_m": max(
                (w["max_step_m"] for w in windows if w["max_step_m"] is not None), default=None
            ),
            "windows": windows,
        }
    return {
        "duration_s": cycle,
        "frames": len(time),
        "loop": loop,
        "ground_m": float(ground_m),
        "contact_m": float(contact_m),
        "stance_source": "authored" if stance is not None else "floor_proximity",
        "root_end_offset_m": root_delta.tolist() if root_xyz is not None else None,
        "feet": feet,
    }


def measure_foot_contact(
    ch, clip_name, *, ground_m=0.0, contact_m=0.001, loop=False, foot_meshes=None
):
    """Extract shoe contact QA from a Character's actual default or authored skin.

    The marker is the centroid of a fixed material patch selected by the lowest
    10 percent of rest-height vertices. A rolling foot can move that marker even
    when a toe or heel pivots in place; use explicit stance for grading foot locks.
    """
    clip = ch.clips[clip_name]
    meshes = {m["name"]: m for m in ch.meshes}
    by_foot = DEFAULT_FEET if foot_meshes is None else foot_meshes
    if (
        not isinstance(by_foot, Mapping)
        or not by_foot
        or any(not isinstance(name, str) or name not in meshes for name in by_foot.values())
        or len(set(by_foot.values())) != len(by_foot)
    ):
        raise ValueError("expected distinct named shoe meshes")
    roots = [(j, p) for j, (owner, p) in enumerate(ch.joints.values()) if owner is None]
    if len(roots) != 1:
        raise ValueError("foot contact QA requires a single rig root")
    rid, rpos = roots[0]
    poses = [ch.matrices(clip_name, i) for i in range(len(clip["time"]))]
    root = np.array([(pose[rid] @ np.r_[rpos, 1.0])[:3] for pose in poses])
    samples = {}
    for side, name in by_foot.items():
        mesh = meshes[name]
        rest_y = mesh["position"][:, 1]
        if not len(rest_y) or not np.isfinite(rest_y).all():
            raise ValueError("invalid rest-space shoe mesh")
        marker = rest_y <= np.quantile(rest_y, 0.10)
        frames = [skin(mesh, pose, slice(None)) for pose in poses]
        samples[side] = (
            [frame[:, 1].min() for frame in frames],
            [frame[marker].mean(axis=0, dtype=np.float64) for frame in frames],
        )
    return measure_foot_samples(
        clip["time"], samples, stance=clip.get("stance"), root_xyz=root,
        ground_m=ground_m, contact_m=contact_m, loop=loop
    )
