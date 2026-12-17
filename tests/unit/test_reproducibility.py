import hashlib
import json

import pytest

from xce.reproducibility import Acceptance, GATES, Recipe, main, recipe_sha256, validate


def make_records(root, operation="locomotion"):
    root.mkdir()
    recipe = Recipe(kind="xce.recipe", version="1.0", operation=operation,
                    revision="test.1", parameters={"profile": "male", "rig_bones": 56})
    source = root / "check.json"
    source.write_text('{"test_fixture":true}\n', encoding="utf-8")
    report = Acceptance(
        kind="xce.acceptance", version="1.0", operation=operation,
        recipe_sha256=recipe_sha256(recipe), build="test-build", platform="Linux-x86_64",
        tools={"godot": "4.7.2"}, artifacts={"check": hashlib.sha256(source.read_bytes()).hexdigest()},
        checks={gate: {"status": "PASS", "evidence": ["check"]} for gate in GATES[operation]},
    )
    return recipe, report, {"check": "check.json"}


def test_fingerprint_independent_of_workspace_and_order(tmp_path):
    a, ar, am = make_records(tmp_path / "account-a")
    b, br, bm = make_records(tmp_path / "account-b")
    reordered = b.model_copy(update={"parameters": {"rig_bones": 56, "profile": "male"}})
    assert recipe_sha256(a) == recipe_sha256(reordered)
    assert validate(a, ar, tmp_path / "account-a", am)["recorded_required_gates_pass"]
    assert validate(b, br, tmp_path / "account-b", bm)["recorded_required_gates_pass"]


def test_incomplete_gate_not_a_pass(tmp_path, capsys):
    root = tmp_path / "sample"
    recipe, report, local = make_records(root)
    payload = report.model_dump()
    payload["checks"]["stance-slip"] = {"status": "NOT_RUN", "reason": "no sample evidence"}
    for name, data in [("recipe", recipe.model_dump()), ("report", payload), ("map", local)]:
        (root / name).write_text(json.dumps(data))
    args = ["verify", str(root / "recipe"), str(root / "report"), str(root), str(root / "map")]
    assert main(args) == 3
    result = json.loads(capsys.readouterr().out)
    assert result["record_valid"] and not result["recorded_required_gates_pass"]
    del payload["checks"]["stance-slip"]
    with pytest.raises(ValueError, match="missing a required gate"):
        Acceptance.model_validate(payload)


def test_changed_recipe_tamper_and_paths_fail_closed(tmp_path):
    root = tmp_path / "sample"
    recipe, report, local = make_records(root, "cutout-2d")
    different = recipe.model_copy(update={"revision": "test.2"})
    with pytest.raises(ValueError, match="does not match"):
        validate(different, report, root, local)
    for name in ("../outside", "C:secret", "a/../b", "a\\outside", "/tmp/a"):
        with pytest.raises(ValueError, match="safe relative"):
            validate(recipe, report, root, {"check": name})
    (root / "check.json").write_text("modified evidence")
    with pytest.raises(ValueError, match="digest mismatch"):
        validate(recipe, report, root, local)


def test_real_cutout_cli_in_two_fresh_stores(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    import PIL
    from PIL import Image, ImageDraw

    def cli(*args):
        output = subprocess.check_output([sys.executable, "-m", "xce.cli", *map(str, args)])
        return json.loads(output)

    source = tmp_path / "synthetic.png"
    im = Image.new("RGB", (96, 72), "#00D050")
    ImageDraw.Draw(im).ellipse((24, 12, 72, 59), fill="#8030C0")
    im.save(source)
    recipe = Recipe(kind="xce.recipe", version="1.0", operation="cutout-2d",
                    revision="matte.1.1.0", parameters={"key": "#00D050"},
                    inputs={"source": {"sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                                       "license": "CC0-1.0"}})
    outputs = []
    for account in ("team-a", "team-b"):
        result = cli("--root", tmp_path / account, "cutout", source,
                     "--license", "CC0-1.0", "--origin", "synthetic-test-fixture", "--key", "#00D050")
        exported = Path(result["directory"])
        manifest = cli("verify", exported)
        assert manifest["qa"]["technical"] == "TECH_PASS"
        assert manifest["inputs"][0]["sha256"] == recipe.inputs["source"].sha256
        assert manifest["inputs"][0]["license"] == "CC0-1.0"
        with Image.open(exported / "rgba.png") as image:
            assert image.size == (96, 72)
            assert image.getpixel((0, 0))[3] == 0 and image.getpixel((48, 35))[3] == 255
        outputs.append((exported, manifest["files"]["rgba.png"]))
    assert not outputs[0][0].samefile(outputs[1][0])
    assert outputs[0][1] == outputs[1][1]
    for output, digest in outputs:
        report = Acceptance(
            kind="xce.acceptance", version="1.0", operation="cutout-2d",
            recipe_sha256=recipe_sha256(recipe), build="fixture", platform=sys.platform,
            tools={"Pillow": PIL.__version__}, artifacts={"image": digest},
            checks={gate: {"status": "PASS", "evidence": ["image"]} for gate in GATES["cutout-2d"]},
        )
        assert validate(recipe, report, output, {"image": "rgba.png"})["recorded_required_gates_pass"]
