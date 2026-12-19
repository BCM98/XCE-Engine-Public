"""Separate millimetre targets, actual XCE skin geometry, and non-comparable proxies."""
from math import isfinite
import numpy as np
from .face_target_landmarks import apparent_eye_openings, reference_points  # registered on pinned skin topology


_DEFINITIONS = {
    "eye_width_mm": ("canthus to canthus, transverse projected", 0,
                     ("inner_canthus", "outer_canthus"), True),
    "eye_height_mm": ("upper lid apex to lower lid nadir, vertical aperture", 1,
                      ("upper_lid_apex", "lower_lid_nadir"), True),
    "inner_eye_gap_mm": ("left to right inner canthus, transverse", 0,
                         ("inner_canthus_L", "inner_canthus_R"), False),
    "nose_width_mm": ("left to right alare, transverse", 0, ("alare_L", "alare_R"), False),
    "nose_height_mm": ("reference image lacks a nose-height endpoint definition", None, (), False),
    "mouth_width_mm": ("left to right cheilion, transverse", 0, ("cheilion_L", "cheilion_R"), False),
    "mouth_height_mm": ("upper to lower vermilion border, vertical", 1,
                        ("upper_vermilion", "lower_vermilion"), True),
    "ear_width_mm": ("reference image lacks an auricular width axis and endpoint definition", None, (), False),
    "ear_height_mm": ("upper helix to lower lobule, vertical", 1,
                      ("helix_top", "lobule_bottom"), True),
}
FACE_TARGET_FIELDS = tuple(_DEFINITIONS)
_ALLOWED_POINTS = frozenset(
    key + ("_" + side if both else "")
    for _, axis, keys, both in _DEFINITIONS.values() if axis is not None
    for key in keys for side in (("L", "R") if both else ("",))
)
_PROXIES = {
    "eye_width_mm": ("orbital surface sample span", 0, ("orbital_inner", "orbital_outer"), True),
    "inner_eye_gap_mm": ("inner orbital surface sample spacing", 0, ("orbital_inner_L", "orbital_inner_R"), False),
    "nose_width_mm": ("alar neighbourhood sample spacing", 0, ("alar_patch_L", "alar_patch_R"), False),
    "nose_height_mm": ("bridge-to-subnasal surface sample span", 1, ("nasal_bridge", "subnasal_patch"), False),
    "mouth_width_mm": ("lateral lip neighbourhood sample span", 0, ("lip_patch_L", "lip_patch_R"), False),
    "mouth_height_mm": ("upper-to-lower lip-adjacent sample span", 1, ("upper_lip_patch", "lower_lip_patch"), True),
    "ear_height_mm": ("lateral ear shell sample height", 1, ("ear_upper", "ear_lower"), True),
    "ear_width_mm": ("lateral ear shell anterior-posterior sample span", 2, ("ear_front", "ear_rear"), True),
}


def validate_face_targets(targets):
    if type(targets) is not dict or not targets or not targets.keys() <= _DEFINITIONS.keys():
        raise ValueError("expected recognized face target fields explicitly in mm")
    if any(type(v) not in (int, float) or not .5 <= v <= 160 or not isfinite(v) for v in targets.values()):
        raise ValueError("face targets must be finite numbers in mm, from .5 to 160")
    return {k:float(v) for k,v in sorted(targets.items())}


def _span(points, axis, keys, both):
    result = {}
    for side in (("L", "R") if both else ("mid",)):
        names = tuple(k+"_"+side for k in keys) if both else keys
        if not all(k in points for k in names):
            return None, {}
        a, b = (points[k] for k in names)
        v = 1000 * abs(float(a[axis]-b[axis]))
        if not isfinite(v) or not .01 <= v <= 500:
            return None, {}
        result[side] = v
    return float(np.mean(list(result.values()))), {k:round(v,4) for k,v in result.items()} if both else {}


def measure_face_targets(ch, profile, targets, *, bindings=None, tolerance_mm=None):
    """Comparisons need anatomical landmark IDs bound to actual skin vertices.

    Bindings are optional versioned XCE mesh annotations, not imported XYZ.
    In their absence use non-comparable proxies and leave residuals null.
    """
    targets = validate_face_targets(targets)
    tolerances = {} if tolerance_mm is None else tolerance_mm
    if type(tolerances) is not dict or not tolerances.keys() <= targets.keys() or any(
        type(v) not in (int,float) or not 0 <= v <= 30 or not isfinite(v) for v in tolerances.values()
    ):
        raise ValueError("tolerances must be finite mm values for recognized targets")
    p, proxy_points, source = reference_points(ch, profile)
    bindings = {} if bindings is None else bindings
    if type(bindings) is not dict or not bindings.keys() <= _ALLOWED_POINTS:
        raise ValueError("unknown anatomical binding")
    if any(type(v) is not int or not 0 <= v < len(p) for v in bindings.values()):
        raise ValueError("expected actual pinned skin vertex indices")
    if len(set(bindings.values())) != len(bindings):
        raise ValueError("distinct anatomical bindings cannot reuse a vertex")
    exact = {k:p[i] for k,i in bindings.items()}
    projected = apparent_eye_openings(ch) if {"eye_width_mm","eye_height_mm","inner_eye_gap_mm"} & targets.keys() else {}
    rows = {}
    for key, target in targets.items():
        definition, axis, keys, both = _DEFINITIONS[key]
        actual, sides = _span(exact,axis,keys,both) if axis is not None else (None,{})
        proxy = None
        if key in _PROXIES:
            method, p_axis, p_keys, p_both = _PROXIES[key]
            value, ps = _span(proxy_points,p_axis,p_keys,p_both)
            if value is not None:
                proxy = {"method":method, "value_mm":round(value,4),
                         "by_side_mm":ps, "comparable_to_target":False}
        outline = projected.get(key,{})
        outline_actual = round(float(np.mean(list(outline.values()))),3) if outline else None
        rows[key] = {
            "definition":definition, "target_mm":target,
            "actual_mm":None if actual is None else round(actual,4),
            "signed_error_mm":None if actual is None else round(actual-target,4),
            "tolerance_mm":tolerances.get(key),
            "within_tolerance":None if actual is None or key not in tolerances else abs(actual-target)<=tolerances[key],
            "by_side_mm":sides, "proxy":proxy,
            "projected_outline": ({"method":"largest visible globe region, front orthographic raster",
                                   "pixel_step_mm":0.2, "value_mm":outline_actual,
                                   "signed_difference_from_label_mm":round(outline_actual-target,3),
                                   "by_side_mm":{k:round(v,3) for k,v in outline.items()},
                                   "clinical_landmark_measurement":False} if outline else None),
            "status":"NOT_COMPARABLE" if axis is None else "NOT_MEASURABLE" if actual is None else "MEASURED",
        }
    mw, ew = (rows.get(k,{}) for k in ("mouth_width_mm", "eye_width_mm"))
    ratio_target = round(mw["target_mm"]/ew["target_mm"],6) if mw and ew else None
    ratio_actual = (round(mw["actual_mm"]/ew["actual_mm"],6)
                    if mw.get("actual_mm") is not None and ew.get("actual_mm") is not None else None)
    return {
        "schema":"xce.face-target-measurements/1", "unit":"mm",
        "frame":"neutral bind pose; X left, Y up, Z anterior", "profile":profile,
        "canonical_head_sha256":source, "measurements":rows,
        "derived_mouth_width_over_one_eye_width":{
            "target":ratio_target, "actual":ratio_actual,
            "signed_error":None if ratio_actual is None else round(ratio_actual-ratio_target,6),
        },
        "scope":"Reference targets are design labels, not scans; proxies are not target comparisons.",
    }
