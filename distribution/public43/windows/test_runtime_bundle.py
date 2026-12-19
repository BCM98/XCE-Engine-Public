import io
import struct
import tarfile
import tempfile
import unittest
from pathlib import Path

import runtime_bundle as runtime


class RuntimePinTests(unittest.TestCase):
    def test_path_rejects_relative_reserved_absolute_and_ambiguous_members(self):
        for path in ("python/../target", "python/aux.txt", "python/C:/path", "/python/Lib/file", "python//Lib/x", "other/foo", "python/Lib/file."):
            with self.subTest(path=path), self.assertRaises(ValueError):
                runtime.safe_name(path)
        self.assertEqual(runtime.safe_name("python/Lib/_abc.py"), "Lib/_abc.py")

    def test_retains_required_components_without_pip_ui_or_debug(self):
        for path in ("python.exe", "python312.dll", "vcruntime140_1.dll", "DLLs/_ssl.pyd", "Lib/zipfile/__init__.py"):
            self.assertTrue(runtime.keep(path), path)
        for path in ("pythonw.exe", "DLLs/tcl86t.dll", "DLLs/_tkinter.pyd", "DLLs/_ssl.pdb", "Lib/ensurepip/__init__.py", "Lib/site-packages/pip/__init__.py", "Lib/tkinter/__init__.py"):
            self.assertFalse(runtime.keep(path), path)

    def test_archive_links_and_collisions_refused_before_extraction(self):
        groups = (("python/Lib/Foo", "python/lib/file"), ("python/Lib/Foo", "python/Lib/Foo"), ("python/Lib/Foo", "python/Lib/Foo/file"), ("python/Lib/Foo/file", "python/Lib/Foo"))
        for members in (*groups, ("python/Lib/Link",)):
            with self.subTest(members=members):
                stream = io.BytesIO()
                with tarfile.open(fileobj=stream, mode="w") as tar:
                    for name in members:
                        info = tarfile.TarInfo(name)
                        if name.endswith("Link"):
                            info.type = tarfile.SYMTYPE
                            info.linkname = "python.exe"
                        tar.addfile(info)
                stream.seek(0)
                with tarfile.open(fileobj=stream) as tar, self.assertRaisesRegex(ValueError, "collision|duplicate|non-regular"):
                    runtime.inspect_members(tar)

    def test_native_pe_check_requires_amd64(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"test.pyd"
            image = bytearray(76); image[:2] = b"MZ"; struct.pack_into("<I", image, 60, 64)
            image[64:70] = b"PE\0\0\x64\x86"; path.write_bytes(image)
            runtime.verify_amd64(path)
            image[68:70] = b"\x4c\x01"; path.write_bytes(image)
            with self.assertRaisesRegex(ValueError, "not AMD64"):
                runtime.verify_amd64(path)

    def test_tampered_archive_leaves_no_destination(self):
        with tempfile.TemporaryDirectory() as d:
            local = Path(d)
            path = local/"cpython-3.12.16+20261215-x86_64-pc-windows-msvc-install_only.tar.gz"
            path.write_bytes(b"tampered")
            dest = local/"runtime"
            with self.assertRaisesRegex(ValueError, "unapproved CPython"):
                runtime.embed_runtime(path, dest)
            self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
