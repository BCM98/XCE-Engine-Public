"""Portable motion transfer stays inside the XCE Character bind contract."""

from copy import deepcopy
import importlib
import json
from pathlib import Path
import struct

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def modules(monkeypatch):
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy")
    pytest.importorskip("cv2")
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    parts = {name: importlib.import_module("premium41." + name) for name in (
        "forms", "mesh", "motion", "realhuman", "retarget", "rig_tiers",
    )}
    return np, parts


def character(parts, profile, licensed=False):
    recipe = json.loads((ROOT / "recipes/production41.json").read_text())
    real = profile if profile in parts["realhuman"].REAL_PROFILES else None
    ch = parts["forms"].human(recipe["profiles"][profile]["dna"], look="studio-soft", real_profile=real)
    if licensed and real:
        raw, _ = parts["realhuman"].licensed(profile)
        parts["realhuman"].shape(ch, profile, raw)
    return ch


@pytest.mark.parametrize("donor,destination,tier", [
    ("male", "real-female", 56),
    ("real-male", "real-female", 256),
])
def test_real_production_pairs_export_transferred_motion(modules, donor, destination, tier, tmp_path):
    np, m = modules
    source = character(m, donor, licensed=True)
    target = character(m, destination, licensed=True)
    assert {donor, destination} <= m["retarget"].MOTION_RETARGET_PROFILES
    m["motion"].animate(source)
    original = source.clips["Walk"]["channels"]["KneeL"].copy()
    report = m["retarget"].transfer(source, target)
    assert set(report) == set(target.clips) == {"Idle", "Bow", "Walk", "Look"}
    for name, clip in target.clips.items():
        np.testing.assert_array_equal(clip["time"], source.clips[name]["time"])
        assert not np.shares_memory(clip["time"], source.clips[name]["time"])
        assert not np.allclose(target.matrices(name, 0), target.matrices(name, len(clip["time"]) // 4))
        assert set(report[name]) == {"HandL", "FootL", "HandR", "FootR"}
        for values in report[name].values():
            assert values["after_max_m"] <= values["before_max_m"] + 1e-5
    np.testing.assert_array_equal(source.clips["Walk"]["channels"]["KneeL"], original)
    m["rig_tiers"].expand_rig(target, tier)
    file = tmp_path / "master.glb"
    m["mesh"].glb(target, file)
    raw = file.read_bytes()
    size = struct.unpack_from("<I", raw, 12)[0]
    gltf = json.loads(raw[20 : 20 + size])
    assert len(gltf["skins"][0]["joints"]) == tier
    assert {clip["name"] for clip in gltf["animations"]} == set(report)


def test_portable_joint_aliases_and_height_scaled_root_motion(modules):
    np, m = modules
    source = character(m, "male")
    target = character(m, "variant")
    m["motion"].animate(source)
    source.clips = {"Walk": source.clips["Walk"]}
    walk = source.clips["Walk"]
    walk["root_delta"] = np.zeros((len(walk["time"]), 3), dtype=np.float32)
    walk["root_delta"][:, 2] = np.linspace(0, 0.4, len(walk["time"]))
    walk["stance"] = {"donor_claim_only": True}
    alias = {name: "recipient_" + name for name in target.joints}
    renamed = m["mesh"].Character(target.height)
    renamed.joints = {
        alias[name]: (alias[parent] if parent is not None else None, pos.copy())
        for name, (parent, pos) in target.joints.items()
    }
    mapping = json.loads(json.dumps(alias))
    assert m["retarget"].validate_joint_map(source, renamed, mapping) == alias
    normal = m["retarget"].transfer(source, target)
    mapped = m["retarget"].transfer(source, renamed, joint_map=mapping)
    assert mapped["Walk"] == {alias[name]: report for name, report in normal["Walk"].items()}
    np.testing.assert_array_equal(
        renamed.clips["Walk"]["root_delta"], walk["root_delta"] * (target.height / source.height)
    )
    assert "stance" not in renamed.clips["Walk"]
    for index in (0, 5, len(walk["time"]) - 1):
        np.testing.assert_array_equal(renamed.matrices("Walk", index), target.matrices("Walk", index))


def test_mapping_rejects_partial_duplicate_wrong_role_and_wrong_bind(modules):
    _, m = modules
    src = character(m, "male")
    dest = character(m, "variant")
    names = {name: name for name in src.joints}
    with pytest.raises(ValueError, match="exactly once"):
        m["retarget"].validate_joint_map(src, dest, {"Pelvis": "Pelvis"})
    with pytest.raises(ValueError, match="exactly once"):
        m["retarget"].validate_joint_map(src, dest, {**names, "Head": "Pelvis"})
    mismatch = {**names, "ArmL": "ThighL", "ThighL": "ArmL"}
    with pytest.raises(ValueError, match="hierarchy"):
        m["retarget"].validate_joint_map(src, dest, mismatch)
    mirror = {name: name[:-1] + ("R" if name.endswith("L") else "L")
              if name.endswith(("L", "R")) else name for name in names}
    with pytest.raises(ValueError, match="bind direction|left and right"):
        m["retarget"].validate_joint_map(src, dest, mirror)
    dest.joints["HandL"] = ("Chest", dest.joints["HandL"][1])
    with pytest.raises(ValueError, match="hierarchy"):
        m["retarget"].validate_joint_map(src, dest, names)


@pytest.mark.parametrize("bad", ["duplicate time", "unknown joint", "quaternion", "root delta"])
def test_invalid_late_clip_does_not_modify_destination(modules, bad):
    np, m = modules
    src = character(m, "male")
    dst = character(m, "variant")
    m["motion"].animate(src)
    good = src.clips["Walk"]
    late = deepcopy(good)
    if bad == "duplicate time":
        late["time"][2] = late["time"][1]
    elif bad == "unknown joint":
        late["channels"]["SourceOutsideRig"] = late["channels"]["KneeL"].copy()
    elif bad == "quaternion":
        late["channels"]["KneeL"][2] = 0
    else:
        late["root_delta"] = np.full((len(late["time"]), 3), np.nan, dtype=np.float32)
    src.clips = {"Walk": good, "BadClip": late}
    with pytest.raises(ValueError):
        m["retarget"].transfer(src, dst)
    assert dst.clips == {}


def test_self_transfer_and_existing_target_are_rejected(modules):
    _, m = modules
    source = character(m, "male")
    target = character(m, "variant")
    m["motion"].animate(source)
    m["motion"].animate(target)
    with pytest.raises(ValueError, match="distinct, empty target"):
        m["retarget"].transfer(source, source)
    with pytest.raises(ValueError, match="distinct, empty target"):
        m["retarget"].transfer(source, target)
    assert len(target.clips) == 4
