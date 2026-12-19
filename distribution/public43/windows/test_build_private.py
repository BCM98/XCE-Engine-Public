"""Static/offline recipe tests. These never run a Windows binary."""
import importlib.util
from pathlib import Path
import re
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("xce_windows_build",HERE/"build.py")
build=importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class PrivateSetupRecipe(unittest.TestCase):
    def test_inclusion_and_owned_deletion_are_exact_and_non_recursive(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            media=root/"media"
            expected={"manifest.json","LICENSE","WINDOWS-RUNTIME-RECEIPT.json","runtime/python.exe",
                      "runtime/Lib/encodings/__init__.py","core/PIL/Image.py",
                      "core/pillow-13.0.0.dist-info/licenses/LICENSE"}
            for rel in expected:
                p=media/rel
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text("fixture",encoding="utf-8")
            build.write_json(media/"manifest.json",{"commit":"b"*40,"version":"4.3.0-preview.7"})
            found=build.include(media)
            self.assertEqual(set(found),expected)
            n=(root/"media.nsh").read_text()
            self.assertEqual(set(re.findall(r'File "media/([^"]+)"',n)),expected)
            delete=[p.replace("\\","/").lstrip("/") for p in re.findall(
                r'Delete "\$INSTDIR\\app([^"]+)"',n)]
            self.assertEqual(set(delete),expected)
            self.assertEqual(len(delete),len(expected))
            rm=[p.replace("\\","/").lstrip("/") for p in re.findall(
                r'RMDir "\$INSTDIR\\app([^"]*)"',n)]
            for i, rel in enumerate(rm):
                self.assertFalse(any(other.startswith(rel+"/") for other in rm[i+1:]))
            self.assertNotIn("RMDir /r",n)
            self.assertNotIn("XCE-Public-Workspace",n)

    def test_compiler_fixture_cannot_receive_a_product_installer_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            build.write_json(root/"manifest.json", {"commit":"b"*40,"version":build.VER,"files":{}})
            with self.assertRaisesRegex(ValueError,"incorrect private Windows package inventory"):
                build.verify_media_ready(root)

    def test_installer_has_no_external_python_fallback(self):
        s=(HERE/"xce.nsi").read_text()
        for marker in ("PythonCore","PYTHON_TRUST","FindPython","powershell.exe","Program Files",
                       "RMDir /r","Downloads/release/python"):
            self.assertNotIn(marker,s)
        for exact in ('RequestExecutionLevel user','XCE-Public-4.3-p7','${IsNativeAMD64}',
                      '$PLUGINSDIR\\media\\runtime\\python.exe','--bundled-core',
                      '$INSTDIR\\app\\runtime\\python.exe','-I -S -B -X utf8','IfSilent no_interactive'):
            self.assertIn(exact,s)
        self.assertNotIn("XCE-Public-4.3-p6",s)

    def test_each_core_distribution_must_keep_its_legal_notice(self):
        names={'annotated-types','pillow','pydantic','pydantic-core','typing-extensions','typing-inspection'}
        fixtures={'core/'+n.replace('-','_')+'-1.0.0.dist-info/licenses/LICENSE':'h' for n in names}
        build.require_core_notices(fixtures,names)
        del fixtures['core/pydantic_core-1.0.0.dist-info/licenses/LICENSE']
        with self.assertRaisesRegex(ValueError,'pydantic-core'):
            build.require_core_notices(fixtures,names)


if __name__=="__main__":
    unittest.main()
