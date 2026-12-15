"""Assemble a disconnected study editor from pinned, verified production results."""

import argparse
import base64
import json
from pathlib import Path

from premium41.master import RECIPE, ROOT, verify
from sheets30 import external


def assemble(root, pins):
    data = {}
    for name in RECIPE["profiles"]:
        folder = root / name
        m = verify(folder, pins[name])
        if m.character_id != name:
            raise ValueError("crossed profile")
        images = {}
        for p in sorted(folder.glob("*.png")):
            if p.stem.startswith("native"):
                continue
            images[p.stem] = "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()
        data[name] = {
            "images": images,
            "edit": m.parameters.model_dump(),
            "meta": m.render,
            "bones": len(m.skeleton),
            "parts": len(m.geometry),
            "clips": m.motion,
            "source": m.source["mode"],
        }
    template = (ROOT / "studio/study41.html").read_text()
    html = template.replace(
        "/*PACK*/null", json.dumps(data, allow_nan=False).replace("<", "\\u003c")
    )
    with external(root / "Studio.html").open("x", encoding="utf-8") as stream:
        stream.write(html)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("pins", type=Path)
    args = p.parse_args()
    assemble(args.root, json.loads(args.pins.read_text()))
