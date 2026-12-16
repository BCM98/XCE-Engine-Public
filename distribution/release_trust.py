"""Verify a publisher's signed update manifest. No signing keys, network or code execution.

Single-format verifier: RFC 8017 §§8.2.2, 9.2. RSA-3072, e=65537, PKCS#1 v1.5,
SHA-256. Compare the *entire* fixed encoding; no ASN.1 reader, algorithm agility
or private-key operations. Only the public modulus supplied by the build is trusted.
"""
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
import json
import re

MAX_MANIFEST = 8192
SIG_BYTES = 384
MAX_SETUP = 512 * 1024 * 1024
_HASH_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
_NUMBER = r"(0|[1-9][0-9]{0,8})"


def valid_pin(modulus: str) -> bool:
    return (isinstance(modulus, str)
            and re.fullmatch(r"[89a-fA-F][0-9a-fA-F]{766}[13579bBdDfF]", modulus) is not None)


def version_key(version: str) -> tuple[int, int, int, int]:
    """Stable x.y.z sorts above x.y.z-preview.N; reject ambiguous spellings."""
    match = isinstance(version, str) and re.fullmatch(
        rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}(?:-preview\.{_NUMBER})?", version)
    if not match:
        raise ValueError("BAD_VERSION")
    a, b, c, p = match.groups()
    return int(a), int(b), int(c), int(p) if p is not None else 1_000_000_000


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("DUPLICATE_KEY")
    return obj


def verify_manifest(body: bytes, signature: bytes, *, modulus: str,
                    product: str, current: str, tag: str) -> dict:
    if (not valid_pin(modulus) or not isinstance(signature, bytes)
            or len(signature) != SIG_BYTES or not isinstance(body, bytes)
            or not 0 < len(body) <= MAX_MANIFEST):
        raise ValueError("BAD_SIGNATURE")
    n, s = int(modulus, 16), int.from_bytes(signature, "big")
    if not 0 < s < n:
        raise ValueError("BAD_SIGNATURE")
    digest_info = _HASH_PREFIX + sha256(body).digest()
    expected = b"\x00\x01" + b"\xff" * (SIG_BYTES - len(digest_info) - 3) + b"\x00" + digest_info
    if not compare_digest(pow(s, 65537, n).to_bytes(SIG_BYTES, "big"), expected):
        raise ValueError("BAD_SIGNATURE")

    try:
        obj = json.loads(body.decode("utf-8"), object_pairs_hook=_unique)
    except RecursionError as ex:
        raise ValueError("BAD_MANIFEST") from ex
    if not isinstance(obj, dict) or set(obj) - {"install"} != {
        "schema", "product", "version", "platform", "filename", "sha256", "size", "expires"
    }:
        raise ValueError("BAD_MANIFEST")
    version = obj["version"]
    if (type(obj["schema"]) is not int or obj["schema"] != 1
            or product not in ("AST", "XCE") or obj["product"] != product
            or obj["platform"] != "windows-x64"
            or ("install" in obj and obj["install"] != "per-user-nsis-s-v1")
            or version_key(version) <= version_key(current)
            or "-" in version or tag != "v" + version
            or obj["filename"] != f"{product}-{version}-Windows-x64-Setup.exe"
            or not isinstance(obj["sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", obj["sha256"])
            or type(obj["size"]) is not int or not 0 < obj["size"] <= MAX_SETUP):
        raise ValueError("BAD_MANIFEST")
    expires = obj["expires"]
    if (not isinstance(expires, str)
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", expires)
            or datetime.strptime(expires, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            <= datetime.now(timezone.utc)):
        raise ValueError("EXPIRED_MANIFEST")
    return obj
