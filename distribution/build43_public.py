"""Assemble the public source's local UI with pinned samples and verified Three.js. No downloads."""
import argparse
import base64
import json
import shutil
import subprocess
import sys
from pathlib import Path

from manage import files, save, sha

ROOT = Path(__file__).resolve().parents[1]

def studio(app, assets):
    data = {}
    for name in ("male", "creature", "real-female", "real-male"):
        if name.startswith("real-") and not (assets / name / "master.json").is_file():
            continue
        folder = assets / name
        m = json.loads((folder / "master.json").read_bytes())
        if (
            m["source"]["mode"] != "NO AI"
            or m["character_id"] != name
            or (not name.startswith("real-") and m["source"]["license"] != "original procedural study")
            or (name.startswith("real-") and not m["source"]["license"].startswith("CC0-1.0"))
        ):
            raise ValueError("private sample")
        expected = {p.name: sha(p) for p in folder.iterdir() if p.name != "SHA256SUMS"}
        if (
            expected
            != {line[66:]: line[:64] for line in (folder / "SHA256SUMS").read_text().splitlines()}
            or m["glb"] != expected["master.glb"]
        ):
            raise ValueError("changed demo")
        output = app / "demo" / name
        output.mkdir(parents=True)
        for f in ("master.glb", "qa.json"):
            shutil.copy2(folder / f, output / f)
        if m["render"].get("hero"):
            shutil.copy2(folder / "native.png", output / "native.png")
        images = {
            p.stem: "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()
            for p in sorted(folder.glob("*.png"))
            if not p.name.startswith("native")
        }
        data[name] = {
            "images": images,
            "edit": m["parameters"],
            "meta": m["render"],
            "bones": len(m["skeleton"]),
            "parts": len(m["geometry"]),
            "clips": m["motion"],
            "source": m["source"]["mode"],
        }
    face_ref = json.loads((app / "recipes/female-face-ref-01.json").read_bytes())
    saved_reference = {"id": face_ref["id"], "proportions": face_ref["proportions"]}
    html = (
        (app / "studio/study41.html")
        .read_text(encoding="utf8")
        .replace("name='female'", "name='male'")
        .replace("/*PACK*/null", json.dumps(data).replace("<", "\\u003c"))
        .replace("/*FACE_REFERENCE_SETTINGS*/null", json.dumps(saved_reference))
        .replace("Golden Male 001", "Male · Study")
        .replace("Golden Creature 001", "Creature · Study")
    )
    (app / "demo/Studio.html").write_text(html.replace("/*QA_AVAILABLE*/true","/*QA_AVAILABLE*/false"), encoding="utf8")


def browser3d(app, runtime):
    """Copy only the existing pinned Three.js runtime and its notice; never download."""
    if runtime is None:
        return
    base = app / "adapters/web40"
    for row in (base / "modules.sha256").read_text(encoding="utf8").splitlines():
        digest, path = row.split()
        source = runtime / path
        if source.is_symlink() or sha(source) != digest:
            raise ValueError("unverified Three.js runtime")
        target = app / "demo/three" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    for name in ("preview3d.html", "preview3d.js"):
        shutil.copy2(base / name, app / "demo" / name)



def setup(samples, three, output):
    if output.exists() or output.is_relative_to(ROOT):
        raise ValueError("use a fresh output directory outside the source checkout")
    tracked = subprocess.check_output(
        ["git", "-C", str(ROOT), "ls-tree", "-rz", "HEAD"], cwd=ROOT
    ).decode().split("\0")
    output.mkdir()
    for row in filter(None, tracked):
        meta, name = row.split("\t", 1)
        mode, kind, digest = meta.split()
        f = ROOT / name
        if kind != "blob" or mode not in {"100644", "100755"} or f.is_symlink():
            raise ValueError("unsafe source file")
        data = subprocess.check_output(["git", "-C", str(ROOT), "cat-file", "blob", digest])
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    for f in ("manage.py", "start.py", "launcher42.py", "launcher.html", "studio_jobs42.py", "tools43.py", "vendor_bootstrap.py"):
        shutil.copy2(output / "distribution" / f, output / f)
    for p in ("male", "creature", "real-female", "real-male"):
        if not (samples / p / "SHA256SUMS").is_file():
            raise ValueError("missing required generated sample: " + p)
    studio(output, samples)
    browser3d(output, three)
    for p in ("male", "creature", "real-female", "real-male"):
        (output / "demo" / p / "qa.json").unlink()
    sys.path.insert(0, str(output / "src"))
    from xce.catalog import command

    command("rebuild-registry", root=output)
    command("audit", root=output)
    dash = output / "reports/catalog/DASHBOARD.html"
    dash.write_text("<!doctype html><meta charset=utf-8><h1>XCE 4.3 Source Preview</h1><p>ART_REVIEW_REQUIRED. Windows/RTX native NOT RUN.</p>", encoding="utf8")
    commit = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    save(output / "manifest.json", {"format": 1, "version": "4.3 Source Preview",
            "channel": "preview", "commit": commit, "target": "Source",
            "modules": ["CORE", "STUDIO", "FACTORY", "SDK"], "files": files(output)})
    print("Verified local app", output, flush=True)

if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("samples", type=Path)
    args.add_argument("three", type=Path)
    args.add_argument("output", type=Path)
    a = args.parse_args()
    setup(a.samples.resolve(),a.three.resolve(),a.output.resolve())
