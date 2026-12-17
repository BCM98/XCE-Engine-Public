import numpy as np
import pytest


def test_independent_finger_motion_moves_skinned_vertices():
    pytest.importorskip("cv2")
    pytest.importorskip("scipy")
    from premium41.forms import human
    from premium41.hands import apply_walk_hand_curl
    from premium41.master import RECIPE
    from premium41.motion import animate, skin
    from premium41.rig_tiers import expand_rig

    ch = human(RECIPE["profiles"]["male"]["dna"])
    animate(ch)
    with pytest.raises(ValueError, match="56"):
        apply_walk_hand_curl(ch, 0.8)
    expand_rig(ch, 56)
    mesh = next(part for part in ch.meshes if part["name"] == "DigitL2")
    base = skin(mesh, ch.matrices("Walk", 12), slice(None))
    original = ch.clips["Walk"]["channels"]["Pelvis"].copy() if "Pelvis" in ch.clips["Walk"]["channels"] else None
    assert apply_walk_hand_curl(ch, 0.8) == 20
    altered = skin(mesh, ch.matrices("Walk", 12), slice(None))
    assert np.linalg.norm(altered - base, axis=1).max() > 0.001
    keys = ch.clips["Walk"]["channels"]["FingerL2Tip"]
    assert np.array_equal(keys[0], keys[-1])
    assert not np.array_equal(keys[0], keys[12])
    if original is not None:
        assert np.array_equal(original, ch.clips["Walk"]["channels"]["Pelvis"])
    assert all("Finger" not in key for key in ch.clips["Idle"]["channels"])


def test_hand_settings_portable_and_requires_weighted_fingers():
    pytest.importorskip("pydantic")
    from premium41.master import Edit
    from xce.animation_preset import AnimationPreset

    preset = AnimationPreset.model_validate({"version": "1.0", "walk": {"hand_curl": 0.72}})
    assert preset.model_dump()["walk"]["hand_curl"] == 0.72
    assert "hand_curl" not in preset.walk.gait_options()
    assert "hand_curl" not in AnimationPreset(version="1.0").model_dump()["walk"]
    with pytest.raises(ValueError, match="56–256"):
        Edit(profile="male", rig_bones=20, animation=preset)
    assert Edit(profile="male", rig_bones=56, animation=preset).receipt()["animation"]["walk"]["hand_curl"] == 0.72
