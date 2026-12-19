"""Read-only optional character-authoring tool inventory. No installer."""
import importlib.metadata as import_meta
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib

from .platform42 import executable

_MARKER = "XCE_BLENDER_TOOL_AUDIT="
_EXPR = ('import bpy,json; print("XCE_BLENDER_TOOL_AUDIT="+json.dumps('
         '{"version":list(bpy.app.version),"extensions_root":bpy.utils.user_resource("EXTENSIONS")}))')
OFFICIAL = {
    "mpfb": {
        "url": "https://extensions.blender.org/add-ons/mpfb/",
        "documented_blender_min": [4, 2, 0],
        "role": "optional Blender humanoid authoring; separate from XCE's embedded CC0 assets",
    },
    "rigify": {
        "url": "https://extensions.blender.org/add-ons/rigify/",
        "documented_blender_min": [4, 2, 0],
        "role": "optional Blender meta-rig authoring; no automatic XCE retarget",
    },
}


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}(?:\.[0-9]{1,3})?", value):
        raise ValueError("invalid version")
    v = tuple(map(int, value.split(".")))
    return (v + (0, 0, 0))[:3]


def _extension(ext_root, package, blender_version):
    detail = dict(OFFICIAL[package])
    # Inspect only the official-repository default location reported by Blender.
    # Never import addons or interpret a manifest as evidence of enablement.
    repository, folder = ext_root / "blender_org", ext_root / "blender_org" / package
    manifest = folder / "blender_manifest.toml"
    try:
        if any(p.is_symlink() for p in (ext_root, repository, folder, manifest)):
            return dict(detail, status="UNSUPPORTED_SYMLINK")
        if not manifest.is_file():
            return dict(detail, status="NOT_FOUND_IN_DEFAULT_REPOSITORY")
        with manifest.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("oversize manifest")
        data = tomllib.loads(raw.decode("utf-8"))
        if data.get("id") != package or data.get("type") != "add-on":
            raise ValueError("wrong manifest identifier")
        minimum = _version(data["blender_version_min"])
        maximum = _version(data["blender_version_max"]) if data.get("blender_version_max") else None
        version = data["version"]
        if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){2}(?:[-+][a-zA-Z0-9.-]{1,40})?", version):
            raise ValueError("invalid add-on version")
        licenses = data.get("license", [])
        if not isinstance(licenses, list) or not all(isinstance(x, str) for x in licenses):
            raise ValueError("invalid manifest license list")
        compatible = blender_version >= minimum and (maximum is None or blender_version < maximum)
        return dict(detail, version=version, licenses=[x[:100] for x in licenses[:8]],
                    minimum=list(minimum), maximum_exclusive=list(maximum) if maximum else None,
                    status="MANIFEST_PRESENT_NOT_EXECUTED" if compatible else "MANIFEST_VERSION_INCOMPATIBLE")
    except (OSError, ValueError, KeyError):
        return dict(detail, status="UNREADABLE_OR_INVALID_MANIFEST")


def _dist_version(name):
    # Package metadata only. No import, loading weights, telemetry or camera.
    try:
        return import_meta.version(name)
    except import_meta.PackageNotFoundError:
        return None


def character_tool_inventory():
    opencv = _dist_version("opencv-contrib-python")
    mediapipe = _dist_version("mediapipe")
    inventory = {
        "schema": "xce.character-tool-inventory/1",
        "runtime": {
            "opencv": {"status": "METADATA_PRESENT" if opencv else "NOT_FOUND", "version": opencv,
                       "role": "XCE Factory image operations, not a landmark model or camera authorisation",
                       "url": "https://opencv.org/license/"},
            "mediapipe": {"status": "METADATA_PRESENT_MODEL_NOT_PROBED" if mediapipe else "OPTIONAL_NOT_FOUND",
                          "version": mediapipe,
                          "role": "optional local image/video landmark estimator; no anatomical scans or native XCE adapter",
                          "url": "https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker"},
        },
        "alternatives": {
            "makehuman": {"status": "REFERENCE_ONLY", "url": "https://static.makehumancommunity.org/makehuman/docs/installing_makehuman.html",
                          "role": "optional standalone character modeller; not needed alongside MPFB"},
            "freemocap": {"status": "REFERENCE_ONLY", "url": "https://docs.freemocap.org/start/install/",
                          "role": "external motion-capture application; no XCE camera integration"},
        },
        "blender": {"status": "NOT_FOUND", "url": "https://www.blender.org/download/",
                    "extensions": {k: dict(v, status="NOT_TESTED") for k, v in OFFICIAL.items()}},
    }
    result = inventory["blender"]
    try:
        exe = executable("blender")
    except (OSError, ValueError):
        result["status"] = "INVALID_EXECUTABLE_CONFIGURATION"
        return inventory
    if not exe:
        return inventory
    options = [exe, "--background", "--factory-startup", "--disable-autoexec", "--offline-mode",
               "--python-exit-code", "7", "--python-expr", _EXPR]
    try:
        proc = subprocess.run(options, check=True, capture_output=True, text=True, timeout=20,
                              env=os.environ.copy())
        payload = [line[len(_MARKER):] for line in proc.stdout.splitlines() if line.startswith(_MARKER)]
        if len(payload) != 1 or len(payload[0]) > 4096:
            raise ValueError("invalid Blender audit output")
        decoded = json.loads(payload[0])
        version = decoded["version"]
        root = decoded["extensions_root"]
        if (not isinstance(version, list) or len(version) != 3
                or any(type(n) is not int or not 0 <= n <= 999 for n in version)
                or not isinstance(root, str) or not Path(root).is_absolute()):
            raise ValueError("invalid Blender audit parameters")
        result.update(status="VERSION_PROBED", version=version)
        result["extensions"] = {k: _extension(Path(root), k, tuple(version)) for k in OFFICIAL}
    except (subprocess.SubprocessError, OSError, ValueError, TypeError, KeyError):
        result["status"] = "FOUND_PROBE_FAILED"
    return inventory
