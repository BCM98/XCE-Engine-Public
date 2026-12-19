from pathlib import Path
import unittest
import json
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace

from xce.blender_tool_audit import _extension, character_tool_inventory

class TestToolAudit(unittest.TestCase):
    def test_manifest_states_no_import(self):
        data = """
id = "mpfb"
type = "add-on"
version = "2.0.18"
blender_version_min = "4.2.0"
blender_version_max = "6.0"
license = ["SPDX:GPL-3.0-or-later"]
"""
        with TemporaryDirectory() as work:
            root=Path(work);pkg=root/'blender_org'/'mpfb';manifest=pkg/'blender_manifest.toml'
            pkg.mkdir(parents=True)
            self.assertEqual(_extension(root,"mpfb",(4,3,2))["status"],"NOT_FOUND_IN_DEFAULT_REPOSITORY")
            manifest.write_text(data)
            (pkg/'__init__.py').write_text('raise RuntimeError("Never execute existing extension")')
            self.assertEqual(_extension(root,"mpfb",(4,3,2))["status"],"MANIFEST_PRESENT_NOT_EXECUTED")
            self.assertEqual(_extension(root,"mpfb",(6,0,0))["status"],"MANIFEST_VERSION_INCOMPATIBLE")
            manifest.write_text(data.replace('id = "mpfb"','id = "other"'))
            self.assertEqual(_extension(root,"mpfb",(4,3,2))["status"],"UNREADABLE_OR_INVALID_MANIFEST")

    def test_no_paths_leak_and_no_automatic_addon_enable(self):
        with TemporaryDirectory() as work:
            payload={"version":[4,3,2],"extensions_root":work}
            with patch('xce.blender_tool_audit.executable',return_value='/usr/bin/blender'), patch(
                    'xce.blender_tool_audit.subprocess.run',return_value=SimpleNamespace(
                        stdout='XCE_BLENDER_TOOL_AUDIT='+json.dumps(payload))) as run:
                report=character_tool_inventory()
            options=run.call_args.args[0]
            for option in ("--offline-mode","--disable-autoexec","--factory-startup"): self.assertIn(option,options)
            self.assertNotIn(work,json.dumps(report));self.assertNotIn("--addons",options)
            self.assertEqual(report['blender']['status'],'VERSION_PROBED')

if __name__=="__main__":
    unittest.main()
