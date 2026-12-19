"""Tests on the shipped adult anatomy. No synthetic point cloud or remote assets."""
import io
from itertools import combinations
from pathlib import Path
import sys

import unittest

try:
    import numpy as np
except ModuleNotFoundError:
    raise unittest.SkipTest("XCE Factory numpy not installed")

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from premium41.identity_face import FACE_DESIGNS, FaceWarp
from premium41.mesh import egg
from premium41.realhuman import licensed


def _anatomy(profile):
    with np.load(io.BytesIO(licensed(profile)[0]), allow_pickle=False) as data:
        return profile, {k: data[k] for k in data.files}


def _check_surfaces(anatomy, identity):
    profile, data = anatomy
    p, tri = data["position"], data["indices"]
    eyes, radii = data["eyes"], data["eye_scale"]
    w = FaceWarp(profile, identity, eyes, radii)
    q, normals = w.skin(p, tri)
    a, b, c = tri.T
    old = np.cross(p[b] - p[a], p[c] - p[a])
    new = np.cross(q[b] - q[a], q[c] - q[a])
    assert np.allclose(np.linalg.norm(normals, axis=1), 1., atol=1e-6)
    assert np.all(np.sum(old * new, axis=1) > 0), "fold in surface orientation"
    assert np.all(np.linalg.norm(new, axis=1) > .35 * np.linalg.norm(old, axis=1))
    assert np.count_nonzero(np.linalg.norm(q - p, axis=1) > .001) > 1000
    assert np.array_equal(q[p[:,1] < .840], p[p[:,1] < .840]), "cut neck seam moved"
    for eye in eyes:
        globe = egg(eye, radii, 18, 30)
        assert np.allclose(w.points(globe) - globe, w.points(eye) - eye, atol=1e-9)
        near = np.linalg.norm((p - eye) / radii, axis=1) < 1.06
        assert near.sum() > 50
        # Eye and real eyelid vertices must move together.
        assert np.allclose(q[near] - p[near], w.points(eye) - eye, atol=6e-8)
    assert np.array_equal(w.points(p), w.points(p))


def _measure(p, q, y, male):
    nearest = lambda xyz: np.argmin(np.linalg.norm(p - xyz, axis=1))
    jaw = [nearest([s*.034, y-.050, .033]) for s in (-1,1)]
    nose = nearest([0, y-.027, .065])
    chin = nearest([0, y-(.077 if male else .070), .052])
    return [q[jaw[1],0]-q[jaw[0],0], q[nose,2], q[chin,1]]


def _check_landmarks(anatomy):
    profile, data = anatomy
    p, eyes, radii = (data[k] for k in ("position", "eyes", "eye_scale"))
    row = lambda q: np.asarray(_measure(p, q, eyes[0,1], profile=="real-male"))
    measures = [row(p)]
    for identity in FACE_DESIGNS:
        q = FaceWarp(profile, identity, eyes, radii).points(p)
        measures.append(row(q))
    # Each pair differs in at least two independent anatomical dimensions
    # by more than 0.2% of stature (3.4 mm on a 1.70 m character).
    for a, b in combinations(measures, 2):
        assert np.count_nonzero(np.abs(a - b) > .002) >= 2


class FaceIdentityTests(unittest.TestCase):
    def test_surfaces(self):
        for profile in ("real-female","real-male"):
            for identity in FACE_DESIGNS:
                with self.subTest(profile=profile, identity=identity):
                    _check_surfaces(_anatomy(profile), identity)

    def test_landmarks(self):
        for profile in ("real-female","real-male"):
            with self.subTest(profile=profile):
                _check_landmarks(_anatomy(profile))

    def test_invalid(self):
        for invalid in ("typo-v1", "", 42, ["jade-scholar-v1"]):
            with self.subTest(identity=invalid), self.assertRaisesRegex(ValueError,"identity"):
                FaceWarp("real-female", invalid, [], [])

if __name__ == "__main__":
    unittest.main()
