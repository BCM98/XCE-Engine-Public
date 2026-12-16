"""Read-only, credential-free transport for stable, signed Windows releases."""
import hashlib
from http.client import HTTPException
import io
import json
import re
import ssl
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
import urllib.request as http

from .release_trust import MAX_MANIFEST, MAX_SETUP, SIG_BYTES, valid_pin, verify_manifest, version_key

_REPOS = {
    "AST": ("BCM98/AST-Public", 1498232762),
    "XCE": ("BCM98/XCE-Engine-Public", 1498209891),
}
_CHUNK = 128 * 1024
_ASSET_ID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"


def _require(ok):
    if not ok:
        raise ValueError("UNTRUSTED_RELEASE")


def _cdn(url, repo_id):
    p = urlsplit(url)
    # Only the first-party release CDN, exact repo id, one UUID and opaque query.
    return (p.scheme == "https" and p.netloc == "release-assets.githubusercontent.com"
            and not p.fragment and re.fullmatch(
                rf"/github-production-release-asset(?:-[0-9a-f]{{6}})?/{repo_id}/{_ASSET_ID}", p.path)
            is not None)


class _Redirect(http.HTTPRedirectHandler):
    def __init__(self, source, repo_id):
        self.source, self.repo_id, self.target = source, repo_id, None

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _require(self.repo_id is not None and not self.target and req.full_url == self.source
                 and code in (301, 302, 303, 307, 308) and _cdn(newurl, self.repo_id))
        self.target = newurl
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url, repo_id, out, limit, sha=None):
    """Never infer a URL from user data. The caller owns the quarantine stream."""
    redirects = _Redirect(url, repo_id)
    client = http.build_opener(http.ProxyHandler({}), redirects, http.HTTPSHandler(context=ssl.create_default_context()))
    req = http.Request(url, headers={"User-Agent": "BCM-Release-Check/1", "Accept-Encoding": "identity"})
    end = time.monotonic() + (180 if limit > 1024 * 1024 else 30)
    total, h = 0, hashlib.sha256()
    try:
        with client.open(req, timeout=12) as response:
            _require(response.status == 200 and response.geturl() == (redirects.target or url)
                     and response.headers.get("Content-Encoding", "identity") == "identity")
            length = response.headers.get("Content-Length")
            if length is not None:
                _require(length.isascii() and length.isdigit() and 0 < int(length) <= limit)
            while True:
                chunk = response.read1(min(_CHUNK, limit + 1 - total))
                if not chunk:
                    break
                total += len(chunk)
                _require(total <= limit and time.monotonic() < end)
                h.update(chunk)
                _require(out.write(chunk) == len(chunk))
            _require(total and (length is None or int(length) == total))
            if sha is not None:
                _require(total == limit and h.hexdigest() == sha)
    except HTTPError as exc:
        exc.close()
        if exc.code == 404 and repo_id is None:
            raise FileNotFoundError("NO_RELEASE") from None
        if exc.code == 404:
            raise ValueError("MISSING_ASSET") from None
        raise OSError("RELEASE_UNAVAILABLE") from None
    except HTTPException:
        raise OSError("RELEASE_UNAVAILABLE") from None


def _fetch_bytes(url, repo_id, size, sha=None):
    out = io.BytesIO()
    _fetch(url, repo_id, out, size, sha)
    return out.getvalue()


def _asset(data, repo, tag, name, limit):
    assets = data.get("assets")
    _require(isinstance(assets, list))
    hits = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
    _require(len(hits) == 1)
    a = hits[0]
    url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
    size, digest = a.get("size"), a.get("digest")
    _require(a.get("state") == "uploaded" and a.get("browser_download_url") == url
             and type(size) is int and 0 < size <= limit and isinstance(digest, str)
             and re.fullmatch("sha256:[a-f0-9]{64}", digest))
    return url, size, digest[7:]


def latest(*, repo: str, product: str, current: str, modulus: str, evidence=False):
    """Only verified newer manifests returned. No trust-on-first-use."""
    _require(valid_pin(modulus) and product in _REPOS and repo == _REPOS[product][0])
    repo_id = _REPOS[product][1]
    raw = _fetch_bytes(f"https://api.github.com/repos/{repo}/releases/latest", None, 1024 * 1024)
    try:
        data = json.loads(raw)
    except RecursionError:
        raise ValueError("BAD_RELEASE") from None
    _require(isinstance(data, dict))
    tag = data.get("tag_name")
    _require(data.get("draft") is False and data.get("prerelease") is False
             and isinstance(tag, str) and tag.startswith("v") and "-" not in tag
             and data.get("html_url") == f"https://github.com/{repo}/releases/tag/{tag}")
    if version_key(tag[1:]) <= version_key(current):
        return None

    def get_file(name, limit):
        url, size, digest = _asset(data, repo, tag, name, limit)
        return _fetch_bytes(url, repo_id, size, digest)

    body = get_file("update.json", MAX_MANIFEST)
    signature = get_file("update.json.sig", SIG_BYTES)
    info = verify_manifest(body, signature, modulus=modulus, product=product, current=current, tag=tag)
    _, size, digest = _asset(data, repo, tag, info["filename"], MAX_SETUP)
    _require(size == info["size"] and digest == info["sha256"])
    return (info, body, signature) if evidence else info


def download(*, repo: str, manifest: dict, out):
    """Use a manifest returned directly by latest(), never one from disk or a request."""
    product, version = manifest["product"], manifest["version"]
    name, size = manifest["filename"], manifest["size"]
    _require(product in _REPOS and repo == _REPOS[product][0] and version_key(version)
             and "-" not in version and name == f"{product}-{version}-Windows-x64-Setup.exe"
             and type(size) is int and 0 < size <= MAX_SETUP
             and re.fullmatch("[a-f0-9]{64}", manifest["sha256"]))
    url = f"https://github.com/{repo}/releases/download/v{version}/{name}"
    _fetch(url, _REPOS[product][1], out, size, manifest["sha256"])
