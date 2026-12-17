import importlib
import json
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def jobs(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "distribution"))
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("studio_jobs42")


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"edit": {"profile": "female"}, "hardware": "AUTO"},
        {"edit": {"profile": "male", "build": 1.5}, "hardware": "AUTO"},
        {"edit": {"profile": "male", "paths": ["x"]}, "hardware": "AUTO"},
        {"edit": {"profile": "creature", "build": 1.02}, "hardware": "AUTO"},
        {"edit": {"profile": "male"}, "hardware": "unknown"},
    ],
)
def test_studio_validates_presets(jobs, payload):
    with pytest.raises(ValueError):
        jobs.settings(payload)


def test_studio_preserves_each_variant(jobs, tmp_path):
    first, hw = jobs.settings({"edit": {"profile": "male", "build": 1.0}, "hardware": "AUTO"})
    second, _ = jobs.settings({"edit": {"profile": "male", "build": 1.08}, "hardware": "AUTO"})
    one, two = (jobs.StudioJob(tmp_path, preset, hw) for preset in (first, second))
    prior = one.input.read_bytes()
    assert one.id != two.id and one.cache != two.cache
    assert one.input != two.input and one.input.read_bytes() == prior
    assert jobs.StudioJob(tmp_path, first, hw).id == one.id

@pytest.mark.parametrize("bones", [20, 56, 64, 96, 128, 192, 256])
def test_studio_accepts_integer_rig_tiers(jobs, bones):
    edit, _ = jobs.settings({"edit": {"profile": "real-female", "rig_bones": bones}, "hardware": "AUTO"})
    assert edit["rig_bones"] == bones


@pytest.mark.parametrize("profile,bones", [
    ("creature", 20), ("creature", 56), ("male", None), ("male", True),
    ("male", "56"), ("male", 56.0), ("male", 21), ("male", 257),
])
def test_studio_rejects_invalid_rig_requests(jobs, profile, bones):
    with pytest.raises(ValueError):
        jobs.settings({"edit": {"profile": profile, "rig_bones": bones}, "hardware": "AUTO"})


def test_omitting_rig_preserves_previous_job_parameters(jobs, tmp_path):
    prior = {"profile": "real-male", "motion_from": None, "anatomy": 0, "wind": 1,
             "arm": 1, "build": 1, "hair_length": 1, "color": ""}
    default, hw = jobs.settings({"edit": {"profile": "real-male"}, "hardware": "AUTO"})
    explicit, _ = jobs.settings({"edit": {"profile": "real-male", "rig_bones": 56}, "hardware": "AUTO"})
    assert json.dumps(default, sort_keys=True) == json.dumps(prior, sort_keys=True)
    before = jobs.StudioJob(tmp_path, prior, hw)
    assert jobs.StudioJob(tmp_path, default, hw).id == before.id
    assert jobs.StudioJob(tmp_path, explicit, hw).id != before.id


def test_ready_rig_count_is_read_from_actual_glb_skin(jobs, tmp_path):
    doc = {"skins": [{"joints": [1, 0]}], "nodes": [{"name": "A"}, {"name": "B"}]}
    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    glb = tmp_path / "master.glb"
    glb.write_bytes(struct.pack("<4sIIII", b"glTF", 2, 20 + len(body), len(body), 0x4E4F534A) + body)
    assert jobs.checked_rig_count(glb, {"A": [], "B": []}) == 2
    with pytest.raises(ValueError):
        jobs.checked_rig_count(glb, {"A": [], "C": []})


@pytest.mark.skipif(not shutil.which("node"), reason="Node is only required for the optional UI test")
def test_studio_rig_control_and_verified_result(jobs):
    from premium41.master import RIG_BONE_TIERS

    program = r"""
const {readFileSync} = require('fs');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const html = readFileSync('studio/study41.html', 'utf8');
assert.deepEqual([...html.match(/<select id="rigBones"[\s\S]*?<\/select>/)[0].matchAll(/<option value="(\d+)"/g)].map(m=>+m[1]),
  JSON.parse(process.argv[1]));
const script = html.split('<script>').at(-1).split('</script>')[0].split('\ntranslate();')[0];
const elements = new Map();
function element(id) {
  if(!elements.has(id)) elements.set(id, {value:'', dataset:{}, getContext(){}, replaceChildren(){}, append(){}});
  return elements.get(id);
}
const context = vm.createContext({
  document:{getElementById:element, createElement:()=>({append(){}})},
  window:{location:{protocol:'file:'}}, clearInterval(){},
});
const run = code => vm.runInContext(code, context);
run(script);
run("name='real-female'; edit={profile:name,wind:1,arm:1,build:1,hair_length:1}; controls()");
assert.equal(element('rigControl').hidden, false);
assert.equal(element('rigBones').value, '20');
assert.equal(run("Object.hasOwn(edit,'rig_bones')"), false);
element('rigBones').value = '56';
element('rigBones').onchange();
assert.equal(run('edit.rig_bones'), 56);
element('undo').onclick();
assert.equal(run("Object.hasOwn(edit,'rig_bones')"), false);
element('rigBones').value = '256';
element('rigBones').onchange();
assert.equal(run('edit.rig_bones'), 256);
element('rigBones').value = '20';
element('rigBones').onchange();
assert.equal(run("Object.hasOwn(edit,'rig_bones')"), false);
run("name='creature'; edit={profile:name,wind:1}; controls()");
assert.equal(element('rigControl').hidden, true);
assert.equal(element('rigBones').disabled, true);
element('rigBones').value = '256';
element('rigBones').onchange();
assert.equal(run("Object.hasOwn(edit,'rig_bones')"), false);
run("showBuild({enabled:true,job:{state:'ready',directory:'a'.repeat(64)+'/',rig_bones:7}})");
assert.match(element('builtRigBones').textContent, /^7 /);
"""
    subprocess.run([shutil.which("node"), "-e", program, json.dumps(RIG_BONE_TIERS)],
                   cwd=ROOT, check=True, timeout=10)
