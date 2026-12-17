"""Deterministic swept-volume fitting for the lower part of a skinned robe.

Uses the actual posed geometry, not an axis-only cloth envelope. This is a
baked fit adjustment; it does not simulate material dynamics or self-collision.
"""

import numpy as np
from scipy.ndimage import gaussian_filter, maximum_filter1d
from scipy.spatial.transform import Rotation, Slerp

from .mesh import normals
from .motion import skin


def _grid(mesh):
    u, v = mesh["uv"].T
    cols, rows = len(np.unique(u)), len(np.unique(v))
    if not 4 <= cols <= 258 or not 4 <= rows <= 256 or cols * rows != len(u):
        raise ValueError("cloth correction requires a regular loft UV grid")
    if not (np.all(np.diff(u.reshape(rows, cols), axis=1) > 0)
            and np.all(np.diff(v.reshape(rows, cols), axis=0) > 0)):
        raise ValueError("cloth correction requires ordered loft rows and columns")
    return rows, cols


def _poses(ch, clip_name, substeps):
    clip = ch.clips[clip_name]
    time = np.asarray(clip["time"], dtype=float)
    if not 2 <= len(time) <= 241 or not np.isfinite(time).all() or np.any(np.diff(time) <= 0):
        raise ValueError("unsupported cloth clip timing")
    fractions = np.arange(substeps) / substeps
    probe = np.r_[np.ravel(time[:-1, None] + np.diff(time)[:, None] * fractions), time[-1]]
    eval_clip = {"time": probe, "channels": {
        joint: Slerp(time, Rotation.from_quat(quat))(probe).as_quat()
        for joint, quat in clip["channels"].items()
    }}
    root = np.zeros((len(probe), 3), float)
    if "root_delta" in clip:
        root = np.array([np.interp(probe, time, col) for col in clip["root_delta"].T]).T
        eval_clip["root_delta"] = root
    ch.clips[clip_name] = eval_clip
    try:
        poses = [ch.matrices(clip_name, i) for i in range(len(probe))]
    finally:
        ch.clips[clip_name] = clip
    return poses, root


def _sections(robe, body, top):
    """Horizontal rays to the actual piecewise-linear loft slices.

    Partially open cross-sections at the hem and upper-body clothing are
    intentionally not audited by this particular lower-robe collision gate.
    """
    lower = robe[0, :, 1].max()
    body = body[(body[:, 1] >= lower) & (body[:, 1] <= top)]
    if not len(body):
        return np.empty(0), np.empty(0), np.empty(0)
    # Ignore only the duplicated UV seam, not the surface segment it closes.
    columns = robe[:, :-1].transpose(1, 0, 2)
    y = body[:, 1]
    section = np.stack([
        np.column_stack((np.interp(y, col[:, 1], col[:, 0]), np.interp(y, col[:, 1], col[:, 2])))
        for col in columns
    ], axis=1)
    center = section.mean(axis=1)
    direction = body[:, (0, 2)] - center
    radius = np.linalg.norm(direction, axis=1)
    unit = direction / np.maximum(radius[:, None], 1e-12)
    u0, u1 = unit.T
    a = section - center[:, None, :]
    edge = np.roll(a, -1, axis=1) - a
    denom = u0[:, None] * edge[:, :, 1] - u1[:, None] * edge[:, :, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        ray = (a[:, :, 0] * edge[:, :, 1] - a[:, :, 1] * edge[:, :, 0]) / denom
        segment = (a[:, :, 0] * u1[:, None] - a[:, :, 1] * u0[:, None]) / denom
    distance = np.where((segment >= -1e-7) & (segment <= 1 + 1e-7) &
                        (ray >= 0) & (np.abs(denom) > 1e-12), ray, np.inf).min(axis=1)
    if not np.isfinite(distance[radius > 1e-7]).all():
        raise ValueError("open or non-simple cloth cross-section")
    return y, np.arctan2(direction[:, 0], direction[:, 1]), distance - radius



def _survey(cloth, rows, cols, bodies, poses, root, ceiling, consume=None):
    minimum = np.inf
    checked = outside = 0
    for i, pose in enumerate(poses):
        geom = skin(cloth, pose, slice(None)).reshape(rows, cols, 3)[::-1]
        # A monotone per-column height supports well-defined horizontal slices.
        if np.any(np.diff(geom[:, :, 1], axis=0) <= 0):
            raise ValueError("non-monotone garment loft in collision sample")
        y, angle, gap = _sections(geom, bodies[i], ceiling + root[i, 1])
        finite = np.isfinite(gap)
        if finite.any():
            minimum = min(minimum, float(gap[finite].min()))
            checked += int(finite.sum())
            outside += int((gap < 0).sum())
            if consume:
                consume(y[finite] - root[i, 1], angle[finite], gap[finite])
    if not checked:
        raise ValueError("no lower garment collision samples")
    return {"samples": checked, "outside_samples": outside, "minimum_radial_clearance_m": minimum,
            "max_penetration_m": max(0.0, -minimum)}


def measure_walk_garment(ch, clip_name="Walk", *, garment="OuterRobe", obstacles=("LegL", "LegR"),
                         substeps=4):
    """Re-measure the current skinned garment/leg pair without changing any geometry."""
    if type(substeps) is not int or not 1 <= substeps <= 4:
        raise ValueError("invalid cloth sampling")
    meshes = {m["name"]: m for m in ch.meshes}
    if garment not in meshes or not obstacles or any(k not in meshes for k in obstacles):
        raise ValueError("cloth measurement needs a garment mesh and obstacle meshes")
    cloth = meshes[garment]
    rows, cols = _grid(cloth)
    poses, root = _poses(ch, clip_name, substeps)
    bodies = [np.concatenate([skin(meshes[n], pose, slice(None)) for n in obstacles]) for pose in poses]
    return _survey(cloth, rows, cols, bodies, poses, root, 0.55 * ch.height)


def fit_walk_garment(ch, clip_name="Walk", *, garment="OuterRobe", obstacles=("LegL", "LegR"),
                     clearance_m=0.004, substeps=2, max_offset_m=0.12):
    """Fit only the lower compatible loft garment to sampled skinned legs.

    The source rest positions, mesh index/UV/weights, and clip are preserved
    except for the selected garment's baked rest vertex positions and normals.
    No update survives if the bounded correction cannot reduce penetration.
    """
    if not (0 < clearance_m <= 0.012 and type(substeps) is int and 1 <= substeps <= 4
            and 0 < max_offset_m <= 0.18):
        raise ValueError("invalid cloth correction bounds")
    meshes = {m["name"]: m for m in ch.meshes}
    if garment not in meshes or not obstacles or any(k not in meshes for k in obstacles):
        raise ValueError("cloth correction needs a garment mesh and obstacle meshes")
    cloth = meshes[garment]
    rows, cols = _grid(cloth)
    original = cloth["position"].copy()
    grid = original.reshape(rows, cols, 3)
    # The lower-robe gate excludes the collar, sleeves and other mesh pairings.
    ceiling = 0.55 * ch.height
    bottom = float(original[:, 1].min())
    bins, az = 64, 96
    if not 0 < bottom < ceiling:
        raise ValueError("invalid lower garment height")
    poses, root = _poses(ch, clip_name, substeps)
    bodies = [np.concatenate([skin(meshes[n], pose, slice(None)) for n in obstacles]) for pose in poses]
    horizontal = grid[:, :, (0, 2)] - grid[:, :-1, (0, 2)].mean(axis=1, keepdims=True)
    bind_angle = np.arctan2(horizontal[:, :, 0], horizontal[:, :, 1]).ravel()
    direction = horizontal.reshape(-1, 2)
    direction /= np.maximum(np.linalg.norm(direction, axis=1)[:, None], 1e-12)

    def bins_y(y):
        return np.clip((y - bottom) / (ceiling - bottom) * (bins - 1), 0, bins - 1)

    def bins_a(angle):
        return (angle / (2 * np.pi) * az) % az

    bind_y = bins_y(original[:, 1])
    bind_a = bins_a(bind_angle)
    lower_y = bind_y.astype(int)
    lower_a = bind_a.astype(int) % az
    weight_y = bind_y - lower_y
    weight_a = bind_a - np.floor(bind_a)
    upper_y = np.minimum(lower_y + 1, bins - 1)
    upper_a = (lower_a + 1) % az

    def measure():
        field = np.zeros((bins, az), float)

        def mark(y, angle, gap):
            req = np.maximum(clearance_m - gap, 0)
            by = np.rint(bins_y(y)).astype(int)
            ba = np.rint(bins_a(angle)).astype(int) % az
            np.maximum.at(field, (by, ba), req)

        result = _survey(cloth, rows, cols, bodies, poses, root, ceiling, mark)
        return result, field

    before, deficit = measure()
    result = before
    total = np.zeros(len(original), float)
    max_iterations = 5
    try:
        for _ in range(max_iterations):
            if result["minimum_radial_clearance_m"] >= 0.0005:
                break
            # Broaden and taper nearby corrections so weights/UVs need not
            # change, and so the surface cannot pinch at an individual probe.
            spread = maximum_filter1d(deficit, size=9, axis=0, mode="nearest")
            spread = maximum_filter1d(spread, size=15, axis=1, mode="wrap")
            spread = gaussian_filter(spread, sigma=(1.7, 2.3), mode=("nearest", "wrap"))
            up = (1 - weight_a) * spread[lower_y, lower_a] + weight_a * spread[lower_y, upper_a]
            dn = (1 - weight_a) * spread[upper_y, lower_a] + weight_a * spread[upper_y, upper_a]
            fade = np.clip((ceiling + 0.025 - original[:, 1]) / 0.025, 0, 1)
            total = np.minimum(total + 1.07 * ((1 - weight_y) * up + weight_y * dn) * fade, max_offset_m)
            corrected = original.copy()
            corrected[:, (0, 2)] += (total[:, None] * direction).astype(np.float32)
            cloth["position"] = corrected
            result, deficit = measure()
        if result["max_penetration_m"] > 0.0005:
            raise ValueError(f"lower garment correction exceeds penetration tolerance: {result['max_penetration_m']:.6f} m")
        if total.any():
            cloth["normal"] = np.float32(normals(cloth["position"].reshape(rows, cols, 3)).reshape(-1, 3))
    except Exception:
        cloth["position"] = original
        raise
    return {"method": "swept_skinned_lower_loft_v1", "clip": clip_name, "sampled_poses": len(poses),
            "substeps_per_key": substeps, "garment": garment, "obstacles": list(obstacles),
            "scope": "lower loft cross-sections above open hem against skinned leg vertices",
            "before": before, "after": result, "largest_bind_offset_m": float(total.max()),
            "penetration_tolerance_m": 0.0005}
