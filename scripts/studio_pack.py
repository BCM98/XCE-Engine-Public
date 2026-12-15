"""Package validated, lossless local frames into an offline Studio document."""

import argparse
import base64
import hashlib
import io
import json
import os
import tempfile
from pathlib import Path

from PIL import Image

from xce.assets import digest

ROOT = Path(__file__).resolve().parents[1]


def encode(path, expected, webp=False):
    if path.is_symlink() or digest(path) != expected:
        raise ValueError("tampered asset")
    if webp:
        with Image.open(path) as image:
            buf = io.BytesIO()
            image.save(buf, format="WEBP", lossless=True, method=2, exact=True)
            blob = buf.getvalue()
            with Image.open(io.BytesIO(blob)) as decoded:
                if image.tobytes() != decoded.tobytes():
                    raise ValueError("lossless WebP mismatch")
    else:
        blob = path.read_bytes()
    return base64.b64encode(blob).decode("ascii"), hashlib.sha256(blob).hexdigest()


def pack(folder, destination):
    if destination.exists():
        raise FileExistsError(destination)
    report = json.loads((folder / "build.json").read_text())
    if report["art"] != "ART_REVIEW_REQUIRED" or report["technical"] != "TECH_PASS":
        raise ValueError("unverified collection")
    sets = {}
    for m in report["measurements"]:
        if m["profile"] not in ("original", "balanced") or m["outfit"] not in ("jade", "indigo"):
            raise ValueError("unexpected recipe")
        key = m["profile"] + "-" + m["outfit"]
        data = sets[key] = {"metrics": m}
        base = folder / key
        data["portrait"] = encode(base / "portrait.png", m["portrait"], True)[0]
        for mode, count in [("orbit", 32), ("motion", 24)]:
            manifest = base / mode / "directions.json"
            if digest(manifest) != m["measurements"][mode]["manifest"]:
                raise ValueError("changed manifest")
            source = json.loads(manifest.read_text())
            if source.get("transfer") != report.get("transfer"):
                raise ValueError("inconsistent art provenance")
            if source["count"] != count or len(source["views"]) != count:
                raise ValueError("missing frames")
            data[mode] = []
            for i, row in enumerate(source["views"]):
                img, h = encode(base / mode / f"view-{i:03}.png", row["sha256"], True)
                ids, j = encode(base / mode / f"part-{i:03}.png", row["labels_sha256"])
                data[mode].append(
                    {
                        "img": img,
                        "mask": ids,
                        "hash": h,
                        "idHash": j,
                        "angle": row["angle"],
                        "size": source["size"],
                        "bbox": row["bbox"],
                        "hidden": row.get("occluded", []),
                    }
                )
    if len(sets) != 4:
        raise ValueError("incomplete set")
    src = ROOT / "studio"
    payload = json.dumps(
        {
            "sets": sets,
            "transfer": report.get("transfer"),
            "art": report["art"],
            "license": report["license"],
            "recipe": report["recipe"]["version"],
            "source": report["source"],
        },
        separators=(",", ":"),
    ).replace("<", r"\u003c")
    library = src / "vendor/fflate.js"
    if digest(library) != "f1207c7b7730d0138d47f46498c8fcfbf55dcfd0a9c76aeafa3c9c1d8b0abc60":
        raise ValueError("unverified ZIP writer")
    code = "/*" + (src / "vendor/fflate.LICENSE").read_text() + "*/" + library.read_text()
    page = (
        (src / "index.html")
        .read_text()
        .replace("/*FFLATE*/", code)
        .replace("/*STYLE*/", (src / "studio.css").read_text())
        .replace("/*APP*/", (src / "studio.js").read_text())
        .replace("/*ASSETS*/", payload)
    )
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf8", dir=destination.parent, delete=False
    ) as handle:
        handle.write(page)
    os.rename(handle.name, destination)
    print(destination.name, destination.stat().st_size, digest(destination))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("destination", type=Path)
    pack(**vars(parser.parse_args()))
