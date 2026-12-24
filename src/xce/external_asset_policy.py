"""Offline per-asset provenance and byte checks; this is not a remote downloader."""
from datetime import date
import hashlib
import os
from pathlib import Path
import re
import stat
from types import MappingProxyType
from urllib.parse import urlsplit


def _provider(site, license_url, license_id, page_prefix, public_bundle_possible, terms_url=None):
    return MappingProxyType(dict(site=site, license_url=license_url, license_id=license_id,
        page_prefix=page_prefix, public_bundle_possible=public_bundle_possible, terms_url=terms_url,
        automated_download=False))


PROVIDERS = MappingProxyType({
    "poly-haven": _provider("polyhaven.com", "https://polyhaven.com/license", "CC0-1.0", "/a/", True,
                            "https://polyhaven.com/our-api"),
    "ambientcg": _provider("ambientcg.com", "https://docs.ambientcg.com/license/", "CC0-1.0", "/a/", True,
                          "https://docs.ambientcg.com/api/"),
    "cgbookcase": _provider("cgbookcase.com", "https://www.cgbookcase.com/textures", "CC0-1.0", "/textures/", True),
    "sharetextures": _provider("sharetextures.com", "https://www.sharetextures.com/p/license",
                               "LicenseRef-ShareTextures-Limited-CC0", "/textures/", False,
                               "https://www.sharetextures.com/p/terms"),
})
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")
_LEAF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\Z")
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_RESERVED = {"con", "prn", "aux", "nul", *(f"{p}{i}" for i in range(1, 10) for p in ("com", "lpt"))}
_MAGIC = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
          ".tif": (b"II*\0", b"MM\0*"), ".tiff": (b"II*\0", b"MM\0*"),
          ".exr": (b"\x76\x2f\x31\x01",), ".hdr": (b"#?RADIANCE", b"#?RGBE")}
_ROLES = {"base-color": {"sRGB", "linear"}, "emissive": {"sRGB", "linear"}, "environment": {"linear"},
          **{name: {"raw"} for name in ("normal", "metallic", "roughness", "ao", "height", "opacity", "orm")}}
_MAX_FILE = 128 * 1024 * 1024
_MAX_TOTAL = 256 * 1024 * 1024


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _object(value, keys):
    return isinstance(value, dict) and set(value) == set(keys.split())


def _verify_page(policy, asset_id, url):
    _require(isinstance(url, str) and 0 < len(url) <= 256 and url.isascii() and
             all(ord(ch) > 32 for ch in url), "Invalid asset page URL.")
    u = urlsplit(url)
    allowed_host = u.netloc in (policy["site"], "www." + policy["site"])
    segments = u.path.rstrip("/").split("/")
    prefix = policy["page_prefix"]
    # ShareTextures adds one category segment; never accept the catalogue or raw-file links.
    expected = prefix + asset_id
    if policy["site"] == "sharetextures.com" and len(segments) == 4 and _ID.fullmatch(segments[2]):
        expected = prefix + segments[2] + "/" + asset_id
    _require(u.scheme == "https" and allowed_host and not u.query and not u.fragment and
             u.path in (expected, expected + "/") and (policy["site"] != "sharetextures.com" or len(segments) == 4),
             "Expected the official page for this individual asset ID.")


def _unlinked_info(p):
    s = p.lstat()
    _require(not stat.S_ISLNK(s.st_mode) and not
             (getattr(s, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)),
             "Linked files or folders are not accepted.")
    return s


def _check_file(path, row):
    before = _unlinked_info(path)
    _require(stat.S_ISREG(before.st_mode) and before.st_size == row["bytes"],
             "Expected a regular local file with the declared size.")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as f:
        meta = os.fstat(f.fileno())
        _require(stat.S_ISREG(meta.st_mode) and os.path.samestat(before, meta) and meta.st_size == row["bytes"],
                 "Asset changed while opening.")
        peek = f.read(min(16, row["bytes"]))
        _require(any(peek.startswith(magic) for magic in _MAGIC[path.suffix.lower()]),
                 "Asset header does not match the approved file extension.")
        digest = hashlib.sha256(peek)
        remain = row["bytes"] - len(peek)
        while remain:
            chunk = f.read(min(remain, 1024 * 1024))
            _require(bool(chunk), "Asset changed while reading.")
            digest.update(chunk); remain -= len(chunk)
        after = os.fstat(f.fileno())
        _require(not f.read(1) and after.st_size == meta.st_size and after.st_mtime_ns == meta.st_mtime_ns and
                 digest.hexdigest() == row["sha256"], "Asset size or SHA-256 did not match.")


def verify_local_asset(root, manifest, *, redistribute=False):
    """Verify selected, extracted image files against one asset's explicit manifest.

    Publisher origin and full image decoding are NOT verified by this offline check.
    The caller supplies a user-reviewed asset page, rights and pre-recorded checksums.
    This function never copies, opens a browser, fetches, bundles, or installs anything.
    """
    keys = "schema provider asset_id source_page license_url license_id checked_on access rights_reviewed files"
    _require(_object(manifest, keys) and manifest["schema"] == "xce.external-asset/1",
             "Expected an individual asset manifest.")
    name, asset_id = manifest["provider"], manifest["asset_id"]
    _require(isinstance(name, str) and name in PROVIDERS and isinstance(asset_id, str) and _ID.fullmatch(asset_id),
             "Unverified asset provider or ID.")
    policy = PROVIDERS[name]
    _verify_page(policy, asset_id, manifest["source_page"])
    _require(manifest["license_url"] == policy["license_url"] and manifest["license_id"] == policy["license_id"] and
             manifest["access"] == "public-manual-download" and manifest["rights_reviewed"] is True,
             "Unknown, restricted, premium, or unreviewed asset terms.")
    checked = manifest["checked_on"]
    _require(isinstance(checked, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", checked),
             "Provide the date the individual asset terms were reviewed.")
    date.fromisoformat(checked)
    _require(isinstance(redistribute, bool) and not (redistribute and not policy["public_bundle_possible"]),
             "Terms prohibit redistribution by XCE.")
    files = manifest["files"]
    _require(isinstance(files, list) and 1 <= len(files) <= 16, "Select 1–16 individual image files.")
    seen = set()
    total = 0
    for row in files:
        _require(_object(row, "filename bytes sha256 role color_space"), "Invalid asset file record.")
        fn, size, digest, role = row["filename"], row["bytes"], row["sha256"], row["role"]
        _require(isinstance(fn, str) and _LEAF.fullmatch(fn) and Path(fn).suffix.lower() in _MAGIC and
                 fn.split(".")[0].casefold() not in _RESERVED and fn.casefold() not in seen,
                 "Unsupported, unsafe or duplicate asset filename.")
        _require(type(size) is int and 4 <= size <= _MAX_FILE and isinstance(digest, str) and _SHA.fullmatch(digest),
                 "Missing size or SHA-256 for asset file.")
        space = row["color_space"]
        _require(isinstance(role, str) and isinstance(space, str) and space in _ROLES.get(role, ()),
                 "Declare a valid role and color space; utility texture channels must stay raw.")
        total += size
        _require(total <= _MAX_TOTAL, "Asset exceeds the local verification size limit.")
        seen.add(fn.casefold())
    root = Path(os.path.abspath(root))
    for directory in (*reversed(root.parents), root):
        _require(stat.S_ISDIR(_unlinked_info(directory).st_mode), "Choose a local asset directory.")
    for row in files:
        _check_file(root / row["filename"], row)
    return {"schema": "xce.external-asset-check/1", "status": "VERIFIED_DECLARED_BYTES",
            "origin_authentication": "NOT_RUN", "image_decode": "NOT_RUN", "provider": name, "asset_id": asset_id,
            "source_page": manifest["source_page"], "license_id": policy["license_id"],
            "license_url": policy["license_url"], "terms_url": policy["terms_url"], "checked_on": checked,
            "mode": "manual-local", "automated_download": False, "redistribute_requested": redistribute,
            "files": [dict(row) for row in files]}
