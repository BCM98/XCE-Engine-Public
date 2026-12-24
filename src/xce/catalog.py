"""Static source catalog. Recipe strings never become executable imports."""

import ast
import json
from pathlib import Path
from typing import Any

from .assets import atomic, digest
from .core import REGISTRY

ROOT = Path(__file__).resolve().parents[2]
BINDINGS = {
    "alpha-parse-v1": "reference.matte ALPHA",
    "anatomy-v22": "precision22.refine BODY FACE",
    "art-transfer-v1": "art_transfer.face_map FACE",
    "production41": "produce41.build BODY SKIN HAIR CLOTH COLLISION DNA ANIM ENGINE RENDER",
    "reference-sheets-v3": "sheets30.analyze SEG",
    "reference-v2": "reference.run SEG",
    "registered-transfer-v3": "pair31.transfer FACE",
    "segmentation-v21": "segment.run SEG",
    "visible-support-v3": "visible32.refine SEG",
}
DATA = {"agent-real-human"}
REAL_HUMAN_ASSETS = Path("recipes/real-human/manifest.json")
# Provider pin files are metadata; they must not be interpreted as formulas
# or executable bindings by the existing source registry.
PROVIDER_DATA = {Path("recipes/image3d-providers/primary-pins.json"),
                 Path("recipes/image3d-providers/source-archives.json"),
                 Path("recipes/image3d-comfy/native-graph-spec.json"),
                 Path("recipes/image3d-comfy/rh-api-profile.json")}


def catalog(root: Path) -> dict[str, Any]:
    entries: dict[str, dict[str, Any]] = {}
    cases = json.loads((root / "reports/TEST_RESULTS.json").read_bytes())["cases"]

    def register(path, raw, kind, binding):
        fid = raw.get("id", path.stem)
        if not isinstance(fid, str) or not fid or fid in entries:
            raise ValueError(f"duplicate or empty formula ID: {fid}")
        item = entries[fid] = {
            "id": fid,
            "kind": kind,
            "version": raw.get("version"),
            "path": path.relative_to(root).as_posix(),
            "sha256": digest(path),
            "status": "DATA_ONLY",
        }
        if kind == "data":
            return
        if not binding or not item["version"]:
            raise ValueError(f"missing implementation or version: {fid}")
        entry, *tags = binding.split()
        module, *names = entry.split(".")
        if not names or not all(s.isidentifier() for s in [module, *names]):
            raise ValueError("invalid entry")
        file = root / ("src/xce" if kind == "core" else "scripts") / (module + ".py")
        tree = ast.parse(file.read_bytes())
        node: Any = tree
        for name in names:
            node = next(
                (
                    n
                    for n in node.body
                    if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name == name
                ),
                None,
            )
            if node is None:
                raise ValueError(f"missing implementation: {entry}")
        if not hasattr(node, "args") or isinstance(node.body[-1], ast.Pass):
            raise ValueError(f"invalid implementation: {entry}")
        tests = raw.get("tests", [])
        if not tests:
            tests = [
                p.relative_to(root).as_posix()
                for p in sorted((root / "tests").rglob("test_*.py"))
                if module in p.read_text(encoding="utf8")
            ]
        item.update(
            status="CODE_PRESENT",
            implementation=file.relative_to(root).as_posix(),
            implementation_sha256=digest(file),
            entry=entry,
            technologies=["TEC-" + t for t in tags],
            input_schema=raw.get("input_schema", ast.unparse(node.args)),
            output_schema=raw.get("output_schema", "Master" if module == "produce41" else None),
            parameters=raw.get("parameters", item["path"]),
            dependencies=raw.get(
                "dependencies",
                sorted(
                    {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
                    | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
                ),
            ),
            compatibility=raw.get("applicability", raw.get("conditions", raw.get("scope"))),
            license=raw.get("license", "Apache-2.0 (code only)"),
            test_candidates=[c["name"] for c in cases if c["name"].split("::")[0] in tests],
            evidence="reports/TEST_RESULTS.json (module associations only, no execution inferred)",
        )

    seen = set()
    for path in sorted((root / "recipes").rglob("*.json")):
        if path.is_symlink():
            raise ValueError("ambiguous recipe")
        raw = json.loads(path.read_bytes())
        if path.relative_to(root) in PROVIDER_DATA:
            register(path, {"id": "provider.data." + path.stem}, "data", None)
            continue
        if path.relative_to(root) == REAL_HUMAN_ASSETS:
            register(path, {"id": "xce.real-human.assets.v1"}, "data", None)
            continue
        if path.stem in seen:
            raise ValueError("ambiguous recipe")
        seen.add(path.stem)
        if path.stem in DATA:
            register(path, raw if path.stem == "agent-real-human" else {}, "data", None)
            if path.stem == "precision-library-v22":
                for row in raw:
                    register(path, row, "member", row["entry"] + " SEG")
        else:
            register(path, raw, "recipe", BINDINGS.get(path.stem))
    if missing := (DATA | BINDINGS.keys()) - seen:
        raise ValueError(f"missing recipes {sorted(missing)}")
    for (fid, rev), (spec, fn) in sorted(REGISTRY.items()):
        register(
            root / "src/xce/core.py",
            {
                **spec.model_dump(),
                "id": fid if fid not in entries else f"{fid}@{rev}",
                "version": rev,
            },
            "core",
            f"image.{fn.__name__} CORE",
        )
    return {"entries": list(entries.values())}


def documents(root):
    data = catalog(root)
    tech: dict[str, Any] = {}
    for item in data["entries"]:
        for tag in item.get("technologies", []):
            tech.setdefault(tag, {"status": "CODE_PRESENT", "formulas": []})["formulas"].append(
                item["id"]
            )
    return {"FORMULA_REGISTRY.json": data, "catalog/TECHNOLOGY_REGISTRY.json": tech}


def command(action, identifier=None, root=ROOT):
    docs = documents(root)
    rows = docs["FORMULA_REGISTRY.json"]["entries"]
    if action == "list":
        return [r["id"] for r in rows]
    if action == "inspect":
        return {r["id"]: r for r in rows}[identifier]
    for name, doc in docs.items():
        target = root / "reports" / name
        expected = json.dumps(doc, sort_keys=True, indent=2) + "\n"
        if action == "rebuild-registry":
            target.parent.mkdir(exist_ok=True, parents=True)
            atomic(target, expected.rstrip())
        elif target.read_text(encoding="utf8") != expected:
            raise ValueError("registry drift: " + name)
    return {
        "entries": len(rows),
        "technologies": len(docs["catalog/TECHNOLOGY_REGISTRY.json"]),
        "art": "ART_REVIEW_REQUIRED",
    }
