"""Versioned, original XCE adult silhouette studies (ratios, not body scans).

The garment and its wearer share the same local measurements before skinning.
Ratios are dimensionless multipliers of the chosen profile; stature is still
in metres. No reference photos or licensed head arrays are altered.
"""
from copy import deepcopy

# stature, build, arm, shoulders, waist, hips, hem breadth, cuff breadth, robe RGB
_STUDIES = {
    "jade-scholar-v1": (1.025, .97, 1.02, .98, .94, .97, .95, .90, (70, 128, 116)),
    "ember-guard-v1": (1.045, 1.04, 1.0, 1.09, 1.03, .97, .86, .79, (128, 66, 52)),
    "mist-wanderer-v1": (.965, .98, .98, .94, 1.04, 1.08, 1.17, 1.17, (121, 139, 162)),
}


def identity_dna(dna, identity):
    """Apply an optional identity to *base* DNA, before user edit multipliers."""
    out = deepcopy(dna)
    if identity is None:
        return out
    if not isinstance(identity, str) or identity not in _STUDIES:
        raise ValueError("unknown adult body identity")
    stature, width, arm, shoulder, waist, hip, hem, cuff, silk = _STUDIES[identity]
    for key, factor in (("height", stature), ("build", width), ("arm", arm)):
        out[key] *= factor
    out.update(shoulder_ratio=shoulder, waist_ratio=waist, hip_ratio=hip,
               hem_ratio=hem, cuff_ratio=cuff, silk=list(silk))
    return out
