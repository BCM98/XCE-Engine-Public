"""Check the production rig-tier input and receipt contract, without rendering."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

from flow_g02 import EditInputError, make_parser, resolve_edit
from premium41.master import Edit, Master, RIG_BONE_TIERS, RECIPE


class RigBoneConfigTest(unittest.TestCase):
    def test_all_exact_tiers_round_trip(self):
        self.assertEqual(RIG_BONE_TIERS, (20, 56, 64, 96, 128, 192, 256))
        for n in RIG_BONE_TIERS:
            with self.subTest(n=n):
                raw = json.dumps({"profile": "male", "rig_bones": n}).encode()
                edit, same = resolve_edit("male", raw, n)
                self.assertEqual(edit.rig_bones, n)
                self.assertEqual(edit.receipt()["rig_bones"], n)
                self.assertIs(same, raw)

    def test_invalid_or_creature_tiers_rejected(self):
        for n in (7, 55, 257, 56.0, "56", True):
            with self.subTest(n=n), self.assertRaises(ValueError):
                Edit.model_validate({"profile": "male", "rig_bones": n})
        for n in RIG_BONE_TIERS:
            with self.subTest(n=n), self.assertRaises(EditInputError):
                resolve_edit("creature", None, n)

    def test_omitted_tier_preserves_legacy_receipt(self):
        for profile in ("male", "real-male", "creature"):
            edit, raw = resolve_edit(profile, None)
            self.assertIsNone(raw)
            self.assertIsNone(edit.rig_bones)
            self.assertNotIn("rig_bones", edit.receipt())
            self.assertNotIn("rig_bones", json.loads(edit.model_dump_json()))
        explicit_null = Edit.model_validate_json('{"profile":"male","rig_bones":null}')
        self.assertNotIn("rig_bones", explicit_null.receipt())

    def test_cli_tier_merges_edit_file_and_rejects_conflict(self):
        parser = make_parser()
        args = parser.parse_args(["real-male", "/work", "--rig-bones", "56", "--delivery", "3d"])
        self.assertEqual(args.rig_bones, 56)
        edit, resolved = resolve_edit(args.profile, b'{"profile":"real-male","arm":1.02}', args.rig_bones)
        self.assertEqual((edit.arm, edit.rig_bones), (1.02, 56))
        self.assertEqual(json.loads(resolved)["rig_bones"], 56)
        with self.assertRaisesRegex(EditInputError, "must match"):
            resolve_edit(args.profile, b'{"profile":"real-male","rig_bones":64}', args.rig_bones)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["real-male", "/work", "--rig-bones", "57", "--delivery", "3d"])

    def test_master_rejects_wrong_number_of_bones(self):
        data = {
            "version": "4.1-study.1", "character_id": "male", "formula": RECIPE["id"],
            "key": "a"*64, "source": {"mode": RECIPE["profiles"]["male"]["mode"], "approved": False},
            "parameters": {"profile": "male", "rig_bones": 56},
            "dna": {}, "plan": {"count": 1}, "geometry": {"mock": True},
            "skeleton": {str(i): [None, [0, 0, 0]] for i in range(56)}, "sockets": {},
            "physics": {}, "motion": ["Idle"], "render": {"views": [{"file": "view-000.png", "angle": 0}]},
            "glb": "a"*64, "art": "ART_REVIEW_REQUIRED",
        }
        self.assertEqual(len(Master.model_validate(data).skeleton), 56)
        data["skeleton"].pop("55")
        with self.assertRaisesRegex(ValueError, "skeleton size does not match"):
            Master.model_validate(data)
        data["parameters"].pop("rig_bones")
        self.assertNotIn("rig_bones", json.loads(Master.model_validate(data).model_dump_json())["parameters"])


if __name__ == "__main__":
    unittest.main()
