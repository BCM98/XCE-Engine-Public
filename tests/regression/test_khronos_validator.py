"""Offline validator interface; external test uses an explicit approved local pin."""
import json
import os
from pathlib import Path
import struct

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def validator(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"scripts"))
    from premium41 import gltf_validator
    return gltf_validator


def _write_glb(path, data):
    encoded = json.dumps(data).encode()
    encoded += b" " * (-len(encoded)%4)
    path.write_bytes(struct.pack("<4sIII4s",b"glTF",2,20+len(encoded),len(encoded),b"JSON")+encoded)
    return path


def test_non_pinned_package_fails_before_any_tool_process(validator,tmp_path,monkeypatch):
    bad = tmp_path/"untrusted.tgz"
    bad.write_bytes(b"not a verified tool")
    def bomb(*args,**kwargs):
        raise AssertionError("must not run Node")
    monkeypatch.setattr(validator,"_node",bomb)
    with pytest.raises(ValueError,match="pinned release"):
        validator.validate_glb(tmp_path/"unused.glb",bad)


@pytest.mark.parametrize("uri", ("file:///private/local.asset","https://example.com/file","data:application/octet-stream;base64,AAAA"))
def test_no_external_or_json_uri_resources(validator,tmp_path,uri):
    glb = _write_glb(tmp_path/"resource.glb",{"asset":{"version":"2.0"},"buffers":[{"uri":uri,"byteLength":3}]})
    with pytest.raises(ValueError,match="URI disabled"):
        validator._glb_bytes(glb)


def test_khronos_valid_and_invalid_fixture(validator,tmp_path):
    configured = os.environ.get("XCE_KHRONOS_TEST_PACKAGE")
    if not configured:
        pytest.skip("set XCE_KHRONOS_TEST_PACKAGE to the exact approved local tarball")
    package = Path(configured)
    good = _write_glb(tmp_path/"valid.glb",{"asset":{"version":"2.0"},"scene":0,"scenes":[{}]})
    bad = _write_glb(tmp_path/"invalid.glb",{"asset":{"version":"2.0"},"scene":3,"scenes":[{}]})
    a = validator.validate_glb(good,package)
    b = validator.validate_glb(bad,package)
    assert a["ok"] and a["report"]["issues"]["numErrors"] == 0
    assert not b["ok"] and b["report"]["issues"]["numErrors"] > 0
    assert a == validator.validate_glb(good,package)
