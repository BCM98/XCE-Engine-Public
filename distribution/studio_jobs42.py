"""Validated jobs for rebuilding the two offline Studio samples."""

import hashlib
import json
import re
import secrets
import struct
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
    profile = data.get("profile") if isinstance(data, dict) else None
    if not isinstance(profile, str) or profile not in allowed:
        raise ValueError("unsupported Studio sample")
    from premium41.master import Edit, RIG_BONE_TIERS
    from premium41.face_reference import effective_edit

    if "rig_bones" in data:
        count = data["rig_bones"]
        if profile == "creature" or type(count) is not int or count not in RIG_BONE_TIERS:
            raise ValueError("unsupported Studio rig tier")
    edit = effective_edit(Edit.model_validate(data))
    edit.apply({key: 1.0 for key in ("arm", "build", "length")})
    # Keep Python-mode default values so legacy Studio job IDs do not change.
    return edit.model_dump(), preset


def checked_rig_count(path: Path, skeleton: dict) -> int:
    # Verify actual GLB skin joints against the already integrity-checked master.
    path = safe(path)
    if not isinstance(skeleton, dict) or not 1 <= len(skeleton) <= 256:
        raise ValueError("invalid master skeleton")
    with path.open("rb") as f:
        header = f.read(20)
        if len(header) != 20:
            raise ValueError("invalid GLB header")
        magic, version, total, length, kind = struct.unpack("<4sIIII", header)
        if (magic != b"glTF" or version != 2 or total != path.stat().st_size
                or not 0 < length <= total - 20 or total > MAX_ASSET_BYTES or kind != 0x4E4F534A):
            raise ValueError("invalid GLB JSON chunk")
        gltf = json.loads(f.read(length))
    skins, nodes = gltf["skins"], gltf["nodes"]
    if not isinstance(skins, list) or len(skins) != 1 or not isinstance(nodes, list):
        raise ValueError("invalid Studio skin")
    joints = skins[0]["joints"]
    if (not isinstance(joints, list) or len(joints) != len(skeleton)
            or any(type(j) is not int or not 0 <= j < len(nodes) for j in joints)
            or len(set(joints)) != len(joints)):
        raise ValueError("GLB joint count does not match master")
    names = [nodes[j]["name"] for j in joints]
    if any(not isinstance(n, str) for n in names) or set(names) != set(skeleton):
        raise ValueError("GLB joint names do not match master")
    return len(joints)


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
            "rig_bones": self.rig_bones,
            **({"identity": self.edits["identity"]} if "identity" in self.edits else {}),
            **({"face_reference": self.edits["face_reference"], "proportions": self.edits["proportions"],
                "face_review": self.face_review}
               if self.edits.get("face_reference") == "female-face-ref-01" else {}),
            **({"face_reference": self.edits["face_reference"], "proportions": self.edits["proportions"],
                "face_review": self.face_review, "anatomical_study": self.anatomical_study}
               if self.edits.get("face_reference") == "female-anatomical-study-v1" else {}),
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
        self.rig_bones = checked_rig_count(master / "master.glb", opened["master"]["skeleton"])
        if "rig_bones" in self.edits and self.rig_bones != self.edits["rig_bones"]:
            raise ValueError("result rig does not match preset")
        if self.edits.get("face_reference") in ("female-face-ref-01", "female-anatomical-study-v1"):
            qa = json.loads(safe(master / "qa.json").read_bytes())["face_target_check"]
            if qa["schema"] != "xce.face-target-measurements/1" or qa["unit"] != "mm":
                raise ValueError("unexpected face reference measurement report")
            allowed = ("eye_width_mm", "eye_height_mm", "inner_eye_gap_mm", "nose_width_mm",
                       "nose_height_mm", "mouth_width_mm", "mouth_height_mm", "ear_width_mm", "ear_height_mm")
            self.face_review = {
                "unit": "mm", "inventory": receipt["inventory"], "master": str(master),
                "rows": [{"id":k, "target":qa["measurements"][k]["target_mm"],
                          "projected":(qa["measurements"][k].get("projected_outline") or {}).get("value_mm"),
                          "status":qa["measurements"][k]["status"]} for k in allowed],
            }
        if self.edits.get("face_reference") == "female-anatomical-study-v1":
            study_id = self.edits["face_reference"]
            if opened["master"]["source"]["face_reference"]["id"] != study_id:
                raise ValueError("wrong anatomical study result")
            proof = json.loads(safe(master / "qa.json").read_bytes())["anatomical_study"]
            if proof["id"] != study_id or type(proof["vertices_moved_over_tenth_mm"]) is not int or proof["vertices_moved_over_tenth_mm"] < 1:
                raise ValueError("missing anatomical study receipt")
            self.anatomical_study = {key: proof[key] for key in ("id", "vertices_moved_over_tenth_mm", "maximum_face_shift_mm")}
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
