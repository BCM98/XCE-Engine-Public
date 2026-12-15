"""Local visible-reference study. All network I/O requires the explicit fetch subcommand."""

import argparse
import hashlib
import io
import json
import os
import tempfile
import time
from pathlib import Path

import cv2 as cv
import numpy as np
from art_transfer import Artwork
from PIL import Image, ImageCms, ImageOps

from xce.assets import digest

ROOT = Path(__file__).resolve().parents[1]
RULES = json.loads((ROOT / "recipes/reference-v2.json").read_text())
ALPHA = json.loads((ROOT / "recipes/alpha-parse-v1.json").read_text())
COLORS = np.uint8(
    [[16, 27, 33], [110, 92, 197], [236, 167, 86], [239, 110, 133], [32, 178, 164], [225, 200, 75]]
)
cv.setNumThreads(1)


def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n")


def weights(folder, name, fetch=False, *, registry=RULES):
    spec = registry["models"][name]
    path = folder / name
    if fetch and not path.exists():
        from urllib.request import urlopen

        folder.mkdir(parents=True, exist_ok=True)
        with urlopen(spec["url"], timeout=60) as response:
            data = response.read(20_000_001)
        if hashlib.sha256(data).hexdigest() != spec["sha256"]:
            raise ValueError("unverified download")
        with path.open("xb") as stream:
            stream.write(data)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 20_000_000:
        raise ValueError("missing or invalid " + name)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != spec["sha256"]:
        raise ValueError("model hash mismatch")
    return data


def source_image(raw):
    if len(raw) > 48 * 1024 * 1024:
        raise ValueError("input exceeds 48 MiB")
    with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP", "TIFF"]) as im:
        w, h = im.size
        if (
            max(w, h) > 8192
            or w * h > 20_000_000
            or getattr(im, "n_frames", 1) != 1
            or im.mode not in ("RGB", "RGBA", "L", "P")
        ):
            raise ValueError("single 8-bit image up to 20 MP and 8192 per axis required")
        image = ImageOps.exif_transpose(im).convert("RGBA")
        if profile := im.info.get("icc_profile"):
            image = ImageCms.profileToProfile(
                image,
                ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                ImageCms.createProfile("sRGB"),
                outputMode="RGBA",
            )
        image.info.clear()
        return image


def assess(points, support):
    if points.shape != (478, 2) or not np.isfinite(points).all():
        return "invalid_face_mesh"
    left, right, nose, mouth, chin = points[RULES["indices"]]
    span = float(np.linalg.norm(right - left))
    if span < RULES["min_eye_span_px"]:
        return "insufficient_eye_resolution"
    if not (left[0] < right[0] and max(left[1], right[1]) < nose[1] < mouth[1] < chin[1]):
        return "unsupported_orientation"
    if abs(nose[0] - (left[0] + right[0]) / 2) > span * RULES["max_nose_offset"]:
        return "oblique_face"
    if support < RULES["min_face_support"]:
        return "low_face_support"
    return None


def matte(rgb, probs, alpha):
    if alpha.min() < 255:
        return alpha.copy(), "source_alpha"
    guide = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
    soft = cv.ximgproc.guidedFilter(guide, 1 - probs[:, :, 0], 6, 90)
    return np.uint8(np.clip((soft - 0.08) / 0.84, 0, 1) * 255 + 0.5), "guided_estimate"


def parts(folder, rgb, alpha, probs):
    ids = np.argmax(probs, axis=2).astype("uint8")
    ids[alpha == 0] = 0
    scores = probs.max(axis=2)
    info = {}
    for i, name in enumerate(RULES["classes"]):
        hit = ids == i
        conf = float(scores[hit].mean()) if hit.any() else 0.0
        box = list(cv.boundingRect(hit.astype("uint8"))) if hit.any() else None
        Image.fromarray(np.where(hit, alpha if i else 255, 0).astype("uint8")).save(
            folder / (name + ".png")
        )
        info[name] = {
            "pixels": int(hit.sum()),
            "mean_confidence": round(conf, 5),
            "xywh": box,
            "status": "REVIEW_REQUIRED"
            if hit.sum() >= 16 and conf >= RULES["min_part_probability"]
            else "BLOCKED",
        }
    Image.fromarray(ids).save(folder / "classes.png")
    Image.fromarray(np.uint8(scores * 255)).save(folder / "confidence.png")
    Image.fromarray(cv.addWeighted(rgb, 0.39, COLORS[ids], 0.61, 0)).save(folder / "masks.png")
    return ids, info


def regions(probs):
    count, _, stats, _ = cv.connectedComponentsWithStats(np.uint8(probs[:, :, 3] > 0.45))
    return sorted((list(map(int, b)) for b in stats[1:count] if b[4] >= 64), key=lambda b: -b[4])


class Analyzer:
    def __init__(self, models):
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self.mp = mp
        self.parser = vision.ImageSegmenter.create_from_options(
            vision.ImageSegmenterOptions(
                base_options=BaseOptions(model_asset_buffer=weights(models, "mpseg")),
                output_confidence_masks=True,
            )
        )
        self.faces = vision.FaceLandmarker.create_from_options(
            vision.FaceLandmarkerOptions(
                base_options=BaseOptions(model_asset_buffer=weights(models, "mpface")),
                num_faces=2,
                output_face_blendshapes=True,
                min_face_detection_confidence=0.45,
            )
        )

    def close(self):
        self.faces.close()
        self.parser.close()

    def image(self, rgb):
        return self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))

    def landmarks(self, rgb, probs):
        h, w = rgb.shape[:2]
        boxes = regions(probs)
        hit = self.faces.detect(self.image(rgb))
        x = y = 0
        if len(hit.face_landmarks) > 1 or (len(boxes) > 1 and boxes[1][4] > 0.30 * boxes[0][4]):
            return None, {}, "ambiguous_faces"
        if not hit.face_landmarks and boxes:
            a, b, c, d, _ = boxes[0]
            r = round(1.55 * max(c, d))
            x, y = max(0, a + c // 2 - r), max(0, b + d // 2 - r)
            crop = rgb[y : b + d // 2 + r, x : a + c // 2 + r]
            h, w = crop.shape[:2]
            hit = self.faces.detect(self.image(crop))
        if len(hit.face_landmarks) != 1:
            return None, {}, "single_face_required"
        points = np.array([(x + p.x * w, y + p.y * h) for p in hit.face_landmarks[0]])
        return points, {k.category_name: round(k.score, 6) for k in hit.face_blendshapes[0]}, None

    def parse(self, preview, *, compare=False, composites=None):
        # Segment alternate composites, retaining the complete winning distribution.
        a = np.asarray(preview)[:, :, 3]
        known = a > 127
        choices = ALPHA["candidates"]
        if (
            (not compare and composites is None)
            or a.min() == 255
            or known.sum() < ALPHA["min_foreground_pixels"]
            or known[[0, -1], :].any()
            or known[:, [0, -1]].any()
        ):
            choices = choices[:1]
        best = -1.0
        scores = []
        for i, (gray, size, border) in enumerate(choices):
            background = Image.new("RGBA", preview.size, (gray, gray, gray, 255))
            rgb = np.asarray(Image.alpha_composite(background, preview).convert("RGB"))
            if size:
                ratio = (size - 2 * border) / max(preview.size)
                w, h = [max(1, round(n * ratio)) for n in preview.size]
                rgb = cv.resize(rgb, (w, h), interpolation=cv.INTER_AREA)
                if border:
                    rgb = cv.copyMakeBorder(
                        rgb, border, border, border, border, cv.BORDER_CONSTANT, value=(gray,) * 3
                    )
            parsed = self.parser.segment(self.image(rgb))
            probs = np.stack(
                [p.numpy_view().reshape(rgb.shape[:2]) for p in parsed.confidence_masks], axis=2
            )
            if border:
                probs = probs[border:-border, border:-border]
            if size:
                probs = cv.resize(probs, preview.size)
            if composites is not None:
                composites.append(probs)
            score = float(probs[:, :, 1:].max(axis=2)[known].mean()) if known.any() else 0.0
            scores.append(round(score, 6))
            if i == 0:
                control = probs
            if score > best:
                best = score
                winner = i
                result = probs
        return result, control, {"recipe": ALPHA, "selected": winner, "scores": scores}

    def analyze(self, raw, folder, license_id):
        start = time.perf_counter()
        if not license_id.strip() or len(license_id) > 160:
            raise ValueError("input grant required")
        original = source_image(raw)
        preview = original.copy()
        preview.thumbnail((RULES["analysis_limit"],) * 2, Image.Resampling.LANCZOS)
        rgba = np.asarray(preview)
        rgb = np.asarray(
            Image.alpha_composite(
                Image.new("RGBA", preview.size, (181, 181, 181, 255)), preview
            ).convert("RGB")
        )
        preview.save(folder / "input.png")
        probs, control, selection = self.parse(preview)
        if selection["selected"]:
            raw_ids = control.argmax(axis=2).astype("uint8")
            raw_ids[rgba[:, :, 3] == 0] = 0
            Image.fromarray(raw_ids).save(folder / "control-classes.png")
            Image.fromarray(cv.addWeighted(rgb, 0.39, COLORS[raw_ids], 0.61, 0)).save(
                folder / "control.png"
            )
        alpha, method = matte(rgb, probs, rgba[:, :, 3])
        ids, info = parts(folder, rgb, alpha, probs)
        cut = original.copy()
        if method != "source_alpha":
            cut.putalpha(Image.fromarray(alpha).resize(original.size, Image.Resampling.BILINEAR))
        cut.save(folder / "cutout.png")
        points, expression, reason = self.landmarks(rgb, probs)
        report = {
            "recipe": RULES,
            "source_sha256": hashlib.sha256(raw).hexdigest(),
            "license": license_id,
            "source_size": original.size,
            "analysis_size": preview.size,
            "matte": method,
            "segmentation": selection,
            "parts": info,
            "provenance": "input detail unknown, masks estimated at analysis size, no super-resolution",
            "visibility": "visible pixels only, other is an accessory candidate, hidden regions unknown",
            "art": "ART_REVIEW_REQUIRED",
            "technical": "BLOCKED",
        }
        if points is not None:
            h, w = ids.shape
            px = np.rint(points).astype(int)
            valid = (px[:, 0] >= 0) & (px[:, 0] < w) & (px[:, 1] >= 0) & (px[:, 1] < h)
            xx, yy = px[valid].T
            support = float(np.sum(probs[yy, xx, 3] * (alpha[yy, xx] / 255)) / 478)
            overlay = rgb.copy()
            for i, (u, v) in enumerate(px):
                key = i in RULES["indices"]
                cv.circle(
                    overlay,
                    (int(u), int(v)),
                    4 if key else 1,
                    (252, 180, 45) if key else (88, 246, 231),
                    -1,
                    cv.LINE_AA,
                )
            Image.fromarray(overlay).save(folder / "landmarks.png")
            scale = np.array(original.size) / preview.size
            report["face_support"] = round(support, 6)
            report["landmarks_px"] = (points * scale).round(4).tolist()
            report["expression_estimates"] = expression
            reason = assess(points * scale, support)
            if not valid[RULES["indices"]].all():
                reason = "cropped_anchors"
            elif any(ids[y, x] != 3 or alpha[y, x] < 128 for x, y in px[[468, 473, 1, 13]]):
                reason = "occluded_anchors"
            if not reason:
                reason = bake(original, ids, probs, points, scale, folder, report)
        report["reason"] = reason
        if not reason:
            report["technical"] = "TECH_PASS"
        report["seconds"] = round(time.perf_counter() - start, 4)
        report["files"] = {
            p.relative_to(folder).as_posix(): digest(p)
            for p in sorted(folder.rglob("*"))
            if p.is_file()
        }
        dump(folder / "reference.json", report)
        return report


def bake(original, ids, probs, points, scale, folder, report):
    # Take a single observed patch from the most interior confidently clothed region.
    cloth = (ids == 4) & (probs[:, :, 4] > 0.62)
    cloth[: int(np.ceil(points[152, 1]))] = False
    dt = cv.distanceTransform(np.pad(np.uint8(cloth), 1), cv.DIST_L2, 5)[1:-1, 1:-1]
    _, radius, _, (u, v) = cv.minMaxLoc(dt)
    radius = int(radius * 0.60)
    if radius < 6:
        return "insufficient_cloth"
    rect = (
        np.rint(np.array([[u - radius, v - radius], [u + radius, v + radius]]) * scale)
        .astype(int)
        .ravel()
    )
    swatch = original.crop(tuple(rect))
    if swatch.getchannel("A").getextrema()[0] < 200:
        return "occluded_patch"
    # Preserve native face samples. Resize only the confidence matte to source dimensions.
    face = (ids == 3) & (probs[:, :, 3] > 0.45)
    hull = np.zeros_like(ids)
    cv.fillConvexPoly(hull, cv.convexHull(np.int32(points)), 1)
    face &= hull > 0
    distance = cv.distanceTransform(np.uint8(face), cv.DIST_L2, 5)
    feather = np.uint8(
        np.clip(distance / max(2, np.linalg.norm(points[468] - points[473]) * 0.06), 0, 1) * 255
    )
    x, y, w, h = cv.boundingRect(hull)
    rect_face = np.rint(np.array([[x, y], [x + w, y + h]]) * scale).astype(int).ravel()
    patch = original.crop(tuple(rect_face))
    alpha = Image.fromarray(feather[y : y + h, x : x + w]).resize(
        patch.size, Image.Resampling.BILINEAR
    )
    patch.putalpha(
        Image.fromarray(np.minimum(np.asarray(alpha), np.asarray(patch.getchannel("A"))))
    )
    anchors = (points[[468, 473, 13]] * scale - rect_face[:2]).round(5)
    pixels = np.asarray(patch)
    samples = pixels[pixels[:, :, 3] > 240, :3]
    if len(samples) < 100 or max(patch.size) > 4096:
        return "invalid_face_extent"
    skin = np.median(samples, axis=0).astype(int)
    # Taper only the sample borders. V1 maps one swatch per consecutive robe panel.
    sy, sx = np.indices((swatch.height, swatch.width), dtype="f4")
    edge = np.minimum.reduce([sx, sy, swatch.width - 1 - sx, swatch.height - 1 - sy])
    opacity = np.uint8(160 * np.clip(edge / (0.14 * swatch.width), 0, 1))
    swatch.putalpha(Image.fromarray(opacity))
    art = folder / "art"
    art.mkdir()
    patch.save(art / "face.png")
    swatch.save(art / "cloth.png")
    spec = {
        "version": 1,
        "source": report["source_sha256"],
        "license": report["license"],
        "eyes_mouth_px": anchors.tolist(),
        "sha256": {n: digest(art / n) for n in ["face.png", "cloth.png"]},
    }
    dump(art / "art.json", spec)
    try:
        Artwork(art)
    except ValueError:
        return "calibration_failed"
    report["bake"] = {
        "face_xyxy": rect_face.tolist(),
        "cloth_xyxy": rect.tolist(),
        "skin_rgb": skin.tolist(),
        "eye_span_px": round(float(np.linalg.norm(anchors[0] - anchors[1])), 3),
        "scope": "visible RGB with baked lighting, measured color proxy, robe patch reused decoratively",
    }
    return None


def run(models, source, output, license_id):
    if output.exists():
        raise FileExistsError(output)
    if source.stat().st_size > 48 * 1024 * 1024:
        raise ValueError("oversize input")
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "study"
        stage.mkdir()
        analyzer = Analyzer(models)
        try:
            result = analyzer.analyze(source.read_bytes(), stage, license_id)
        finally:
            analyzer.close()
        os.rename(stage, output)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    download = sub.add_parser("fetch")
    download.add_argument("models", type=Path)
    download.add_argument("--v21", action="store_true")
    job = sub.add_parser("analyze")
    for name in ("models", "source", "output"):
        job.add_argument(name, type=Path)
    job.add_argument("--license", required=True)
    args = parser.parse_args()
    if args.command == "fetch":
        registry = (
            json.loads((ROOT / "recipes/segmentation-v21.json").read_text()) if args.v21 else RULES
        )
        for key in registry["models"]:
            weights(args.models, key, True, registry=registry)
    else:
        data = run(args.models, args.source, args.output, args.license)
        print(data["technical"], data["reason"], data["seconds"])
        if data["reason"]:
            raise SystemExit(2)
