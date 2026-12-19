"""Open a verified local XCE GLB in Blender with a non-destructive face review.

Run using Blender's --disable-autoexec. This works offline, installs no add-on,
and accepts only the matching metadata/GLB format produced for an XCE face build.
"""
import argparse
import json
import re
import struct
import sys
from hashlib import sha256
from pathlib import Path

TEXT_NAME = "XCE face review · target and projected measurements"
HELP_NAME = "XCE face review · read me"
MAX_GLB = 64 * 1024 * 1024
MAX_REPORT = 96 * 1024
TARGET_ID = "female-face-ref-01"
SCHEMA = "xce.face-review-handoff/1"
CHECK_SCHEMA = "xce.face-target-measurements/1"


def report_data(path):
    with path.open("rb") as f:
        report = f.read(MAX_REPORT + 1)
    if not 0 < len(report) <= MAX_REPORT:
        raise ValueError("invalid local face review JSON size")
    d = json.loads(report)
    if (d.get("schema") != SCHEMA or d.get("face_reference", {}).get("id") != TARGET_ID
            or d["face_reference"].get("version") != "1.0"
            or not re.fullmatch("[0-9a-f]{64}", d.get("glb_sha256", ""))
            or d.get("measurements", {}).get("schema") != CHECK_SCHEMA
            or d["measurements"].get("unit") != "mm"
            or type(d.get("rig_bones")) is not int or not 20 <= d["rig_bones"] <= 256):
        raise ValueError("unsupported XCE face review receipt")
    return d


def pixels_data(path, digest):
    with path.open("rb") as f:
        data = f.read(MAX_GLB + 1)
    if not 32 <= len(data) <= MAX_GLB or sha256(data).hexdigest() != digest:
        raise ValueError("GLB bytes do not match the face review receipt")
    magic, version, length, size, chunk = struct.unpack_from("<4sIIII", data)
    if (magic, version, length, chunk) != (b"glTF", 2, len(data), 0x4E4F534A) or not 2 <= size < len(data) - 28:
        raise ValueError("not a supported GLB v2")
    g = json.loads(data[20:20+size])
    if any("uri" in x for k in ("buffers", "images") for x in g.get(k, [])):
        raise ValueError("external or unverified asset URI in GLB")
    return set(x["name"] for x in g["animations"])


def verify_scene(bpy, d, clips):
    scene = bpy.context.scene
    assert scene.get("XCE_glb_sha256") == d["glb_sha256"]
    assert scene.get("XCE_face_reference") == d["face_reference"]["id"]
    assert scene.get("XCE_measurement_unit") == "mm"
    assert json.loads(bpy.data.texts[TEXT_NAME].as_string()) == d
    armatures = [o for o in scene.objects if o.type == "ARMATURE"]
    assert len(armatures) == 1 and len(armatures[0].data.bones) == d["rig_bones"]
    meshes = [o for o in scene.objects if o.type == "MESH" and any(m.type == "ARMATURE" for m in o.modifiers)]
    assert meshes and all(o.data.uv_layers for o in meshes)
    actions = [a for a in bpy.data.actions if a.fcurves and a.frame_range[1] > a.frame_range[0]]
    assert all(any(c.lower() in a.name.lower() for a in actions) for c in clips)
    measured = sum(row["projected_outline"] is not None for row in d["measurements"]["measurements"].values())
    return {"status": "PASS", "face_reference": d["face_reference"]["id"],
            "glb_sha256": d["glb_sha256"], "blender": bpy.app.version_string,
            "rigged_meshes": len(meshes), "bones": d["rig_bones"], "clips": sorted(clips),
            "target_rows": len(d["measurements"]["measurements"]), "projected_rows": measured,
            "created_landmark_objects": 0}


def run(args):
    import bpy

    d = report_data(args.report)
    clips = pixels_data(args.glb, d["glb_sha256"])
    if clips != set(d["animations"]):
        raise ValueError("clip list does not match paired source")
    if args.verify_only:
        if not args.blend.is_file() or args.blend.is_symlink():
            raise ValueError("review .blend does not exist as a normal file")
        bpy.ops.wm.open_mainfile(filepath=str(args.blend.resolve()), load_ui=False, use_scripts=False)
        print("XCE_REVIEW " + json.dumps(verify_scene(bpy, d, clips), ensure_ascii=False))
        return
    if args.blend.exists() or args.blend.is_symlink() or args.blend.suffix.lower() != ".blend":
        raise ValueError("choose a new .blend file; existing files will not be replaced")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if bpy.ops.import_scene.gltf(filepath=str(args.glb.resolve())) != {"FINISHED"}:
        raise RuntimeError("local GLB did not import")
    scene = bpy.context.scene
    scene["XCE_glb_sha256"] = d["glb_sha256"]
    scene["XCE_face_reference"] = d["face_reference"]["id"]
    scene["XCE_measurement_unit"] = "mm"
    scene["XCE_review"] = "Reference and projected results only, not clinical measurements"
    body = bpy.data.texts.new(TEXT_NAME)
    body.write(json.dumps(d, ensure_ascii=False, indent=2))
    help_text = bpy.data.texts.new(HELP_NAME)
    help_text.write(
        "Mặt nữ châu Á – tham chiếu 01 | XCE face review\n\n"
        "Select the target and projected measurements text block. Units are mm.\n"
        "Projected values come from the XCE mesh; missing comparable landmarks stay null.\n"
        "No source photograph, private landmark seed or scan is embedded.\n"
        "Preserves the source armature, materials, meshes and motions, and adds no rig controls.\n"
    )
    from mathutils import Vector
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                space = area.spaces.active
                space.region_3d.view_rotation = Vector((-.35, 1, -.14)).to_track_quat("-Z", "Y")
                space.region_3d.view_distance = 3.1
                space.region_3d.view_location = (0, 0, .92)
                space.overlay.show_overlays = False
            elif area.type == "TEXT_EDITOR":
                area.spaces.active.text = help_text
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()), compress=True)
    print("XCE_REVIEW " + json.dumps(verify_scene(bpy, d, clips), ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--blend", type=Path, required=True)
    parser.add_argument("--verify-only", action="store_true")
    run(parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []))


if __name__ == "__main__":
    main()
