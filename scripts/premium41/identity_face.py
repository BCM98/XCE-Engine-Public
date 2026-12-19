"""Original, fictional adult face designs on the two pinned CC0 anatomical masters.

Coordinates are Y-up, +Z toward the camera, in units of standing height.
The seven bounded controls are geometry, not changes to texture, polycount, or
demographic labels. They define rest identities, not expression morph targets.
"""
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class FaceDesign:
    jaw_width: float
    cheek_width: float
    orbit_spacing: float
    nose_projection: float
    mouth_width: float
    chin_length: float
    chin_projection: float


# XCE-authored proportions, not measurements of any actual person.
FACE_DESIGNS = {
    "jade-scholar-v1": FaceDesign(-.18, .13, .090, -.0050, -.13, .006, -.002),
    "ember-guard-v1": FaceDesign(.23, -.035, -.080, .0060, .16, .001, .0055),
    "mist-wanderer-v1": FaceDesign(-.065, -.15, .035, .0025, .05, -.006, -.004),
}


def _smooth(t):
    t = np.clip(t, 0., 1.)
    return t * t * (3. - 2. * t)


class FaceWarp:
    """Continuous field shared by skin, eye surfaces and socket boundaries."""
    def __init__(self, profile, identity, eyes, eye_radii):
        if profile not in ("real-male", "real-female"):
            raise ValueError("face design requires a real adult profile")
        if not isinstance(identity, str) or identity not in FACE_DESIGNS:
            raise ValueError("unknown XCE face identity")
        self.design = FACE_DESIGNS[identity]
        self.eyes = np.asarray(eyes, dtype=np.float64)
        self.radii = np.asarray(eye_radii, dtype=np.float64)
        self.lip_drop = .048 if profile == "real-female" else .054
        self.chin_drop = .070 if profile == "real-female" else .077

    def points(self, value):
        p = np.asarray(value, dtype=np.float64)
        x, y, z = np.moveaxis(p, -1, 0)
        d = self.design
        level = y - self.eyes[1, 1]
        # Keep posterior head, cut neck boundary and crown fixed. The jaw band
        # reaches the mandible's sides; lips/chin/nose affect front surfaces only.
        sides = _smooth((z + .012) / .04) * _smooth((y - .845) / .015)
        front = _smooth((z - .008) / .035)
        chin_front = _smooth((z - .030) / .016)
        def band(c, r): return np.exp(-((level - c) / r) ** 2)
        def bell(v, r): return np.exp(-(v / r) ** 2)
        jaw = band(-self.chin_drop + .018, .024) * sides
        cheek = band(-.018, .020) * sides * bell(np.abs(x) - .032, .021)
        lips = band(-self.lip_drop, .008) * bell(x, .025) * front
        nose = band(-.026, .014) * bell(x, .011) * front
        chin = band(-self.chin_drop, .015) * bell(x, .025) * chin_front
        ux = x * (d.jaw_width * jaw + d.cheek_width * cheek + d.mouth_width * lips)
        uy = -d.chin_length * chin
        uz = d.nose_projection * nose + d.chin_projection * chin
        delta = np.stack([ux, uy, uz], axis=-1)
        # Translate each eye rigidly, including the immediate eyelid ring.
        # The influence falls smoothly into surrounding skin without offsets at UV seams.
        for eye in self.eyes:
            rho = np.linalg.norm((p - eye) / self.radii, axis=-1)
            blend = 1. - _smooth((rho - 1.09) / .86)
            target = np.array([eye[0] * d.orbit_spacing, 0., 0.])
            delta += (target - delta) * blend[..., None]
        return p + delta * _smooth((y - .840) / .018)[..., None]

    def skin(self, p, tri):
        q = self.points(p).astype(np.float32)
        return q, face_normals(p, q, tri)

def face_normals(p, q, tri):
    # Rebuild area-weighted normals on the original geometric vertex welds,
    # rather than averaging across disconnected UV chart seams or moving UVs.
    # Source coordinates are pinned float32 data; use exact matching, not epsilon.
    _, weld = np.unique(p, axis=0, return_inverse=True)
    a, b, c = tri.T
    cross = np.cross(q[b] - q[a], q[c] - q[a])
    totals = np.zeros((int(weld.max()) + 1, 3), dtype=np.float64)
    for corner in (a, b, c):
        np.add.at(totals, weld[corner], cross)
    totals = totals[weld]
    sizes = np.linalg.norm(totals, axis=1, keepdims=True)
    if np.any(sizes < 1e-14):
        raise ValueError("degenerate identity face normal")
    return (totals / sizes).astype(np.float32)
