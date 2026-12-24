#!/usr/bin/env python3
"""Fixed local routes for the public source and installed app. No auto-install."""
import json
from pathlib import Path
import runpy
import sys

ROOT=Path(__file__).resolve().parent
ROUTES={
    "optimal-flow":"scripts/xce_optimal_flow.py",
    "humanoit":"scripts/xce_humanoit.py",
    "image3d-extra":"scripts/xce_image3d_extra.py",
    "core":None,
}
WORKERS={"segment.py":"scripts/segment.py","export_views41.py":"scripts/export_views41.py"}

def checked(rel):
    p=ROOT
    for component in rel.split("/"):
        p=p/component
        if p.is_symlink():raise ValueError("Unsafe XCE file")
    if not p.is_file():raise ValueError("Missing XCE entrypoint")
    return p

def bootstrap():
    sys.path[:0]=[str(ROOT),str(ROOT/"src"),str(ROOT/"scripts")]
    if not (ROOT/"manifest.json").is_file():return True
    if (ROOT/"core_local43.py").is_file():
        from core_local43 import ready
        sys.path.insert(0,str(ready(ROOT)))
    elif (ROOT/"core").is_dir():
        sys.path.insert(0,str(ROOT/"core"))
    if (ROOT/"public_factory.py").is_file():
        from public_factory import Factory
        factory=Factory(ROOT,json.loads((ROOT/"manifest.json").read_bytes())["target"])
        if factory.valid:sys.path.append(str(factory.folder))
        return factory.valid
    return False

def main(args=None):
    args=list(sys.argv[1:] if args is None else args)
    if not args or args[0] in ("-h","--help"):
        print("XCE public | python XCE.py <optimal-flow|core|image3d-extra|humanoit|anime-tools review> [args]")
        print("Use your installed XCE shortcut to open the local control panel.")
        return 0
    try:
        name=args.pop(0)
        active_factory=bootstrap()
        if name=="core":
            if (ROOT/"manifest.json").is_file() and args and args[0] in {"produce","build","factory"} and not active_factory:
                raise ValueError("Install/verify optional Factory in the local launcher first")
            from xce.cli import main as core
            return core(args)
        if name=="_public-worker":
            rel=WORKERS.get(args.pop(0) if args else "")
        elif name=="anime-tools" and args[:1]==["review"]:
            args=args[1:];rel="extensions/character-tools/xce_blender_review.py"
        else:rel=ROUTES.get(name)
        if rel is None:raise ValueError("Unknown public route")
        p=checked(rel);sys.argv=[str(p),*args]
        runpy.run_path(str(p),run_name="__main__")
        return 0
    except (OSError,RuntimeError,ValueError) as exc:
        print("XCE:",exc,file=sys.stderr);return 2
if __name__=="__main__":raise SystemExit(main())
