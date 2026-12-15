"""Read-only 3D integration surface. Requires a trusted inventory pin."""

import json
from pathlib import Path
from typing import Any

from .assets import digest


def open_master(folder: Path, pin: str) -> dict[str, Any]:
    index = folder / "SHA256SUMS"
    if folder.is_symlink() or index.is_symlink() or digest(index) != pin:
        raise ValueError("untrusted inventory")
    table = {}
    for p in sorted(folder.rglob("*")):
        if p.is_symlink() or p.is_junction():
            raise ValueError("linked asset")
        if p.is_file() and p != index:
            table[p.relative_to(folder).as_posix()] = digest(p)
    if index.read_text(encoding="utf8") != "".join(f"{v}  {k}\n" for k, v in table.items()):
        raise ValueError("changed asset")
    m = json.loads((folder / "master.json").read_bytes())
    engine = json.loads((folder / "engine.json").read_bytes())
    if (
        m["version"] != "4.1-study.1"
        or m["art"] != "ART_REVIEW_REQUIRED"
        or m["glb"] != table["master.glb"]
        or engine["file"] != m["glb"]
        or set(m["motion"]) != set(engine["playback"])
        or set(m["skeleton"]) != set(engine["bones"])
    ):
        raise ValueError("3D reference mismatch")
    return {
        "format": "GLB",
        "path": str((folder / "master.glb").resolve()),
        "sha256": m["glb"],
        "master": m,
        "inventory": pin,
    }
