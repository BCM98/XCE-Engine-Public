"""All update tests use isolated fixtures. No real update, signing identity or installer."""

import hashlib
import io
import json
import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "distribution"))
from distribution import updates43 as u  # noqa: E402

# Only PE header markers: test payload is neither software nor a real installer.
PE = b"MZ" + bytes(58) + bytes([64, 0, 0, 0]) + b"PE\x00\x00\x64\x86"
API = f"https://api.github.com/repos/{u.REPO}/releases/latest"


class Response(io.BytesIO):
    status = 200

    def __init__(self, url, data):
        super().__init__(data)
        self.url = url
        self.headers = {"Content-Length": str(len(data))}

    def geturl(self):
        return self.url


class Feed:
    """Synthetic signed GitHub release through the real trust, limits and staging code."""

    def __init__(self, folder):
        from cryptography.hazmat.primitives.asymmetric import rsa

        self.folder = folder
        self.calls = []
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        self.pin = format(self.key.public_key().public_numbers().n, "x")
        self.release()

    def release(self, version="4.4.0", payload=PE, **changes):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        self.filename = f"XCE-{version}-Windows-x64-Setup.exe"
        prefix = f"https://github.com/{u.REPO}/releases"
        m = dict(
            schema=1,
            product="XCE",
            version=version,
            platform="windows-x64",
            filename=self.filename,
            size=len(payload),
            sha256=hashlib.sha256(payload).hexdigest(),
            expires="2099-12-31T23:59:59Z",
        )
        m.update(changes)
        self.body = json.dumps(m).encode()
        self.sig = self.key.sign(self.body, padding.PKCS1v15(), hashes.SHA256())
        assets = []
        self.data = {}
        for name, content in [
            (self.filename, payload),
            ("update.json", self.body),
            ("update.json.sig", self.sig),
        ]:
            url = f"{prefix}/download/v{version}/{name}"
            self.data[url] = content
            assets.append(
                dict(
                    state="uploaded",
                    browser_download_url=url,
                    name=name,
                    size=len(content),
                    digest="sha256:" + hashlib.sha256(content).hexdigest(),
                )
            )
        self.meta = dict(
            prerelease=False,
            draft=False,
            tag_name="v" + version,
            html_url=f"{prefix}/tag/v{version}",
            assets=assets,
        )

    def open(self, request, timeout):
        url = request.full_url
        self.calls.append(url)
        if url == API:
            if self.meta is None:
                raise HTTPError(url, 404, "absent", {}, None)
            return Response(url, json.dumps(self.meta).encode())
        return Response(url, self.data[url])


@pytest.fixture
def fake(tmp_path, monkeypatch):
    pytest.importorskip("cryptography", reason="install cryptography for signed-release fixtures")
    f = Feed(tmp_path / "profile" / "cache")
    monkeypatch.setattr(u, "_directory", lambda info: f.folder)
    monkeypatch.setattr(u, "PUBLISHER_MODULUS", f.pin)
    monkeypatch.setattr(u.feed.http, "build_opener", lambda *_: f)
    return f


def done(obj):
    if obj.worker:
        obj.worker.join(timeout=10)
        assert not obj.worker.is_alive()
    return obj.status(False)


def auto(obj):
    obj.action("updates-auto", {"enabled": True}, False)
    return done(obj)


def check(obj):
    obj.action("updates-check", {"check": True}, False)
    return done(obj)


def test_nopin_and_unsupported(monkeypatch, tmp_path):
    monkeypatch.setattr(u, "_directory", lambda info: None)
    assert u.Updates({}).status(False)["state"] == "unsupported"
    monkeypatch.setattr(u, "_directory", lambda info: tmp_path)
    monkeypatch.setattr(u, "PUBLISHER_MODULUS", "")
    obj = u.Updates({})
    assert obj.status(False)["state"] == "unconfigured"
    with pytest.raises(ValueError):
        obj.action("updates-check", {"check": True}, False)
    assert not list(tmp_path.iterdir())


def test_manual_and_scoped_consent(fake, monkeypatch):
    obj = u.Updates({})
    assert done(obj)["state"] == "idle" and not fake.calls
    for bad in [{}, {"enabled": 1}, {"enabled": "true"}, {"enabled": True, "url": "ignored"}]:
        with pytest.raises(ValueError):
            obj.action("updates-auto", bad, False)
    with pytest.raises(RuntimeError):
        obj.action("updates-check", {"check": True}, True)
    assert not fake.calls
    m = check(obj)
    assert m["state"] == "available" and len(fake.calls) == 3
    for bad in [{"consent": 1, "token": m["token"]}, {"token": "stale", "consent": True}]:
        with pytest.raises(ValueError):
            obj.action("updates-download", bad, False)
    obj.action("updates-download", {"consent": True, "token": m["token"]}, False)
    r = done(obj)
    assert r["state"] == "staged" and len(fake.calls) == 4
    assert (fake.folder / fake.filename).read_bytes() == PE
    assert not r["automatic"]
    shown = []
    monkeypatch.setattr(os, "startfile", lambda *a: shown.append(a), raising=False)
    obj.action("updates-reveal", {"consent": True, "token": r["token"]}, False)
    r = done(obj)
    assert shown == [(str(fake.folder), "explore")]
    (fake.folder / fake.filename).write_bytes(b"changed")
    obj.action("updates-reveal", {"consent": True, "token": r["token"]}, False)
    assert done(obj)["state"] == "invalid" and len(shown) == 1


def test_startup_auto_throttle_replacement_and_disable(fake):
    obj = u.Updates({})
    assert auto(obj)["state"] == "staged"
    a = fake.folder / fake.filename
    assert len(fake.calls) == 4
    assert done(u.Updates({}))["state"] == "staged" and len(fake.calls) == 4
    (fake.folder / "checked.json").write_text('{"time":0}')
    fake.release("4.10.0")
    new = u.Updates({})
    assert done(new)["state"] == "staged" and len(fake.calls) == 8
    assert not a.exists()
    assert [p.name for p in fake.folder.glob("*.exe")] == [fake.filename]
    new.action("updates-auto", {"enabled": False}, False)
    assert done(u.Updates({}))["automatic"] is False and len(fake.calls) == 8


def test_defer_and_resume(fake):
    obj = u.Updates({})
    assert obj.action("updates-auto", {"enabled": True}, True)["state"] == "deferred"
    assert not fake.calls
    obj.status(False)
    assert done(obj)["state"] == "staged"


def test_cancel_during_transfer(fake, monkeypatch):
    begin, resume = threading.Event(), threading.Event()
    original = u.feed.download

    def slow(**opts):
        begin.set()
        assert resume.wait(timeout=5)
        original(**opts)

    monkeypatch.setattr(u.feed, "download", slow)
    obj = u.Updates({})
    obj.action("updates-auto", {"enabled": True}, False)
    assert begin.wait(timeout=5)
    obj.action("updates-auto", {"enabled": False}, False)
    resume.set()
    assert done(obj)["state"] == "idle"
    assert not list(fake.folder.rglob("*.part")) and not list(fake.folder.rglob("*.exe"))


@pytest.mark.parametrize(
    "scenario",
    [
        "corrupt",
        "bad-signature",
        "foreign",
        "redirect",
        "pre",
        "expired",
        "not-pe",
        "size",
        "same",
        "old",
        "none",
        "storage",
        "hardlink",
    ],
)
def test_fail_closed(fake, monkeypatch, scenario):
    expected = "invalid"
    if scenario == "corrupt":
        fake.data[fake.meta["assets"][0]["browser_download_url"]] = b"X" * len(PE)
    if scenario == "bad-signature":
        asset = fake.meta["assets"][2]
        fake.data[asset["browser_download_url"]] = bytes(384)
        asset["digest"] = "sha256:" + hashlib.sha256(bytes(384)).hexdigest()
    if scenario == "foreign":
        fake.release(product="AST")
    if scenario == "redirect":
        fake.meta["assets"][1]["browser_download_url"] = "https://example.invalid/update.json"
    if scenario == "pre":
        fake.meta["prerelease"] = True
    if scenario == "expired":
        fake.release(expires="2000-01-01T00:00:00Z")
    if scenario == "not-pe":
        fake.release(payload=b"not-an-installer")
    if scenario == "size":
        fake.release(size=len(PE) + 1)
    if scenario == "same":
        fake.release("4.3.0")
        monkeypatch.setattr(u, "CURRENT_VERSION", "4.3.0")
        expected = "current"
    if scenario == "old":
        fake.release("4.2.0")
        expected = "current"
    if scenario == "none":
        fake.meta = None
        expected = "empty"
    if scenario == "storage":
        monkeypatch.setattr(u.shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
        expected = "space"
    if scenario == "hardlink":
        fake.folder.mkdir(parents=True)
        other = fake.folder.parent / "other"
        other.write_bytes(PE)
        os.link(other, fake.folder / fake.filename)
    result = auto(u.Updates({}))
    assert result["state"] == expected and "token" not in result
    if scenario != "hardlink":
        assert not list(fake.folder.rglob("*.exe"))
    else:
        assert other.read_bytes() == PE
    assert not list(fake.folder.rglob("*.part"))


def test_rollback_and_same_version_change_rejected(fake):
    fake.release("4.9.0")
    obj = u.Updates({})
    assert auto(obj)["state"] == "staged"
    exact = fake.folder / fake.filename
    fake.release("4.8.0")
    assert check(obj)["state"] == "invalid"
    fake.release("4.9.0", payload=PE + b"changed")
    assert check(obj)["state"] == "invalid"
    assert exact.read_bytes() == PE


def test_redirect_filters():
    base = "https://release-assets.githubusercontent.com/github-production-release-asset-2e65be/1498209891/ab3cc0f0-5c19-4a31-abcd-59ea1adec123"
    assert u.feed._cdn(base + "?signed-query", 1498209891)
    for url in [
        base.replace("https:", "http:"),
        base + "#other",
        base.replace(".com", ".com.evil.test"),
        base.replace("1498209891", "1"),
    ]:
        assert not u.feed._cdn(url, 1498209891)


def test_no_network_if_local_preference_is_not_a_boolean(fake):
    fake.folder.mkdir(parents=True)
    pref = fake.folder / "preferences.json"
    pref.write_text('{"automatic":1, "schema":1}')
    obj = u.Updates({})
    assert not done(obj)["automatic"] and not fake.calls
    pref.write_text("[true]")
    assert done(u.Updates({}))["state"] == "error"
    assert not fake.calls


def test_auto_request_retries_after_a_job_interrupt(fake, monkeypatch):
    begin, resume = threading.Event(), threading.Event()
    original = u.feed.download

    def slow(**opts):
        begin.set()
        assert resume.wait(timeout=5)
        original(**opts)

    monkeypatch.setattr(u.feed, "download", slow)
    obj = u.Updates({})
    obj.action("updates-auto", {"enabled": True}, False)
    assert begin.wait(timeout=5)
    obj.pause()
    resume.set()
    obj.worker.join(timeout=7)
    assert obj.status(True)["state"] == "deferred"
    assert not list(fake.folder.rglob("*.exe"))
    obj.status(False)
    assert done(obj)["state"] == "staged"


def test_default_authenticode_and_missing_production_pin(tmp_path):
    from distribution import install43 as upgrade

    assert not upgrade.check_authenticode(tmp_path / "not-a-real-file.exe", "")
    assert not upgrade.configured()
    assert not upgrade.managed(tmp_path)
    assert not u.Updates({}).quit_code()


def test_protocol_must_be_signed_and_explicit(fake):
    fake.release(install="external-script")
    assert auto(u.Updates({}))["state"] == "invalid"
    fake.release()
    obj = u.Updates({})
    assert auto(obj)["state"] == "staged"
    obj.can_install = True
    obj.action("updates-on-quit", {"enabled": True}, False)
    assert obj.quit_code() == 0


def test_install_requires_separate_opt_in(fake):
    from distribution import install43 as upgrade

    fake.release(install=upgrade.PROTOCOL)
    obj = u.Updates({})
    obj.can_install = True
    with pytest.raises(ValueError):
        obj.action("updates-on-quit", {"enabled": True}, False)
    assert auto(obj)["state"] == "staged"
    assert obj.quit_code() == 0
    for requested in [1, "1", ["true"], None]:
        with pytest.raises(ValueError):
            obj.action("updates-on-quit", {"enabled": requested}, False)
    obj.action("updates-on-quit", {"enabled": True}, False)
    assert obj.quit_code() == upgrade.QUIT_TO_UPDATE
    obj.action("updates-auto", {"enabled": False}, False)
    assert obj.quit_code() == 0
    assert not u._allowed(obj.prefs, install=True)


@pytest.mark.parametrize(
    "case",
    ["missing_auth", "elevated", "consent_revoked", "modified", "unavailable", "failed", "success"],
)
def test_handoff_policy_without_executing_anything(case, fake, monkeypatch, tmp_path):
    from contextlib import nullcontext
    from distribution import install43 as upgrade

    fake.release(install=upgrade.PROTOCOL)
    obj = u.Updates({})
    obj.can_install = True
    assert auto(obj)["state"] == "staged"
    obj.action("updates-on-quit", {"enabled": True}, False)
    root = tmp_path / "installed"
    root.mkdir()
    (root / "manifest.json").write_text('{"target":"Windows-x64","modules":["CORE","STUDIO"]}')
    monkeypatch.setattr(upgrade, "managed", lambda path: path == root)
    monkeypatch.setattr(upgrade, "active", lambda base: root)
    monkeypatch.setattr(upgrade, "locked_setup", lambda *a, **k: nullcontext())

    def guard(path, *, exclusive):
        assert exclusive is True and path.name == "session.lock"
        if case == "unavailable":
            raise OSError("still busy")
        return nullcontext()

    monkeypatch.setattr(upgrade, "session_lock", guard)

    def trust(path, pin, *, product, version):
        assert path == fake.folder / fake.filename and product == "XCE" and version == "4.4.0"
        if case == "consent_revoked":
            obj.action("updates-on-quit", {"enabled": False}, False)
        return case != "missing_auth"

    monkeypatch.setattr(upgrade, "check_authenticode", trust)
    monkeypatch.setattr(upgrade, "standard_token", lambda: case != "elevated")
    if case == "modified":
        (fake.folder / fake.filename).write_bytes(b"changed")
    # No CreateProcess or executable in this fixture: record intent only.
    requests = []

    def recorder(path):
        requests.append(path)
        return case == "success"

    monkeypatch.setattr(upgrade, "_run_setup", recorder)
    monkeypatch.setattr(upgrade, "_is_success", lambda *a: True)
    state = upgrade.after_exit(root)
    assert state == {"unavailable": "locked", "failed": "failed", "success": "applied"}.get(
        case, "blocked"
    )
    if case in {"success", "failed"}:
        assert upgrade.after_exit(root) == "previous"
        assert requests == [fake.folder / fake.filename]
    else:
        assert not requests
