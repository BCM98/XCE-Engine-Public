"""Versioned, original XCE adult silhouette studies (ratios, not body scans).

The garment and its wearer share the same local measurements before skinning.
Ratios are dimensionless multipliers of the chosen profile; stature is still
in metres. No reference photos or licensed head arrays are altered.
"""
from copy import deepcopy
from math import isfinite

# stature, build, arm, shoulders, waist, hips, hem breadth, cuff breadth, robe RGB
_STUDIES = {
    "jade-scholar-v1": (1.025, .97, 1.02, .98, .94, .97, .95, .90, (70, 128, 116)),
    "ember-guard-v1": (1.045, 1.04, 1.0, 1.09, 1.03, .97, .86, .79, (128, 66, 52)),
    "mist-wanderer-v1": (.965, .98, .98, .94, 1.04, 1.08, 1.17, 1.17, (121, 139, 162)),
}


BODY_FEATURES = {
    "shoulder_width": ("shoulder_ratio", .06),
    "waist_width": ("waist_ratio", .08),
    "hip_width": ("hip_ratio", .07),
    "upper_arm_girth": ("upper_arm_ratio", .08),
    "leg_girth": ("leg_girth_ratio", .06),
}


def identity_dna(dna, identity, body_features=None):
    """Apply optional identity and normalized body edits before general edit multipliers."""
    out = deepcopy(dna)
    if identity is not None:
        if not isinstance(identity, str) or identity not in _STUDIES:
            raise ValueError("unknown adult body identity")
        stature, width, arm, shoulder, waist, hip, hem, cuff, silk = _STUDIES[identity]
        for key, factor in (("height", stature), ("build", width), ("arm", arm)):
            out[key] *= factor
        out.update(shoulder_ratio=shoulder, waist_ratio=waist, hip_ratio=hip,
                   hem_ratio=hem, cuff_ratio=cuff, silk=list(silk))
    if body_features is not None:
        if not isinstance(body_features, dict) or not body_features.keys() <= BODY_FEATURES.keys():
            raise ValueError("unknown adult body feature")
        for feature in BODY_FEATURES:
            value = body_features.get(feature, 0)
            if type(value) not in (int, float) or not -1 <= value <= 1 or not isfinite(value):
                raise ValueError("body feature must be a finite number between -1 and 1")
            if value:
                key, range_ = BODY_FEATURES[feature]
                out[key] = out.get(key, 1.0) * (1 + value * range_)
    return out
