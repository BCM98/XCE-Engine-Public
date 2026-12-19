"""Fit regressions measured on posed adult surface vertices (no simulated cloth)."""
from pathlib import Path
import hashlib
import json

import pytest

ROOT = Path(__file__).resolve().parents[2]
IDS = (None, "jade-scholar-v1", "ember-guard-v1", "mist-wanderer-v1")
np = pytest.importorskip("numpy")


@pytest.fixture(scope="module")
def factory():
    pytest.importorskip("scipy")
    with pytest.MonkeyPatch.context() as env:
        env.syspath_prepend(str(ROOT / "scripts"))
        from premium41.forms import human
        from premium41.identity_body import identity_dna
        from premium41.motion import animate
        from premium41.realhuman import licensed, shape
        from premium41.rig_tiers import expand_rig

        def make(profile, identity, bones=20):
            base = json.loads((ROOT / "recipes/production41.json").read_bytes())["profiles"][profile]["dna"]
            dna = identity_dna(base, identity)
            ch = human(dna, look="studio-soft", real_profile=profile)
            shape(ch, profile, licensed(profile)[0])
            animate(ch)
            if bones != 20:
                expand_rig(ch, bones)
            assert len(ch.joints) == bones and "OuterRobe" in ch.qa()
            return ch
        yield make


def _front_clearance(verts, triangles, points):
    """Cast +Z against every candidate projected triangle. Return gap in metres."""
    tri = verts[triangles].astype(float)
    lo, hi = tri[:, :, :2].min(axis=1), tri[:, :, :2].max(axis=1)
    i, j = np.nonzero(((points[:, None, :2] >= lo - 1e-8)
                       & (points[:, None, :2] <= hi + 1e-8)).all(axis=2))
    a, b, c = tri[j].transpose(1, 0, 2)
    x, y, d = b-a, c-a, points[i]-a
    def cross(a,b):
        return a[:,0]*b[:,1]-a[:,1]*b[:,0]
    denom = cross(x,y)
    with np.errstate(divide="ignore", invalid="ignore"):
        u, v = cross(d,y)/denom, cross(x,d)/denom
    good = (u >= -1e-5) & (v >= -1e-5) & (u+v <= 1.00001)
    z = np.full(len(points), -np.inf)
    np.maximum.at(z, i[good], (a[:,2] + u*x[:,2] + v*y[:,2])[good])
    assert np.isfinite(z).all()
    return points[:,2] - z


@pytest.mark.parametrize("profile", ("real-female", "real-male"))
@pytest.mark.parametrize("identity", IDS)
def test_wrist_and_lapel_skinning(factory, profile, identity):
    from scipy.spatial.transform import Rotation
    from premium41.cloth import _sections
    from premium41.motion import skin
    ch = factory(profile, identity)
    meshes = {m["name"]:m for m in ch.meshes}
    robe = meshes["OuterRobe"]
    tri = robe["triangles"]
    uv = robe["uv"][tri].mean(1)
    front = tri[(abs(uv[:,0]-.5) < .20) & (uv[:,1] < .35)]
    # A deeper editable chest bow is a separate stress pose, not a stock clip.
    for clip, frame, deep in (("Idle",0,False), ("Walk",6,False),
                               ("Walk",18,False), ("Bow",36,False), ("Bow",36,True)):
        if deep:
            ch.clips[clip]["channels"]["Chest"][frame] = Rotation.from_euler("x",24,degrees=True).as_quat()
        pose = ch.matrices(clip,frame)
        def posed(name):
            return skin(meshes[name],pose,slice(None))
        trim = np.vstack([posed("WovenLapel"+side) for side in "LR"])
        assert _front_clearance(posed("OuterRobe"),front,trim).min() > .001
        for side in "LR":
            # Test the part of arm/palm inside the distal sleeve's height
            # range. The free end of each hand belongs outside the open cuff.
            sleeve = posed("Sleeve"+side).reshape(55,57,3)[::-1]
            points = np.vstack([posed("ArmBase"+side),posed("Palm"+side)])
            _, _, gap = _sections(sleeve, points, .75*ch.height)
            assert len(gap) > 600 and gap.min() > .001


def test_identity_parameters_are_original_repeatable_and_independent(factory):
    from premium41.identity_body import identity_dna
    base = json.loads((ROOT / "recipes/production41.json").read_bytes())["profiles"]["real-female"]["dna"]
    before = json.dumps(base,sort_keys=True)
    assert identity_dna(base,None) == base and identity_dna(base,None)["skin"] is not base["skin"]
    with pytest.raises(ValueError):
        identity_dna(base,"unsupported")
    signatures = []
    for name in IDS:
        ch = factory("real-female",name)
        ms = {m["name"]:m["position"]/ch.height for m in ch.meshes}
        def span_x(mesh):
            return np.ptp(ms[mesh][:,0])
        # True normalized shapes, insensitive to texture and uniform stature.
        signatures.append((span_x("Undersuit"),span_x("Sash"),span_x("OuterRobe"),
                           span_x("SleeveL")))
    assert all(len({round(float(v),4) for v in field})==len(IDS) for field in zip(*signatures))
    assert json.dumps(base,sort_keys=True)==before


@pytest.mark.parametrize("bones", (56,256))
def test_identity_keeps_advanced_rig_and_glb_repeatable(factory,tmp_path,bones):
    from premium41.mesh import glb
    digests = []
    for i in range(2):
        ch = factory("real-male","mist-wanderer-v1",bones)
        dest = tmp_path/f"actor_{i}.glb"
        glb(ch,dest)
        raw = dest.read_bytes()
        assert raw[:4]==b"glTF" and len(raw)>100_000
        doc = json.loads(raw[20:20+int.from_bytes(raw[12:16],"little")])
        assert len(doc["skins"][0]["joints"])==bones
        assert {a["name"] for a in doc["animations"]}=={"Bow","Idle","Look","Walk"}
        digests.append(hashlib.sha256(raw).hexdigest())
    assert digests[0]==digests[1]
