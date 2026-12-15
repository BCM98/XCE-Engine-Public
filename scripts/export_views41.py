"""Export verified V4.1 orbit images as bounded, read-back-checked Character40 packages."""

import argparse
import json
import tempfile
from pathlib import Path

from PIL import Image
from premium41.master import verify

from xce.assets import digest
from xce.universal import Character, View, inspect, write

# These are material groups, not independently verified semantic labels.
PARTS = {"skin": "skin", "hair": "hair", "silk": "cloth", "gold": "accessories", "fur": "unknown"}


def export(root: Path, pin: str, destination: Path):
    from sheets30 import external

    master = verify(root, pin)
    target = external(destination)
    if target.is_relative_to(root.resolve()):
        raise ValueError("keep the master immutable")
    frames = master.render["views"]
    px, py = master.render["pivot"]
    batches = []
    omitted = []
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "export"
        stage.mkdir(mode=0o700)
        for offset in range(0, len(frames), 16):
            views = []
            objects = {}

            def add(path, objects=objects):
                sha = digest(path)
                objects[sha] = path
                return sha

            for index, frame in enumerate(frames[offset : offset + 16], offset):
                w, h = frame["size"]
                image = add(root / frame["file"])
                # Only the front has separate visible material passes. Keep all other
                # views intact as a single unknown plane. Never infer missing masks.
                layers = {"unknown": image}
                if index == 0:
                    layers = {}
                    for key in master.render["materials"][1:]:
                        part = PARTS[key]
                        plane = root / f"layer-{key}.png"
                        with Image.open(plane, formats=["PNG"]) as im:
                            if (
                                im.size != (w, h)
                                or im.mode != "RGBA"
                                or w * h > 8_000_000
                                or getattr(im, "is_animated", False)
                            ):
                                raise ValueError("invalid front plane")
                            if not im.getchannel("A").getbbox():
                                omitted.append(key)
                                continue
                        layers[part] = add(plane)
                views.append(
                    View(
                        slot=f"view-{index:03}",
                        source=image,
                        image=image,
                        provenance="NATIVE_RENDER",
                        width=w,
                        height=h,
                        pivot=(px * w, py * h),
                        layers=layers,
                        registration="REVIEW_REQUIRED",
                    )
                )
            record = Character(
                version="4.0",
                character_id=master.character_id,
                inputs={
                    "master": digest(root / "master.json"),
                    "glb": master.glb,
                    "inventory": pin,
                },
                license="internal_analysis",
                formula=master.formula,
                revision=master.version,
                coordinates="px-right-down-top-left-straight-sRGB",
                camera="UNCALIBRATED",
                hidden="UNKNOWN",
                art=master.art,
                views=views,
            )
            archive = stage / f"views-{offset:03}.zip"
            write(archive, record, objects)
            checksum = digest(archive)
            if inspect(archive, checksum) != record:
                raise ValueError("Character40 readback failed")
            batches.append(
                {"file": archive.name, "sha256": checksum, "slots": [v.slot for v in views]}
            )
        verify(root, pin)
        manifest = {
            "master_inventory": pin,
            "character_id": master.character_id,
            "art": master.art,
            "packages": batches,
            "empty_front_materials": omitted,
        }
        (stage / "index.json").write_text(json.dumps(manifest, indent=2) + "\n")
        stage.rename(target)
        return digest(target / "index.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master", type=Path)
    parser.add_argument("inventory_sha256")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(export(args.master, args.inventory_sha256, args.destination))
