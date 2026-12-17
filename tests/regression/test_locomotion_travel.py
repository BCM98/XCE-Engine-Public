"""Travel is opt-in, advances the root, and anchors planted shoe markers."""

import pytest

from xce.animation_preset import AnimationPreset


def test_old_walk_round_trips_without_new_fields():
    preset = AnimationPreset.model_validate({"version": "1.0"})
    assert "motion" not in preset.model_dump()["walk"]
    assert "travel_m" not in preset.walk.gait_options()
    explicit = AnimationPreset.model_validate({"version": "1.0", "walk": {"motion": "in_place"}})
    assert explicit == preset
    assert explicit.model_dump() == preset.model_dump()


@pytest.mark.parametrize(
    "walk",
    [
        {"motion": "travel"},
        {"motion": "travel", "travel_m": 0.0},
        {"motion": "travel", "travel_m": 0.21},
        {"motion": "travel", "travel_m": True},
        {"motion": "in_place", "travel_m": 0.1},
        {"travel_m": 0.1},
    ],
)
def test_travel_requires_an_explicit_safe_pair(walk):
    with pytest.raises(ValueError):
        AnimationPreset.model_validate({"version": "1.0", "walk": walk})


def test_travel_configuration_round_trips():
    walk = {"motion": "travel", "travel_m": 0.12}
    preset = AnimationPreset.model_validate({"version": "1.0", "walk": walk})
    assert preset.walk.gait_options()["motion"] == "travel"
    assert preset.walk.gait_options()["travel_m"] == 0.12


def test_support_anchor_translates_only_between_support_windows(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    np = pytest.importorskip("numpy")
    from premium41.locomotion import forward_targets

    progress = np.linspace(0, 1, 101)
    for offset in (0.0, 0.5):
        body_z, foot_z = forward_targets(progress, offset, 0.6, 0.12)
        unwrapped = progress + offset
        cycle = np.floor(unwrapped)
        planted = unwrapped - cycle <= 0.6
        for c in np.unique(cycle[planted]):
            assert np.ptp(foot_z[planted & (cycle == c)]) < 1e-12
        assert body_z[-1] - body_z[0] == pytest.approx(0.12)
        assert foot_z[-1] - foot_z[0] == pytest.approx(0.12)


@pytest.mark.parametrize("tier,distance", [(56, 0.02), (256, 0.20)])
def test_traveling_character_keeps_authored_ground_lock(tier, distance, monkeypatch):
    from pathlib import Path

    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    from scipy.spatial.transform import Rotation, Slerp

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from premium41.foot_contact import measure_foot_contact
    from premium41.forms import human
    from premium41.gait import humanoid_walk
    from premium41.master import Edit, RECIPE
    from premium41.motion import stress
    from premium41.rig_tiers import expand_rig

    edit = Edit(profile="male")
    ch = human(edit.apply(RECIPE["profiles"][edit.profile]["dna"]), look="studio-soft")
    expand_rig(ch, tier)
    ch.clips["Walk"] = humanoid_walk(ch)
    assert "travel_m" not in ch.clips["Walk"]
    assert "loop_space" not in stress(ch)["Walk"]
    clip = humanoid_walk(
        ch, motion="travel", travel_m=distance, fps=12, period=0.65, stance_ratio=0.8
    )
    ch.clips["Walk"] = clip
    qa = measure_foot_contact(ch, "Walk", loop=True)
    loop = stress(ch)["Walk"]
    assert ch.clips["Walk"]["travel_m"] == distance
    assert loop["loop_space"] == "root_relative"
    assert loop["matrix_loop_max"] < 1e-5
    assert loop["absolute_matrix_loop_max"] == pytest.approx(distance, abs=1e-6)
    assert loop["net_root_offset_m"] == pytest.approx([0.0, 0.0, distance], abs=1e-6)
    assert qa["root_end_offset_m"] == pytest.approx([0.0, 0.0, distance], abs=1e-6)
    for foot in qa["feet"].values():
        assert foot["missed_contact_samples"] == 0
        assert foot["max_stance_drift_m"] < 1e-5
        assert foot["max_penetration_m"] < 1e-5
        assert foot["loop_seam_error_m"] < 1e-5

    # Sample the GLB playback interpolation, not just the exact authored key poses.
    time = clip["time"].astype(float)
    phase = time / time[-1]
    assert all(np.isclose(phase, knot, atol=1e-7).any() for knot in (0.3, 0.5, 0.8))
    dense = np.linspace(0.0, time[-1], (len(time) - 1) * 8 + 1)
    cycle = dense / dense[-1]
    cycle[-1] = 0.0
    ch.clips["Walk"] = {
        **clip,
        "time": dense,
        "channels": {
            key: Slerp(time, Rotation.from_quat(values))(dense).as_quat()
            for key, values in clip["channels"].items()
        },
        "root_delta": np.column_stack([
            np.interp(dense, time, clip["root_delta"][:, axis]) for axis in range(3)
        ]),
        "stance": {
            side: ((cycle + offset) % 1) <= 0.8
            for side, offset in (("L", 0.0), ("R", 0.5))
        },
    }
    for foot in measure_foot_contact(ch, "Walk", loop=True)["feet"].values():
        assert foot["missed_contact_samples"] == 0
        assert foot["max_stance_drift_m"] < 0.001
        assert foot["max_penetration_m"] < 0.001
