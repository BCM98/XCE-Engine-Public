import json
from pathlib import Path
import sys
import unittest

from xce.toolchain_catalog import TOOLS, catalog_report, plan, normalize_selection

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "distribution"))
from vendor_bootstrap import PINS


def vendor_row(tool):
    return {k: PINS[tool][k] for k in ("file", "url", "bytes", "sha256")}


def offer_for(target):
    lock = json.loads((ROOT / "distribution/public43/locks" / (target + ".json")).read_bytes())
    files = [x for x in lock["wheels"] if x["profile"] == "3D FACTORY"]
    if target == "Windows-x64":
        files.append(vendor_row("godot"))
    return {"plan": "existing-token-must-not-leak", "files": files, "godot_manual": target.startswith("macOS")}


class ToolchainCatalogTest(unittest.TestCase):
    def test_public_23_exact_registry_and_anatomy_is_not_an_installed_extension(self):
        rows = catalog_report()["rows"]
        self.assertEqual(len(rows), 23)
        self.assertEqual(len({r["id"] for r in rows}), 23)
        self.assertEqual(len({r["url"] for r in rows}), 23)
        r = rows[0]
        self.assertEqual(r["id"], "mpfb2")
        self.assertFalse(r["installed"])
        self.assertIn("CC0", r["related_capability"])
        self.assertEqual({r.flow for r in TOOLS}, {"geometry", "material", "review-export"})

    def test_alias_dedup_and_exclusive_body_defaults(self):
        report = plan(["OpenCV", "CV2", "opencv-contrib-python", "MPFB", "MakeHuman", "gltf Transform", "meshopt", "meshoptimizer"])
        self.assertEqual(report["ignored_alternatives"], ["makehuman"])
        self.assertEqual(report["selected"], ["mpfb2", "opencv", "gltf-transform", "meshoptimizer"])
        self.assertEqual(report["manual_pending"], ["mpfb2", "gltf-transform", "meshoptimizer"])
        self.assertEqual(normalize_selection(), ("opencv",))
        self.assertEqual(plan([])["routes"], [])
        self.assertEqual(report["download_bytes"], 0)

    def test_exact_profile_descriptors_and_no_duplicate_existing_download(self):
        for target in ("Windows-x64", "macOS-arm64", "macOS-x64"):
            with self.subTest(target=target):
                offer = offer_for(target)
                offer["files"].append(offer["files"][0])  # route alias, not another download
                p = plan(["opencv", "cv2"], target, offer)
                self.assertEqual(p["selected"], ["opencv"])
                self.assertTrue(p["single_existing_grant"])
                n = 6 if target == "Windows-x64" else 5
                self.assertEqual(len(p["routes"][0]["files"]), n)
                self.assertEqual(p["download_bytes"], sum(x["bytes"] for x in offer["files"][:n]))
                self.assertEqual(p["routes"][0]["godot_manual"], target != "Windows-x64")
                self.assertNotIn(offer["plan"], str(p))
                self.assertEqual(plan(["opencv"], target, offer, installed={"opencv": "present"})["routes"], [])

    def test_blender_is_only_explicit_and_current_backend_has_two_grants(self):
        addon = {"plan": "tool-ticket", "files": [vendor_row("blender")]}
        target = "Windows-x64"
        self.assertEqual([x["id"] for x in plan(None, target, offer_for(target), blender_offer=addon)["routes"]], ["factory"])
        both = plan(["opencv", "blender"], target, offer_for(target), blender_offer=addon)
        self.assertFalse(both["single_existing_grant"])
        self.assertEqual([x["id"] for x in both["routes"]], ["factory", "blender-authoring"])
        self.assertEqual(both["routes"][1]["files"], [vendor_row("blender")])

    def test_source_and_manual_capabilities_never_create_transfer(self):
        p = plan(["opencv", "MediaPipe", "Open3D", "MeshLab"], "source")
        self.assertTrue(p["no_download_started"])
        self.assertFalse(p["routes"][0]["compatible"])
        self.assertEqual(p["download_bytes"], 0)
        self.assertEqual(p["manual_pending"], ["meshlab", "open3d", "mediapipe"])
        self.assertEqual(plan(["mpfb2"], installed={"mpfb2": {"state": "present"}})["manual_pending"], [])

    def test_unknown_platform_source_and_conflicts_are_not_relayed(self):
        with self.assertRaises(ValueError):
            plan(["arbitrary module"])
        with self.assertRaises(ValueError):
            plan(["opencv"], "linux", offer_for("Windows-x64"))
        o = offer_for("Windows-x64")
        o["files"].append({**o["files"][0], "sha256": "0"*64})
        with self.assertRaisesRegex(ValueError, "Conflicting pin"):
            plan(["opencv"], "Windows-x64", o)
        with self.assertRaises(ValueError):
            plan(["opencv"], "macOS-arm64", {"plan": True, "files": [vendor_row("godot")]})
        with self.assertRaises(ValueError):
            plan(["opencv"], "Windows-x64", {"plan": True, "files": [vendor_row("blender")]})


if __name__ == "__main__":
    unittest.main()


def test_combined_factory_and_optional_blender_have_one_provider_grant():
    target="Windows-x64"
    base=offer_for(target)
    combined={**base,"blender_requested":True,
              "files":[*base["files"],vendor_row("blender")]}
    merged=plan(["OpenCV","cv2","Blender"],target,combined,blender_offer=combined)
    assert merged["single_existing_grant"] and len(merged["routes"])==1
    assert merged["routes"][0]["plan_args"] == {"include_blender":True}
    assert len(merged["routes"][0]["files"])==7
    assert merged["download_bytes"]==sum(i["bytes"] for i in combined["files"])
    import pytest
    with pytest.raises(ValueError,match="not named"):
        plan(["OpenCV"],target,combined)
