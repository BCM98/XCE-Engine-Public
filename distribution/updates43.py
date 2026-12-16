"""Opt-in, per-user XCE release staging. Never starts an installer or changes the install."""

from __future__ import annotations

import base64
import json
import os
import platform
import secrets
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

from manage import save, sha
from vendor_bootstrap import is_pe_x64, safe_ancestry

from . import release_feed as feed
from .release_trust import valid_pin, verify_manifest, version_key

# Review/update both in the authenticated source BEFORE signing the first bootstrap build.
# There is no user, workspace, environment or network key override.
CURRENT_VERSION = "4.3.0-preview.2"
PUBLISHER_MODULUS = ""
REPO = "BCM98/XCE-Engine-Public"
INTERVAL = 86400
RESERVE = 64 * 1024 * 1024


def _directory(info):
    if (
        sys.platform != "win32"
        or sys.maxsize <= 2**32
        or platform.machine().lower() not in {"amd64", "x86_64"}
        or info.get("target") != "Windows-x64"
    ):
        return None
    path = Path(os.getenv("LOCALAPPDATA", ""))
    if not path.is_absolute() or not path.is_relative_to(Path.home()):
        raise ValueError("invalid profile")
    return path / "XCE" / "Updates"


def _checked(path):
    safe_ancestry(path)
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("not a regular file")
    return path


def _json(path):
    if not _checked(path).exists():
        return {}
    if path.stat().st_size > 16384:
        raise ValueError("invalid local state")
    obj = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(obj, dict):
        raise TypeError("invalid local state")
    return obj


def _allowed(path, install=False):
    data = _json(path)
    return (
        set(data) in ({"automatic", "schema"}, {"automatic", "schema", "install"})
        and data["automatic"] is True
        and type(data["schema"]) is int
        and data["schema"] == 1
        and type(data.get("install", False)) is bool
        and (not install or data.get("install") is True)
    )


def _seal(path, manifest):
    if (
        not _checked(path).is_file()
        or path.stat().st_size != manifest["size"]
        or sha(path) != manifest["sha256"]
        or not is_pe_x64(path)
    ):
        raise ValueError("unverified installer")


def _mark_internet(path):
    # Keep Windows' internet-zone protections on manually launched downloads.
    if sys.platform == "win32":
        with open(str(path) + ":Zone.Identifier", "xb") as zone:
            zone.write(b"[ZoneTransfer]\r\nZoneId=3\r\n")


class _Paused(Exception):
    pass


class _Writer:
    def __init__(self, file, cancelled):
        self.file, self.cancelled = file, cancelled

    def write(self, chunk):
        if self.cancelled.is_set():
            raise _Paused()
        return self.file.write(chunk)


class Updates:
    """Called by the loopback Launcher. All network and package I/O runs off its HTTP loop."""

    def __init__(self, info, *, root=None, replay=True):
        self.lock = threading.RLock()
        self.auto = False
        self.enabled = False
        self.can_install = False
        self.on_quit = False
        self.last_result = ""
        self.attempted = {}
        self.worker = None
        self.offer = None
        self.next_check = 0
        self.state = "idle"
        self._cancel = threading.Event()
        self.active_auto = False
        try:
            self.folder = _directory(info)
            if not self.folder:
                self.state = "unsupported"
                return
            if not valid_pin(PUBLISHER_MODULUS):
                self.state = "unconfigured"
                return
            safe_ancestry(self.folder)
            self.prefs = self.folder / "preferences.json"
            self.high = self.folder / "highest.json"
            self.receipt = self.folder / "staged.json"
            self.gate = self.folder / "staging.lock"
            self.auto = _allowed(self.prefs)
            self.on_quit = _allowed(self.prefs, install=True)
            if root is not None:
                from .install43 import managed

                self.can_install = managed(root)
                self.on_quit = self.on_quit and self.can_install
            last = _json(self.folder / "last-status.json").get("result")
            if last in ("applied", "failed", "blocked", "locked"):
                self.last_result = last
            self.attempted = _json(self.folder / "last-attempt.json")
            if self.attempted.get("result") == "pending":
                self.last_result = "failed"
            self.enabled = True
            # No network in a fresh/default install. Recheck any old signed cache locally.
            if replay and (_checked(self.receipt).exists() or self.auto):
                self._start("startup")
        except (ValueError, TypeError, OSError, RecursionError, RuntimeError):
            self.enabled = False
            self.state = "error"

    def pause(self):
        with self.lock:
            self._cancel.set()

    def _start(self, operation):
        if self.worker and self.worker.is_alive():
            raise RuntimeError("update in progress")
        self.state = {"download": "downloading", "reveal": "checking"}.get(operation, "checking")
        self._cancel = threading.Event()
        self.active_auto = operation in {"auto", "startup"} and self.auto
        self.worker = threading.Thread(target=self._run, args=(operation,), daemon=True)
        self.worker.start()

    def status(self, busy):
        with self.lock:
            working = bool(self.worker and self.worker.is_alive())
            if self.auto and self.enabled and not working and time.time() >= self.next_check:
                if busy:
                    self.state = "deferred"
                else:
                    self._start("auto")
                    working = True
            result = {
                "state": self.state,
                "enabled": self.enabled,
                "automatic": self.auto,
                "onQuit": self.on_quit,
                "canInstall": self.can_install,
                "outcome": self.last_result,
                "working": working,
                "busy": busy,
                "current": CURRENT_VERSION,
            }
            if self.state in {"available", "staged"} and self.offer:
                m, _, _, token = self.offer
                result.update(
                    version=m["version"],
                    size=m["size"],
                    filename=m["filename"],
                    sha256=m["sha256"],
                    protocol=m.get("install") == "per-user-nsis-s-v1"
                    and self.attempted.get("sha256") != m["sha256"],
                    token=token,
                )
            return result

    def quit_code(self):
        from .install43 import QUIT_TO_UPDATE, PROTOCOL

        with self.lock:
            if (
                self.enabled
                and self.can_install
                and self.auto
                and self.on_quit
                and self.state == "staged"
                and self.offer
                and self.offer[0].get("install") == PROTOCOL
                and self.attempted.get("sha256") != self.offer[0]["sha256"]
                and not (self.worker and self.worker.is_alive())
            ):
                return QUIT_TO_UPDATE
        return 0

    def action(self, key, payload, busy):
        with self.lock:
            if not self.enabled or not isinstance(payload, dict):
                raise ValueError("updates unavailable")
            if key == "updates-on-quit":
                if (
                    not self.can_install
                    or not self.auto
                    or set(payload) != {"enabled"}
                    or type(payload["enabled"]) is not bool
                ):
                    raise ValueError("install consent requires automatic downloads")
                save(
                    _checked(self.prefs),
                    {"schema": 1, "automatic": True, "install": payload["enabled"]},
                )
                self.on_quit = payload["enabled"]
            elif key == "updates-auto":
                if set(payload) != {"enabled"} or type(payload["enabled"]) is not bool:
                    raise ValueError("explicit choice required")
                value = payload["enabled"]
                if value != self.auto:
                    safe_ancestry(self.folder)
                    self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                    save(_checked(self.prefs), {"schema": 1, "automatic": value})
                    self.auto = value
                    self.on_quit = False
                    if not value:
                        self.pause()
                        if self.state == "deferred":
                            self.state = "idle"
                    else:
                        self.next_check = 0
            elif busy or (self.worker and self.worker.is_alive()):
                raise RuntimeError("busy")
            elif key == "updates-check" and payload == {"check": True} and payload["check"] is True:
                self._start("check")
            elif (
                key in {"updates-download", "updates-reveal"}
                and self.offer
                and set(payload) == {"token", "consent"}
                and payload["consent"] is True
                and payload["token"] == self.offer[3]
                and self.state == ("available" if key == "updates-download" else "staged")
            ):
                self._start(key.split("-")[1])
            else:
                raise ValueError("unknown or expired action")
            return self.status(busy)

    def _accept(self, m, body, signature):
        with self.lock:
            if self._cancel.is_set() or (self.active_auto and not _allowed(self.prefs)):
                raise _Paused()
            self.offer = m, body, signature, secrets.token_urlsafe(24)

    def _verify(self, body, signature, version):
        m = verify_manifest(
            body,
            signature,
            modulus=PUBLISHER_MODULUS,
            product="XCE",
            current=CURRENT_VERSION,
            tag="v" + version,
        )
        high = _json(self.high)
        if high:
            previous = high.get("version")
            if version_key(previous) > version_key(version) or (
                version == previous and high.get("sha256") != m["sha256"]
            ):
                raise ValueError("release rollback or replacement")
        return m

    def _restore(self):
        data = _json(self.receipt)
        if not data or version_key(data.get("version")) <= version_key(CURRENT_VERSION):
            return False
        body = base64.b64decode(data["body"], validate=True)
        signature = base64.b64decode(data["sig"], validate=True)
        m = self._verify(body, signature, data["version"])
        _seal(self.folder / m["filename"], m)
        self._accept(m, body, signature)
        return True

    def _check(self, automatic):
        now = int(time.time())
        due = self.folder / "checked.json"
        if automatic:
            if not _allowed(self.prefs):
                self.auto = False
                return "idle"
            last = _json(due).get("time")
            if type(last) is int and 0 <= now - last < INTERVAL:
                self.next_check = last + INTERVAL
                return "staged" if self._restore() else "recent"
        self.next_check = now + INTERVAL
        try:
            latest = feed.latest(
                repo=REPO,
                product="XCE",
                current=CURRENT_VERSION,
                modulus=PUBLISHER_MODULUS,
                evidence=True,
            )
        except FileNotFoundError:
            save(_checked(due), {"time": now})
            return "empty"
        if self._cancel.is_set():
            raise _Paused()
        if latest is None:
            save(_checked(due), {"time": now})
            return "current"
        m, body, signature = latest
        self._verify(body, signature, m["version"])
        save(_checked(self.high), {"version": m["version"], "sha256": m["sha256"]})
        self._accept(m, body, signature)
        if automatic or _checked(self.folder / m["filename"]).exists():
            state = self._stage()
            save(_checked(due), {"time": now})
            return state
        return "available"

    def _stage(self):
        m, body, signature, _ = self.offer
        self._verify(body, signature, m["version"])
        path = _checked(self.folder / m["filename"])
        if self._cancel.is_set():
            raise _Paused()
        if not path.exists():
            if shutil.disk_usage(self.folder).free < m["size"] + RESERVE:
                return "space"
            self.state = "downloading"
            with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
                part = Path(tmp) / "update.part"
                with part.open("xb") as out:
                    feed.download(repo=REPO, manifest=m, out=_Writer(out, self._cancel))
                    out.flush()
                    os.fsync(out.fileno())
                _seal(part, m)
                _mark_internet(part)
                self._verify(body, signature, m["version"])
                with self.lock:
                    if self._cancel.is_set() or (self.active_auto and not _allowed(self.prefs)):
                        raise _Paused()
                    # No replace: a concurrent or unknown file may not be overwritten.
                    if sys.platform == "win32":
                        part.rename(_checked(path))
                    else:
                        os.link(part, _checked(path))
                        part.unlink()
        _seal(path, m)
        receipt = {
            "version": m["version"],
            "body": base64.b64encode(body).decode(),
            "sig": base64.b64encode(signature).decode(),
        }
        old = _json(self.receipt)
        save(_checked(self.receipt), receipt)
        save(_checked(self.folder / "checked.json"), {"time": int(time.time())})
        if old and old.get("version") != m["version"]:
            self._retire(old, m)
        self._accept(m, body, signature)
        return "staged"

    def _retire(self, old, new):
        # Only evict an older, authenticated package from our own staging folder.
        try:
            m = verify_manifest(
                base64.b64decode(old["body"], validate=True),
                base64.b64decode(old["sig"], validate=True),
                modulus=PUBLISHER_MODULUS,
                product="XCE",
                current="0.0.0",
                tag="v" + old["version"],
            )
            if version_key(m["version"]) < version_key(new["version"]):
                path = self.folder / m["filename"]
                _seal(path, m)
                path.unlink()
        except (OSError, ValueError, TypeError, KeyError):
            pass  # Unknown/modified files stay untouched.

    def _run(self, operation):
        state = "error"
        try:
            safe_ancestry(self.folder)
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            with closing(sqlite3.connect(_checked(self.gate), timeout=0)) as guard:
                guard.execute("BEGIN EXCLUSIVE")
                if self._cancel.is_set():
                    raise _Paused()
                if operation == "startup" and not self.auto:
                    state = "staged" if self._restore() else "idle"
                elif operation in {"startup", "auto", "check"}:
                    state = self._check(operation != "check")
                elif operation == "download":
                    state = self._stage()
                elif operation == "reveal":
                    requested = self.offer[0]
                    if not self._restore() or self.offer[0] != requested:
                        raise ValueError("no verified cache")
                    if self._cancel.is_set():
                        raise _Paused()
                    os.startfile(str(self.folder), "explore")  # Windows folder only, not file.
                    state = "staged"
        except _Paused:
            state = "deferred" if self.auto else "idle"
        except (ValueError, KeyError, TypeError, RecursionError, RuntimeError):
            state = "invalid"
        except (OSError, sqlite3.Error):
            state = "error"
        finally:
            with self.lock:
                if self._cancel.is_set():
                    state = "deferred" if self.auto else "idle"
                    self.next_check = 0
                elif state in {"error", "invalid"}:
                    self.next_check = time.time() + INTERVAL
                self.state = state
