"""Independent direction set validation, pixels + rig projection metadata."""

import hashlib
import json
import math
from pathlib import Path

from PIL import Image

from .assets import digest
from .contracts import DirectionSpec


def check(folder: Path, spec: DirectionSpec, *, initial: bool = False):
    data = json.loads((folder / "directions.json").read_text())
    views = data["views"]
    if (
        data["source"] != "d6be85417d3e256861ee733eea6916093a7af7c79c16366181fd8abcaeb38cf5"
        or data["camera"] != "orthographic orbit, fixed world light"
        or not 0 < data["ortho_scale"] < 1e6
    ):
        raise ValueError("unverified fixture or camera")
    hierarchy = {k: v["parent"] for k, v in views[0]["bones"].items()} if views else {}
    from .contracts import RigSpec

    RigSpec(version="1.0", rig_id="RiggedFigure", parents=hierarchy)
    if (data["count"], data["size"], tuple(data["pivot"])) != (
        spec.count,
        spec.size,
        spec.pivot,
    ) or data["art"] != "ART_REVIEW_REQUIRED":
        raise ValueError("invalid setup")
    if [r["angle"] for r in views] != spec.angles():
        raise ValueError("angle mismatch")
    expected = {f"view-{i:03d}.png" for i in range(spec.count)}
    if {p.name for p in folder.glob("*.png")} != expected:
        raise ValueError("wrong view set")
    seen: set[str] = set()
    for i, v in enumerate(views):
        if v["file"] != f"view-{i:03d}.png" or not v["bones"]:
            raise ValueError("incomplete view")
        path = folder / v["file"]
        key = digest(path)
        if {k: b["parent"] for k, b in v["bones"].items()} != hierarchy:
            raise ValueError("rig mismatch")
        for bone in v["bones"].values():
            for part in ("head", "tail"):
                x, y, z = bone[part]
                if not (0 <= x < spec.size and 0 <= y < spec.size and 0 < z and math.isfinite(z)):
                    raise ValueError("invalid projected joint")
        if path.is_symlink():
            raise ValueError("duplicate or linked view")

        with Image.open(path) as im:
            if im.format != "PNG" or im.mode != "RGBA" or im.size != (spec.size, spec.size):
                raise ValueError("format")
            alpha = im.getchannel("A")
            box = alpha.getbbox()
            raster = hashlib.sha256(im.tobytes()).hexdigest()
            if raster in seen:
                raise ValueError("duplicate pixels")
            seen.add(raster)
            if (
                not box
                or min(box[:2]) <= 0
                or max(box[2:]) >= spec.size
                or alpha.getextrema() != (0, 255)
            ):
                raise ValueError("empty, clipped or nontransparent")
        if initial:
            v.update(sha256=key, bbox=list(box), pixels_sha256=raster)
        elif v["sha256"] != key or v["bbox"] != list(box) or v["pixels_sha256"] != raster:
            raise ValueError("view changed")
    data["technical"] = "TECH_PASS"
    return data
