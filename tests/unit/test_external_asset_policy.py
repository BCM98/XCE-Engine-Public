from copy import deepcopy
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xce.external_asset_policy import PROVIDERS, verify_local_asset

BASES = {
    "poly-haven": ("wood_test", "https://polyhaven.com/a/wood_test"),
    "ambientcg": ("Fabric030", "https://ambientcg.com/a/Fabric030"),
    "cgbookcase": ("fabric-01", "https://www.cgbookcase.com/textures/fabric-01"),
    "sharetextures": ("fabric-1", "https://www.sharetextures.com/textures/fabric/fabric-1"),
}


class AssetPolicyTests(unittest.TestCase):
    def setUp(self):
        box = TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.root = Path(box.name).resolve()
        self.data = b"\x89PNG\r\n\x1a\nnot decoded by this byte-only check"
        (self.root / "fabric.png").write_bytes(self.data)

    def manifest(self, provider="poly-haven"):
        asset_id, source = BASES[provider]
        p = PROVIDERS[provider]
        return {"schema":"xce.external-asset/1", "provider":provider, "asset_id":asset_id, "source_page":source,
                "license_url":p["license_url"], "license_id":p["license_id"], "checked_on":"2026-12-19",
                "access":"public-manual-download", "rights_reviewed":True, "files":[
                    {"filename":"fabric.png", "bytes":len(self.data), "sha256":hashlib.sha256(self.data).hexdigest(),
                     "role":"base-color", "color_space":"sRGB"}]}

    def test_all_four_are_local_only_and_reports_do_not_claim_origin(self):
        for provider in BASES:
            with self.subTest(provider=provider):
                receipt = verify_local_asset(self.root, self.manifest(provider))
                self.assertEqual("VERIFIED_DECLARED_BYTES", receipt["status"])
                self.assertFalse(receipt["automated_download"])
                self.assertEqual("NOT_RUN", receipt["origin_authentication"])
                self.assertEqual("NOT_RUN", receipt["image_decode"])

    def test_sharetextures_no_redistribution_and_no_bare_cc0_override(self):
        m = self.manifest("sharetextures")
        with self.assertRaisesRegex(ValueError, "redistribution"):
            verify_local_asset(self.root, m, redistribute=True)
        m["license_id"] = "CC0-1.0"
        with self.assertRaises(ValueError):
            verify_local_asset(self.root, m)

    def test_unsafe_page_byte_count_hash_file_type_and_rights_fail_closed(self):
        m = self.manifest()
        for bad in [dict(source_page="https://polyhaven.com@elsewhere.example/a/wood_test"),
                    dict(source_page="https://polyhaven.com/a/an_unrelated_item"),
                    dict(source_page="https://polyhaven.com/a/wood_test?q=direct"),
                    dict(access="premium"), dict(rights_reviewed=False), dict(download=True)]:
            with self.assertRaises(ValueError):
                verify_local_asset(self.root, {**m, **bad})
        for bad in [dict(filename="../fabric.png"), dict(filename="fabric.exe"), dict(bytes=4), dict(sha256="a"*64),
                    dict(role="normal"), dict(color_space=[])]:
            broken = deepcopy(m); broken["files"][0].update(bad)
            with self.assertRaises(ValueError):
                verify_local_asset(self.root, broken)

    def test_signature_and_link_rejected(self):
        m = self.manifest()
        raw = b"Z" * len(self.data)
        (self.root / "fabric.png").write_bytes(raw)
        m["files"][0]["sha256"] = hashlib.sha256(raw).hexdigest()
        with self.assertRaisesRegex(ValueError, "header"):
            verify_local_asset(self.root, m)
        link = self.root / "link.png"
        try:
            link.symlink_to("fabric.png")
        except OSError:
            self.skipTest("creating symlinks is not available")
        m["files"][0]["filename"] = "link.png"
        with self.assertRaisesRegex(ValueError, "Linked"):
            verify_local_asset(self.root, m)
