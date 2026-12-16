"""XCE Windows preview: install user-consented, hash-pinned core wheels locally."""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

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
        return ready(root)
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
            wheel = work / row["file"]
            fetch(row, wheel)
            unpack(wheel, stage, row)
        if not verify(stage, spec):
            raise ValueError("Unexpected aggregate core inventory")
        guard(destination)
        if destination.exists():
            return ready(root)
        stage.rename(destination)
    return ready(root)
