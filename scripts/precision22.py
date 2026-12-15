"""CPU anatomy study. Image-only inputs. Coordinates always refer to the oriented source."""

import argparse
import hashlib
import json
import os
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image
from reference import ROOT, dump, source_image, weights
from segment import PALETTE, infer

from xce.assets import digest

CFG = json.loads((ROOT / "recipes/anatomy-v22.json").read_text())
REGIONS = {
    "oval": [
        10,
        338,
        297,
        332,
        284,
        251,
        389,
        356,
        454,
        323,
        361,
        288,
        397,
        365,
        379,
        378,
        400,
        377,
        152,
        148,
        176,
        149,
        150,
        136,
        172,
        58,
        132,
        93,
        234,
        127,
        162,
        21,
        54,
        103,
        67,
        109,
    ],
    "right_eye": [33, 160, 158, 133, 153, 144],
    "left_eye": [362, 385, 387, 263, 373, 380],
    "right_brow": [70, 63, 105, 66, 107, 55, 65, 52, 53, 46],
    "left_brow": [300, 293, 334, 296, 336, 285, 295, 282, 283, 276],
    "nose": [168, 98, 2, 327],
    "upper_lip": [61, 37, 0, 267, 291, 13],
    "lower_lip": [61, 14, 291, 314, 17, 84],
    "right_iris": [469, 470, 471, 472],
    "left_iris": [474, 475, 476, 477],
    "forehead": [10, 109, 67, 103, 70, 107, 336, 300, 332, 297, 338],
    "chin": [17, 377, 152, 148],
    "right_cheek": [116, 205, 50],
    "left_cheek": [345, 425, 280],
}
FINGERS = {
    name: list(range(1 + 4 * i, 5 + 4 * i))
    for i, name in enumerate(("thumb", "index", "middle", "ring", "pinky"))
}


def hand_model(stack, folder):
    from mediapipe.tasks.python import BaseOptions, vision

    options = vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_buffer=weights(folder, "hand", registry=CFG)),
        num_hands=1,
        min_hand_detection_confidence=0.35,
    )
    return stack.enter_context(vision.HandLandmarker.create_from_options(options))


def box(points, w, h, pad):
    low = np.maximum(np.floor(points.min(0) - pad), 0).astype(int)
    high = np.minimum(np.ceil(points.max(0) + pad + 1), [w, h]).astype(int)
    if (high <= low).any():
        raise ValueError("off-frame ROI")
    return [int(i) for i in (*low, *high)]


def detect(model, rgb, rect, kind):
    import mediapipe as mp

    x, y, u, v = rect
    patch = rgb[y:v, x:u]
    if min(patch.shape[:2]) < 12:
        return None, None
    hit = model.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(patch)))
    sets = getattr(hit, kind + "_landmarks")
    if len(sets) != 1:
        return None, None
    pts = np.array([[x + p.x * (u - x), y + p.y * (v - y)] for p in sets[0]])
    if not np.isfinite(pts).all() or len(pts) != (21 if kind == "hand" else 478):
        return None, None
    confidence = float(hit.handedness[0][0].score) if kind == "hand" else None
    return pts, confidence


def shape(points):
    def dist(a, b):
        return float(np.linalg.norm(points[a] - points[b]))

    eye = dist(468, 473)
    if eye < 1:
        return {}
    return {
        "eye_span_px": eye,
        "eye_roll_deg": float(np.degrees(np.arctan2(*(points[473] - points[468])[::-1]))),
        "eye_width_over_span": [dist(33, 133) / eye, dist(362, 263) / eye],
        "nose_width_over_span": dist(98, 327) / eye,
        "mouth_width_over_span": dist(61, 291) / eye,
        "lip_height_over_span": dist(0, 17) / eye,
        "jaw_width_over_span": dist(172, 397) / eye,
        "forehead_over_span": dist(10, 168) / eye,
        "mouth_dy_px": float(points[291, 1] - points[61, 1]),
        "nose_lateral_offset_over_span": float((points[1, 0] - points[[468, 473], 0].mean()) / eye),
        "cheek_asymmetry_over_span": (dist(1, 234) - dist(1, 454)) / eye,
    }


def components(mask, minimum):
    count, labels, stats, _ = cv.connectedComponentsWithStats(mask.astype(np.uint8))
    keep = [i for i in range(1, count) if stats[i, 4] >= minimum]
    return np.isin(labels, keep), [stats[i].tolist() for i in keep]


def refine(rgb, alpha, ids, details, hand, face, theta=None):
    h, w = alpha.shape
    valid = alpha > 0
    _x, y, b, height = cv.boundingRect(valid.astype("uint8"))
    if not b or ids.shape != alpha.shape or rgb.shape[:2] != ids.shape:
        raise ValueError("empty or misaligned source")
    size = max(height, 1)
    yy, xx = np.ogrid[:h, :w]
    rel = (yy - y) / size
    poses = details["pose_normalized"]
    points = np.array(details["face_xy_analysis"])
    origin = "UNKNOWN"
    if points.shape == (478, 2):
        points *= np.array([w, h]) / details["analysis_size"]
        rect = box(points, w, h, np.ptp(points, axis=0).max() * 0.45)
        refined, _ = detect(face, rgb, rect, "face")
        origin = "COARSE_ESTIMATED"
        if refined is not None:
            points = refined
            origin = "ROI_ESTIMATED"
    else:
        points = None
    hair = ids == 1
    cloth = ids == 4
    skin_prior = np.isin(ids, [2, 3, 6])
    facial = np.zeros_like(alpha)
    if points is not None:
        cv.fillPoly(facial, [np.rint(points[REGIONS["oval"]]).astype(np.int32)], 1)
    # Sample skin chroma locally from the semantic face or limb evidence, never luminance alone.
    lab = cv.cvtColor(rgb, cv.COLOR_RGB2LAB)
    seed = (ids == 3) & valid
    if points is not None:
        seed = (facial > 0) & valid & ~hair
    if seed.sum() < 32:
        seed = skin_prior & valid
    chroma = np.median(lab[seed, 1:], axis=0) if seed.any() else None
    similar = np.zeros_like(valid)
    if chroma is not None:
        for top in range(0, h, 256):
            strip = lab[top : top + 256, :, 1:].astype("f4")
            similar[top : top + 256] = np.linalg.norm(strip - chroma, axis=2) < CFG["skin_radius"]
    support = cv.dilate(skin_prior.astype("uint8"), np.ones((7, 7), np.uint8)) > 0
    exposed = similar & valid & ~hair
    skin = exposed & support
    face_mask = (ids == 3) & exposed
    if points is not None:
        face_mask = (facial > 0) & valid & ~hair & ((ids == 3) | similar)
    # Only for the registered full-body T-pose study. A side view can hide a wrist entirely.
    tpose = theta is not None
    if tpose:
        # Respect a substantial semantic proposal. At oblique angles keep only the leading
        # side of the skin component, in the direction of the projected facial normal.
        yaw = np.radians(theta)
        if (ids == 3).sum() > size * size * 0.001:
            face_mask = (ids == 3) & valid
        elif abs(np.sin(yaw)) > 0.1:
            possible = exposed & (rel > 0.055) & (rel < 0.18) & ~cloth
            leading = (w / 2 - xx) * np.sign(np.sin(yaw))
            extent = np.max(np.where(possible, leading, 0))
            width = size * 0.05 * (1 + np.cos(yaw))
            face_mask = possible & (leading > max(0, extent - width))
        elif np.cos(yaw) < 0:
            face_mask[:] = False
        skin |= exposed & (rel < 0.31) & (rel > 0.045) & ~cloth
    if tpose:
        hsv = cv.cvtColor(rgb, cv.COLOR_RGB2HSV)
        # Gold ornament candidate for the two Lotus costumes, restricted to the head band.
        accessory = (
            (rel < 0.2)
            & valid
            & (hsv[:, :, 0] >= 15)
            & (hsv[:, :, 0] < 38)
            & (hsv[:, :, 1] > 72)
            & (hsv[:, :, 2] > 70)
        )
    else:
        accessory = (ids == 5) & valid
    accessory, instances = components(accessory, CFG["min_component"])
    face_mask &= ~accessory
    hands = {}
    for side, k in [("left", 15), ("right", 16)]:
        proposal = None
        if poses and min(poses[k][2:]) > 0.45:
            proposal = np.array(poses[k][:2]) * [w, h]
        reach = 0.115 * size
        if tpose:
            cosine = np.cos(np.radians(theta))
            across = (side == "left") == (cosine > 0)
            band = valid & (rel > 0.17) & (rel < 0.30)
            ys, xs = np.nonzero(band)
            if len(xs) and abs(cosine) > 0.2:
                tip = xs.max() if across else xs.min()
                reach = max(0.045, 0.104 * abs(cosine)) * size
                proposal = np.array([tip + (-1 if across else 1) * reach * 0.44, np.median(ys)])
            elif len(xs) and (side == "left") == bool(np.sin(np.radians(theta)) > 0):
                # A near-profile T pose exposes at most one hand. Use a visible
                # component near the projected shoulder, never fill the far hand.
                rows, cols = np.nonzero(
                    band & exposed & (rel > 0.2) & (rel < 0.29) & (np.abs(xx - w / 2) < 0.1 * size)
                )
                proposal = np.array([np.median(cols), np.median(rows)]) if len(cols) > 16 else None
                reach = 0.085 * size
            else:
                proposal = None
        mask = np.zeros_like(valid)
        coords = None
        score = None
        if proposal is not None:
            rect = box(proposal[None, :], w, h, reach * 0.94)
            coords, score = detect(hand, rgb, rect, "hand")
            a, c, u, v = rect
            gate = np.zeros_like(alpha)
            if coords is not None:
                cv.fillConvexPoly(gate, cv.convexHull(np.int32(coords)), 1)
                gate = cv.dilate(gate, np.ones((7, 7), np.uint8))
            elif tpose:
                gate[c:v, a:u] = 1
                gate[(np.abs(xx - proposal[0]) > 0.55 * reach).repeat(h, axis=0)] = 0
            else:
                gate[c:v, a:u] = skin_prior[c:v, a:u]
            candidate = exposed & (gate > 0) & ~accessory
            if tpose:
                candidate &= (rel > (0.20 if abs(cosine) <= 0.2 else 0.17)) & (rel < 0.30)
            mask, _ = components(candidate, CFG["min_component"])
        hands[side] = (mask, coords, score)
    union = hands["left"][0] | hands["right"][0]
    skin = (skin | face_mask | union) & ~accessory
    return (
        {
            "face": face_mask,
            "skin": skin,
            "hands": union,
            "accessories": accessory,
            "hair": hair,
            "cloth": cloth,
            "background": ~valid,
        },
        hands,
        points,
        origin,
        instances,
    )


def crop(folder, name, rgb, alpha, mask, mask_name):
    x, y, w, h = cv.boundingRect(mask.astype("uint8"))
    if not w:
        return {"state": "UNKNOWN"}
    rgba = np.dstack(
        [
            rgb[y : y + h, x : x + w],
            np.where(mask[y : y + h, x : x + w], alpha[y : y + h, x : x + w], 0).astype("uint8"),
        ]
    )
    path = folder / (name + ".png")
    Image.fromarray(rgba).save(path)
    Image.fromarray(rgba[:, :, 3]).save(folder / (mask_name + ".png"))
    with Image.open(path) as checked:
        if not np.array_equal(np.asarray(checked), rgba):
            raise ValueError("lossy crop")
    return {"xywh": [x, y, w, h], "state": "ESTIMATED", "rgb_max_error": 0}


def visibility(points, mask):
    if points is None:
        return []
    h, w = mask.shape
    return [
        "ESTIMATED" if 0 <= x < w and 0 <= y < h and mask[y, x] else "UNKNOWN"
        for x, y in np.rint(points).astype(int)
    ]


def export(folder, rgb, alpha, ids, result, details):
    masks, hands, points, origin, instances = result
    transform = crop(folder, "face", rgb, alpha, masks["face"], "face-alpha")
    outline = np.zeros_like(alpha)
    overlay = rgb.copy()
    if points is not None:
        for i, indices in enumerate(REGIONS.values(), 1):
            cv.fillPoly(outline, [np.rint(points[indices]).astype(np.int32)], i)
        for x, y in np.int32(points):
            cv.circle(overlay, (x, y), 1, (70, 240, 215), -1)
    outline[~masks["face"]] = 0
    Image.fromarray(outline).save(folder / "face-regions.png")
    dump(
        folder / "face-transform.json",
        dict(
            transform, coordinates="top-left source pixels, no warp", size=list(alpha.shape[::-1])
        ),
    )
    dump(
        folder / "face-landmarks.json",
        {
            "points": points.tolist() if points is not None else [],
            "regions": REGIONS,
            "measurements": shape(points) if points is not None else {},
        },
    )
    dump(
        folder / "face-visibility.json",
        {
            "state": origin,
            "points": visibility(points, masks["face"]),
            "ears": "UNKNOWN",
            "pupils": "UNKNOWN",
            "hairline": "UNKNOWN",
        },
    )
    dump(
        folder / "face-confidence.json",
        {
            "semantic_mean": details["confidence"]["face"],
            "landmark_confidence": None,
            "calibrated": False,
        },
    )
    dump(
        folder / "face-manifest.json",
        {"files": {p.name: digest(p) for p in folder.glob("face*")}, "status": "REVIEW_REQUIRED"},
    )
    anchors = {}
    landmarks = {}
    states = {}
    scores = {}
    for side, (mask, coords, score) in hands.items():
        tag = "hand-" + side
        states[side] = crop(folder, tag, rgb, alpha, mask, tag + "-mask")
        states[side].update(points=visibility(coords, mask), palm_orientation="UNKNOWN")
        landmarks[side] = coords.tolist() if coords is not None else []
        scores[side] = {"handedness_score": score, "mask_confidence": None}
        anchors[side] = (
            {
                "wrist": coords[0].tolist(),
                "palm": coords[[0, 5, 9, 13, 17]].mean(0).tolist(),
                "state": "ESTIMATED",
            }
            if coords is not None
            else {"state": "UNKNOWN"}
        )
        if coords is not None:
            for x, y in np.int32(coords):
                cv.circle(overlay, (x, y), 2, (255, 192, 60), -1)
    dump(folder / "hand-landmarks.json", dict(landmarks, fingers=FINGERS))
    for name, value in [("anchors", anchors), ("visibility", states), ("confidence", scores)]:
        dump(folder / f"hand-{name}.json", value)
    for key, mask in masks.items():
        Image.fromarray(
            np.where(mask, alpha, 0).astype("uint8") if key != "background" else 255 - alpha
        ).save(folder / (key + "-full.png"))
    kernel = np.ones((2 * CFG["trimap_px"] + 1,) * 2, np.uint8)
    hair = masks["hair"].astype("uint8")
    trimap = cv.erode(hair, kernel) * 127 + cv.dilate(hair, kernel) * 128
    Image.fromarray(trimap).save(folder / "trimap.png")
    unknown = (alpha > 0) & ~np.logical_or.reduce(list(masks.values()))
    Image.fromarray(unknown.astype("uint8") * 255).save(folder / "unknown.png")
    Image.fromarray(overlay).save(folder / "landmarks.png")
    Image.fromarray(PALETTE[ids]).save(folder / "control.png")
    Image.fromarray(palette(masks)).save(folder / "masks.png")
    return {
        "instances_xywh_area": instances,
        "face": transform,
        "hands": states,
        "unknown_pixels": int(unknown.sum()),
    }


def palette(masks):
    labels = np.full(masks["background"].shape, 7, np.uint8)
    for i, key in [
        (1, "hair"),
        (4, "cloth"),
        (2, "skin"),
        (3, "face"),
        (6, "hands"),
        (5, "accessories"),
        (0, "background"),
    ]:
        labels[masks[key]] = i
    return PALETTE[labels]


def run(models, source, dest, license_id):
    if dest.exists():
        raise FileExistsError(dest)
    if not license_id.strip() or source.stat().st_size > 48 * 1024**2:
        raise ValueError("bounded licensed input required")
    start = time.perf_counter()
    if source.name.startswith("view-") and (source.parent / "directions.json").is_file():
        raise ValueError("known Studio render: use pipeline22 geometry route")
    raw = source.read_bytes()
    im = source_image(raw)
    rgb = np.asarray(im.convert("RGB"))
    from mediapipe.tasks.python import BaseOptions, vision

    with ExitStack() as stack:
        predict = infer(stack, models)
        outputs, alpha, details = predict(im)
        ids = cv.resize(outputs["v21"], im.size, interpolation=cv.INTER_NEAREST)
        if details["alpha"] == "source_alpha":
            alpha = np.array(im.getchannel("A"))
        else:
            alpha = cv.resize(alpha, im.size)
        ids[alpha == 0] = 0
        face = stack.enter_context(
            vision.FaceLandmarker.create_from_options(
                vision.FaceLandmarkerOptions(
                    base_options=BaseOptions(model_asset_buffer=weights(models, "mpface")),
                    num_faces=2,
                )
            )
        )
        result = refine(rgb, alpha, ids, details, hand_model(stack, models), face)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp) / "modules"
        folder.mkdir()
        preview = im.copy()
        preview.thumbnail((1024, 1024))
        preview.save(folder / "input.png")
        evidence = export(folder, rgb, alpha, ids, result, details)
        report = {
            "source_sha256": hashlib.sha256(raw).hexdigest(),
            "source_size": im.size,
            "license": license_id,
            "formula": CFG,
            "matte": details["alpha"],
            "technical": "REVIEW_REQUIRED",
            "art": CFG["review"],
            "seconds": time.perf_counter() - start,
            "evidence": evidence,
            "parts": {
                k: {
                    "pixels": int(v.sum()),
                    "mean_confidence": details["confidence"].get(k),
                    "status": "REVIEW_REQUIRED",
                }
                for k, v in result[0].items()
            },
            "files": {p.name: digest(p) for p in folder.iterdir()},
        }
        dump(folder / "precision.json", report)
        os.rename(folder, dest)
        return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("models", type=Path)
    p.add_argument("source", type=Path, nargs="?")
    p.add_argument("dest", type=Path, nargs="?")
    p.add_argument("--license")
    p.add_argument("--fetch", action="store_true")
    args = p.parse_args()
    if args.fetch:
        weights(args.models, "hand", True, registry=CFG)
    elif args.source and args.dest and args.license:
        run(args.models, args.source, args.dest, args.license)
    else:
        p.error("source, dest and --license required")
