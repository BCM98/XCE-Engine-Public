"""Unit checks for the rendered robe visibility detector."""

from pathlib import Path

import pytest

np=pytest.importorskip("numpy")
Rotation=pytest.importorskip("scipy.spatial.transform").Rotation


@pytest.fixture(scope="module")
def audit():
    with pytest.MonkeyPatch.context() as env:
        env.syspath_prepend(str(Path(__file__).resolve().parents[2]/"scripts"))
        import audit_robe_walk
        yield audit_robe_walk


def test_front_leg_is_counted_only_inside_robe(audit):
    ids = np.zeros((17, 17),dtype=np.uint8)
    z = np.zeros_like(ids,dtype=np.uint16)
    robe = np.zeros_like(ids)
    robe[2:15,2:15] = 1
    ref = np.full_like(z,300)
    ids[8,8] = 10
    z[8,8] = 290
    ids[2,7] = 10   # exposed at the outline, not a confirmed hole
    ids[7,8] = 10
    z[7,8] = 302   # same screen pixel, but behind the cloth
    ids[7,9] = 10
    z[7,9] = 299   # within depth tolerance
    ids[10,9] = 11 # unknown/non-leg mesh in front
    actual=audit.penetration_mask(ids,z,robe,ref,[10])
    assert np.argwhere(actual).tolist()==[[8,8]]


def test_zero_depth_does_not_wrap(audit):
    ids=np.full((11,11),20,dtype=np.uint8)
    robe=np.ones_like(ids)
    z=np.full_like(ids,65535,dtype=np.uint16)
    assert not audit.penetration_mask(ids,z,robe,z,[20]).any()


def test_rejects_inconsistent_projection_shape(audit):
    grid=np.zeros((7,7),dtype=np.uint8)
    with pytest.raises(ValueError,match="projection"):
        audit.penetration_mask(grid,grid,grid,grid[:-1],[2])


def test_glb_between_key_sampling_keeps_endpoints(audit):
    clip={
        "time":np.array([0.,1.,3.]),
        "channels":{"Pelvis":Rotation.from_euler("z",[0,90,120],degrees=True).as_quat()},
        "root_delta":np.array([[0,0,0],[0,1,2],[0,3,4]],dtype=np.float32),
    }
    sampled=audit.linear_samples(clip,2)
    assert sampled["time"].tolist()==[0.,.5,1.,2.,3.]
    assert np.array_equal(sampled["channels"]["Pelvis"][::2],clip["channels"]["Pelvis"])
    assert Rotation.from_quat(sampled["channels"]["Pelvis"][1]).as_euler("xyz",degrees=True)[2]==pytest.approx(45)
    assert sampled["root_delta"][1].tolist()==[0,.5,1.]


def test_subpixel_open_hem_excludes_overlap_at_or_below_its_rim(audit):
    candidates=np.ones((4,3),dtype=bool)
    above,rim=audit.classify_hem(candidates,2.074)
    assert above.sum()==6 and rim.sum()==6
    assert above[1].all() and not above[2].any()
    assert np.array_equal(above|rim,candidates)


def test_opening_cap_must_be_before_leg(audit):
    mask=np.zeros((5,5),dtype=bool)
    mask[2,2]=mask[2,3]=mask[0,0]=True
    depth=np.full((5,5),41000,dtype=np.uint16)
    depth[2,3]=30000
    rim=np.array([[-.6,-.6,0],[.6,-.6,0],[.6,.6,0],[-.6,.6,0]])
    passed=audit.open_hem_rays(mask,depth,rim,0,0,2)
    assert np.argwhere(passed).tolist()==[[2,2]]
