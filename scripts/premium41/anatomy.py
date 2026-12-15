"""Designed limb sections for procedural studies. Never derive anatomy from covered pixels."""

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from .mesh import normals


def refine(ch, strength):
    """Keep the original UV chart, bone order and limb endpoints."""
    if not 0 < strength <= 1 or "HandL" not in ch.joints:
        raise ValueError("invalid anatomical profile")
    for m in ch.meshes:
        if not m["name"].startswith(("ArmBase", "Leg")):
            continue
        arm = m["name"].startswith("ArmBase")
        side = m["name"][-1]
        sign = 1 if side == "L" else -1
        rows = len(np.unique(m["uv"][:, 1]))
        p = m["position"].reshape(rows, -1, 3).astype(float) / ch.height
        t = 1 - p[:, 0, 1]
        first, last = t[[0, -1]]
        joint = "Elbow" if arm else "Knee"
        bend = 1 - ch.joints[joint + side][1][1] / ch.height
        # Concentrate existing loops around the hinge. Endpoints remain fixed.
        step = np.linspace(0, 1, rows)
        mid = (bend - first) / (last - first)
        s = PchipInterpolator(
            [0, mid - 0.16, mid, mid + 0.16, 1], [0, mid - 0.09, mid, mid + 0.09, 1]
        )(step)
        t = first + (last - first) * (step + strength * (s - step))
        q = PchipInterpolator(step, p)(step + strength * (s - step))
        center = (q.max(axis=1, keepdims=True) + q.min(axis=1, keepdims=True)) / 2
        v = q - center

        # Front biceps / quadriceps, posterior triceps / calf, lateral joint condyles.
        def bulge(offset, width, t=t, bend=bend):
            return strength * np.exp(-(((t[:, None] - bend - offset) / width) ** 2))

        upper = bulge(-0.076 if arm else -0.11, 0.055 if arm else 0.095)
        lower = bulge(0.052 if arm else 0.097, 0.043 if arm else 0.065)
        cap = bulge(0, 0.018 if arm else 0.026)
        v[:, :, 0] *= 1 + 0.10 * upper + 0.08 * lower + 0.06 * cap
        v[:, :, 2] *= 1 + 0.09 * upper + 0.10 * lower
        v[:, :, 2] += (
            0.002 * upper + (0.001 if arm else -0.003) * lower + (-0.001 if arm else 0.002) * cap
        )
        v[:, :, 0] += sign * 0.0015 * lower
        q = center + v
        # Re-evaluate weights at the new loops, independently of surface arc length.
        names = (
            ["Chest", "Arm" + side, joint + side, "Hand" + side]
            if arm
            else ["Thigh" + side, joint + side, "Foot" + side]
        )
        anchors = (
            [
                first - 0.025,
                first + 0.037,
                bend - 0.04 - strength * 0.035,
                bend + 0.045 + strength * 0.03,
                last - 0.004,
            ]
            if arm
            else [0.55, 0.68 - strength * 0.06, 0.76 + strength * 0.064, 0.91, 0.963]
        )
        levels = [0, 1, 1, 2, 3] if arm else [0, 0, 1, 1, 2]
        a = np.interp(t, anchors, levels)
        left = a.astype(int)
        w = a - left
        order = [list(ch.joints).index(k) for k in names]
        j = m["joints"].reshape(rows, -1, 4)
        j[:, :, 0] = np.take(order, left)[:, None]
        j[:, :, 1] = np.take(order, np.minimum(left + 1, len(order) - 1))[:, None]
        weights = m["weights"].reshape(rows, -1, 4)
        weights[:, :, 0] = (1 - w)[:, None]
        weights[:, :, 1] = w[:, None]
        m["position"][:] = (q * ch.height).reshape(-1, 3)
        m["normal"][:] = normals(q).reshape(-1, 3)
        m["source"] = "designed anatomical sections"


def topology(mesh):
    """Analyze raw connectivity separately from coincident positions at UV seams."""
    p = mesh["position"]
    tri = mesh["triangles"]
    edges = np.concatenate([tri[:, [i, (i + 1) % 3]] for i in range(3)])
    unique, counts = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
    graph = coo_matrix((np.ones(len(unique)), unique.T), shape=(len(p), len(p)))
    a, b, c = mesh["uv"][tri].transpose(1, 0, 2)
    u, v = b - a, c - a
    return {
        "components": int(connected_components(graph, directed=False, return_labels=False)),
        "boundary_edges": int(np.sum(counts == 1)),
        "nonmanifold_edges": int(np.sum(counts > 2)),
        "coincident_positions_1um": len(p) - len(np.unique(np.rint(p * 1e6), axis=0)),
        "collapsed_uv_faces": int(np.sum(u[:, 0] * v[:, 1] == u[:, 1] * v[:, 0])),
        "self_intersection": "NOT_TESTED",
    }


def bend_probe(ch):
    """Local stretch measured on indexed edges within 60 mm of a hinge."""
    from scipy.spatial.transform import Rotation

    from .motion import skin

    results = {}
    for m in ch.meshes:
        name = m["name"]
        if not name.startswith(("ArmBase", "Leg")):
            continue
        key = ("Elbow" if name.startswith("ArmBase") else "Knee") + name[-1]
        center = ch.joints[key][1]
        p = m["position"]
        tri = m["triangles"]
        edges = np.unique(
            np.sort(np.concatenate([tri[:, [j, (j + 1) % 3]] for j in range(3)]), axis=1), axis=0
        )
        a, b = edges[(np.linalg.norm(p[edges] - center, axis=2) < 0.06).all(axis=1)].T
        if not len(a):
            raise ValueError("missing hinge support")
        rest = np.linalg.norm(p[a] - p[b], axis=1)
        results[name] = {}
        for degrees in (30, 60, 90):
            pose = ch.matrices()
            r = Rotation.from_euler(
                "x", degrees if key.startswith("Knee") else -degrees, degrees=True
            ).as_matrix()
            # All descendants rotate about this hinge in the isolated flexion test.
            for index, k in enumerate(ch.joints):
                while k and k != key:
                    k = ch.joints[k][0]
                if k:
                    pose[index, :3, :3] = r
                    pose[index, :3, 3] = center - r @ center
            xyz = skin(m, pose, slice(None))
            ratio = np.linalg.norm(xyz[a] - xyz[b], axis=1) / rest
            if not np.isfinite(ratio).all():
                raise ValueError("invalid edge stretch")
            results[name][str(degrees)] = {
                "edges": len(a),
                "min": float(ratio.min()),
                "max": float(ratio.max()),
                "p95_abs_change": float(np.quantile(abs(ratio - 1), 0.95)),
            }
    return results
