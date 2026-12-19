"""Cross-platform tests for the Windows package verifier (not native execution)."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from prepare import FLAGS, probe_core
from verify_bundled_runtime import checked_app, digest


def synthetic_app(root):
    # Independent local dummy layout tests inventory enforcement only.
    files={
        "runtime/python.exe":"exe","runtime/python312.dll":"dll","runtime/python3.dll":"abi3",
        "runtime/python312._pth":".\nLib\nDLLs\n",
        "runtime/Lib/encodings/__init__.py":"stdlib",
        "runtime/vcruntime140.dll":"vc","runtime/vcruntime140_1.dll":"vc",
        "start.py":"app","public_factory.py":"factory",
        "core/PIL/Image.py":"core",
    }
    for name,text in files.items():
        target=root/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(text,encoding="utf8")
    manifest={"target":"Windows-x64","modules":["CORE","STUDIO","SDK"],"channel":"preview",
              "files":{name:digest(root/name) for name in files}}
    (root/"manifest.json").write_text(json.dumps(manifest),encoding="utf8")
    return digest(root/"manifest.json")


class TestBundledRuntime(unittest.TestCase):
    def test_pinned_paths_and_verified_exact_core_bundle(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary)
            pin=synthetic_app(root)
            self.assertEqual(checked_app(root,pin),root)
            with self.assertRaisesRegex(ValueError,"pin mismatch"):
                checked_app(root,"0"*64)
            (root/"runtime"/"python312._pth").write_text(".\nimport site\n")
            with self.assertRaisesRegex(ValueError,"payload changed"):
                checked_app(root,pin)
            manifest=root/"manifest.json"
            data=json.loads(manifest.read_text())
            data["files"]["runtime/python312._pth"]=digest(root/"runtime"/"python312._pth")
            manifest.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,"restricted"):
                checked_app(root,digest(manifest))

    def test_never_runs_system_interpreter(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary);synthetic_app(root)
            with patch("prepare.subprocess.run",return_value=SimpleNamespace(
                    stdout='{"status":"PASS","abi":"win-amd64"}')) as invoke:
                self.assertEqual(probe_core(root)["status"],"PASS")
            args=invoke.call_args.args[0]
            self.assertEqual(Path(args[0]),root/"runtime"/"python.exe")
            self.assertEqual(tuple(args[1:6]),FLAGS)
            self.assertEqual(args[-2].splitlines()[1],"import importlib.util, json, sqlite3, ssl, sys, sysconfig")
            self.assertEqual(Path(args[-1]),root)
            self.assertTrue(invoke.call_args.kwargs["check"])
            self.assertEqual(invoke.call_args.kwargs["cwd"],root/"runtime")
            (root/"runtime"/"python.exe").unlink()
            with self.assertRaisesRegex(ValueError,"Missing private Python"):
                probe_core(root)

if __name__=="__main__":
    unittest.main()
