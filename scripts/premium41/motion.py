"""Fixed-step angular spring bake and local quaternion clips."""

import numpy as np
from scipy.spatial.transform import Rotation

from .locomotion import root_relative_loop_error


def spring(force, stiffness, damping, limit):
    # Run multiple cycles before sampling the last one to settle the initial transient.
    angle = velocity = 0.0
    trace = []
    for f in list(force[:-1]) * 8:
        for _ in range(4):
            velocity += (f - stiffness * angle - damping * velocity) / 96
            angle += velocity / 96
            if abs(angle) > limit:
                angle = np.clip(angle, -limit, limit)
                velocity = 0.0
        trace.append(angle)
    tail = trace[-(len(force) - 1) :]
    return np.array(tail + [tail[0]])


def animate(ch, wind=1):
    animal = "Tail" in ch.joints
    long_hem = any(
        m["name"] == "OuterRobe" and m["position"][:, 1].min() < ch.height * 0.08 for m in ch.meshes
    )
    stride = 0.83 if long_hem else 1
    for name, period in (
        [("Breath", 3), ("Trot", 1)]
        if animal
        else [("Idle", 3), ("Bow", 3), ("Walk", 1), ("Look", 4)]
    ):
        t = np.arange(24 * period + 1) / 24
        s = np.sin(t * 2 * np.pi / period)
        lift = 0.5 - 0.5 * np.cos(t * 2 * np.pi / period)
        channels = {}

        def rot(k, x=0, y=0, z=0, *, t=t, channels=channels):
            values = np.stack(np.broadcast_arrays(x + 0 * t, y + 0 * t, z + 0 * t), 1)
            channels[k] = np.float32(Rotation.from_euler("xyz", values, degrees=True).as_quat())

        if animal:
            rot("Head", x=6 * s, y=9 * lift)
            rot("Tail", y=spring(235 * s * wind, 16, 4, 22))
            if name == "Trot":
                for i, k in enumerate(("FrontL", "FrontR", "RearL", "RearR")):
                    rot(k, x=(1 if i in (0, 3) else -1) * s * 17)
        else:
            rot(
                "Chest",
                x=(13 if name == "Bow" else 1.35) * lift,
                y=(2 * s if name == "Walk" else s),
            )
            rot(
                "Head",
                x=10 * lift if name == "Bow" else -1.15 * lift,
                y=(22 if name == "Look" else 3) * s,
            )
            rot("Neck", x=1.2 * lift)
            rot("Spine", x=(10 if name == "Bow" else 0.45) * lift)
            for a, k in [(1, "L"), (-1, "R")]:
                rot("Arm" + k, x=a * s * (7 if name == "Walk" else 1.3), z=a * lift * 1.2)
                rot("Elbow" + k, x=-2 * lift)
                if name == "Walk":
                    rot("Thigh" + k, x=-a * s * 9 * stride)
                    rot("Knee" + k, x=12 * stride * np.maximum(0, a * np.cos(2 * np.pi * t)))
                    rot("Foot" + k, x=a * s * 6)
            drive = wind * 45 * s + np.gradient(np.gradient(lift)) * 550
            rot("HairRoot", z=spring(drive, 30, 7, 6))
            rot("HairTip", z=spring(drive, 12, 3, 10))
            rot("Drape", x=spring(40 * s if name == "Walk" else drive * 0.44, 25, 6, 5))
        ch.clips[name] = {"time": np.float32(t), "channels": channels}


def stress(ch):
    out = {}
    for name, clip in ch.clips.items():
        m = np.array([ch.matrices(name, i) for i in range(len(clip["time"]))])
        joint = np.array([np.r_[p, 1.0] for _, p in ch.joints.values()])
        poses = (m @ joint[None, :, :, None])[:, :, :3, 0]
        feet = [i for i, k in enumerate(ch.joints) if k.startswith("Foot")]
        if not np.isfinite(m).all():
            raise ValueError("non-finite animation matrices")
        err, travel = root_relative_loop_error(m, clip)
        if err > 1e-5:
            raise ValueError("loop drift")
        out[name] = {
            "keys": len(m),
            "matrix_loop_max": err,
            **travel,
            "peak_joint_step_m": float(np.linalg.norm(np.diff(poses, axis=0), axis=2).max()),
            "ankle_range_y_m": np.ptp(poses[:, feet, 1], axis=0).tolist(),
        }
    return out


def skin(m, pose, indices):
    pts = m["position"][indices]
    result = np.zeros_like(pts)
    for i in range(m["weights"].shape[1]):
        if not m["weights"][indices, i].any():
            continue
        mats = pose[m["joints"][indices, i]]
        result += m["weights"][indices, i, None] * (
            (mats[:, :3, :3] @ pts[:, :, None])[:, :, 0] + mats[:, :3, 3]
        )
    return result


def contacts(ch):
    """Measure actual bound vertices. Hair response projects a hinge away from torso spheres."""
    meshes = {m["name"]: m for m in ch.meshes}
    human = "Drape" in ch.joints
    shoes = [m for k, m in meshes.items() if k.startswith("Slipper") or k.endswith("Paw")]
    if human:
        locks = [m for k, m in meshes.items() if k.startswith("Tress")]
        hair = {k: np.concatenate([m[k] for m in locks]) for k in ("position", "weights", "joints")}
        cages = [
            (list(ch.joints).index(c["joint"]), np.r_[ch.joints[c["joint"]][1], 1], c["radius"])
            for c in ch.colliders
        ]

        def gap(pose):
            p = skin(hair, pose, slice(None))
            return min(
                float(np.linalg.norm(p - (pose[j] @ center)[:3], axis=1).min() - r)
                for j, center, r in cages
            )

    stats = {}
    for name, clip in ch.clips.items():
        result = {}
        above = []
        inside = []
        before = []
        after = []
        corrections = []
        for i in range(len(clip["time"])):
            pose = ch.matrices(name, i)
            above.append([float(skin(m, pose, slice(None))[:, 1].min()) for m in shoes])
            if not human:
                continue
            start = gap(pose)
            before.append(start)
            q = clip["channels"]["HairRoot"]
            base = Rotation.from_quat(q[i])
            clearance = start
            correction = 0
            while clearance < 0.001 and correction < 42:
                correction += 2
                q[i] = (Rotation.from_euler("x", correction, degrees=True) * base).as_quat()
                pose = ch.matrices(name, i)
                clearance = gap(pose)
            after.append(clearance)
            corrections.append(correction)
            # Estimate leg containment from the deformed front/back centre lines of the robe.
            robe = meshes["OuterRobe"]
            seam = np.flatnonzero(np.isin(robe["uv"][:, 0], [0, 0.5]))
            rails = skin(robe, pose, seam).reshape(-1, 2, 3)[::-1]
            legs = np.concatenate([skin(meshes["Leg" + k], pose, slice(None)) for k in ("L", "R")])
            _, y, z = legs.T
            overlap = (y > rails[0, :, 1].max()) & (y < 0.55 * ch.height)
            lo, hi = [np.interp(y[overlap], r[:, 1], r[:, 2]) for r in rails.transpose(1, 0, 2)]
            inside.append(float(max(0, (lo - z[overlap]).max(), (z[overlap] - hi).max())))
        if name in ("Walk", "Trot"):
            if "stance" not in clip:
                offsets = np.zeros((len(above), 3), np.float32)
                offsets[:, 1] = -np.min(above, axis=1)
                clip["root_delta"] = offsets
                above = [
                    [float(skin(m, ch.matrices(name, i), slice(None))[:, 1].min()) for m in shoes]
                    for i in range(len(above))
                ]
            result["largest_root_compensation_m"] = float(np.max(abs(clip["root_delta"])))
        result["lowest_sole_m"] = float(np.min(above))
        result["largest_both_off_ground_m"] = max(0, float(np.min(above, axis=1).max()))
        if human:
            result.update(
                min_hair_before_m=min(before),
                min_hair_after_m=min(after),
                max_adjustment_deg=max(corrections),
                adjusted_frames=int(np.count_nonzero(corrections)),
                leg_beyond_robe_depth_m=max(inside),
            )
        stats[name] = result
    return stats
