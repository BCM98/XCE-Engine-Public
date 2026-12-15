"""Offline paired-board audit. Keep all output, including landmarks and hashes, private."""

import argparse
from pathlib import Path

import numpy as np
from pair31 import ANCHORS, load_panels, match, read
from PIL import Image
from precision22 import REGIONS
from sheets30 import digest, dump, external
from visible32 import CFG, CLASSES


def supported(frame):
    points = frame["pts"]
    if points.shape != (478, 2) or not np.isfinite(points).all():
        raise ValueError("missing landmarks")
    h, w = frame["alpha"].shape
    x, y = np.rint(points).astype(int).T
    valid = (x >= 0) & (x < w) & (y >= 0) & (y < h)
    m = frame["masks"]
    visible = (m["face"] >= 160) & (frame["alpha"] >= 160)
    for k in ("hair", "cloth", "hands", "accessories"):
        visible &= m[k] == 0
    valid[valid] = visible[y[valid], x[valid]]
    return valid


def residuals(a, b, row):
    """Exclude fitting anchors, invalid samples, and occluded projections."""
    keep = supported(a) & supported(b)
    keep[ANCHORS] = False
    matrix = np.array(row["transform"])
    pred = a["pts"] @ matrix[:, :2].T + matrix[:, 2]
    errors = np.linalg.norm(pred - b["pts"], axis=1)
    groups = {}
    for name, indices in {"all": list(range(len(keep))), **REGIONS}.items():
        distances = errors[indices][keep[indices]]
        groups[name] = {
            "count": len(distances),
            "median_px": float(np.median(distances)) if len(distances) else None,
            "p95_px": float(np.quantile(distances, 0.95)) if len(distances) else None,
        }
    return groups


def verify_layers(folder, frame):
    def pixels(name):
        with Image.open(folder / (name + ".png")) as image:
            return np.array(image)

    alpha, ids = pixels("alpha"), pixels("ids")
    if (
        alpha.shape != frame["alpha"].shape
        or ids.shape != alpha.shape
        or ids.max() >= len(CLASSES)
        or not np.array_equal(alpha > 0, ids > 0)
    ):
        raise ValueError("inconsistent exclusive labels")
    if frame["alpha"].min() < 255 and not np.array_equal(frame["alpha"], alpha):
        raise ValueError("native alpha changed")
    observed = pixels("observed")
    if not np.array_equal(observed[:, :, 3], alpha) or not np.array_equal(
        observed[alpha > 0, :3], frame["rgb"][alpha > 0]
    ):
        raise ValueError("visible pixels changed")
    for i, k in enumerate(CLASSES[1:], 1):
        if not np.array_equal(pixels("visible-" + k), np.where(ids == i, alpha, 0)):
            raise ValueError("incorrect layer")


def audit(archive, pin, study, visible):
    panels = load_panels(archive, pin, study)
    frames = {p["key"]: p for g in panels.values() for p in g}
    report = read(visible / "visible.json")
    if (
        report["recipe"] != CFG
        or report["archive_sha256"] != pin
        or report["study_sha256"] != digest(study / "study.json")
        or set(frames) != set(report["panels"])
    ):
        raise ValueError("inconsistent evidence")
    files = {
        p.relative_to(visible).as_posix(): digest(p)
        for p in visible.rglob("*.png")
        if not p.is_symlink() and not p.parent.is_symlink()
    }
    if files != report["files"]:
        raise ValueError("changed output")
    for k, f in frames.items():
        verify_layers(visible / k, f)
    checks = {}
    for row, actual in zip(
        match(panels["portrait"], panels["figure"]), report["registration"], strict=True
    ):
        key = row["figure"]
        if any(actual.get(k) != v for k, v in row.items()):
            raise ValueError("registration changed")
        folder = visible / key
        if "block" in actual:
            if any(folder.glob("registered-*.png")):
                raise ValueError("unexpected blocked output")
            checks[key] = {"block": actual["block"]}
            continue
        if row.get("anchor_median_px") is None:
            raise ValueError("unanchored transfer")
        with (
            Image.open(folder / "registered-base.png") as a,
            Image.open(folder / "registered-face.png") as b,
            Image.open(folder / "registered-support.png") as m,
        ):
            delta = np.any(np.array(a) != np.array(b), axis=2)
            if delta[np.array(m) == 0].any() or delta.sum() != actual["visible_core"]["changed"]:
                raise ValueError("out of support")
        checks[key] = residuals(frames[row["portrait"]], frames[key], row)
    return {
        "art": CFG["art"],
        "result": "TECH_PASS",
        "observed_panels": len(frames),
        "pngs": len(files),
        "visible_sha256": digest(visible / "visible.json"),
        "pairs": checks,
        "scope": "Layer accounting and observed 2D residuals in native figure pixels. Excludes fit anchors. No ground truth for pose, segmentation or identity.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("archive", "study", "visible", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    dump(external(args.out), audit(args.archive, args.sha256, args.study, args.visible))
