"""One unattended update only after the normal per-user Launcher's clean exit."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path

from manage import active, save
from vendor_bootstrap import safe_ancestry

from . import updates43 as up
from .win_gate import locked_setup, session_lock
from .win_verify import _system, check_authenticode, standard_token

# Separate, reviewed SHA-256 pin of the Windows code signing leaf certificate's DER.
PUBLISHER_CERT_SHA256 = ""
QUIT_TO_UPDATE = 78
PROTOCOL = "per-user-nsis-s-v1"


def configured():
    return bool(
        up.valid_pin(up.PUBLISHER_MODULUS)
        and re.fullmatch(r"[a-fA-F0-9]{64}", PUBLISHER_CERT_SHA256)
    )


def managed(root):
    if sys.platform != "win32" or not configured() or not standard_token():
        return False
    base = Path(os.getenv("LOCALAPPDATA", "")) / "XCE-Preview" / "releases"
    return (
        root.parent == base
        and bool(re.fullmatch("[0-9a-f]{16}", root.name))
        and base.is_absolute()
        and base.is_relative_to(Path.home())
    )


@contextmanager
def session(info):
    if not configured() or info.get("target") != "Windows-x64":
        yield
        return
    directory = up._directory(info)
    if directory is None:
        raise ValueError("invalid installation")
    safe_ancestry(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    guard = up._checked(directory / "session.lock")
    if not guard.exists():
        try:
            guard.touch(exist_ok=False)
        except FileExistsError:
            pass
    with session_lock(up._checked(guard)):
        yield


def _run_setup(path):
    # No release, HTTP or UI data may provide arguments, switches or a destination.
    system = _system()
    result = subprocess.run(
        [str(path), "/S", "/XCE-UPDATE-1"],
        cwd=system,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def _is_success(root, m, prior):
    base = root.parent
    current = active(base)
    if current == root or active(base, "previous") != root:
        return False
    info = json.loads((current / "manifest.json").read_bytes())
    return (
        info.get("update_version") == m["version"]
        and info["target"] == "Windows-x64"
        and set(info["modules"]) == set(prior["modules"])
    )


def _apply(root, info, updates):
    if not up._allowed(updates.prefs, install=True) or not updates._restore():
        return "blocked"
    m, body, signature, _ = updates.offer
    if m.get("install") != PROTOCOL or active(root.parent) != root:
        return "blocked"
    file = updates.folder / m["filename"]
    ident = {"version": m["version"], "sha256": m["sha256"]}
    attempt = up._checked(updates.folder / "last-attempt.json")
    record = up._json(attempt)
    if record and all(record.get(k) == v for k, v in ident.items()):
        return "previous"
    with locked_setup(file):
        up._seal(file, m)
        if not check_authenticode(file, PUBLISHER_CERT_SHA256, product="XCE", version=m["version"]):
            save(attempt, {**ident, "result": "blocked"})
            return "blocked"
        # Revalidate inside both interlocks after the OS trust check, just before launch.
        updates._verify(body, signature, m["version"])
        up._seal(file, m)
        if (
            not standard_token()
            or not up._allowed(updates.prefs, install=True)
            or active(root.parent) != root
        ):
            return "blocked"
        save(attempt, {**ident, "result": "pending"})
        state = "failed"
        try:
            if _run_setup(file) and _is_success(root, m, info):
                state = "applied"
        finally:
            save(attempt, {**ident, "result": state})
        return state


def after_exit(root):
    """Called only by the verified manage.py wrapper, not by the Launcher web server."""
    if not managed(root):
        return "blocked"
    info = json.loads((root / "manifest.json").read_bytes())
    updates = up.Updates(info, replay=False)
    if not updates.enabled or not updates.on_quit:
        return "blocked"
    status = up._checked(updates.folder / "last-status.json")
    result = "blocked"
    try:
        with session_lock(up._checked(updates.folder / "session.lock"), exclusive=True):
            with closing(sqlite3.connect(up._checked(updates.gate), timeout=0)) as guard:
                guard.execute("BEGIN EXCLUSIVE")
                result = _apply(root, info, updates)
    except (OSError, sqlite3.Error, subprocess.SubprocessError):
        result = "locked"
    except (ValueError, TypeError, KeyError, RuntimeError, RecursionError):
        result = "blocked"
    if result != "previous":
        save(status, {"result": result})
    return result
