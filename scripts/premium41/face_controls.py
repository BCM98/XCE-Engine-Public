"""Editable rest-face controls. XCE-authored fields; no portrait or clinical data."""
from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from numbers import Real
from types import MappingProxyType
import numpy as np


@dataclass(frozen=True)
class FeatureSpec:
    region: str
    operation: str
    amplitude: float
    center: tuple = ()
    radius: tuple = ()
    bilateral: bool = False


# Positional strengths and support zones are fractions of stature; Y is from
# the orbit plane. Eyes' contour/cant controls use dimensionless quantities.
FEATURE_SPECS = MappingProxyType({
    "eye_spacing": FeatureSpec("eye", "eye", .0024),
    "eye_elevation": FeatureSpec("eye", "eye", .0020),
    "eye_width": FeatureSpec("eye", "eye", .19),
    "eye_aperture": FeatureSpec("eye", "eye", .23),
    "eye_outer_tilt": FeatureSpec("eye", "eye", .18),
    "brow_height": FeatureSpec("eye", "y", .0028, (.019,.018,.046), (.020,.015,.023), True),
    "nasal_root_depth": FeatureSpec("nose", "z", .0032, (0.,.007,.053), (.017,.017,.031)),
    "nasal_bridge_depth": FeatureSpec("nose", "z", .0032, (0.,-.010,.055), (.018,.015,.027)),
    "nasal_bridge_width": FeatureSpec("nose", "spread", .0020, (.006,-.010,.055), (.012,.017,.024), True),
    "nasal_tip_projection": FeatureSpec("nose", "z", .0038, (0.,-.026,.064), (.015,.015,.025)),
    "nasal_tip_height": FeatureSpec("nose", "y", .0024, (0.,-.026,.064), (.016,.014,.027)),
    "nasal_alar_width": FeatureSpec("nose", "spread", .0024, (.010,-.029,.054), (.013,.014,.022), True),
    "nasal_base_height": FeatureSpec("nose", "y", .0024, (0.,-.034,.054), (.016,.013,.025)),
    "ear_projection": FeatureSpec("ear", "spread", .0045, (.049,-.010,-.009), (.017,.036,.023), True),
    "ear_height": FeatureSpec("ear", "y", .0036, (.049,-.013,-.009), (.018,.036,.024), True),
    "ear_length": FeatureSpec("ear", "length", .22, (.049,-.013,-.009), (.021,.040,.027), True),
    "ear_lobe_length": FeatureSpec("ear", "-y", .0032, (.045,-.030,-.006), (.015,.017,.020), True),
    "mouth_width": FeatureSpec("mouth", "spread", .0035, (.015,-.049,.049), (.021,.016,.024), True),
    "upper_lip_fullness": FeatureSpec("mouth", "z", .0024, (0.,-.045,.056), (.018,.009,.023)),
    "lower_lip_fullness": FeatureSpec("mouth", "z", .0024, (0.,-.053,.055), (.019,.010,.023)),
    "philtrum_length": FeatureSpec("mouth", "-y", .0018, (0.,-.043,.052), (.016,.013,.020)),
    "mouth_corner_height": FeatureSpec("mouth", "y", .0025, (.014,-.050,.050), (.015,.016,.023), True),
    "cheek_width": FeatureSpec("midface", "spread", .0052, (.036,-.020,.024), (.023,.026,.034), True),
    "cheek_projection": FeatureSpec("midface", "z", .0042, (.029,-.026,.039), (.022,.024,.028), True),
    "maxilla_projection": FeatureSpec("midface", "z", .0038, (.018,-.038,.041), (.022,.023,.028), True),
    "jaw_width": FeatureSpec("jaw", "spread", .0051, (.029,-.056,.024), (.023,.030,.033), True),
    "chin_projection": FeatureSpec("jaw", "z", .0044, (0.,-.067,.052), (.024,.022,.025)),
    "chin_height": FeatureSpec("jaw", "-y", .0034, (0.,-.069,.048), (.023,.021,.022)),
})
EYE_REGION = frozenset(k for k, s in FEATURE_SPECS.items() if s.operation == "eye")


def validate_features(value):
    if value is None:
        return {}
    if not isinstance(value, Mapping) or len(value) > len(FEATURE_SPECS):
        raise ValueError("invalid XCE face features mapping")
    if any(not isinstance(k, str) or k not in FEATURE_SPECS for k in value):
        raise ValueError("unknown XCE face feature")
    result = {}
    for key in FEATURE_SPECS:
        if key in value:
            v = value[key]
            if isinstance(v, bool) or not isinstance(v, Real) or not -1 <= v <= 1 or not isfinite(v):
                raise ValueError(f"invalid face feature {key}: expected a number in [-1, 1]")
            if v:
                result[key] = float(v)
    return result


def _smooth(t):
    t = np.clip(t, 0, 1)
    return t*t*(3 - 2*t)


class FeatureWarp:
    def __init__(self, profile, controls, eyes, radii):
        if profile not in ("real-female", "real-male"):
            raise ValueError("face controls require a real adult profile")
        self.controls = validate_features(controls)
        self.eyes = np.asarray(eyes, dtype=float)
        self.radii = np.asarray(radii, dtype=float)
        self.male = profile == "real-male"
        self.y = float(self.eyes[:, 1].mean())

    def _features(self, p):
        result = np.zeros_like(p)
        for key, value in self.controls.items():
            spec = FEATURE_SPECS[key]
            if spec.operation == "eye":
                continue
            x, y, z = spec.center
            if self.male:
                x *= 1.08
                y -= {"mouth": .005, "jaw": .007}.get(spec.region, 0.)
            for side in (-1, 1) if spec.bilateral else (1,):
                c = np.array([x*side, self.y+y, z])
                distance = np.linalg.norm((p-c)/spec.radius, axis=-1)
                w = spec.amplitude * value * np.maximum(0., 1-distance)**4 * (4*distance+1)
                if spec.operation == "spread":
                    result[..., 0] += side*w
                elif spec.operation in ("y","-y"):
                    result[..., 1] += w if spec.operation == "y" else -w
                elif spec.operation == "z":
                    result[..., 2] += w
                elif spec.operation == "length":
                    result[..., 1] += w*(p[..., 1]-c[1])
        return result

    def points(self, value, *, globe=False):
        p = np.asarray(value, dtype=float)
        if not self.controls:
            return p
        strength = lambda key: self.controls.get(key, 0.)*FEATURE_SPECS[key].amplitude
        if globe:
            # The iris UV and ellipsoidal globe remain rigid during lid edits.
            eye = self.eyes[int(p[...,0].mean() >= 0)]
            return p + [np.sign(eye[0])*strength("eye_spacing"), strength("eye_elevation"), 0.]
        detail = self._features(p)
        for eye in self.eyes:
            side = np.sign(eye[0])
            axis = (p-eye)/self.radii
            radius = np.linalg.norm(axis, axis=-1)
            direction = axis * [1+strength("eye_width"), 1+strength("eye_aperture"), 1.]
            angle = side*strength("eye_outer_tilt")
            co, si = np.cos(angle), np.sin(angle)
            direction = direction @ [[co,si,0.],[-si,co,0.],[0.,0.,1.]]
            direction *= (radius/np.maximum(np.linalg.norm(direction,axis=-1),1e-14))[...,None]
            # Lids near the eyeball preserve their ellipsoidal radius.
            orbit = self.radii*(direction-axis) + [side*strength("eye_spacing"),strength("eye_elevation"),0.]
            blend = 1-_smooth((radius-1.09)/.64)
            detail = detail*(1-blend[...,None])+orbit*blend[...,None]
        return p + detail*_smooth((p[...,1]-.840)/.013)[...,None]


def check_face_surface(before, after, triangles):
    a,b,c = triangles.T
    old = np.cross(before[b]-before[a],before[c]-before[a])
    new = np.cross(after[b]-after[a],after[c]-after[a])
    area_ratio = np.linalg.norm(new,axis=-1)/np.linalg.norm(old,axis=-1)
    if (not np.isfinite(after).all() or np.any((area_ratio<.27)|(area_ratio>4.))
            or np.any(np.sum(old*new,axis=-1)<=0)):
        raise ValueError("face feature combination folds or over-stretches the surface; reduce magnitudes")
