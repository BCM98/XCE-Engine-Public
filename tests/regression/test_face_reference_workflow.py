"""Fallback dispatch, persisted overrides, local pack integrity and Studio UI."""
from csv import DictWriter
import importlib
import io
import json
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]
REF = "female-face-ref-01"


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"scripts"))
    monkeypatch.syspath_prepend(str(ROOT/"distribution"))
    return (
        importlib.import_module("flow_g02"),
        importlib.import_module("studio_jobs42"),
        importlib.import_module("premium41.face_reference"),
        importlib.import_module("premium41.reference_pack"),
    )


def test_only_fresh_unconfigured_adult_female_runs_fallback(modules):
    flow, _, cfg, _ = modules
    edit, snap = flow.resolve_edit("real-female", None, 256)
    ref, fitted = cfg.spec()
    assert edit.face_reference == REF and edit.proportions == fitted and edit.identity is None
    assert json.loads(snap)["proportions"] == fitted.model_dump()
    again, same = flow.resolve_edit("real-female",snap)
    assert again == edit and same is snap
    for kind in ("real-male", "creature", "male"):
        e, raw = flow.resolve_edit(kind,None)
        assert e.face_reference is None and raw is None
    assert ref["targets"]["eye_width_mm"] == 32 and ref["targets"]["eye_height_mm"] == 14
    assert ref["targets"]["nose_height_mm"] == 40 and ref["fit_stature_m"] == 1.70
    assert ref["proportions"]["body"] == {}


def test_old_files_optout_named_and_custom_do_not_silently_change(modules):
    flow, studio, _, _ = modules
    preserved = b'{"profile":"real-female","color":"#e7e5df"}'
    legacy, same = flow.resolve_edit("real-female",preserved)
    assert same is preserved and legacy.face_reference is None and legacy.proportions is None
    manual, _ = flow.resolve_edit("real-female",None,face_reference="legacy")
    assert manual.face_reference=="legacy" and manual.proportions is None
    other, _ = flow.resolve_edit("real-female",None,identity="ember-guard-v1")
    assert other.proportions is None and other.identity=="ember-guard-v1"
    old_identity = b'{"profile":"real-female","identity":"mist-wanderer-v1"}'
    preserved_id, same_id = flow.resolve_edit("real-female",old_identity)
    assert same_id is old_identity and preserved_id.face_reference is None
    custom = b'{"profile":"real-female","face_reference":"auto","proportions":{"version":"1.0","face":{"eye_width":0.2}}}'
    edited, _ = flow.resolve_edit("real-female",custom)
    assert edited.face_reference=="legacy" and edited.proportions.face=={"eye_width":0.2}
    selected,_ = studio.settings({"edit":{"profile":"real-female","face_reference":"auto"},"hardware":"AUTO"})
    original,_ = studio.settings({"edit":{"profile":"real-female"},"hardware":"AUTO"})
    assert selected["face_reference"] == REF and {"face_reference","proportions"}.isdisjoint(original)
    with pytest.raises(flow.EditInputError):
        flow.resolve_edit("real-male",None,face_reference="auto")


def fixture_pack(modules,tmp_path):
    *_,constants=modules
    marks=[]; rows=[]
    for i in range(290):
        point=[float(i),0.0,0.0]
        bounds=[1.,1.,1.] if i<280 else [0.,0.,0.]
        ident=f"anatomy_{i}"
        marks.append({"id":ident,"region":"face","side":"mid","anchor_kind":"artist_draft",
                      "xyz_mm":point,"delta_limit_mm":bounds})
        for axis,base,delta in zip("xyz",point,bounds):
            rows.append({"parameter_id":f"{ident}.{axis}","region":"face","side":"mid","axis":axis,
                         "default_mm":base,"min_mm":base-delta,"max_mm":base+delta,"editable":str(delta>0),
                         "anchor_kind":"artist_draft","source":constants.CSV_SOURCE})
    data={"schema_version":"1.0.0","profile_id":"XCE_ORIGINAL_FANTASY_WOMAN_001","status":constants.STATUS,
          "units":{"landmark":"mm","body":"mm","scene":"m"},"landmarks":marks,
          "facial_measurements":[{"id":f"m{i}","landmark_a":"anatomy_0","landmark_b":f"anatomy_{i}",
                                  "axes":["x"],"target_mm":i,"tolerance_mm":1} for i in range(1,30)],
          "body_measurements":[{"draft":i} for i in range(36)]}
    fout=io.StringIO();writer=DictWriter(fout,fieldnames=sorted(constants.CSV_FIELDS));writer.writeheader();writer.writerows(rows)
    j=tmp_path/"XCE_character_parameters(1).json";c=tmp_path/"XCE_face_landmark_parameters(1).csv"
    z=tmp_path/"private.zip"
    j.write_text(json.dumps(data),encoding="utf8")
    c.write_text(fout.getvalue(),encoding="utf8")
    with ZipFile(z,"w") as archive:
        archive.write(j,"Reference/XCE_character_parameters.json")
        archive.write(c,"Reference/XCE_face_landmark_parameters.csv")
        archive.writestr("Reference/not_executed.py", "raise RuntimeError('ZIP code is not trusted')")
    return constants,z,j,c


def test_private_pack_genuine_counts_and_no_extraction(modules,tmp_path):
    source,z,j,c=fixture_pack(modules,tmp_path)
    report=source.read_pack(z,j,c)
    assert (report["landmarks"],report["axis_rows"],report["editable_flags_not_controls"])==(290,870,840)
    assert report["derived_proposed_face_measurements"]==29 and report["body_targets_not_applied"]==36
    assert report["geometry_inputs_applied"]==report["external_downloads"]==0
    assert len(list(tmp_path.iterdir())) == 3


def test_private_pack_rejects_tampering_and_unsafe_paths(modules,tmp_path):
    source,z,j,c=fixture_pack(modules,tmp_path)
    tampered=c.read_bytes().replace(b"anatomy_0.x",b"anatomy_1.x",1)
    c.write_bytes(tampered)
    with pytest.raises(ValueError,match="byte-for-byte"):
        source.read_pack(z,j,c)
    with pytest.raises(ValueError):
        source.audit_tables(j.read_bytes(),tampered)
    with ZipFile(z,"a") as archive:
        archive.writestr("../ignore.py","raise RuntimeError('never execute')")
    with pytest.raises(ValueError,match="unsafe"):
        source.read_pack(z,j,c)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node not installed")
def test_browser_auto_save_and_old_import(modules):
    _,_, cfg,_=modules
    s=r"""
const {readFileSync}=require('node:fs'),a=require('node:assert/strict'),vm=require('node:vm');
const html=readFileSync('studio/study41.html','utf8');
const src=html.split('<script>').at(-1).split('</script>')[0].split('\ntranslate();')[0]
 .replace('/*FACE_REFERENCE_SETTINGS*/null',process.argv[1]);
const els=new Map();
function el(id){if(!els.has(id))els.set(id,{value:'',dataset:{},getContext(){},replaceChildren(){},append(){}});return els.get(id)}
const c=vm.createContext({document:{getElementById:el,createElement:()=>({append(){}})},
window:{location:{protocol:'file:'}},clearInterval(){}});
const run=source=>vm.runInContext(source,c);run(src);
a.equal(run("freshSettings({profile:'real-female'},'real-female').face_reference"),'auto');
a.equal(run("parseEdit({profile:'real-female'},'real-female').face_reference"),undefined);
const made=JSON.parse(run("JSON.stringify(persistentSettings({profile:'real-female',face_reference:'auto'}))"));
a.equal(made.face_reference,'female-face-ref-01');a.equal(made.proportions.face.eye_spacing,-.75);
a.equal(run("persistentSettings({profile:'real-female',face_reference:'auto',identity:'jade-scholar-v1'}).proportions"),undefined);
a.throws(()=>run("parseEdit({profile:'real-male',face_reference:'auto'},'real-male')"));
a.throws(()=>run("parseEdit({profile:'real-female',proportions:{version:'1.0',face:{eye_width:2}}},'real-female')"));
const customSetup="name='real-female'; edit=parseEdit({profile:name,proportions:{version:'1.0',face:{nasal_tip_projection:.25},body:{waist_width:-.35}}},name)";
for(const next of ['legacy','identity']){
 run(customSetup);
 el('faceReference').value='female-face-ref-01';
 el('faceReference').onchange();
 a.equal(run('edit.proportions.face.nasal_tip_projection'),.25);
 if(next==='legacy'){
  el('faceReference').value='legacy';el('faceReference').onchange();
 }else{
  el('identityPreset').value='mist-wanderer-v1';el('identityPreset').onchange();
 }
 a.equal(run('edit.proportions.face.nasal_tip_projection'),.25);
 a.equal(run('edit.proportions.body.waist_width'),-.35);
}
// An exact saved copy from the actual bundled choice is not a custom override.
run("name='real-female'; edit=persistentSettings({profile:name,face_reference:'auto'})");
el('faceReference').value='legacy';el('faceReference').onchange();
a.equal(run('edit.proportions'),undefined);
a.equal(run('edit.face_reference'),'legacy');

"""
    bundled, _=cfg.spec()
    subprocess.run(["node","-e",s,json.dumps(bundled)],cwd=ROOT,check=True,timeout=10)
