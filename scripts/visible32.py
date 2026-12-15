"""Native-resolution visible support. No camera, pose, identity or material palette input."""

import argparse
import os
import tempfile
import time
from pathlib import Path

import cv2 as cv
import numpy as np
from hybrid31 import assign, save
from pair31 import CFG as PAIR
from pair31 import load_panels, read
from PIL import Image
from segment import CLASSES, PALETTE
from sheets30 import ROOT, digest, dump, external

CFG = read(ROOT / "recipes/visible-support-v3.json")
REMAP = np.uint8([0] + [CLASSES.index(k) for k in PAIR["relative_depth"]])


def exterior(rgb, prior):
    """Estimate scanline backgrounds only from jointly clear, low-noise borders."""
    h, w = prior.shape
    if min(h, w) < 64:
        return None
    n = max(4, w // 25)
    bands = [slice(2, n), slice(w - n, w - 2)]
    colors = []
    errors = []
    for band in bands:
        if np.mean(prior[:, band] <= 64) < CFG["minimum_clear_fraction"]:
            return None
        strip = rgb[:, band].astype("f4")
        med = np.median(strip, axis=1)
        colors.append(med)
        errors.append(np.quantile(np.linalg.norm(strip - med[:, None], axis=2), 0.9))
    spread = np.linalg.norm(colors[0] - colors[1], axis=1)
    if np.quantile(spread, 0.9) > CFG["side_agreement_p90"] or max(errors) > CFG["side_noise_p90"]:
        return None
    # Linear interpolation permits a slight gradient. Avoid a full float RGB canvas.
    delta = np.empty_like(prior, dtype="f4")
    x = np.linspace(0, 1, w, dtype="f4")[None, :, None]
    for y in range(0, h, 128):
        rows = slice(y, y + 128)
        bg = colors[0][rows, None] * (1 - x) + colors[1][rows, None] * x
        delta[rows] = np.linalg.norm(rgb[rows] - bg, axis=2)
    return delta, float(max(2.0, max(errors) * 1.6))


def connected(mask, seeds):
    count, labels = cv.connectedComponents(np.uint8(mask))
    keep = np.bincount(labels[seeds], minlength=count) > 0
    keep[0] = False
    return keep[labels]


def estimate(rgb, prior, delta, noise):
    # Reject distant clutter. A transparent edge must be connected to a supported
    # region. A low-contrast fold surrounded by fabric is not open background.
    radius = min(CFG["max_gap_px"], max(3, round(min(prior.shape) * 0.02)))
    near = cv.distanceTransform(np.uint8(prior < 112), cv.DIST_L2, 5) <= radius
    # Robustly separate JPEG residue from flat, lossless backgrounds.
    flat = (
        np.mean(delta < 0.5) > 0.25
        and np.all(delta[:, [0, -1]] < 0.5)
        and np.all(delta[[0, -1], :] < 0.5)
    )
    if flat:
        noise = 0.5
    contrast = delta > noise
    if not flat:
        gray = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
        patch = np.ones((5, 5), np.uint8)
        texture = cv.dilate(gray, patch) - cv.erode(gray, patch)
        contrast &= ((prior > 135) | (texture > 12) | (delta > 60)) & ((prior > 38) | (delta > 60))
    seed = (prior > 165) & (delta > 2 * noise)
    if seed.sum() < 32:
        return None
    if flat:
        edge = connected(contrast, seed)
        # Refuse an exterior model leaking to a frame edge.
        if edge[[0, -1], :].any() or edge[:, [0, -1]].any():
            return None
    else:
        edge = connected(contrast & near, seed)
    border = np.zeros_like(edge)
    border[[0, -1], :] = True
    border[:, [0, -1]] = True
    closed = cv.morphologyEx(np.uint8(edge), cv.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
    outside = connected(~closed, border | (prior < 35))
    inside = ~outside & ~edge & (prior >= 140)
    # A local contrast ratio retains partial coverage on fine structures.
    # Limit the ratio to the contour. Do not divide the whole garment by local texture.
    kernel = np.ones((3, 3), np.uint8)
    peak = cv.dilate(delta, kernel)
    rim = edge & (cv.erode(np.uint8(edge | inside), kernel) == 0)
    opacity = np.float32(edge | inside)
    opacity[rim] = np.clip(delta[rim] / np.maximum(peak[rim], noise), 0, 1)
    if not flat:
        weak = (prior < 170) & (delta < 50)
        opacity[weak] *= np.maximum(
            np.clip((prior[weak].astype("f4") - 45) / 125, 0, 1),
            np.clip((texture[weak].astype("f4") - 10) / 32, 0, 1),
        )
        opacity = cv.ximgproc.guidedFilter(rgb, opacity, 2, 8.0)
        opacity[~(edge | inside)] = 0
        opacity = np.clip(opacity, 0, 1)
    # Keep disagreements inspectable even when an estimate is fully opaque.
    uncertain = rim | inside | ((prior >= 128) != (opacity >= 0.5)) | ((prior > 45) & (prior < 210))
    return np.uint8(np.rint(opacity * 255)), uncertain, flat


def garment_islands(ids, alpha):
    """Test a missing region against the semantic contacts on its observed boundary."""
    unknown = (ids == 7) & (alpha > 0)
    _count, index, stats, _ = cv.connectedComponentsWithStats(np.uint8(unknown))
    proposal = np.zeros_like(unknown)
    for i in np.flatnonzero(stats[1:, 4] >= max(64, ids.size * 0.001)) + 1:
        x, y, w, h, area = stats[i]
        region = np.s_[max(0, y - 2) : y + h + 2, max(0, x - 2) : x + w + 2]
        hit = index[region] == i
        ring = (cv.dilate(np.uint8(hit), np.ones((5, 5), np.uint8)) > 0) & ~hit
        adjacent = np.bincount(ids[region][ring], minlength=8)
        contact = adjacent[1:7].sum()
        if (
            adjacent[4] >= max(0.88 * contact, 2 * np.sqrt(area))
            and adjacent[4] >= 0.25 * ring.sum()
        ):
            proposal[region] |= hit
    return proposal


def refine(frame, predict=None):
    rgb, native, masks = frame["rgb"], frame["alpha"], frame["masks"]
    if native.size > CFG["max_pixels"] or rgb.shape != (*native.shape, 3):
        raise ValueError("unaligned or oversized panel")
    if any(a.shape != native.shape or a.dtype != np.uint8 for a in masks.values()):
        raise ValueError("unaligned mask")
    prior = 255 - masks["background"]
    original = REMAP[assign(frame, prior)]
    alpha = prior.copy()
    risk = (alpha > 0) & (alpha < 255)
    flat = False
    method = "semantic fallback"
    if native.min() < 255:
        alpha = native.copy()
        method = "native"
    elif (sides := exterior(rgb, prior)) is not None:
        result = estimate(rgb, prior, *sides)
        if result is not None:
            alpha, risk, flat = result
            method = "connected exterior"
    ids = REMAP[assign(frame, alpha)]
    # Protect face, hands and ornaments. Flag changed semantic assignments.
    if method == "connected exterior":
        if (
            flat
            and predict is not None
            and np.count_nonzero((alpha > 127) & (prior < 128)) > 0.05 * np.count_nonzero(alpha)
        ):
            out, _, details = predict(Image.fromarray(np.dstack([rgb, alpha])))
            if details["padded_consensus"]:
                second = cv.resize(out["v21"], alpha.shape[::-1], interpolation=cv.INTER_NEAREST)
                replace = np.isin(ids, [1, 4, 7]) & np.isin(second, [1, 4]) & (alpha > 0)
                ids[replace] = second[replace]
                method = "connected exterior + padded consensus"
        valid = (ids > 0) & (ids != 7) & (prior >= 128) & (alpha >= 160)
        if valid.any():
            distance, index = cv.distanceTransformWithLabels(
                np.uint8(~valid), cv.DIST_L2, 5, labelType=cv.DIST_LABEL_PIXEL
            )
            lut = np.zeros(index.max() + 1, np.uint8)
            lut[index[valid]] = ids[valid]
            nearest = lut[index]
            add = (ids == 7) & (distance <= CFG["max_gap_px"]) & np.isin(nearest, [1, 4])
            ids[add] = nearest[add]
            risk |= add
        if flat:
            proposed = garment_islands(ids, alpha)
            ids[proposed] = 4
            risk |= proposed
        # A strong contrast split between semantic interiors supports narrow
        # corrections along their mutual boundary, never on other named regions.
        hair, cloth = ids == 1, ids == 4
        gray = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
        kernel = np.ones((5, 5), np.uint8)
        cores = [cv.erode(np.uint8(m & (prior >= 200)), kernel) > 0 for m in (hair, cloth)]
        if min(int(c.sum()) for c in cores) >= 64:
            dark, light = [float(np.median(gray[c])) for c in cores]
            if flat:
                light = float(np.quantile(gray[cloth], 0.75))
            if light - dark >= 80:
                low, high = dark + 0.38 * (light - dark), dark + 0.72 * (light - dark)
                for src, dst, claim, label in [
                    (hair, cloth, gray < low, 1),
                    (cloth, hair, gray > high, 4),
                ]:
                    seeds = src & claim
                    if flat and label == 1:
                        # A narrow ornament can separate two sections of hair.
                        # Bridge seed proximity only, without changing the ornament.
                        seeds |= (
                            cv.distanceTransform(np.uint8(~seeds), cv.DIST_L2, 5)
                            <= CFG["max_gap_px"]
                        ) & claim
                    hits = connected((hair | cloth) & claim, seeds)
                    near = cv.distanceTransform(np.uint8(~src), cv.DIST_L2, 5) <= CFG["max_gap_px"]
                    change = hits & (near | (flat and label == 1)) & dst & (alpha >= 128)
                    ids[change] = label
                    risk |= change
    risk |= ((alpha > 0) & (ids != original)) | (ids == 7) | ((ids != original) & (prior >= 64))
    return alpha, ids, risk, method


def face_guard(source, target, row):
    """Restrict a registered proposal to mutually visible facial cores."""
    from pair31 import feather, transfer, warp

    if row.get("block") or row.get("anchor_median_px") is None:
        raise ValueError("paired landmarks required")
    base, proposal, _ = transfer(source, target, row)
    h, w = base.shape[:2]
    matrix = np.float32(row["measurements"]["working_transform"])

    def core(f):
        # Exclude even thin foreground locks, hands, jewelry and weak support.
        m = f["masks"]
        valid = (m["face"] >= 160) & (m["background"] < 96) & (f["alpha"] >= 160)
        for k in ("hair", "cloth", "hands", "accessories"):
            valid &= m[k] == 0
        return cv.erode(
            np.uint8(valid), np.ones((3, 3), np.uint8), borderType=cv.BORDER_CONSTANT, borderValue=0
        )

    support = warp(core(source), matrix, (w, h), cv.INTER_NEAREST) & cv.resize(
        core(target), (w, h), interpolation=cv.INTER_NEAREST_EXACT
    )
    # A partially masked iris creates split detail. Keep the original eye pair
    # where either iris is occluded or falls outside the reliable intersection.
    from precision22 import REGIONS

    factor = row["measurements"]["display_scale"]
    points = (target["pts"] + 0.5) * factor - 0.5
    iris = np.zeros_like(support)
    eyes = np.zeros_like(support)
    for side in ("left", "right"):
        for layer, part in [(iris, "iris"), (eyes, "eye")]:
            cv.fillConvexPoly(
                layer, cv.convexHull(np.int32(np.rint(points[REGIONS[side + "_" + part]]))), 1
            )
    preserve = bool((iris & (support == 0)).any())
    if preserve:
        pad = max(3, round(0.12 * np.linalg.norm(points[468] - points[473])))
        eyes = cv.dilate(
            eyes | iris, cv.getStructuringElement(cv.MORPH_ELLIPSE, (2 * pad + 1, 2 * pad + 1))
        )
        support[eyes > 0] = 0
    if support.sum() < 0.04 * (target["box"][3] * row["measurements"]["display_scale"]) ** 2:
        raise ValueError("insufficient mutual face support")
    mix = feather(support, max(2, 0.05 * target["box"][3] * row["measurements"]["display_scale"]))
    result = np.uint8(np.rint(base + (proposal.astype("f4") - base) * mix[:, :, None]))
    delta = np.any(result != base, axis=2)
    if delta[support == 0].any() or not delta.any():
        raise ValueError("invalid protected transfer")
    row["proposal_measurements"] = row.pop("measurements")
    row["visible_core"] = {
        "pixels": int(support.sum()),
        "changed": int(delta.sum()),
        "outside_changes": 0,
        "kept_original_eyes": preserve,
        "rejected_changes": int((np.any(proposal != base, axis=2) & (support == 0)).sum()),
    }
    return {"registered-base": base, "registered-face": result, "registered-support": support * 255}


def export_panel(frame, folder, predict=None):
    folder.mkdir()
    start = time.perf_counter()
    alpha, ids, risk, method = refine(frame, predict)
    rgba = np.dstack([frame["rgb"], alpha])
    rgba[alpha == 0] = 0
    save(folder / "observed.png", rgba)
    save(folder / "alpha.png", alpha)
    save(folder / "prior.png", 255 - frame["masks"]["background"])
    save(folder / "semantic.png", PALETTE[ids])
    save(folder / "review.png", np.uint8(risk) * 255)
    save(folder / "ids.png", ids)
    parts = {}
    for i, key in enumerate(CLASSES[1:], 1):
        select = ids == i
        mask = np.where(select, alpha, 0).astype("uint8")
        save(folder / ("visible-" + key + ".png"), mask)
        parts[key] = {
            "pixels": int(select.sum()),
            "state": "REVIEW_REQUIRED" if select.any() and key != "unknown" else "UNKNOWN",
        }
    return {
        "method": method,
        "parts": parts,
        "review_pixels": int(risk.sum()),
        "seconds": time.perf_counter() - start,
        "landmarks": len(frame["pts"]),
        "unobserved": "UNKNOWN",
        "art": CFG["art"],
        "technical": "REVIEW_REQUIRED",
    }


def run(archive, expected, study, dest, models=None):
    from contextlib import ExitStack

    from pair31 import match
    from segment import infer

    dest = external(dest)
    study_pin = digest(study / "study.json")
    groups = load_panels(archive, expected, study)
    frames = {f["key"]: f for group in groups.values() for f in group}
    if not frames:
        raise ValueError("no processed panels")
    rows = match(groups["portrait"], groups["figure"])
    results = {}
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp, ExitStack() as stack:
        stage = Path(tmp) / "visible"
        stage.mkdir(mode=0o700)
        predict = infer(stack, models) if models else None
        for key, frame in frames.items():
            panel = results[key] = export_panel(frame, stage / key, predict)
            panel["source_sha256"] = digest(study / (key + ".png"))
        for row in rows:
            if "block" in row:
                continue
            try:
                images = face_guard(frames[row["portrait"]], frames[row["figure"]], row)
            except ValueError as exc:
                row["block"] = str(exc)
                continue
            for name, image in images.items():
                save(stage / row["figure"] / (name + ".png"), image)
        if digest(study / "study.json") != study_pin or digest(archive) != expected:
            raise ValueError("inputs changed")
        report = {
            "recipe": CFG,
            "archive_sha256": expected,
            "study_sha256": study_pin,
            "classes": CLASSES,
            "panels": results,
            "padded_backend": bool(predict),
            "registration": rows,
            "art": CFG["art"],
            "technical": "REVIEW_REQUIRED",
            "hidden": "UNKNOWN",
            "limits": "Exclusive visible estimates only. Source-composited RGB. Resampled face study, no geometry or identity approval.",
            "files": {
                p.relative_to(stage).as_posix(): digest(p) for p in sorted(stage.rglob("*.png"))
            },
        }
        dump(stage / "visible.json", report)
        os.rename(stage, dest)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("archive", "study", "dest"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--models", type=Path)
    args = parser.parse_args()
    r = run(args.archive, args.sha256, args.study, args.dest, args.models)
    print(r["technical"], len(r["panels"]), r["art"])
