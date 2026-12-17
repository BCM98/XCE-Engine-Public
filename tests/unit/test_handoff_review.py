import hashlib
import json
from zipfile import ZipFile

import pytest

from xce import handoff_review
from xce.handoff_review import VerificationMismatch, load_receipt, main, verify_bundle


def sha(payload):
    return hashlib.sha256(payload).hexdigest()


@pytest.fixture
def handoff(tmp_path):
    tmp_path = tmp_path.resolve()
    bundle = tmp_path / "copied.zip"
    receipt_file = tmp_path / "receipt.json"
    values = {
        "source_key": "a" * 64,
        "inventory": "b" * 64,
        "glb": sha(b"GLB fixture; this test verifies bytes, not rendering"),
        # A receipt may move across drives or users; these paths must not be opened.
        "handoff": "/unused/old/path/Other.zip",
        "master": "/unused/old/path/Master",
    }
    payload = {
        "master.glb": b"GLB fixture; this test verifies bytes, not rendering",
        "preview.png": b"preview fixture",
        "README-VI.md": b"readme fixture",
        "handoff.json": json.dumps(
            {
                "format": "xce-3d-handoff.1",
                "art": "ART_REVIEW_REQUIRED",
                "source_key": values["source_key"],
                "inventory_sha256": values["inventory"],
                "glb_sha256": values["glb"],
            }
        ).encode("utf-8"),
    }
    with ZipFile(bundle, "w") as z:
        for name, body in payload.items():
            z.writestr(name, body)
        sums = "".join(f"{sha(payload[name])}  {name}\n" for name in sorted(payload))
        z.writestr("SHA256SUMS", sums.encode("ascii"))
    values["handoff_sha256"] = sha(bundle.read_bytes())
    receipt_file.write_text(json.dumps(values), encoding="utf-8")
    return bundle, receipt_file, values


def test_copied_handoff_ignores_old_receipt_paths(handoff, capsys):
    bundle, receipt_file, pins = handoff
    assert main([str(bundle), "--receipt", str(receipt_file)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["schema"] == "xce-handoff-review.1"
    assert report["file"] == "copied.zip"
    assert report["checks"] == {"archive_matches_receipt": True, "internal_checksums_and_links": True}
    assert report["archive_sha256"] == pins["handoff_sha256"]
    assert report["glb_sha256"] == pins["glb"]
    assert "rendering" in " ".join(report["limits"])
    assert {p.name for p in bundle.parent.iterdir()} == {"copied.zip", "receipt.json"}


def test_archive_mismatch_rejects_before_zip_parser(handoff, monkeypatch):
    bundle, _, pins = handoff
    with bundle.open("ab") as f:
        f.write(b"changed bytes")
    monkeypatch.setattr(
        handoff_review, "verify_links", lambda *_: pytest.fail("unexpected archive access")
    )
    with pytest.raises(VerificationMismatch, match="ZIP SHA-256"):
        verify_bundle(bundle, pins)


@pytest.mark.parametrize("key", ["source_key", "inventory", "glb"])
def test_matching_outer_hash_with_wrong_inner_link_still_fails(handoff, key, capsys):
    bundle, receipt_file, pins = handoff
    receipt_file.write_text(json.dumps({**pins, key: "c" * 64}), encoding="utf-8")
    assert main([str(bundle), "--receipt", str(receipt_file)]) == 1
    assert json.loads(capsys.readouterr().err)["status"] == "mismatch"


def test_reject_duplicated_trusted_receipt_pin(handoff):
    _, receipt_file, pins = handoff
    body = json.dumps(pins).removesuffix("}") + ',"inventory":"' + ("c" * 64) + '"}'
    receipt_file.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match="repeats a JSON key"):
        load_receipt(receipt_file)


def test_invalid_receipt_shape_is_not_a_mismatch(handoff, capsys):
    bundle, receipt_file, _ = handoff
    receipt_file.write_text('{"handoff_sha256":"not-a-hash"}', encoding="utf-8")
    assert main([str(bundle), "--receipt", str(receipt_file)]) == 2
    assert json.loads(capsys.readouterr().err)["status"] == "error"


def test_reject_linked_handoff(handoff):
    bundle, _, pins = handoff
    alias = bundle.with_name("linked.zip")
    try:
        alias.symlink_to(bundle)
    except (OSError, NotImplementedError):  # e.g. Windows without symlink permission
        pytest.skip("symlink creation not available")
    with pytest.raises(ValueError, match="linked paths"):
        verify_bundle(alias, pins)
