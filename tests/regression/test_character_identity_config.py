"""Character preset input, cache and Studio integration."""
import importlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = ("jade-scholar-v1", "ember-guard-v1", "mist-wanderer-v1")


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "distribution"))
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("studio_jobs42"), importlib.import_module("flow_g02")


def test_cli_identity_and_legacy_serialization(modules):
    _, flow = modules
    assert flow.IDENTITY_PRESETS == EXPECTED
    for profile in ("real-female", "real-male"):
        for identity in EXPECTED:
            parsed = flow.make_parser().parse_args([
                profile, "work", "--identity", identity, "--rig-bones", "56", "--delivery", "3d",
            ])
            edit, raw = flow.resolve_edit(profile, None, parsed.rig_bones, identity=parsed.identity)
            assert (edit.identity, edit.rig_bones) == (identity, 56)
            assert json.loads(raw)["identity"] == identity
    legacy = b'{"profile":"real-female"}'
    edit, raw = flow.resolve_edit("real-female", legacy)
    assert raw is legacy and "identity" not in edit.receipt()
    same = b'{"profile":"real-female","identity":null}'
    edit, raw = flow.resolve_edit("real-female", same)
    assert raw is same and "identity" not in edit.receipt()


def test_invalid_identity_fails_before_factory(modules):
    _, flow = modules
    with pytest.raises(flow.EditInputError, match="supported identity"):
        flow.resolve_edit("creature", None, identity=EXPECTED[0])
    with pytest.raises(flow.EditInputError, match="must match"):
        flow.resolve_edit("real-male", b'{"profile":"real-male","identity":"jade-scholar-v1"}',
                          identity=EXPECTED[1])
    for invalid in ("jade-scholar-v2", True, 10, {"v": 1}):
        with pytest.raises(flow.EditInputError):
            flow.resolve_edit("real-male", json.dumps({"profile": "real-male", "identity": invalid}))


def test_studio_has_distinct_job_ids_and_rejects_non_adults(modules, tmp_path):
    jobs, _ = modules
    selectors = [None, *EXPECTED]
    def job(identity):
        data, hardware = jobs.settings({"edit": {"profile": "real-female", "identity": identity},
                                        "hardware": "AUTO"})
        assert ("identity" in data) == (identity is not None)
        return jobs.StudioJob(tmp_path, data, hardware)
    built = [job(x) for x in selectors]
    assert len({j.id for j in built}) == len({j.cache for j in built}) == 4
    assert [json.loads(j.input.read_bytes()).get("identity") for j in built] == selectors
    assert job(EXPECTED[1]).id == built[2].id
    with pytest.raises(ValueError):
        jobs.settings({"edit": {"profile": "male", "identity": EXPECTED[0]}, "hardware": "AUTO"})


@pytest.mark.skipif(shutil.which("node") is None, reason="Node not installed")
def test_studio_identity_roundtrip_and_ui():
    program = r"""
const {readFileSync} = require('fs');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const html = readFileSync('studio/study41.html', 'utf8');
const ids=JSON.parse(process.argv[1]);
assert.deepEqual([...html.match(/<select id="identityPreset"[\s\S]*?<\/select>/)[0].matchAll(/<option value="([^"]*)"/g)].map(x=>x[1]),['',...ids]);
const locales=JSON.parse(readFileSync('distribution/locales43.json'));
for(const d of Object.values(locales))for(const key of ['Heading','Default','Jade','Ember','Mist','Hint'])assert(d['studio.identity'+key]);
const script=html.split('<script>').at(-1).split('</script>')[0].split('\ntranslate();')[0];
const elements=new Map();
function element(id){
 if(!elements.has(id))elements.set(id,{value:'',dataset:{},getContext(){},replaceChildren(){},append(){}});
 return elements.get(id);
}
const ctx=vm.createContext({document:{getElementById:element,createElement:()=>({append(){}})},window:{location:{protocol:'file:'}},clearInterval(){}});
const run=code=>vm.runInContext(code,ctx);
run(script);
run("name='real-female';edit={profile:name,...editDefaults};controls()");
assert.equal(element('identityControl').hidden,false);
assert.equal(element('identityPreset').value,'');
element('identityPreset').value=ids[0];
element('identityPreset').onchange();
assert.equal(run('edit.identity'),ids[0]);
element('undo').onclick();
assert.equal(run('edit.identity'),undefined);
element('redo').onclick();
assert.equal(run('edit.identity'),ids[0]);
assert.equal(run("parseEdit({profile:'real-male',identity:'ember-guard-v1'},'real-male').identity"),ids[1]);
assert.throws(()=>run("parseEdit({profile:'real-male',identity:'ember-guard-v2'},'real-male')"));
run("name='creature';edit={profile:name,...editDefaults};controls()");
assert.equal(element('identityControl').hidden,true);
assert.equal(element('identityPreset').disabled,true);
assert.throws(()=>run("parseEdit({profile:'creature',identity:'jade-scholar-v1'},'creature')"));
"""
    subprocess.run(["node", "-e", program, json.dumps(EXPECTED)], cwd=ROOT, check=True, timeout=10)
