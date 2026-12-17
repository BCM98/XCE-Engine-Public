"""Geometry reuse regressions on the real Factory/digest path (no network)."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_plan_and_driver_keys_do_not_change_geometry(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    from flow_g02 import production_keys

    geometry = {"edit": {"profile":"male", "rig_bones":56}, "input_sha256":"a" * 64}
    base = {"plan": {"count":1, "size":128}, "renderer": {"GL_RENDERER":"base"}}
    old, render = production_keys(geometry, base)
    count, count_render = production_keys(geometry, {**base, "plan":{"count":2, "size":128}})
    size, size_render = production_keys(geometry, {**base, "plan":{"count":1, "size":192}})
    driver, driver_render = production_keys(geometry, {**base, "renderer":{"GL_RENDERER":"other"}})
    assert old == count == size == driver
    assert len({render, count_render, size_render, driver_render}) == 4
    altered = {**geometry, "edit":{"profile":"male", "rig_bones":56, "animation":{"version":"1.0"}}}
    anim, anim_render = production_keys(altered, base)
    assert anim != old and anim_render != render
    changed, changed_render = production_keys({**geometry, "input_sha256":"b" * 64}, base)
    assert changed != old and changed_render != render


@pytest.fixture
def factory(tmp_path):
    for module in ("numpy", "cv2", "scipy", "moderngl"):
        pytest.importorskip(module)
    godot = os.environ.get("XCE_GODOT_PATH") or shutil.which("godot")
    if not godot:
        pytest.skip("Godot dependency missing")
    env = {**os.environ, "XCE_GODOT_PATH": str(Path(godot).resolve()),
           "PYTHONPATH": os.pathsep.join(filter(None, (str(ROOT/"src"), os.environ.get("PYTHONPATH")))),
           "PYTHONDONTWRITEBYTECODE":"1"}
    cache = tmp_path/"cache"

    def run(*opts, good=True):
        command = [sys.executable, "-B", "-m", "xce.cli", "produce", "male", str(cache), *opts]
        proc = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        if not good:
            assert proc.returncode == 2 and not proc.stdout, (proc.stdout, proc.stderr)
            return json.loads(proc.stderr.splitlines()[-1])
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        return json.loads(proc.stdout)

    def geometry_entry():
        rows = map(json.loads, (cache/"events.jsonl").read_text(encoding="utf-8").splitlines())
        keys = [row["key"] for row in rows if row["node"] == "geometry"
                and row["state"] in ("EXECUTED", "CACHED", "REBUILT")]
        return cache/keys[-1]

    return run, geometry_entry


def test_reuse_geometry_across_plan_and_guard_import(factory, tmp_path):
    run, geometry_entry = factory
    standard = ["--delivery", "3d", "--rig-bones", "56"]
    base = run(*standard, "--count", "1", "--size", "128")
    assert base["steps"] == {"master":"EXECUTED", "handoff":"EXECUTED"}
    assert base["geometry_cache"] == "EXECUTED"
    entry = geometry_entry()
    assert (entry/"data"/"geometry"/"master.glb").is_file()

    for count, size in ((2, 128), (1, 192)):
        rendered = run(*standard, "--count", str(count), "--size", str(size))
        assert rendered["geometry_cache"] == "CACHED"
        assert rendered["steps"] == {"master":"EXECUTED", "handoff":"EXECUTED"}
        assert rendered["glb"] == base["glb"] and rendered["geometry_inventory"] == base["geometry_inventory"]
        assert rendered["inventory"] != base["inventory"]
        assert geometry_entry() == entry
        warm = run(*standard, "--count", str(count), "--size", str(size))
        assert warm["steps"] == {"master":"CACHED", "handoff":"CACHED"}
        assert warm["inventory"] == rendered["inventory"]

    # Byte drift without a corresponding receipt triggers recovery, not silent reuse.
    glb = entry/"data"/"geometry"/"master.glb"
    glb.write_bytes(b"corrupted private test cache only")
    recovered = run(*standard, "--count", "1", "--size", "128")
    assert recovered["geometry_cache"] == "REBUILT"
    assert recovered["glb"] == base["glb"] and glb.is_file()
    assert any(p.is_dir() for p in entry.parent.glob(".rejected-*"))

    # Even a well-formed, re-sealed different tier may not be consumed for this edit.
    other = run("--delivery", "3d", "--rig-bones", "64", "--count", "1", "--size", "128")
    other_entry = geometry_entry()
    assert other["geometry_cache"] == "EXECUTED" and other_entry != entry
    data = entry/"data"/"geometry"
    shutil.rmtree(data)
    shutil.copytree(other_entry/"data"/"geometry", data)
    incoming = json.loads((other_entry/"receipt.json").read_bytes())
    incoming["key"] = entry.name
    (entry/"receipt.json").write_text(json.dumps(incoming), encoding="utf-8")
    failure = run(*standard, "--count", "2", "--size", "192", good=False)
    assert failure["stage"] == "master"


def test_animation_preset_invalidates_geometry_and_fresh_isolates(factory, tmp_path):
    run, geometry_entry = factory
    params = ("--delivery", "3d", "--rig-bones", "56", "--count", "1", "--size", "128")
    first = run(*params)
    baseline_key = geometry_entry()
    preset = tmp_path/"walk.json"
    preset.write_text('{"version":"1.0","walk":{"stance_ratio":0.65}}', encoding="utf-8")
    baked = run(*params, "--animation-preset", str(preset))
    assert baked["geometry_cache"] == "EXECUTED" and geometry_entry() != baseline_key
    assert baked["glb"] != first["glb"] and baked["geometry_inventory"] != first["geometry_inventory"]
    assert baked["animation"]["walk"]["stance_ratio"] == 0.65
    fresh = run(*params, "--fresh")
    assert fresh["geometry_cache"] == "EXECUTED"
    assert fresh["master"] != first["master"] and fresh["glb"] == first["glb"]
