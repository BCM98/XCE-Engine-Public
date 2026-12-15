"""Match independently observed portrait and body panels. No column or calibrated yaw prior."""

import json

import cv2 as cv
import numpy as np
from PIL import Image
from sheets30 import ROOT, digest, layout, source_image, verify

CFG = json.loads((ROOT / "recipes/registered-transfer-v3.json").read_text())


ANCHORS = [33, 133, 362, 263, 468, 473, 1, 4, 61, 291, 13, 152]


def read(path):
    return json.loads(path.read_text())


def load_panels(archive, expected, study):
    meta, blobs = verify(archive)
    job = read(study / "study.json")
    if digest(archive) != expected or job["package_sha256"] != expected or meta != job["declared"]:
        raise ValueError("unmatched archive")
    if (
        meta["grant"] != "internal_analysis"
        or job["art"] != CFG["art"]
        or job["technical"] != "REVIEW_REQUIRED"
        or set(blobs) != {"portrait", "figure"}
    ):
        raise ValueError("requires permitted, paired study")
    groups = {}
    for role, blob in blobs.items():
        source = source_image(blob)
        cuts, _ = layout(source, meta["sources"][role]["count"])
        group = groups[role] = []
        for i, (a, b) in enumerate(cuts):
            key = f"{role}-{i + 1:02d}"
            panel = job["sheets"][role]["panels"][i]
            if panel["duplicate"]:
                continue
            folder = study / key

            def check(path, folder=folder):
                if (
                    folder.is_symlink()
                    or path.is_symlink()
                    or digest(path) != job["files"][path.relative_to(study).as_posix()]
                ):
                    raise ValueError("changed evidence")
                return path

            image = source.crop((a, 0, b, source.height))
            if image.width * image.height > CFG["max_work_pixels"]:
                raise ValueError("panel over CPU budget")
            with Image.open(check(study / (key + ".png"))) as stored:
                if stored.size != image.size or stored.tobytes() != image.tobytes():
                    raise ValueError("wrong source region")
            if not (folder / "precision.json").exists():
                continue
            if read(check(folder / "precision.json"))["source_sha256"] != panel["sha256"] or panel[
                "sha256"
            ] != digest(study / (key + ".png")):
                raise ValueError("unmatched segmentation")
            masks = {}
            for name in [*CFG["relative_depth"], "background"]:
                p = folder / ("unknown.png" if name == "unknown" else name + "-full.png")
                with Image.open(check(p)) as m:
                    if m.size != image.size or m.mode != "L":
                        raise ValueError("wrong mask")
                    masks[name] = np.array(m)
            pts = np.array(read(check(folder / "face-landmarks.json"))["points"], np.float32)
            rgb = np.array(image.convert("RGB"))
            group.append(
                {
                    "key": key,
                    "rgb": rgb,
                    "gray": cv.cvtColor(rgb, cv.COLOR_RGB2GRAY),
                    "alpha": np.array(image.getchannel("A")),
                    "masks": masks,
                    "pts": pts,
                    "box": cv.boundingRect(np.uint8(masks["face"] > 127)),
                }
            )
    return groups


def locate(source, target):
    x, y, w, h = source["box"]
    X, Y, W, H = target["box"]
    if min(w, h, W, H) < 12:
        return None
    p = round(0.14 * max(w, h))
    a, b = max(0, x - p), max(0, y - p)
    template = source["gray"][b : y + h + p, a : x + w + p]
    u, v = max(0, X - W), max(0, Y - H)
    search = target["gray"][v : Y + 2 * H, u : X + 2 * W]
    if template.std() < 5 or search.std() < 5:
        return None
    best = -1
    transform = None
    scales = np.geomspace(
        max(0.01, 0.65 * min(W / w, H / h)), min(2.0, 1.5 * max(W / w, H / h)), CFG["scale_samples"]
    )
    for scale in scales:
        if min(template.shape) * scale < 12 or np.any(
            np.array(template.shape) * scale > np.array(search.shape) + 0.49
        ):
            continue
        tile = cv.resize(template, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
        if tile.std() < 5:
            continue
        _, score, _, (i, j) = cv.minMaxLoc(cv.matchTemplate(search, tile, cv.TM_CCOEFF_NORMED))
        if score > best:
            best = score
            transform = np.array(
                [
                    [scale, 0, i + u - scale * a + (scale - 1) / 2],
                    [0, scale, j + v - scale * b + (scale - 1) / 2],
                ],
                np.float32,
            )
    if transform is None:
        return None
    # Use measured eye, nose, chin and mouth correspondences when available. Never mirror a profile.
    err = None
    registration = "template"
    if source["pts"].shape == target["pts"].shape == (478, 2):
        s, t = source["pts"][ANCHORS], target["pts"][ANCHORS]

        def residual(m):
            return float(np.median(np.linalg.norm(s @ m[:, :2].T + m[:, 2] - t, axis=1)))

        fit, _ = cv.estimateAffinePartial2D(s, t, method=cv.LMEDS)
        if (
            fit is not None
            and abs(fit[0, 1]) < 0.2 * fit[0, 0]
            and 0.85 < fit[0, 0] / transform[0, 0] < 1.15
            and residual(fit) < residual(transform)
        ):
            transform = fit.astype("f4")
            registration = "landmarks"
        err = residual(transform)
    return {
        "portrait": source["key"],
        "figure": target["key"],
        "score": best,
        "transform": transform.tolist(),
        "method": registration,
        "anchor_median_px": err,
    }


def match(sources, targets):
    rows = []
    for t in targets:
        scores = sorted([r for p in sources if (r := locate(p, t))], key=lambda r: -r["score"])
        if not scores:
            rows.append({"figure": t["key"], "block": "missing support"})
            continue
        row = scores[0].copy()
        row["margin"] = row["score"] - scores[1]["score"] if len(scores) > 1 else None
        row["alternatives"] = {r["portrait"]: r["score"] for r in scores[1:]}
        if row["score"] < CFG["minimum_correlation"]:
            row["block"] = "weak local match"
        elif (
            row["anchor_median_px"] is None and row["score"] < CFG["minimum_unanchored_correlation"]
        ):
            row["block"] = "weak unanchored match"
        elif row["margin"] is not None and row["margin"] < CFG["minimum_margin"]:
            row["block"] = "ambiguous view"
        elif (
            row["anchor_median_px"] is not None
            and row["anchor_median_px"] > CFG["landmark_error_fraction"] * t["box"][3]
        ):
            row["block"] = "anchor drift"
        rows.append(row)
    for r in rows:
        if "portrait" in r and any(
            other is not r
            and other.get("portrait") == r["portrait"]
            and other["score"] >= r["score"]
            for other in rows
        ):
            r["block"] = "duplicate match"
    return rows


def warp(src, matrix, size, method=cv.INTER_LINEAR):
    return cv.warpAffine(src, matrix, size, flags=method, borderMode=cv.BORDER_CONSTANT)


def feather(mask, radius):
    d = cv.distanceTransform(np.uint8(mask), cv.DIST_L2, 5)
    t = np.clip(d / max(1, radius), 0, 1)
    return t * t * (3 - 2 * t)


def transfer(src, dst, row):
    if "block" in row or row["portrait"] != src["key"] or row["figure"] != dst["key"]:
        raise ValueError("unverified pairing")
    h, w = dst["gray"].shape
    matrix = np.array(row["transform"], np.float32)
    factor = max(1, min(CFG["max_display_scale"], round(1 / np.linalg.norm(matrix[0, :2]))))
    if h * w * factor**2 > CFG["max_work_pixels"]:
        raise ValueError("explicit output budget exceeded")
    matrix *= factor
    matrix[:, 2] += (factor - 1) / 2
    size = (w * factor, h * factor)
    base = cv.resize(dst["rgb"], size, interpolation=cv.INTER_LANCZOS4)
    artist = warp(src["rgb"], matrix, size, cv.INTER_CUBIC)
    radius = dst["box"][3] * factor
    skin = np.maximum(src["masks"]["face"], src["masks"]["skin"])
    y, x = np.ogrid[: src["gray"].shape[0], : src["gray"].shape[1]]
    a, b, c, d = src["box"]
    band = (y < b + d * 1.05) & (y > b - 0.2 * d) & (x > a - 0.2 * c) & (x < a + 1.2 * c)
    area = warp(np.uint8((skin > 95) & band), matrix, size, cv.INTER_NEAREST)
    ti = cv.resize(np.maximum(dst["masks"]["face"], dst["masks"]["skin"]), size)
    # Fill holes in the segmentation around eyes and stray locks from the
    # corresponding view, without extrapolating beyond observed foreground.
    support = area & (ti > 55)
    k = max(3, int(radius * 0.165) | 1)
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (k, k))
    support = cv.morphologyEx(support, cv.MORPH_CLOSE, kernel)
    if row["anchor_median_px"] is not None:
        chin = cv.convexHull(np.int32(np.rint(src["pts"] @ matrix[:, :2].T + matrix[:, 2])))
        cv.fillConvexPoly(support, chin, 1)
    else:
        support = cv.dilate(support, np.ones((9, 9), np.uint8))
        sg = warp(255 - src["masks"]["background"], matrix, size)
        tg = cv.resize(255 - dst["masks"]["background"], size)
        support &= (sg > 70) & (tg > 70)
    weight = feather(support, 0.055 * radius)
    if (weight > 0.9).sum() < 0.04 * radius**2:
        raise ValueError("insufficient projected coverage")
    # Preserve the outfit and occluders. Limited texture detail transfer to aligned hair only.
    hs = warp(src["masks"]["hair"], matrix, size)
    ht = cv.resize(dst["masks"]["hair"], size)
    hood = warp(
        np.uint8(y.repeat(src["gray"].shape[1], axis=1) < b + d), matrix, size, cv.INTER_NEAREST
    )
    agreement = np.abs(artist.astype("f4") - base).mean(2) < 22
    hair = feather((hs > 180) & (ht > 180) & (hood > 0), 0.065 * radius) * cv.GaussianBlur(
        np.float32(agreement), (0, 0), 2
    )
    protect = cv.resize(np.maximum(dst["masks"]["cloth"], dst["masks"]["hands"]), size) > 90
    weight[protect] = 0
    hair[protect] = 0
    total = np.maximum(weight, 0.55 * hair)
    out = np.uint8(np.rint(base * (1 - total[:, :, None]) + artist * total[:, :, None]))
    core = weight > 0.99

    def err(rgb):
        return float(np.abs(rgb.astype("f4")[core] - artist[core]).mean())

    if not core.any():
        raise ValueError("empty face core")
    row["measurements"] = {
        "display_scale": factor,
        "face_core_pixels": int(core.sum()),
        "projected_mae_before": err(base),
        "projected_mae_after": err(out),
        "changed_protected_pixels": int(np.any(out != base, axis=2)[protect].sum()),
        "changed_pixels": int(np.any(out != base, axis=2).sum()),
        "working_transform": matrix.tolist(),
    }
    return base, out, np.uint8(total * 255 + 0.5)
