"""Validated jobs for rebuilding the two offline Studio samples."""

import hashlib
import json
import re
import secrets
from pathlib import Path

from manage import safe, save, sha

PROFILES = {"AUTO", "XCE_RTX3050_4GB_OPTIMIZED"}
REAL = {"real-female", "real-male"}
ASSETS = {
    "master.glb": "master.glb",
    "preview.png": "view-000.png",
    "XCE-3D-Handoff.zip": "XCE-3D-Handoff.zip",
}
STATES = {"CACHED", "EXECUTED", "REBUILT"}
MAX_ASSET_BYTES = 64 * 1024 * 1024


def settings(payload, *, factory=False):
    if not isinstance(payload, dict) or set(payload) != {"edit", "hardware"}:
        raise ValueError("invalid request")
    preset = payload["hardware"]
    if not isinstance(preset, str) or preset not in PROFILES:
        raise ValueError("invalid hardware policy")
    data = payload["edit"]
    allowed = ({"male", "variant", "creature"} if factory else {"male", "creature"}) | REAL
    if not isinstance(data, dict) or data.get("profile") not in allowed:
        raise ValueError("unsupported Studio sample")
    from premium41.master import Edit

    edit = Edit.model_validate(data)
    edit.apply({key: 1.0 for key in ("arm", "build", "length")})
    return edit.model_dump(), preset


class StudioJob:
    def __init__(self, projects: Path, edits, hardware, *, count=4, size=256, delivery="3d"):
        raw = json.dumps(edits, sort_keys=True, allow_nan=False).encode("utf-8")
        self.edits = edits
        self.hardware = hardware
        self.count, self.size, self.delivery = count, size, delivery
        config = f"{hardware}:{count}:{size}".encode("ascii")
        key = hashlib.sha256(raw + b"\x00" + config)
        self.cache = safe(projects / ("workbench-" + key.hexdigest()))
        key.update(b"\x00" + delivery.encode("ascii"))
        self.id = key.hexdigest()
        self.cache.mkdir(mode=0o700, exist_ok=True)
        home = safe(projects / ".studio")
        home.mkdir(mode=0o700, exist_ok=True)
        self.input = safe(home / (self.id + ".json"))
        if self.input.exists() and json.loads(self.input.read_bytes()) != edits:
            raise ValueError("Studio preset file changed")
        if not self.input.exists():
            save(self.input, edits)
        self.receipt = safe(home / (self.id + "-" + secrets.token_hex(8) + ".result"))
        self.result = None
        self.error = None
        self.proc = None

    def start(self, spawn):
        safe(self.cache / "STOP").unlink(missing_ok=True)
        self.proc = spawn(
            [
                "produce",
                self.edits["profile"],
                self.cache,
                "--edit",
                self.input,
                "--count",
                str(self.count),
                "--size",
                str(self.size),
                "--delivery",
                self.delivery,
            ],
            self.hardware,
            self.receipt,
        )
        return self

    def status(self):
        code = self.proc.poll()
        if code is None:
            return {"state": "building"}
        if code != 0 or self.error:
            return {"state": "stopped" if (self.cache / "STOP").exists() else "failed"}
        if self.result is None:
            try:
                self.result = self.verify()
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError):
                self.error = True
                return {"state": "failed"}
        return {
            "state": "ready",
            "directory": self.id + "/",
            "sha256": self.result["master.glb"][1],
            "handoff_sha256": self.result["XCE-3D-Handoff.zip"][1],
            "steps": self.steps,
            "elapsed_seconds": self.elapsed,
        }

    def verify(self):
        from xce.sdk42 import open_master

        receipt = json.loads(safe(self.receipt).read_bytes())
        master = safe(Path(receipt["master"]))
        if not master.is_absolute() or not master.resolve().is_relative_to(self.cache.resolve()):
            raise ValueError("output outside job workspace")
        if not re.fullmatch(r"[a-f0-9]{64}", receipt["inventory"]):
            raise ValueError("invalid inventory")
        opened = open_master(master, receipt["inventory"])
        expected = {"master", "handoff"} | ({"sprites"} if self.delivery == "all" else set())
        self.steps, self.elapsed = receipt["steps"], receipt["elapsed_seconds"]
        if (
            not isinstance(self.steps, dict)
            or self.steps.keys() != expected
            or not all(state in STATES for state in self.steps.values())
            or type(self.elapsed) not in (float, int)
            or not 0 <= self.elapsed < 86_400
            or receipt["delivery"] != self.delivery
            or opened["master"]["plan"]["size"] != self.size
            or opened["master"]["plan"]["count"] != self.count
        ):
            raise ValueError("wrong workflow receipt")
        archive = safe(Path(receipt["handoff"]))
        if (
            not archive.is_absolute()
            or not archive.resolve().is_relative_to(self.cache.resolve())
            or archive.name != ASSETS["XCE-3D-Handoff.zip"]
            or archive.stat().st_size > MAX_ASSET_BYTES
            or sha(archive) != receipt["handoff_sha256"]
        ):
            raise ValueError("untrusted handoff")
        if opened["master"]["parameters"] != self.edits or opened["sha256"] != receipt["glb"]:
            raise ValueError("result does not match preset")
        result = {}
        for key, name in ASSETS.items():
            if (
                key == "preview.png"
                and opened["master"]["render"]["views"][0].get("beauty") == "beauty-front.png"
            ):
                name = "beauty-front.png"
            path = archive if key == "XCE-3D-Handoff.zip" else safe(master / name)
            result[key] = (path, sha(path))
        return result

    def read(self, key):
        if self.status()["state"] != "ready" or key not in ASSETS:
            raise FileNotFoundError(key)
        path, expected = self.result[key]
        with safe(path).open("rb") as f:
            data = f.read(MAX_ASSET_BYTES + 1)
        if len(data) > MAX_ASSET_BYTES or hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("changed or oversized Studio asset")
        return data
