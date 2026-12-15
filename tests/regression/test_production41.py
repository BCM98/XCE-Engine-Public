"""Development invariants. All models and source references remain outside these tests."""

import graphlib
import importlib
import json
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image


@pytest.fixture
def api(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    return importlib.import_module("premium41.master")


@pytest.fixture
def engine(api):
    pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    pytest.importorskip("scipy")
    pytest.importorskip("moderngl")
    return importlib.import_module("produce41")


def test_profile_envelope(api):
    assert api.Plan(count=64, hero=8192).hero == 8192
    for bad in (
        {"count": 361},
        {"hero": 8192, "ram_mb": 1536},
        {"count": 360, "size": 2048},
        {"size": -1},
    ):
        with pytest.raises(ValueError):
            api.Plan(**bad)


def test_binding_profiles(api):
    for bad in ({"wind": float("nan")}, {"arm": 0.1}, {"path": "/"}, {"color": "bad"}):
        with pytest.raises(ValueError):
            api.Edit(profile="male", **bad)
    with pytest.raises(ValueError):
        api.Edit(profile="creature", arm=0.99).apply({})
    src = api.RECIPE["profiles"]["male"]["dna"]
    new = api.Edit(profile="male", arm=0.95, color="#aabbcc").apply(src)
    assert new["silk"] == [170, 187, 204] and new["arm"] < src["arm"]


def test_intake_preserves_legacy(api):
    dna = dict.fromkeys(
        [
            "body_id",
            "face_id",
            "hair_id",
            "costume_id",
            "material",
            "rig",
            "motion",
            "physics",
            "direction",
            "lod",
            "recipe_version",
        ],
        "example",
    )
    dna.update(
        version="1.0",
        equipment=[],
        skin_tone="#aaaaaa",
        hair_color="#bbbbbb",
        eye_color="#cccccc",
        seed=4,
    )
    source = {
        "version": "1.0",
        "dna": dna,
        "character_id": "v1",
        "description": "test",
        "directions": {
            "version": "1.0",
            "count": 32,
            "size": 512,
            "pivot": [0.5, 0.5],
            "projection": "orthographic",
        },
    }
    result = api.migrate_v1(json.dumps(source))
    assert result["legacy"] == source and len(result["angles"]) == 32
    source["version"] = "4.0"
    with pytest.raises(ValueError):
        api.migrate_v1(json.dumps(source))


def test_private_guard(api, tmp_path):
    p = tmp_path / "result"
    p.mkdir()
    (p / "alias").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        api.inventory(p)


def test_proof_graph(api):
    from proof41 import schedule

    jobs = {i: () if not i else (i - 1,) for i in range(112)}
    assert list(schedule(jobs, str, 2, lambda: False)) == list(jobs)
    with pytest.raises(graphlib.CycleError):
        schedule({1: (1,)}, str, 2, lambda: False)
    with pytest.raises(InterruptedError):
        schedule(jobs, str, 1, lambda: True)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="process groups")
def test_worker_limits(api, tmp_path):
    from proof41 import sha, worker

    p = tmp_path / "proof.png"
    Image.new("RGBA", (48, 52), (20, 0, 0, 200)).save(p)
    assert worker(p, sha(p), 10)["box"] == [0, 0, 48, 52]
    with pytest.raises(subprocess.TimeoutExpired):
        worker(p, sha(p), 0.000001)
    with pytest.raises(ValueError):
        worker(p, "0" * 64, 10)


def test_deny_missing_source(engine, api, tmp_path):
    with pytest.raises(ValueError):
        engine.build(tmp_path / "master", api.Edit(profile="female"), api.Plan())
    assert not (tmp_path / "master").exists()


def test_fox_glb(engine, api, tmp_path):
    ch = engine.fox(api.RECIPE["profiles"]["creature"]["dna"])
    engine.animate(ch)
    dst = tmp_path / "fox.glb"
    engine.glb(ch, dst)
    data = dst.read_bytes()
    sig, v, size, n, t = struct.unpack("<4sIII4s", data[:20])
    assert (sig, v, size, t) == (b"glTF", 2, len(data), b"JSON")
    doc = json.loads(data[20 : 20 + n])
    assert len(doc["skins"][0]["joints"]) == 7
    assert {a["name"] for a in doc["animations"]} == {"Breath", "Trot"}
    assert len(doc["meshes"]) == len(ch.qa())
    with pytest.raises(FileExistsError):
        engine.glb(ch, dst)
    ch.meshes[0]["weights"][0] = 0
    with pytest.raises(ValueError):
        ch.qa()


def test_pose_skin_and_limits(engine, api):
    import numpy as np
    from premium41.motion import skin, spring

    ch = engine.human(api.RECIPE["profiles"]["male"]["dna"])
    engine.animate(ch)
    mesh = next(x for x in ch.meshes if x["name"] == "OuterRobe")
    assert np.allclose(skin(mesh, ch.matrices(), slice(None)), mesh["position"])
    qa = engine.contacts(ch)
    assert qa["Walk"]["largest_both_off_ground_m"] < 1e-5
    assert qa["Walk"]["leg_beyond_robe_depth_m"] < 1e-4
    assert max(v["matrix_loop_max"] for v in engine.stress(ch).values()) < 1e-5
    assert max(abs(spring(np.ones(49) * 300, 16, 4, 4))) <= 4


def test_hair_hinge(engine, api):
    ch = engine.human(api.RECIPE["profiles"]["male"]["dna"])
    engine.animate(ch)
    clip = ch.clips["Idle"]
    ch.clips = {"stress": {"time": clip["time"][:2], "channels": clip["channels"]}}
    ch.colliders[0]["radius"] += 0.04
    trace = engine.contacts(ch)["stress"]
    assert trace["min_hair_before_m"] < 0 < trace["min_hair_after_m"]
    assert trace["adjusted_frames"] == 2


def test_disocclusion(engine):
    from premium41.outputs import shift

    im = Image.new("RGBA", (5, 1))
    im.putpixel((1, 0), (0, 255, 0, 255))
    im.putpixel((2, 0), (0, 0, 255, 255))
    depth = Image.new("I;16", (5, 1), 32768)
    depth.putpixel((1, 0), 16384)
    after, loss = shift(im, depth, 1)
    assert loss == 1 and after.getpixel((2, 0)) == (0, 255, 0, 255)
    assert not after.getpixel((1, 0))[3]


def test_trot_contact(engine, api):
    ch = engine.fox(api.RECIPE["profiles"]["creature"]["dna"])
    engine.animate(ch)
    report = engine.contacts(ch)["Trot"]
    assert report["largest_root_compensation_m"] > 0.001
    assert abs(report["lowest_sole_m"]) < 1e-6
    assert report["largest_both_off_ground_m"] < 1e-6
    assert engine.stress(ch)["Trot"]["matrix_loop_max"] < 1e-5


def test_hem_limits(engine):
    import numpy as np
    from premium41.mesh import loft

    sample = engine.Study.__new__(engine.Study)
    sample.config = {"side_top": 0, "top": 0, "sleeve_cuff": 250}
    sample.scale = sample.side_scale = 500
    sample.trailing = np.full(500, 0.18)
    skirt = loft([(0.35, 0.0, 0.0, 0.064, 0.04), (0.95, 0.0, 0.0, 0.16, 0.122)])
    before = skirt.copy()
    sample.train(skirt)
    assert np.array_equal(skirt[0], before[0])
    assert skirt[-1, 0, 2] < before[-1, 0, 2] and skirt[-1, 24, 2] == before[-1, 24, 2]
    assert np.all(skirt[:, :, 1] > 0)


def test_reject_nonfinite(engine, api):
    ch = engine.fox(api.RECIPE["profiles"]["creature"]["dna"])
    ch.meshes[0]["weights"][0, 0] = float("nan")
    with pytest.raises(ValueError):
        ch.qa()
