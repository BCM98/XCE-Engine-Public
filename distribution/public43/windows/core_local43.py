"""XCE Windows preview: install user-consented, hash-pinned core wheels locally."""
import json
import os
import re
import secrets
import socket
import sys
import tempfile
import time
from http.client import IncompleteRead, RemoteDisconnected
from pathlib import Path
from urllib.error import HTTPError, URLError

from public_factory import fetch, guard, unpack, verify


def inputs(root):
    if (sys.platform != "win32" or sys.implementation.name != "cpython"
            or sys.version_info[:2] != (3, 12) or sys.version_info[:3] < (3, 12, 10)
            or sys.version_info.releaselevel != "final"):
        raise ValueError("Official CPython 3.12.10 or newer 3.12 x64 release required")
    import platform
    if sys.maxsize <= 2**32 or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise ValueError("x64 CPython required")
    spec = json.loads((root / "core-local43.json").read_bytes())
    if set(spec) != {"factory_files", "factory_pin"} or not (
        isinstance(spec["factory_files"], int)
        and spec["factory_files"] > 0
        and re.fullmatch("[a-f0-9]{64}", spec["factory_pin"])
    ):
        raise ValueError("Invalid core inventory")
    local = Path(os.environ["LOCALAPPDATA"])
    if not local.is_absolute() or not local.is_relative_to(Path.home()):
        raise ValueError("Per-user runtime location required")
    destination = guard(local / "XCE-Public" / ("Core-Windows-x64-" + spec["factory_pin"][:16]))
    return destination, spec


def ready(root):
    destination, spec = inputs(root)
    if not destination.is_dir() or not verify(destination, spec):
        raise RuntimeError("Verified XCE core not installed; rerun official XCE setup")
    return destination


def install(root):
    """Called only by verified, interactive setup after the user selects consent."""
    destination, spec = inputs(root)
    if destination.exists():
        if not destination.is_dir():
            raise ValueError("Core cache path must be a directory")
        if verify(destination, spec):
            return destination
    lock = json.loads((root / "distribution" / "locks" / "Windows-x64.json").read_bytes())
    rows = [r for r in lock["wheels"] if r["profile"] == "CORE"]
    if lock["target"] != "Windows-x64" or lock["python"] != "3.12" or len(rows) != 6:
        raise ValueError("Unexpected Windows core lock")
    for row in rows:
        name = row["file"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+\.whl", name) or not re.fullmatch("[a-f0-9]{64}", row["sha256"]):
            raise ValueError("Unexpected wheel name or hash")
    guard(destination.parent).mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=guard(destination.parent)) as temporary:
        work = Path(temporary)
        stage = work / "core"
        stage.mkdir(mode=0o700)
        for row in rows:
            stage_wheel(row, work, stage)
        if not verify(stage, spec):
            raise ValueError("Unexpected aggregate core inventory")
        activate(stage, destination, spec)
    return ready(root)


def transient_download_error(exc):
    if isinstance(exc, HTTPError):
        return exc.code in {408, 500, 502, 503, 504}
    if isinstance(exc, URLError):
        exc = exc.reason
    return isinstance(exc, (TimeoutError, ConnectionResetError, ConnectionAbortedError,
                            IncompleteRead, RemoteDisconnected)) or (
        isinstance(exc, socket.gaierror) and exc.errno == socket.EAI_AGAIN
    )


def stage_wheel(row, work, stage):
    """Retry a temporary network failure once; never reuse an incomplete wheel."""
    for attempt in range(2):
        with tempfile.TemporaryDirectory(dir=work) as temp:
            wheel = Path(temp) / row["file"]
            try:
                fetch(row, wheel)
            except (OSError, IncompleteRead) as exc:
                if attempt or not transient_download_error(exc):
                    raise
            else:
                unpack(wheel, stage, row)
                return
        time.sleep(1)


def activate(stage, destination, spec):
    """Swap in a verified stage; preserve a corrupt per-user cache for recovery."""
    guard(destination)
    quarantine = None
    if destination.exists():
        if not destination.is_dir():
            raise ValueError("Core cache path must be a directory")
        if verify(destination, spec):
            return
        candidate = guard(destination.with_name(destination.name + "-invalid-" + secrets.token_hex(8)))
        destination.rename(candidate)
        quarantine = candidate
    try:
        stage.rename(destination)
    except OSError:
        guard(destination)
        if destination.is_dir() and verify(destination, spec):
            return
        if quarantine is not None and not destination.exists():
            guard(quarantine).rename(destination)
        raise
