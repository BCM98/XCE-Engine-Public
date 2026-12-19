"""Entrypoint for embedded CPython and standalone Linux or macOS sources."""

import json
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
info = json.loads((root / "manifest.json").read_bytes())
paths = [
    str(root / key)
    for key in (".", "src", "scripts", "core", "factory", "ai")
    if (root / key).is_dir()
]
sys.path[:0] = paths
os.environ.update(
    PYTHONPATH=os.pathsep.join(paths),
    PYTHONNOUSERSITE="1",
    PYTHONUTF8="1",
    PYTHONDONTWRITEBYTECODE="1",
    PYTHONSAFEPATH="1",
    OPENBLAS_NUM_THREADS="1",
)
sys.dont_write_bytecode = True
if sys.argv[1:2] == ["dependencies"]:
    import importlib
    from importlib.metadata import distributions

    def normal(n):
        return n.replace("-", "_").lower()

    if info["target"] == "Source":
        expected = json.loads((root / "distribution" / "factory43-versions.json").read_bytes())
        from importlib.metadata import PackageNotFoundError, version

        for name, expected_version in expected.items():
            try:
                found_version = version(name)
            except PackageNotFoundError as exc:
                raise ValueError(f"source preview dependency missing: {name}") from exc
            if found_version != expected_version:
                raise ValueError(f"source preview dependency mismatch: {name} {found_version}")
        print(json.dumps(expected))
        raise SystemExit(0)
    found = {normal(d.name): d.version for d in distributions(path=paths)}
    lock = json.loads((root / "distribution" / "locks" / (info["target"] + ".json")).read_bytes())
    expected = {}
    for row in lock["wheels"]:
        if {"CORE": "CORE", "AI OFFLINE": "AI", "3D FACTORY": "FACTORY"}[
            row["profile"]
        ] not in info["modules"]:
            continue
        name, v = row["file"].split("-")[:2]
        if found.get(normal(name)) != v:
            raise ValueError("version mismatch: " + name)
        expected[name] = v
    for mod in (
        ["sqlite3", "PIL.Image", "pydantic"]
        + (
            ["moderngl", "glcontext", "numpy", "scipy.interpolate", "cv2"]
            if "FACTORY" in info["modules"]
            else []
        )
        + (["mediapipe"] if "AI" in info["modules"] else [])
    ):
        importlib.import_module(mod)
    print(json.dumps(expected))
elif sys.argv[1:2] == ["analyze"]:
    if "AI" not in info["modules"]:
        raise SystemExit("AI OFFLINE required")
    import argparse

    from precision22 import run

    parser = argparse.ArgumentParser()
    parser.add_argument("models", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--license", required=True)
    a = parser.parse_args(sys.argv[2:])
    run(a.models, a.source, a.destination, a.license)
    print(
        json.dumps({"report": str(a.destination / "precision.json"), "art": "ART_REVIEW_REQUIRED"})
    )
elif len(sys.argv) == 1 or sys.argv[1] == "launcher":
    from launcher42 import launch

    launch(root, info)
else:
    from xce.cli import main

    command = sys.argv[1:2]
    if command == ["produce"] and "FACTORY" not in info["modules"]:
        raise SystemExit("3D FACTORY required")
    if command == ["art-master"] and "FACTORY" not in info["modules"] and not {"-h", "--help"}.intersection(sys.argv[2:]):
        raise SystemExit("3D FACTORY required: activate XCE Factory first. Art Master does not download dependencies.")
    sys.exit(main())
