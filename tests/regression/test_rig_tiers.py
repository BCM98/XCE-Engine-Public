"""Verify exported skeletons, skinning and authored motion for XCE rig tiers."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

np = pytest.importorskip("numpy")
ROOT = Path(__file__).resolve().parents[2]
TIERS = (56, 64, 96, 128, 192, 256)
SIZE = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
DTYPE = {5123: "<u2", 5125: "<u4", 5126: "<f4"}


@pytest.fixture(scope="module")
def study():
    pytest.importorskip("cv2")
    pytest.importorskip("scipy")
    with pytest.MonkeyPatch.context() as env:
        env.syspath_prepend(str(ROOT / "src"))
        env.syspath_prepend(str(ROOT / "scripts"))
        from premium41.anatomy import refine
        from premium41.forms import human
        from premium41.master import Edit, RECIPE
        from premium41.mesh import glb
        from premium41.motion import animate, contacts
        from premium41.rig_tiers import expand_rig

        dna = RECIPE["profiles"]["male"]["dna"]
        character = human(dna, look="studio-soft")
        # Preserve the existing designed anatomical volumes as well as the rig.
        refine(character, 0.65)
        animate(character)
        contacts(character)
        character.qa()

        def export(bones, directory):
            assert Edit(profile="male", rig_bones=bones).rig_bones == bones
            ch = copy.deepcopy(character)
            expand_rig(ch, bones)
            dest = directory / "master.glb"
            glb(ch, dest)
            return dest, ch

        yield character, export


def read_glb(path):
    data = path.read_bytes()
    magic, version, length, size, kind = struct.unpack_from("<4sIII4s", data)
    assert (magic, version, length, kind) == (b"glTF", 2, len(data), b"JSON")
    end = 20 + size
    doc = json.loads(data[20:end])
    bin_size, kind = struct.unpack_from("<I4s", data, end)
    assert kind == b"BIN\x00" and end + 8 + bin_size == length
    binary = memoryview(data)[end + 8:]

    def accessor(i):
        a = doc["accessors"][i]
        view = doc["bufferViews"][a["bufferView"]]
        dtype, width = np.dtype(DTYPE[a["componentType"]]), SIZE[a["type"]]
        assert view["buffer"] == 0 and "byteStride" not in view and "sparse" not in a
        start = view.get("byteOffset", 0) + a.get("byteOffset", 0)
        assert start + a["count"] * width * dtype.itemsize <= view.get("byteOffset", 0) + view["byteLength"] <= bin_size
        return np.frombuffer(binary, dtype=dtype, count=a["count"] * width, offset=start).reshape(-1, width)

    return doc, accessor


@pytest.mark.parametrize("bones", TIERS)
def test_glb_rig_tier_export(study, tmp_path, bones):
    from premium41.motion import skin as skin_positions

    base, export = study
    path, ch = export(bones, tmp_path)
    doc, accessor = read_glb(path)
    (skin,) = doc["skins"]
    indices = skin["joints"]
    assert len(indices) == len(set(indices)) == len(ch.joints) == bones
    nodes = doc["nodes"]
    names = [nodes[i]["name"] for i in indices]
    assert len(set(names)) == bones
    assert names[:len(base.joints)] == list(base.joints)
    parents = {}
    for i, node in enumerate(nodes):
        for child in node.get("children", ()):
            assert child not in parents
            parents[child] = i
    assert [i for i in indices if i not in parents] == [skin["skeleton"]]
    inv = accessor(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
    assert inv.shape == (bones, 4, 4) and np.isfinite(inv).all()
    world = {}
    for j, i in enumerate(indices):
        mat = np.eye(4)
        mat[:3, 3] = nodes[i].get("translation", (0, 0, 0))
        parent = parents.get(i)
        if parent is not None:
            assert parent in world, "weighted bones must belong to the one exported hierarchy"
            mat = world[parent] @ mat
        world[i] = mat
        np.testing.assert_allclose(mat @ inv[j], np.eye(4), atol=1e-6)

    hits = np.zeros(bones, dtype=np.int64)
    mass = np.zeros(bones)
    original_meshes = {m["name"]:m for m in base.meshes}
    assert set(original_meshes) <= {m["name"] for m in doc["meshes"]}
    bound = {n["mesh"]: n["skin"] for n in nodes if "mesh" in n}
    for mesh_i, mesh in enumerate(doc["meshes"]):
        assert bound[mesh_i] == 0
        for prim in mesh["primitives"]:
            attrs = prim["attributes"]
            assert "JOINTS_1" not in attrs and "WEIGHTS_1" not in attrs
            vertices = accessor(attrs["POSITION"])
            ids = accessor(attrs["JOINTS_0"])
            weights = accessor(attrs["WEIGHTS_0"])
            assert ids.dtype == np.dtype("<u2")
            assert ids.shape == weights.shape == (len(vertices), 4)
            assert np.isfinite(weights).all() and np.min(weights) >= 0 and np.max(ids) < bones
            np.testing.assert_allclose(weights.sum(1), 1, atol=1e-5)
            mask = weights > 0.01  # Do not pass decorative joints with near-zero dummy weight.
            hits += np.bincount(ids[mask], minlength=bones)
            mass += np.bincount(ids.ravel(), weights=weights.ravel(), minlength=bones)
            # Preserve developed limb sections and topology in the neutral bind pose.
            if before := original_meshes.get(mesh["name"]):
                np.testing.assert_array_equal(accessor(prim["indices"]).ravel(), before["triangles"].ravel())
                if mesh["name"].startswith(("ArmBase", "Leg")):
                    np.testing.assert_allclose(vertices, before["position"], atol=1e-6)
                    assert np.all(np.ptp(vertices, axis=0) > 1e-4)
    assert min(mass) > 0
    assert min(hits[len(base.joints):]) >= 2, {names[i]: int(hits[i]) for i in range(len(base.joints), bones) if hits[i] < 2}

    animations = {a["name"]: a for a in doc["animations"]}
    assert set(base.clips) <= set(animations)
    for name, source in base.clips.items():
        animation = animations[name]
        channels = {(nodes[c["target"]["node"]]["name"], c["target"]["path"]): animation["samplers"][c["sampler"]]
                    for c in animation["channels"]}
        for joint, values in source["channels"].items():
            sampler = channels[(joint, "rotation")]
            np.testing.assert_array_equal(accessor(sampler["input"]).ravel(), source["time"])
            quats = accessor(sampler["output"])
            np.testing.assert_array_equal(quats, values)
            np.testing.assert_allclose(np.linalg.norm(quats, axis=1), 1, atol=1e-5)
        if "root_delta" in source:
            root_name = nodes[skin["skeleton"]]["name"]
            sampler = channels[(root_name, "translation")]
            np.testing.assert_array_equal(accessor(sampler["input"]).ravel(), source["time"])
            np.testing.assert_array_equal(accessor(sampler["output"]), source["root_delta"] + base.joints[root_name][1])
        # Authored legacy joint motion still drives the expanded skin.
        middle = len(source["time"]) // 3
        posed = ch.matrices(name, middle)
        assert np.max(np.abs(posed - ch.matrices(name, 0))) > 1e-4
        original_pose = base.matrices(name, middle)
        np.testing.assert_allclose(posed[:len(base.joints)], original_pose, atol=2e-6)
        for mesh in ch.meshes:
            if before := original_meshes.get(mesh["name"]):
                sample = np.linspace(0, len(mesh["position"]) - 1, num=32, dtype=int)
                np.testing.assert_allclose(skin_positions(mesh, posed, sample),
                                           skin_positions(before, original_pose, sample), atol=3e-6)


@pytest.mark.parametrize("bones", (56, 256))
def test_godot_import_and_playback(study, tmp_path, bones):
    godot = os.environ.get("XCE_QA_GODOT") or shutil.which("godot")
    if not godot:
        pytest.skip("Godot 4 is not installed")
    version = subprocess.run([godot, "--version"], check=True, capture_output=True, text=True, timeout=15).stdout
    if not version.startswith("4."):
        pytest.skip("Requires Godot 4")
    base, export = study
    path, _ = export(bones, tmp_path)
    report = tmp_path / "engine.json"
    env = {**os.environ, **{v: str(tmp_path) for v in ("HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME")}}
    p = subprocess.run([godot, "--headless", "--path", str(ROOT / "adapters/godot"),
                        "--script", "res://read_master41.gd", "--", str(path), str(report)],
                       capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0, (p.stdout, p.stderr)
    result = json.loads(report.read_bytes())
    assert result["file"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert len(result["bones"]) == bones and result["meshes"] >= len(base.meshes)
    assert set(base.clips) <= set(result["playback"])
    assert all(x["max_rotation_rad"] > 0.001 for x in result["playback"].values())
