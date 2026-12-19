import json

import numpy as np
import pytest

from premium41.art_master import ID, TIERS, approved_asset, build, check_static_glb


@pytest.mark.parametrize("quality,vertices,triangles", [("studio",22481,29230),("high",74174,116044)])
def test_both_artist_levels_are_the_exact_approved_authored_assets(quality,vertices,triangles):
    cfg,mesh=approved_asset(quality)
    assert cfg["source_multires_level"]==TIERS[quality]
    assert mesh["position"].shape==(vertices,3) and mesh["indices"].shape==(triangles,3)
    assert mesh["eyeL_indices"].shape==mesh["eyeR_indices"].shape==(1088,3)
    assert 1.40 < mesh["position"][:,1].min() < 1.45
    assert 1.62 < mesh["position"][:,1].max() < 1.70
    assert np.isfinite(mesh["position"]).all() and np.max(mesh["uv"])<=1


def test_studio_art_build_public_contract_and_no_overwrite(tmp_path):
    out=tmp_path/"art"
    got=build(out,"studio")
    receipt=json.loads((out/"art-master.json").read_bytes())
    assert got==receipt and got["id"]==ID
    assert got["art"]=="ART_REVIEW_REQUIRED" and got["rig"]=="NOT_PRESENT" and got["decimated"] is False
    assert got["meshes"]["Face"]["triangles"]==29230 and got["meshes"]["Face"]["vertices"]>=22481
    d=check_static_glb(out/"art-master.glb")
    assert set(x["name"] for x in d["nodes"])=={"Face","OcularL","OcularR"}
    assert d["materials"][0]["pbrMetallicRoughness"]["metallicRoughnessTexture"]
    with pytest.raises(ValueError,match="unused"):
        build(out,"studio")
