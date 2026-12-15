"""Direct images and reproducible 2.5D layers with explicit disocclusion."""

import numpy as np
from PIL import Image

from .render import View


def shift(img, depth, pixels):
    a = np.array(img)
    z = np.array(depth)
    out = np.zeros_like(a)
    y, x = np.where(a[:, :, 3] > 0)
    d = z[y, x].astype(float)
    dest = x + np.rint((32768 - d) * pixels / 16384).astype(int)
    ok = (dest >= 0) & (dest < a.shape[1])
    # Choose nearest fragment for each destination. Never fill unseen background.
    order = np.lexsort((d[ok], dest[ok] + a.shape[1] * y[ok]))
    idx = np.flatnonzero(ok)[order]
    _, first = np.unique(dest[idx] + a.shape[1] * y[idx], return_index=True)
    keep = idx[first]
    out[y[keep], dest[keep]] = a[y[keep], x[keep]]
    return Image.fromarray(out), len(y) - len(keep)


def render(ch, path, plan):
    v = View(ch)
    animal = "Tail" in ch.joints
    w, h = (plan.size, plan.size) if animal else (int(plan.size * 0.625), plan.size)
    meta = {
        "projection": "orthographic",
        "Y_up": True,
        "span_m": 1.115 * ch.height,
        "origin_y_m": 0.5 * ch.height,
        "depth": "uint16 = floor(65535*(0.5-z_m/4)), background 65535",
        "views": [],
        "renderer": v.ctx.info["GL_RENDERER"],
        "look": getattr(ch, "look", "legacy"),
        "beauty_msaa_samples": v.aa_samples,
        "pass_sampling": "single sample for aligned object IDs, normals and depth",
        "pivot": [0.5, 0.5 + 0.5 / 1.115],
    }
    try:
        for i in range(plan.count):
            angle = 360 * i / plan.count
            frame = v.shot(w, h, angle)
            box = frame.getbbox()
            if not box or min(box[:2]) == 0 or box[2] == w or box[3] == h:
                raise ValueError("clipped view")
            key = f"view-{i:03}.png"
            record = {"file": key, "angle": angle, "size": [w, h]}
            if i == 0 and v.aa_samples:
                # Preserve an AA preview separately. The canonical front must match
                # its disjoint analytical layers byte for byte (Character40 contract).
                record["beauty"] = "beauty-front.png"
                frame.save(path / record["beauty"])
            else:
                frame.save(path / key)
            meta["views"].append(record)
        if plan.hero:
            v.shot(plan.hero, plan.hero, 22).save(path / "native.png")
            if plan.hero > 4096:
                v.shot(4096, 4096, 0).save(path / "native4096.png")
                meta["secondary"] = {"type": "native front", "px": 4096, "angle": 0}
            meta["hero"] = {
                "type": "native raster of reconstructed/generated surfaces",
                "px": plan.hero,
                "angle": 22,
                "tile": v.size,
            }
        if not animal:
            v.shot(1024, 1024, 22, portrait=True).save(path / "portrait.png")
        rgba, normal, obj, depth = v.shot(w, h, passes=True)
        if v.aa_samples:
            rgba.save(path / meta["views"][0]["file"])
        labels = np.array(obj)
        mask = np.array(rgba)[:, :, 3] > 0
        if not np.array_equal(labels > 0, mask) or not np.array_equal(
            np.array(depth) < 65535, mask
        ):
            raise ValueError("pass coverage mismatch")
        materials = ["empty"] + sorted({m["material"] for m in ch.meshes})
        objects = ["empty"] + [m["name"] for m in ch.meshes]
        mid = np.uint8([0] + [materials.index(m["material"]) for m in ch.meshes])[labels]
        meta.update(objects=objects, materials=materials)
        for name, img in [
            ("depth", depth),
            ("normals", normal),
            ("objects", obj),
            ("materials", Image.fromarray(mid)),
            ("alpha", rgba.getchannel("A")),
        ]:
            img.save(path / (name + ".png"))
        a = np.array(rgba)
        check = np.zeros_like(a)
        for idx, key in enumerate(materials[1:], 1):
            layer = np.where((mid == idx)[:, :, None], a, 0)
            check |= layer
            Image.fromarray(layer).save(path / ("layer-" + key + ".png"))
        if not np.array_equal(check, a):
            raise ValueError("layer mismatch")
        reproj, missing = shift(rgba, depth, 16)
        reproj.save(path / "parallax.png")
        meta.update(
            visible_pixels=int(mask.sum()), lost_samples=missing, layer_readback="exact in memory"
        )
        for key in ch.clips:
            size = 256
            width = size if animal else 160
            sheet = Image.new("RGBA", (width * 6, size * 4))
            n = len(ch.clips[key]["time"]) - 1
            for i in range(24):
                frame = v.shot(width, size, 52, key, i * n // 24)
                sheet.paste(frame, (width * (i % 6), size * (i // 6)))
            sheet.save(path / (key + ".png"))
        meta["atlas"] = {
            "grid": [6, 4],
            "samples": 24,
            "angle": 52,
            "seconds": {k: float(c["time"][-1]) for k, c in ch.clips.items()},
        }
    finally:
        v.close()
    return meta
