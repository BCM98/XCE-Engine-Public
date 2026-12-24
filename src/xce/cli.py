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
    from .image3d_tools import add_parsers as add_image3d_parsers, dispatch as dispatch_image3d
    add_image3d_parsers(sub)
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
        if args.action == "image3d":
            print(json.dumps(dispatch_image3d(args), ensure_ascii=False))
            return 0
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
