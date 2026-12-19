"""Local toolchain inventory and routing. This module never provisions software."""
from importlib.metadata import PackageNotFoundError, version
import shutil
import sys

from .toolchain_catalog import catalog_report, plan

CORE_VERSION = {"annotated-types": "0.8.0", "Pillow": "13.0.0", "pydantic": "2.13.4",
                "pydantic-core": "2.46.4", "typing-extensions": "4.16.0", "typing-inspection": "0.4.5"}
FACTORY_VERSION = {
    "numpy": "2.3.5", "scipy": "1.16.3", "opencv-contrib-python": "4.13.0.92",
    "moderngl": "5.12.0", "glcontext": "3.2.0",
}
LOCAL_DIST = {
    "opencv": "opencv-contrib-python", "mediapipe": "mediapipe",
    "open3d": "open3d", "trimesh": "trimesh", "openimageio": "openimageio",
    "opencolorio": "opencolorio", "openexr": "openexr",
}
COMMANDS = {
    "makehuman": "makehuman", "instant-meshes": "instant-meshes", "meshlab": "meshlab",
    "material-maker": "material-maker", "armorpaint": "armorpaint", "gimp": "gimp",
    "krita": "krita", "freemocap": "freemocap", "gltf-transform": "gltf-transform",
    "meshoptimizer": "gltfpack", "draco": "draco_encoder", "ktx-software": "ktx",
    "gltf-validator": "gltf_validator",
}
BLENDER_BUILTINS = (
    "Cycles", "EEVEE", "Geometry Nodes", "Hair Curves", "Multires/Sculpt",
    "Shader Nodes", "Cloth/Soft Body", "Shape Keys", "IK/FK", "Baking", "bpy",
)


def distribution(n):
    try:
        return version(n)
    except PackageNotFoundError:
        return None


def read_toolchain(*, target="source", selected=None, probe_blender=False):
    """Distinguish package metadata or a PATH hit from verified operational proof."""
    observed = {}
    expected_packages = {**CORE_VERSION, **FACTORY_VERSION}
    ver = {p: distribution(p) for p in expected_packages}
    for ident, package in LOCAL_DIST.items():
        ver[package] = ver[package] if package in ver else distribution(package)
        expected = FACTORY_VERSION.get(package)
        seen = ver[package]
        observed[ident] = {
            "state": ("missing" if seen is None else "incompatible" if expected and seen != expected else "present"),
            "version": seen, "expected": expected, "basis": "python-distribution-metadata",
            "operationally_verified": False,
        }
    for ident, command in COMMANDS.items():
        observed[ident] = {"state": "unknown" if shutil.which(command) else "missing",
                           "basis": "PATH candidate, no binary executed", "operationally_verified": False}
    bdata = {"status": "NOT_PROBED", "command_found": bool(shutil.which("blender"))}
    if probe_blender:
        from .blender_tool_audit import character_tool_inventory

        authoring = character_tool_inventory()
        bdata = authoring["blender"]
        if bdata["status"] == "VERSION_PROBED":
            parts = tuple(bdata["version"])
            observed["blender"] = {"state": "present" if (4, 3, 0) <= parts < (6, 0, 0) else "incompatible",
                                   "basis": "offline version handshake", "version": bdata["version"]}
        for ext, ident in (("mpfb", "mpfb2"), ("rigify", "rigify")):
            data = bdata.get("extensions", {}).get(ext, {})
            status = data.get("status")
            observed[ident] = {
                "state": "present" if status == "MANIFEST_PRESENT_NOT_EXECUTED" else
                "missing" if status == "NOT_FOUND_IN_DEFAULT_REPOSITORY" else
                "incompatible" if status == "MANIFEST_VERSION_INCOMPATIBLE" else "unknown",
                "basis": "official manifest only, extension not enabled or executed",
                "version": data.get("version"),
            }
    data = catalog_report(target=target, installed=observed)
    data.update(
        observed_host=sys.platform,
        requested_plan=plan(selected, target, installed=observed),
        dependencies={p: {"expected": expected_packages[p], "observed": ver[p],
                          "layer": "Core" if p in CORE_VERSION else "Factory",
                          "state": "READY" if ver[p] == expected_packages[p] else
                                   "MISSING" if ver[p] is None else "INCOMPATIBLE",
                          "scope": "local metadata only"}
                      for p in expected_packages},
        blender={**bdata, "builtin_facilities": list(BLENDER_BUILTINS),
                 "each_is_not_an_install": True, "supported_automation_here": ["offline GLB and face review handoff"]},
        roles={
            "core": "6 pinned Python wheels in packaged bootstrap",
            "factory": "5 pinned wheels in the same consent flow; Godot is platform-dependent",
            "godot": "Engine playback/import evidence, not a Khronos validator",
            "viewer": "Pinned Three runtime in assembled Studio is not a second package download",
            "codec": "Uncompressed native GLB retained; decoder/playback/export qualification required for alternatives",
            "glTF Validator": "Optional read-only CLI with explicit local verified archive; no package fetch",
        },
    )
    return data
