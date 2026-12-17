"""Optional humanoid deform tiers. Keep the original animation rig as the common base."""

import numpy as np
from scipy.spatial import cKDTree


TIERS = (20, 56, 64, 96, 128, 192, 256)
BASE = (
    "Pelvis", "Spine", "Chest", "Neck", "Head",
    "ArmL", "ElbowL", "HandL", "ThighL", "KneeL", "FootL",
    "ArmR", "ElbowR", "HandR", "ThighR", "KneeR", "FootR",
    "HairRoot", "HairTip", "Drape",
)
REGIONS = (
    ("Pelvis", "HipFlex"), ("Spine", "TorsoFlex"), ("Chest", "ChestFlex"),
    ("Neck", "NeckFlex"), ("Head", "HeadSurface"),
    ("ArmL", "UpperArmL"), ("ArmR", "UpperArmR"),
    ("ElbowL", "ForearmL"), ("ElbowR", "ForearmR"),
    ("ThighL", "UpperLegL"), ("ThighR", "UpperLegR"),
    ("KneeL", "LowerLegL"), ("KneeR", "LowerLegR"),
    ("HairRoot", "HairUpper"), ("HairTip", "HairLower"), ("Drape", "RobeFlex"),
    ("FootL", "ShoeL"), ("FootR", "ShoeR"),
)
GRID = 1_000_000


def _smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def _points(p):
    # Shared surface points, including coincident UV seams, use identical controls.
    return np.rint(p.astype(np.float64) * GRID) / GRID


def _anchors(points, count):
    points = np.unique(points, axis=0)
    if len(points) < count:
        raise ValueError("insufficient distinct surface support for rig tier")
    index = int(np.argmin(((points - points.mean(axis=0)) ** 2).sum(axis=1)))
    distance = np.full(len(points), np.inf)
    anchors = []
    # Progressive sampling makes the anchors of lower tiers stable in higher tiers.
    for _ in range(count):
        anchor = points[index]
        anchors.append(anchor)
        distance = np.minimum(distance, ((points - anchor) ** 2).sum(axis=1))
        index = int(np.argmax(distance))
    return np.array(anchors)


def expand_rig(ch, total):
    """Add two flex joints per digit and weighted local surface controls.

    Identity locals on new joints exactly inherit the authored clip transforms.
    The extra bones can be posed independently in tools that import the GLB.
    """
    if type(total) is not int or total not in TIERS or tuple(ch.joints) != BASE:
        raise ValueError("unsupported humanoid rig tier")
    if total == 20:
        return ch

    by_name = {m["name"]: m for m in ch.meshes}
    fingers = {f"Digit{s}{i}": (s, i) for s in ("L", "R") for i in range(5)}
    if not fingers.keys() <= by_name.keys():
        raise ValueError("humanoid rig requires the original digit surfaces")
    for mesh in ch.meshes:
        weights = mesh["weights"]
        joints = mesh["joints"]
        if (weights[:, 2:] != 0).any():
            raise ValueError("base humanoid expects at most two influences")
        same = joints[:, 0] == joints[:, 1]
        weights[same, 0] += weights[same, 1]
        weights[same, 1] = 0

    for name, (side, digit) in fingers.items():
        m = by_name[name]
        hand = "Hand" + side
        parent = BASE.index(hand)
        if not ((m["joints"][:, 0] == parent).all() and (m["weights"][:, 0] == 1).all()):
            raise ValueError("digit binding incompatible with humanoid rig tier")
        p = m["position"]
        bottom, top = float(p[:, 1].min()), float(p[:, 1].max())
        if top <= bottom:
            raise ValueError("digit has no longitudinal extent")
        center = (p.max(axis=0) + p.min(axis=0)) * 0.5
        progress = (top - p[:, 1]) / (top - bottom)
        first, tip = _smooth(progress / 0.5), _smooth((progress - 0.48) / 0.46)
        base_name, tip_name = f"Finger{side}{digit}Base", f"Finger{side}{digit}Tip"
        index = len(ch.joints)
        for n, owner, at in ((base_name, hand, 0.18), (tip_name, base_name, 0.57)):
            pivot = center.copy()
            pivot[1] = top - at * (top - bottom)
            ch.bone(n, owner, pivot / ch.height)
        m["joints"][:, :3] = parent, index, index + 1
        m["weights"][:, :3] = np.stack((1 - first, first * (1 - tip), first * tip), axis=1)

    extra = total - len(ch.joints)
    if extra < 0:
        raise ValueError("rig tier smaller than the digit rig")
    surfaces = [(m, _points(m["position"])) for m in ch.meshes if m["name"] not in fingers]
    counts = [sum(i % len(REGIONS) == r for i in range(extra)) for r in range(len(REGIONS))]
    groups = {}
    for (parent, label), count in zip(REGIONS, counts):
        if count:
            pid = BASE.index(parent)
            support = [
                p[((m["joints"][:, :2] == pid) & (m["weights"][:, :2] > 1e-4)).any(axis=1)]
                for m, p in surfaces
            ]
            anchors = _anchors(np.concatenate(support), count)
            groups[parent] = (label, anchors, [], cKDTree(anchors))

    for i in range(extra):
        parent, _ = REGIONS[i % len(REGIONS)]
        label, anchors, slots, _ = groups[parent]
        j = len(slots)
        slots.append(len(ch.joints))
        ch.bone(f"{label}{j + 1:02d}", parent, anchors[j] / ch.height)

    for mesh, points in surfaces:
        j, w = mesh["joints"], mesh["weights"]
        for slot in (0, 1):
            for parent, (_, anchors, slots, tree) in groups.items():
                active = (j[:, slot] == BASE.index(parent)) & (w[:, slot] > 1e-4)
                if not active.any():
                    continue
                if len(anchors) == 1:
                    near = np.zeros(int(active.sum()), dtype=int)
                    local = 0.65
                else:
                    distance, near = tree.query(points[active], k=2)
                    # Fade into the original base at cell boundaries, without
                    # requiring a fifth or sixth skin influence.
                    local = 0.65 * _smooth((distance[:, 1] - distance[:, 0]) / distance[:, 1])
                    near = near[:, 0]
                moved = w[active, slot] * local
                j[active, slot + 2] = np.take(slots, near)
                w[active, slot + 2] = moved
                w[active, slot] -= w[active, slot + 2]

    if len(ch.joints) != total:
        raise ValueError("incorrect humanoid rig tier size")
    return ch
