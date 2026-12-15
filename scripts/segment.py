"""Visible modules only. A labeled render bypasses inference entirely."""

import argparse
import hashlib
import json
from contextlib import ExitStack
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image
from reference import ROOT, Analyzer, dump, matte, source_image, weights

from xce.assets import digest

CFG = json.loads((ROOT / "recipes/segmentation-v21.json").read_text())
CLASSES = ["background", "hair", "skin", "face", "cloth", "accessories", "hands", "unknown"]
PALETTE = np.uint8(
    [
        [22, 29, 42],
        [141, 102, 204],
        [234, 158, 83],
        [242, 104, 128],
        [37, 175, 150],
        [255, 221, 90],
        [121, 187, 250],
        [105, 110, 116],
    ]
)


def guided(rgb, planes):
    guide = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
    filt = cv.ximgproc.createGuidedFilter(guide, CFG["guide_radius"], CFG["guide_eps"])
    filtered = np.stack([filt.filter(plane) for plane in planes.transpose(2, 0, 1)], axis=2)
    filtered = np.clip(filtered, 0, 1)
    return filtered / np.maximum(filtered.sum(2, keepdims=True), 1e-7)


def pose_regions(pose, shape):
    h, w = shape
    hands = np.zeros(shape, np.uint8)
    if not pose:
        return None, hands

    def visible(i):
        return pose[i][2] > 0.5 and pose[i][3] > 0.5

    def xy(i):
        return np.array(pose[i][:2]) * [w, h]

    for i in [15, 16]:
        points = [xy(j) for j in range(i, i + 7, 2) if visible(j)]
        if len(points) >= 3:
            hull = cv.convexHull(np.int32(points))
            cv.fillConvexPoly(hands, hull, 1)
    if not all(visible(i) for i in (0, 11, 12)):
        return None, hands
    center = xy(0)
    radius = int(np.linalg.norm(center - (xy(11) + xy(12)) / 2) * 1.65)
    x, y = np.int32(center)
    if radius < 24 or not (0 <= x < w and 0 <= y < h):
        return None, hands
    return (
        slice(max(0, y - radius), min(h, y + radius)),
        slice(max(0, x - radius), min(w, x + radius)),
    ), hands


def infer(stack, folder):
    from mediapipe.tasks.python import BaseOptions, vision

    engine = Analyzer(folder)
    stack.callback(engine.close)

    def options(name):
        return BaseOptions(model_asset_buffer=weights(folder, name, registry=CFG))

    pose = stack.enter_context(
        vision.PoseLandmarker.create_from_options(
            vision.PoseLandmarkerOptions(base_options=options("pose"), num_poses=2)
        )
    )
    hair = stack.enter_context(
        vision.ImageSegmenter.create_from_options(
            vision.ImageSegmenterOptions(base_options=options("hair"))
        )
    )
    if hair.labels != ["background", "hair"]:
        raise ValueError("unexpected hair classes")

    def process(im, compare=False):
        preview = im.copy()
        preview.thumbnail((CFG["analysis_limit"],) * 2, Image.Resampling.LANCZOS)
        rgb = np.array(
            Image.alpha_composite(
                Image.new("RGBA", preview.size, (181, 181, 181, 255)), preview
            ).convert("RGB")
        )
        alpha = np.array(preview.getchannel("A"))
        composites = []
        adaptive, raw, choice = engine.parse(preview, compare=compare, composites=composites)
        # Fixed equal votes across both padded contexts. Never choose by maximum confidence.
        padded = len(composites) == 4
        consensus = (composites[2] + composites[3]) * 0.5 if padded else raw
        del composites
        alpha, method = matte(rgb, raw, alpha)
        points, _, reason = engine.landmarks(rgb, consensus)
        poses = pose.detect(engine.image(rgb)).pose_landmarks
        body = [[p.x, p.y, p.visibility, p.presence] for p in poses[0]] if len(poses) == 1 else []
        box, hands = pose_regions(body, alpha.shape)
        if box is None and points is not None:
            x, y, w, h = cv.boundingRect(np.float32(points))
            box = (
                slice(max(0, y - h), min(len(rgb), y + 2 * h)),
                slice(max(0, x - w), min(rgb.shape[1], x + 2 * w)),
            )
        scores = consensus.copy()
        if box is not None and rgb[box].size:
            hit = hair.segment(engine.image(rgb[box]))
            hair_score = hit.confidence_masks[1].numpy_view().reshape(rgb[box].shape[:2])
            local = scores[box]
            # Add hair evidence only, without treating a portrait crop as a body parser.
            boost = CFG["hair_weight"] * hair_score[:, :, None]
            local *= 1 - boost
            local[:, :, 1] += boost[:, :, 0]
        scores = guided(rgb, scores)
        ids = scores.argmax(2).astype(np.uint8)
        ids[(hands > 0) & (ids == 2)] = 6
        ids[(alpha > 0) & (ids == 0)] = 7
        ids[alpha == 0] = 0
        conf = scores.max(2)
        confidence = {
            name: float(conf[ids == i].mean()) if np.any(ids == i) and i in (1, 2, 3, 4) else None
            for i, name in enumerate(CLASSES)
        }
        report = {
            "alpha": method,
            "face_reason": reason,
            "body_count": len(poses),
            "pose_normalized": body,
            "face_xy_analysis": points.tolist() if points is not None else [],
            "hair_crop": box is not None,
            "analysis_size": preview.size,
            "confidence": confidence,
            "comparison_only": choice if compare else None,
            "padded_consensus": padded,
            "review": [k for k, v in confidence.items() if v is None or v < CFG["review_below"]],
        }
        outputs = {"v21": ids}
        if compare:
            for name, p in [("control", raw), ("adaptive", adaptive)]:
                outputs[name] = np.where(alpha > 0, p.argmax(2), 0).astype("uint8")
        return outputs, alpha, report

    return process


def direct(im, labels):
    if im.mode != "RGBA" or labels.mode != "L" or im.size != labels.size:
        raise ValueError("unaligned render passes")
    ids = np.asarray(labels)
    alpha = np.array(im.getchannel("A"))
    if ids.max() > 6 or not np.array_equal(ids != 0, alpha > 0) or not alpha.any():
        raise ValueError("invalid ID coverage")
    return np.uint8([0, 7, 3, 1, 5, 4, 4])[ids], alpha


def write_modules(dest, ids, alpha):
    if ids.shape != alpha.shape or ids.max() >= len(CLASSES):
        raise ValueError("invalid module map")
    Image.fromarray(ids).save(dest / "classes.png")
    Image.fromarray(alpha).save(dest / "alpha.png")
    for i, name in enumerate(CLASSES):
        mask = np.where(ids == i, alpha, 0).astype("uint8") if i else 255 - alpha
        Image.fromarray(mask).save(dest / (name + ".png"))


def receipt(dest, meta):
    dump(
        dest / "manifest.json",
        dict(
            meta,
            formula=CFG,
            classes=CLASSES,
            status="REVIEW_REQUIRED",
            files={p.name: digest(p) for p in sorted(dest.iterdir()) if p.is_file()},
        ),
    )


def run(source, dest, license_id, models=None, labels=None, front=None):
    if not license_id.strip() or source.stat().st_size > 48 * 1024**2:
        raise ValueError("grant and bounded image required")
    if dest.exists():
        raise FileExistsError(dest)
    raw = source.read_bytes()
    meta = {"source": hashlib.sha256(raw).hexdigest(), "license": license_id}
    if source.name.startswith("view-") and (source.parent / "directions.json").is_file():
        record = json.loads((source.parent / "directions.json").read_text())
        rows = [v for v in record["views"] if v.get("file") == source.name]
        if len(rows) != 1 or rows[0]["sha256"] != meta["source"]:
            raise ValueError("unverified render")
        labels = source.with_name(source.name.replace("view-", "part-"))
        if digest(labels) != rows[0]["labels_sha256"]:
            raise ValueError("label hash mismatch")
    if labels is not None:
        with Image.open(source) as im, Image.open(labels) as parts:
            ids, alpha = direct(im, parts)
            meta.update(
                route=CFG["routes"]["geometry"],
                labels=digest(labels),
                scope="resolved Studio IDs, base unknown, face includes head",
            )
    else:
        if models is None:
            raise ValueError("models required for unlabeled input")
        im = source_image(raw)
        with ExitStack() as stack:
            predict = infer(stack, models)
            result, alpha, details = predict(im)
            if front is not None:
                from view_consensus import RECIPE, OrbitVote

                if front.stat().st_size > 48 * 1024**2:
                    raise ValueError("oversized anchor")
                front_raw = front.read_bytes()
                seed = source_image(front_raw)
                if seed.size != im.size or any(
                    i.getchannel("A").getextrema()[0] != 0 for i in (im, seed)
                ):
                    raise ValueError("registered RGBA views required")
                anchor, _, info = predict(seed)
                if (
                    not info["face_xy_analysis"]
                    or not info["padded_consensus"]
                    or not details["padded_consensus"]
                ):
                    raise ValueError("frontal face and clear margins required")
                query = im.copy()
                for image in (seed, query):
                    image.thumbnail((CFG["analysis_limit"],) * 2, Image.Resampling.LANCZOS)
                vote = OrbitVote(np.asarray(seed), anchor["v21"])
                result["v21"] = vote.apply(np.asarray(query), result["v21"])
                meta.update(anchor=hashlib.sha256(front_raw).hexdigest(), orbit_recipe=RECIPE)
        ids = cv.resize(result["v21"], im.size, interpolation=cv.INTER_NEAREST)
        native = np.asarray(im.getchannel("A"))
        if native.min() < 255:
            alpha = native
            details["alpha"] = "source_alpha"
        else:
            alpha = cv.resize(alpha, im.size, interpolation=cv.INTER_LINEAR)
        ids[(alpha > 0) & (ids == 0)] = 7
        ids[alpha == 0] = 0
        meta.update(
            route=RECIPE["id"] if front is not None else CFG["routes"]["reference"],
            details=details,
            scope="visible estimates, accessories and hands candidates only, hidden unknown",
        )
    dest.mkdir(parents=True)
    write_modules(dest, ids, alpha)
    receipt(dest, meta)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--license", dest="license_id", required=True)
    p.add_argument(
        "--front", type=Path, help="paired external frontal RGBA with identical registration"
    )
    g = p.add_mutually_exclusive_group()
    g.add_argument("--models", type=Path)
    g.add_argument("--labels", type=Path)
    run(**vars(p.parse_args()))
