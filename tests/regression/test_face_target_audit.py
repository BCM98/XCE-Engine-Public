"""Actual projected anatomy vs independent descriptive image labels."""
import json
from pathlib import Path
import pytest

np = pytest.importorskip("numpy")
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def sample():
    pytest.importorskip("scipy")
    pytest.importorskip("cv2")
    with pytest.MonkeyPatch.context() as env:
        env.syspath_prepend(str(ROOT/"scripts"))
        from premium41.face_target_audit import measure_face_targets, validate_face_targets
        from premium41.forms import human
        from premium41.realhuman import licensed, shape
        profile = "real-female"
        dna = json.loads((ROOT/"recipes/production41.json").read_text())["profiles"][profile]["dna"]
        ch = human(dna, real_profile=profile, look="studio-soft")
        shape(ch,profile,licensed(profile)[0])
        yield ch, profile, measure_face_targets, validate_face_targets


def test_projected_both_eyes_and_targets_do_not_fake_exact_landmark_residuals(sample):
    ch, profile, measure, _ = sample
    targets = {"eye_width_mm":32, "eye_height_mm":14, "inner_eye_gap_mm":32, "nose_width_mm":30,
             "nose_height_mm":40, "mouth_width_mm":48, "mouth_height_mm":18,
             "ear_width_mm":32, "ear_height_mm":56}
    r = measure(ch,profile,targets,tolerance_mm={"eye_width_mm":1.5})
    rows = r["measurements"]
    assert all(x["actual_mm"] is None and x["signed_error_mm"] is None for x in rows.values())
    assert rows["eye_width_mm"]["within_tolerance"] is None
    assert rows["nose_height_mm"]["status"] == rows["ear_width_mm"]["status"] == "NOT_COMPARABLE"
    assert rows["nose_width_mm"]["proxy"]["value_mm"] > 0
    assert not rows["nose_width_mm"]["proxy"]["comparable_to_target"]
    projection = rows["eye_width_mm"]["projected_outline"]
    assert 20 < projection["value_mm"] < 23
    assert set(projection["by_side_mm"]) == {"L","R"}
    assert not projection["clinical_landmark_measurement"]
    assert 37 < rows["inner_eye_gap_mm"]["projected_outline"]["value_mm"] < 41
    assert r["derived_mouth_width_over_one_eye_width"]["target"] == 1.5
    assert r == measure(ch,profile,targets,tolerance_mm={"eye_width_mm":1.5})
    json.dumps(r,allow_nan=False)


@pytest.mark.parametrize("bad", ({"eye_width_mm":True}, {"eye_width_mm":"32"},
    {"eye_width_mm":float("nan")}, {"eye_width_mm":.032}, {"eye_width_cm":3.2},
    {"eye_width_mm":[32]}, {"eye_width_mm":161}, {}, []))
def test_reject_units_nonfinite_boolean_and_coercions(sample,bad):
    _,_,_,validate = sample
    with pytest.raises(ValueError):
        validate(bad)


def test_bound_points_and_signed_residual_use_actual_vertices(sample):
    ch, profile, measure, _ = sample
    m = next(m for m in ch.meshes if m["name"]=="Face")
    xyz = m["position"]
    indices = np.flatnonzero(xyz[:,2]>.02)
    i, j = (int(indices[k]) for k in (np.argmax(xyz[indices,0]),np.argmin(xyz[indices,0])))
    # These two arbitrary skin points only test mechanics, not alare annotation.
    v = 1000*abs(float(xyz[i,0])-float(xyz[j,0]))
    targets = {"nose_width_mm":30}
    row = measure(ch,profile,targets,bindings={"alare_L":i,"alare_R":j},
                  tolerance_mm={"nose_width_mm":2})["measurements"]["nose_width_mm"]
    assert row["actual_mm"] == pytest.approx(v,abs=.000051)
    assert row["signed_error_mm"] == pytest.approx(v-30,abs=.000051)
    assert row["within_tolerance"] == (abs(v-30)<=2)
    with pytest.raises(ValueError,match="indices"):
        measure(ch,profile,targets,bindings={"alare_L":[.03,1.,.02]})
    with pytest.raises(ValueError,match="reuse"):
        measure(ch,profile,targets,bindings={"alare_L":i,"alare_R":i})
    with pytest.raises(ValueError,match="tolerances"):
        measure(ch,profile,targets,tolerance_mm={"nose_width_mm":True})
    old = m["triangles"]
    try:
        m["triangles"] = np.roll(old,1,axis=0)
        with pytest.raises(ValueError,match="pinned"):
            measure(ch,profile,targets)
    finally:
        m["triangles"] = old
