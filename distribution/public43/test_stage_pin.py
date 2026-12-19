"""Offline source-input parity, not installer verification."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import stage
from xce.catalog import catalog


class StagePinContract(unittest.TestCase):
    def test_formula_registry_classifies_bundled_face_reference_as_data(self):
        row = next(item for item in catalog(stage.SOURCE)["entries"] if item["id"] == "female-face-ref-01")
        self.assertEqual((row["kind"], row["status"], row["version"]), ("data", "DATA_ONLY", "1.0"))
        self.assertNotIn("entry", row)

    def test_stage_gate_pins_real_tracked_content_and_not_recipe_or_scratch(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            def git(*args):
                return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.PIPE, text=True).strip()
            def commit():
                git("add", "--all")
                git("-c", "user.name=XCE QA", "-c", "user.email=xce-qa@example.invalid",
                    "commit", "--quiet", "-m", "fixture")
            runtime = root / "src" / "fixture.py"
            runtime.parent.mkdir()
            runtime.write_text("safe\n")
            recipe = root / "distribution" / "public43" / "stage.py"
            recipe.parent.mkdir(parents=True)
            recipe.write_text("separate packaging recipe\n")
            git("init", "--quiet")
            commit()
            first = git("rev-parse", "HEAD")
            tree = git("rev-parse", "HEAD^{tree}")
            expected = {"src/fixture.py": git("rev-parse", "HEAD:src/fixture.py")}
            expected_pin = hashlib.sha256(json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            with patch.object(stage, "SOURCE", root), patch.object(stage, "INPUT_PIN", expected_pin):
                self.assertEqual(stage.input_inventory(), expected)
                self.assertEqual(stage.source_gate(tree)["state"], "PASS")
                self.assertFalse(stage.source_gate(tree)["installer_built"])
                self.assertEqual(stage.source_gate()["tree"], tree)
                (root / "local-note.txt").write_text("not tracked; neither stage builds nor pin includes this")
                self.assertEqual(stage.source_gate()["actual"], expected_pin)
                (root / "local-note.txt").unlink()
                recipe.write_text("changed recipe only\n")
                commit()
                self.assertEqual(stage.source_gate()["state"], "PASS")
                runtime.write_text("real changed runtime\n")
                commit()
                self.assertEqual(stage.source_gate()["state"], "INPUT_PIN_MISMATCH")
                self.assertEqual(stage.source_gate(first)["state"], "PASS")
                with self.assertRaises(ValueError):
                    stage.source_gate("HEAD~1")

if __name__ == "__main__":
    unittest.main()
