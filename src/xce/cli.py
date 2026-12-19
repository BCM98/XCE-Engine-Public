"""Offline CLI. All successful commands return JSON."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .assets import Library
from .contracts import JobSpec
from .core import REGISTRY, Engine, verify
from .universal import inspect


def main(argv=None):
    p = argparse.ArgumentParser(prog="xce")
    p.add_argument("--root", type=Path, default=Path(".xce"))
    sub = p.add_subparsers(dest="action", required=True)
    add = sub.add_parser("import")
    add.add_argument("file", type=Path)
    for name in ["license", "origin"]:
        add.add_argument("--" + name, required=True)
    add.add_argument("--category", default="image")
    add.add_argument("--provenance", default="unknown")
    cutout = sub.add_parser("cutout", help="Export a 2D PNG with matte 1.1.0")
    cutout.add_argument("file", type=Path)
    cutout.add_argument("--license", required=True)
    cutout.add_argument("--origin", required=True)
    selector = cutout.add_mutually_exclusive_group()
    selector.add_argument("--key", help="Known flat background, e.g. #00D050")
    selector.add_argument("--mask", type=Path, help="Matching grayscale or binary mask")
    sub.add_parser("find").add_argument("text")
    for name in ["run", "enqueue"]:
        sub.add_parser(name).add_argument("spec", type=Path)
    for name in ["resume", "history"]:
        sub.add_parser(name).add_argument("id")
    sub.add_parser("verify").add_argument("folder", type=Path)
    sub.add_parser("recipes")
    check = sub.add_parser("verify-character")
    check.add_argument("file", type=Path)
    check.add_argument("--sha256", required=True)
    sub.add_parser("drain")
    sdk = sub.add_parser("master3d")
    sdk.add_argument("directory", type=Path)
    sdk.add_argument("--sha256", required=True)
    handoff = sub.add_parser("verify-handoff", help="Verify a copied XCE 3D ZIP")
    handoff.add_argument("bundle", type=Path)
    handoff.add_argument("--receipt", required=True, type=Path)
    sub.add_parser("doctor")
    art = sub.add_parser("art-master", help="Generate the validated high-detail static female Art Master GLB")
    art.add_argument("output", type=Path, help="new workspace for GLB, receipt and optional previews")
    art.add_argument("--quality", choices=("studio", "high"), default="high")
    art.add_argument("--preview", action="store_true", help="render three angles with XCE; needs local OpenGL")
    art.add_argument("--preview-size", type=int, default=640)
    blender_review = sub.add_parser("blender-face-review", help="Open a verified XCE master in Blender with the attached measurement table")
    blender_review.add_argument("master", type=Path)
    blender_review.add_argument("--sha256", required=True, help="XCE master inventory SHA-256")
    blender_review.add_argument("--output", required=True, type=Path, help="new .blend path")
    blender_review.add_argument("--blender", type=Path, help="compatible Blender executable already installed")
    blender_review.add_argument("--optics-groom", action="store_true", help="optional native Blender eyes, skin and groom for the experimental female study; no GLB edit")
    toolchain = sub.add_parser("toolchain", help="Read local tool discovery and compatible setup routes")
    toolchain.add_argument("--select", action="append", metavar="TOOL",
                           help="Repeat to choose workflows/tools; aliases are deduplicated")
    toolchain.add_argument("--probe-blender", action="store_true", help="Performs an offline Blender version/manifest probe")
    gltf = sub.add_parser("validate-glb", help="Offline Khronos review of a single self-contained GLB")
    gltf.add_argument("file", type=Path)
    gltf.add_argument("--khronos-package", required=True, type=Path,
                      help="Already local immutable Khronos npm archive; not downloaded")
    asset = sub.add_parser("verify-external-asset", help="Verify metadata and bytes of a local licensed raster material")
    asset.add_argument("manifest", type=Path, help="individual local asset manifest")
    asset.add_argument("--asset-root", required=True, type=Path)
    asset.add_argument("--redistribute", action="store_true", help="check redistribution eligibility; never publishes")
    pack = sub.add_parser("audit-face-reference", help="Audit a local ZIP and matching standalone reference JSON+CSV")
    pack.add_argument("zip", type=Path)
    pack.add_argument("json", type=Path)
    pack.add_argument("csv", type=Path)
    production = sub.add_parser("produce", add_help=False, help="Premium41 → Character40")
    production.add_argument("options", nargs=argparse.REMAINDER)
    standard = sub.add_parser("workflow-standard", add_help=False,
                              help="Inspect gates or verify repeatability evidence")
    standard.add_argument("options", nargs=argparse.REMAINDER)
    sub.add_parser("audit")
    animation = sub.add_parser("animation-preset", help="Print a starter or normalized animation preset")
    animation.add_argument("file", type=Path, nargs="?")
    review = sub.add_parser("review-animation", help="Review animation tracks in a local GLB")
    review.add_argument("file", type=Path)
    review.add_argument("--require-loop", action="append", default=[], metavar="NAME")
    review.add_argument("--gap-seconds", type=float, metavar="SECONDS")
    formula = sub.add_parser("formula").add_subparsers(dest="operation", required=True)
    for name in ("list", "verify", "rebuild-registry"):
        formula.add_parser(name)
    formula.add_parser("inspect").add_argument("identifier")
    args, unknown = p.parse_known_args(argv)
    if unknown and (args.action not in ("produce", "workflow-standard") or unknown != ["--help"]):
        p.error("unrecognized arguments")
    try:
        if args.action == "verify-external-asset":
            from .external_asset_policy import verify_local_asset

            def unique(rows):
                out = {}
                for key, value in rows:
                    if key in out:
                        raise ValueError("duplicate asset manifest field")
                    out[key] = value
                return out

            with args.manifest.open("rb") as file:
                data = file.read(65537)
            if not 0 < len(data) <= 65536:
                raise ValueError("invalid asset manifest size")
            print(json.dumps(verify_local_asset(args.asset_root, json.loads(data, object_pairs_hook=unique),
                                                redistribute=args.redistribute)))
            return 0
        if args.action == "art-master":
            from premium41.art_master import build

            print(json.dumps(build(args.output, args.quality, with_preview=args.preview, preview_size=args.preview_size)))
            return 0
        if args.action == "blender-face-review":
            from .blender_face_handoff import blender_face_review

            print(json.dumps(blender_face_review(args.master, args.sha256, args.output, blender=args.blender,
                                                 optics_groom=args.optics_groom), ensure_ascii=False))
            return 0
        if args.action == "toolchain":
            from .catalog import ROOT
            from .toolchain_runtime import read_toolchain

            config = ROOT / "manifest.json"
            target = json.loads(config.read_bytes()).get("target", "source") if config.is_file() else "source"
            print(json.dumps(read_toolchain(target=target, selected=args.select, probe_blender=args.probe_blender)))
            return 0
        if args.action in ("validate-glb", "audit-face-reference"):
            import subprocess
            from .catalog import ROOT

            script = ROOT / "scripts" / "premium41"
            if args.action == "validate-glb":
                command = [script / "gltf_validator.py", args.file, "--khronos-package", args.khronos_package]
            else:
                command = [script / "reference_pack.py", args.zip, args.json, args.csv]
            return subprocess.run([sys.executable, "-B", *command], check=False).returncode
        if args.action == "workflow-standard":
            from .reproducibility import main as repeatability

            return repeatability([*unknown, *args.options])
        if args.action == "verify-handoff":
            from .handoff_review import main as review_handoff

            return review_handoff([str(args.bundle), "--receipt", str(args.receipt)])
        if args.action == "verify":
            print(verify(args.folder).model_dump_json())
            return 0
        if args.action == "recipes":
            print(json.dumps([entry[0].model_dump() for entry in REGISTRY.values()]))
            return 0
        if args.action == "animation-preset":
            from .animation_preset import AnimationPreset, load_preset

            preset = load_preset(args.file) if args.file else AnimationPreset(version="1.0")
            print(preset.model_dump_json(indent=2))
            return 0
        if args.action == "review-animation":
            from .animation_review import main as review_animation

            options = [str(args.file)]
            for name in args.require_loop:
                options.extend(("--require-loop", name))
            if args.gap_seconds is not None:
                options.extend(("--gap-seconds", str(args.gap_seconds)))
            return review_animation(options)
        if args.action == "master3d":
            from .sdk42 import open_master

            print(json.dumps(open_master(args.directory, args.sha256)))
            return 0
        if args.action == "doctor":
            import os

            from .platform42 import device_details, policy
            from .workflow40 import hardware

            host = hardware(Path.cwd())
            devices = device_details()
            profile = "XCE_RTX3050_4GB_OPTIMIZED" if "3050" in str(devices) else "AUTO"
            print(
                json.dumps(
                    {
                        **host,
                        **devices,
                        "recommended": profile,
                        "policy": policy(os.environ.get("XCE_PROFILE", profile)),
                    }
                )
            )
            return 0
        if args.action == "produce":
            import subprocess

            from .catalog import ROOT

            script = ROOT / "scripts/flow_g02.py"
            if not script.is_file():
                raise ValueError("production requires editable XCE checkout")
            return subprocess.run(
                [sys.executable, script, *unknown, *args.options], check=False
            ).returncode
        if args.action in ("audit", "formula"):
            from .catalog import command

            print(
                json.dumps(
                    command(getattr(args, "operation", "verify"), getattr(args, "identifier", None))
                )
            )
            return 0
        if args.action == "verify-character":
            from zipfile import BadZipFile

            try:
                record = inspect(args.file, args.sha256)
            except (ValueError, OSError, BadZipFile, KeyError, RuntimeError, SyntaxError):
                print(json.dumps({"error": "character integrity check failed"}), file=sys.stderr)
                return 2
            print(
                json.dumps(
                    {
                        "art": record.art,
                        "views": len(record.views),
                        "planes": len(record.objects()),
                        "blocked_transfers": sum(v.registration == "BLOCKED" for v in record.views),
                        "rgba_max_error": 0,
                    }
                )
            )
            return 0
        db = Library(args.root)
        try:
            result = dispatch(args, db)
            print(json.dumps(result, default=str, ensure_ascii=False))
        finally:
            db.close()
    except (ValueError, OSError, sqlite3.Error, KeyError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    return 0


def dispatch(a, db):
    engine = Engine(db)
    if a.action == "import":
        return db.ingest(a.file, a.license, a.origin, a.category, a.provenance).model_dump()
    if a.action == "cutout":
        # Validate the job fields before ingesting a source or optional mask.
        draft = JobSpec(
            version="1.0", source="0" * 64, formula_id="matte", revision="1.1.0", key=a.key
        )
        src = db.ingest(a.file, a.license, a.origin)
        mask = db.ingest(a.mask, a.license, a.origin, category="mask") if a.mask else None
        spec = JobSpec.model_validate(
            {**draft.model_dump(), "source": src.sha256, "mask": mask.sha256 if mask else None}
        )
        output = engine.work(engine.enqueue(spec))
        return {"directory": str(output.resolve()), "manifest": verify(output).model_dump()}
    if a.action == "find":
        return db.find(a.text)
    if a.action == "history":
        return db.history(a.id)
    if a.action == "drain":
        return engine.drain()
    if a.action == "resume":
        return engine.work(a.id)
    job = engine.enqueue(JobSpec.model_validate_json(a.spec.read_bytes()))
    return job if a.action == "enqueue" else engine.work(job)


if __name__ == "__main__":
    sys.exit(main())
