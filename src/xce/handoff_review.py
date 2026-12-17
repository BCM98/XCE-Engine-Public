"""Verify a copied XCE 3D handoff using a separately trusted build receipt."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import json
from pathlib import Path
import re
import stat
import sys
from zipfile import BadZipFile

from .assets import digest
from .handoff42 import MAX_BYTES, MEMBERS, verify as verify_links

RECEIPT_LIMIT = 64 * 1024
ZIP_LIMIT = (len(MEMBERS) + 1) * MAX_BYTES + 1024 * 1024
PINS = ("handoff_sha256", "source_key", "inventory", "glb")


class VerificationMismatch(ValueError):
    """The ZIP does not meet the supplied receipt or handoff format."""


def _local_file(path, limit):
    path = Path(path).absolute()
    if any(part.is_symlink() or part.is_junction() for part in (path, *path.parents)):
        raise ValueError("linked paths are not accepted")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= limit:
        raise ValueError("input must be one non-empty regular file within the size limit")
    identity = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return path, identity


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("receipt repeats a JSON key")
        obj[key] = value
    return obj


def _pins(receipt):
    if not isinstance(receipt, Mapping):
        raise ValueError("trusted receipt must be a JSON object")
    pins = {key: receipt.get(key) for key in PINS}
    if any(
        type(value) is not str or not re.fullmatch("[0-9a-f]{64}", value)
        for value in pins.values()
    ):
        raise ValueError("receipt needs lowercase SHA-256 values: " + ", ".join(PINS))
    return pins


def load_receipt(path):
    path, identity = _local_file(path, RECEIPT_LIMIT)
    with path.open("rb") as f:
        payload = f.read(RECEIPT_LIMIT + 1)
    if len(payload) > RECEIPT_LIMIT or _local_file(path, RECEIPT_LIMIT)[1] != identity:
        raise ValueError("receipt changed while reading")
    return _pins(json.loads(payload, object_pairs_hook=_unique_keys))


def verify_bundle(bundle, receipt):
    """Return an integrity report; receipt authenticity is the caller's responsibility."""
    pins = _pins(receipt)
    path, identity = _local_file(bundle, ZIP_LIMIT)
    expected = pins["handoff_sha256"]
    if digest(path) != expected:
        raise VerificationMismatch("ZIP SHA-256 does not match the trusted receipt")
    try:
        observed = verify_links(path, pins["source_key"], pins["inventory"], pins["glb"])
    except (BadZipFile, ValueError, KeyError, TypeError, RuntimeError, RecursionError) as exc:
        raise VerificationMismatch("ZIP members or internal handoff links did not verify") from exc
    if observed != expected or _local_file(path, ZIP_LIMIT)[1] != identity:
        raise VerificationMismatch("ZIP changed while verifying")
    return {
        "schema": "xce-handoff-review.1",
        "file": path.name,
        "status": "verified",
        "archive_sha256": observed,
        "source_key": pins["source_key"],
        "inventory_sha256": pins["inventory"],
        "glb_sha256": pins["glb"],
        "checks": {"archive_matches_receipt": True, "internal_checksums_and_links": True},
        "limits": [
            "The caller must independently trust the receipt; this is not signature verification.",
            "No model rendering, animation playback, engine import, or art review was performed.",
            "The original master inventory and source license are not independently verified.",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Verify a local XCE ZIP with a separately trusted CLI build receipt."
    )
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(verify_bundle(args.bundle, load_receipt(args.receipt)), ensure_ascii=True))
        return 0
    except VerificationMismatch as exc:
        print(json.dumps({"status": "mismatch", "error": str(exc)}), file=sys.stderr)
        return 1
    except OSError:
        print(
            json.dumps({"status": "error", "error": "could not read the input files"}),
            file=sys.stderr,
        )
        return 2
    except (ValueError, TypeError, RecursionError) as exc:
        message = (
            "invalid receipt JSON"
            if isinstance(exc, (json.JSONDecodeError, UnicodeError))
            else str(exc)
        )
        print(json.dumps({"status": "error", "error": message}, ensure_ascii=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
