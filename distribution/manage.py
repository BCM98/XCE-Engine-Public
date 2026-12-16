"""Offline, side-by-side Preview installs. Run from verified media with Python -I -B."""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODULES = {"CORE", "STUDIO", "FACTORY", "SDK", "AI"}
CHANNELS = ("development", "preview", "stable")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf8") as f:
        json.dump(value, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def safe(path):
    if any(p.is_symlink() or p.is_junction() for p in [path, *path.parents]):
        raise ValueError("linked installation path")
    return path


def target():
    machine = platform.machine().lower()
    if sys.maxsize <= 2**32 or sys.version_info[:2] != (3, 12):
        raise ValueError("CPython 3.12 x64/arm64 required")
    if os.name == "nt" and sys.getwindowsversion().major < 10:
        raise ValueError("Windows 10 or newer required")
    osname = {"Darwin": "macOS"}.get(platform.system(), platform.system())
    return (
        osname
        + "-"
        + {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}[machine]
    )


def files(path):
    result = {}
    for p in path.rglob("*"):
        if p.is_symlink() or p.is_junction():
            raise ValueError("linked member")
        if p.is_dir():
            continue
        if not p.is_file() or p.stat().st_nlink != 1:
            raise ValueError("invalid file")
        if p != path / "manifest.json":
            result[p.relative_to(path).as_posix()] = sha(p)
    return result


def verify(path, pin, channel):
    safe(path)
    manifest = path / "manifest.json"
    if sha(safe(manifest)) != pin:
        raise ValueError("inventory pin mismatch")
    info = json.loads(manifest.read_bytes())
    if (
        info["target"] != target()
        or info["channel"] != channel
        or info["format"] != 1
        or not re.fullmatch("[a-f0-9]{40}", info["commit"])
    ):
        raise ValueError("incompatible channel, target or schema")
    if files(path) != info["files"]:
        raise ValueError("changed payload")
    return info


def selected(key, profiles):
    for prefix, module in [
        ("factory/", "FACTORY"),
        ("ai/", "AI"),
        ("demo/", "STUDIO"),
        ("adapters/unity", "SDK"),
        ("adapters/web40", "SDK"),
    ]:
        if key.startswith(prefix):
            return module in profiles
    return True


def python(path):
    return str(path / "runtime/python.exe") if os.name == "nt" else sys.executable


def check(path):
    for action in ("audit", "dependencies", "doctor"):
        subprocess.run(
            [python(path), "-I", "-B", "-X", "utf8", path / "start.py", action],
            check=True,
            timeout=120,
            cwd=path,
            stdout=sys.stderr,
        )


def active(base, slot="active"):
    state = json.loads(safe(base / "state.json").read_bytes())
    entry = state[slot]
    if not entry or not re.fullmatch("[0-9a-f]{16}", entry["folder"]):
        raise ValueError("no release in slot")
    path = safe(base / entry["folder"])
    verify(path, entry["pin"], state["channel"])
    return path


def change(base, action, pin=None, profiles=None, channel="preview", source=ROOT, *, auto=False):
    base = safe(Path(os.path.abspath(base)))
    if base.is_relative_to(source) or source.is_relative_to(base):
        raise ValueError("use separate installation media")
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    flag = safe(base / "state.json")
    if not flag.exists() and any(p.name != ".lock" for p in base.iterdir()):
        raise ValueError("choose an empty directory")
    if os.name == "nt" and len(str(base)) > 96:
        raise ValueError("choose a shorter local installation path")
    with closing(sqlite3.connect(safe(base / ".lock"), timeout=0)) as db:
        db.execute("BEGIN EXCLUSIVE")
        state = (
            json.loads(flag.read_bytes())
            if flag.exists()
            else {"active": None, "previous": None, "channel": channel}
        )
        if state["channel"] != channel:
            raise ValueError("channel switch requires new directory")
        if action == "rollback":
            previous = active(base, "previous")
            check(previous)
            state["active"], state["previous"] = state["previous"], state["active"]
        elif action == "uninstall":
            # Remove only verified managed trees. User projects always live outside this directory.
            paths = [active(base, k) for k in ("active", "previous") if state[k]]
            for entry in state.get("retired", []):
                if not re.fullmatch("[a-f0-9]{16}", entry["folder"]):
                    raise ValueError("invalid folder")
                path = safe(base / entry["folder"])
                try:
                    verify(path, entry["pin"], channel)
                except (ValueError, OSError):
                    continue
                if path not in paths:
                    paths.append(path)
            save(flag, {"active": None, "previous": None, "channel": channel})
            for path in paths:
                shutil.rmtree(path)
            return {"removed": len(paths)}
        else:
            if action not in {"install", "repair", "update"}:
                raise ValueError("unknown operation")
            if not state["active"] and action != "install":
                raise ValueError("no current installation")
            if action == "update":
                active(base)
            info = verify(source, pin, channel)
            if auto:
                if action != "update" or profiles or info["target"] != "Windows-x64":
                    raise ValueError("invalid unattended update")
                # Read only the embedded release policy from the verified new media.
                sys.path.insert(0, str(source))
                from distribution.install43 import managed
                from distribution.release_trust import version_key
                from distribution.updates43 import CURRENT_VERSION
                prior = active(base)
                old = json.loads((prior / "manifest.json").read_bytes())
                if (not managed(prior) or info.get("update_version") != CURRENT_VERSION
                        or "-" in CURRENT_VERSION
                        or version_key(CURRENT_VERSION) <= version_key(old.get("update_version"))):
                    raise ValueError("automatic downgrade or incompatible media")
            if action == "repair" and state["active"]["commit"] != info["commit"]:
                raise ValueError("use the same release for repair")
            choice = set(profiles or (state["active"] or {}).get("modules", info["modules"])) | {
                "CORE"
            }
            if "AI" in choice:
                choice.add("FACTORY")
            if not choice <= set(info["modules"]) or not choice <= MODULES:
                raise ValueError("module unavailable")
            length = sum(
                (source / key).stat().st_size for key in info["files"] if selected(key, choice)
            )
            if shutil.disk_usage(base).free < length + 67108864:
                raise OSError("insufficient disk space")
            folder = os.urandom(8).hex()
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                stage = Path(tmp) / "app"
                newfiles = {k: v for k, v in info["files"].items() if selected(k, choice)}
                for key in newfiles:
                    path = stage / key
                    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    shutil.copy2(source / key, path)
                save(
                    stage / "manifest.json", {**info, "files": newfiles, "modules": sorted(choice)}
                )
                staged_pin = sha(stage / "manifest.json")
                verify(stage, staged_pin, channel)
                check(stage)
                verify(stage, staged_pin, channel)
                stage.rename(base / folder)
            old = state["previous"]
            if action == "repair":
                old = state["active"]
            else:
                state["previous"] = state["active"]
            state["active"] = {
                "folder": folder,
                "commit": info["commit"],
                "modules": sorted(choice),
                "pin": staged_pin,
            }
            if old:
                state.setdefault("retired", []).append(old)
        save(flag, state)
        return state


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action",
        choices=[
            "verify",
            "install",
            "update",
            "repair",
            "rollback",
            "uninstall",
            "launch",
            "check",
        ],
    )
    p.add_argument("directory", type=Path)
    p.add_argument("--pin")
    p.add_argument("--auto-update", action="store_true")
    p.add_argument("--modules", nargs="+", choices=sorted(MODULES))
    p.add_argument("--channel", choices=CHANNELS, default="preview")
    a, extra = p.parse_known_args()
    if a.auto_update and a.action != "update":
        p.error("only update supports --auto-update")
    if extra and a.action != "launch":
        p.error("unexpected arguments")
    if a.action == "verify":
        info = verify(ROOT, a.pin, a.channel)
        print(info["commit"], info["target"])
    elif a.action in ("launch", "check"):
        path = active(safe(Path(os.path.abspath(a.directory))))
        if a.action == "check":
            check(path)
        else:
            code = subprocess.run(
                [python(path), "-I", "-B", path / "start.py", *extra], check=False
            ).returncode
            # A regular, managed Launcher explicitly quit after its jobs finished.
            # Its HTTP server is gone. Keep this wrapper alive only for the side-by-side update.
            if (code == 78 and os.name == "nt" and extra in ([], ["launcher"])
                    and ROOT == path.parent.parent / "tools"
                    and active(path.parent) == path):
                sys.path.insert(0, str(path))
                from distribution.install43 import after_exit
                after_exit(path)
                return 0
            return code
    else:
        print(json.dumps(change(a.directory, a.action, a.pin, a.modules, a.channel, auto=a.auto_update)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
