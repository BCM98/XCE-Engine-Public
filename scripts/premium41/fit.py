"""Private calibration and observed image projection. Coordinates are supplied with the asset."""

import json

import cv2 as cv
import numpy as np
from check_visible32 import audit
from PIL import Image
from reference import weights
from scipy.interpolate import LinearNDInterpolator
from scipy.ndimage import gaussian_filter1d


def read(p):
    return json.loads(p.read_text())


def smooth(x):
    t = np.clip(x, 0, 1)
    return t * t * (3 - 2 * t)


def resample(im, x, y):
    return cv.remap(
        im, np.float32(x), np.float32(y), cv.INTER_CUBIC, borderMode=cv.BORDER_REPLICATE
    )


def rgb(tex):
    return np.clip(np.rint(tex), 0, 255).astype(np.uint8)


def bake(p, width, height, shader):
    # Independently evaluate texture samples on the unwrapped cylindrical surface.
    h, w = p.shape[:2]
    x, y = np.meshgrid(
        np.linspace(0, w - 1, width, dtype="f4"), np.linspace(0, h - 1, height, dtype="f4")
    )
    coords = cv.remap(np.float32(p), x, y, cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
    return rgb(shader(*coords.transpose(2, 0, 1), np.cos(np.pi * (x * 2 / (w - 1) - 1))))


class Study:
    def __init__(self, root, pin, config, models):
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self.qa = audit(root / "inputs/sources.zip", pin, root / "study", root / "visible")
        self.config = c = read(config)

        if set(c) != {
            "frontal",
            "profile",
            "portrait",
            "top",
            "floor",
            "center",
            "side_center",
            "side_top",
            "side_floor",
            "shoulder",
            "waist",
            "hem",
            "sleeve_cuff",
            "wrist_offset",
            "shoulder_offset",
            "skin",
            "hair",
            "silk",
            "height",
            "left",
            "right",
            "profile_fit",
        }:
            raise ValueError("invalid calibration fields")
        if not (
            1 < c["height"] < 2.4
            and c["top"] < c["shoulder"] < c["waist"] < c["sleeve_cuff"] < c["hem"] < c["floor"]
        ):
            raise ValueError("invalid proportions")
        for k in ("skin", "silk", "hair"):
            if len(c[k]) != 3 or not all(0 <= v <= 245 for v in c[k]):
                raise ValueError("invalid pigment")

        def panel(key):
            name = c[key]
            if name not in read(root / "visible/visible.json")["panels"]:
                raise ValueError("unbound panel")
            return np.array(Image.open(root / "study" / (name + ".png")).convert("RGB")), np.array(
                Image.open(root / "visible" / name / "alpha.png")
            )

        self.front, self.alpha = panel("frontal")
        self.side, alpha = panel("profile")
        self.face, self.facealpha = panel("portrait")
        self.profiles = [panel(k) for k in ("left", "right")]
        self.center = c["center"]
        self.scale = c["floor"] - c["top"]
        self.side_scale = c["side_floor"] - c["side_top"]
        if min(self.scale, self.side_scale) < 128:
            raise ValueError("too small")
        occupied = alpha >= 128
        contour = np.argmax(occupied, axis=1)
        trailing = alpha.shape[1] - 1 - np.argmax(occupied[:, ::-1], axis=1)
        self.trailing = gaussian_filter1d((trailing - c["side_center"]) / self.side_scale, 5)
        self.depth = gaussian_filter1d((c["side_center"] - contour) / self.side_scale, 4)
        options = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_buffer=weights(models, "mpface")), num_faces=2
        )
        with vision.FaceLandmarker.create_from_options(options) as model:
            detections = model.detect(
                mp.Image(image_format=mp.ImageFormat.SRGB, data=self.face)
            ).face_landmarks
        if len(detections) != 1 or len(detections[0]) != 478:
            raise ValueError("requires a single supported face")
        h, w = self.face.shape[:2]
        self.pts = xyz = np.array([(p.x * w, p.y * h, p.z * w) for p in detections[0]])
        src = xyz[[10, 152, 33, 263, 1, 468, 473], :2]
        dst = np.array(read(root / "study" / c["frontal"] / "face-landmarks.json")["points"])[
            [10, 152, 33, 263, 1, 468, 473]
        ]
        mat, _ = cv.estimateAffinePartial2D(src, dst, method=cv.LMEDS)
        if mat is None or mat[0, 0] <= 0 or abs(mat[0, 1]) > 0.1 * mat[0, 0]:
            raise ValueError("invalid portrait alignment")
        residual = np.linalg.norm(src @ mat[:, :2].T + mat[:, 2] - dst, axis=1)
        self.alignment = {
            "median_px": float(np.median(residual)),
            "max_px": float(residual.max()),
            "fit": mat.tolist(),
            "points": len(xyz),
        }
        if residual.max() > np.linalg.norm(dst[-1] - dst[-2]) * 0.2:
            raise ValueError("unstable alignment")
        self.factor = mat[0, 0] / self.scale
        self.cx = (xyz[468, 0] + xyz[473, 0]) / 2
        self.chin = xyz[152, 1]
        self.chin_t = (dst[1, 1] - c["top"]) / self.scale
        self.shape = LinearNDInterpolator(xyz[:468, :2], xyz[:468, 2])
        self.iris = xyz[[468, 473]]
        self.hair = np.float32(c["hair"])
        self.skin = np.float32(c["skin"])
        self.silk = np.float32(c["silk"])

    def head(self, p):
        x, y, z = p.transpose(2, 0, 1)
        xx = self.cx + x / self.factor
        yy = self.chin + (1 - y - self.chin_t) / self.factor
        zfit = self.shape(xx, yy)
        w = (
            smooth((z - 0.014) / 0.018)
            * smooth((self.chin - yy + 4) / 25)
            * smooth((yy - self.pts[10, 1] + 2) / 16)
        )
        w *= smooth((0.041 - abs(x)) / 0.013)
        valid = np.isfinite(zfit)
        w *= cv.GaussianBlur(np.float32(valid), (7, 7), 1.7)
        depth = 0.051 - np.nan_to_num(zfit) * self.factor
        # Fade the depth displacement at the convex hull to avoid a hard step.
        delta = np.where(valid, (depth - z) * w, 0)
        p[:, :, 2] += cv.GaussianBlur(delta, (9, 9), 1.7)

        def shade(x, y, z, front):
            xx = self.cx + x / self.factor
            yy = self.chin + (1 - y - self.chin_t) / self.factor
            sample = resample(self.face, xx, yy)
            conf = smooth(front / 0.42) * smooth(
                (resample(self.facealpha, xx, yy).astype(float) - 90) / 140
            )
            side = smooth((self.chin - yy) / 70)
            base = self.hair + (self.skin - self.hair) * smooth((front + 0.6) / 0.8)[:, :, None] * (
                1 - side[:, :, None]
            )
            out = sample * conf[:, :, None] + base * (1 - conf[:, :, None])
            # Orthographic side projections, masked to avoid double eyes or mouths.
            for i, (side, alpha) in enumerate(self.profiles):
                sign = 1 - 2 * i
                cx, cy, scale = self.config["profile_fit"][i]
                u = cx - sign * z * scale
                v = cy + (1 - y - self.chin_t) * scale
                weight = smooth((sign * x - 0.025) / 0.014) * smooth((0.044 - z) / 0.019)
                weight *= smooth((resample(alpha, u, v).astype(float) - 70) / 160)
                weight *= smooth((u - 3) / 24) * smooth((side.shape[1] - 4 - u) / 24)
                out += (resample(side, u, v) - out) * weight[:, :, None]
            return out

        return bake(p, 1024, 640, shade)

    def robe(self, p, sleeve=False):
        c = self.config

        def shade(x, y, z, front):
            xx = self.center + x * self.scale
            yy = c["top"] + (1 - y) * self.scale
            if not sleeve:
                # Keep sleeve and hand samples out of the skirt's material.
                reach = (
                    np.interp(yy, [c["waist"], c["sleeve_cuff"], c["hem"]], [0.06, 0.083, 0.165])
                    * self.scale
                )
                xx = np.where(
                    yy > c["waist"], self.center + np.clip(xx - self.center, -reach, reach), xx
                )
            # Extruded fabric past the observed hem is procedural, never sample the shoes.
            sample = resample(self.front, xx, yy)
            mask = resample(self.alpha, xx, yy).astype(float) / 255
            frontweight = smooth((front + 0.05) / 0.6) * mask
            frontweight *= smooth((c["hem"] - yy + 5) / 9)
            if not sleeve:
                frontweight *= 1 - smooth((abs(x) - 0.036) / 0.02) * smooth(
                    (0.256 - (1 - y)) / 0.034
                ) * smooth((151 - sample.mean(2)) / 60)
            sky = np.float32(self.silk)[None, None, :]
            pattern = (8 * np.cos(362 * x + 4 * y) + 4 * np.cos(910 * x - 5 * y))[:, :, None]
            base = sky + pattern
            # The side is constrained by a measured silhouette, not by a calibrated camera.
            return sample * frontweight[:, :, None] + base * (1 - frontweight[:, :, None])

        return bake(p, 768, 896, shade)

    def depth_at(self, t):
        c = self.config
        return float(
            np.clip(
                np.interp(
                    c["side_top"] + t * self.side_scale, np.arange(len(self.depth)), self.depth
                ),
                0.035,
                0.15,
            )
        )

    def t(self, k):
        return (self.config[k] - self.config["top"]) / self.scale

    def train(self, robe):
        """Fit the trailing hem to the rear outline below the wrists. Keep the front fixed."""
        x, y, z = robe.transpose(2, 0, 1)
        t = 1 - y
        ratio = smooth((t - self.t("sleeve_cuff")) / 0.4)
        rows = self.config["side_top"] + t * self.side_scale
        distance = np.clip(
            np.interp(rows, np.arange(len(self.trailing)), self.trailing), 0.06, 0.20
        )
        back = smooth(-z / 0.085)
        outer = np.maximum(-z.min(1, keepdims=True), 0.01)
        z -= ratio * back * np.clip(distance - outer, 0, 0.06)
        # Extra fabric falls closer to the floor at the sides and back.
        y -= smooth((t - 0.80) / 0.15) * (0.012 + 0.018 * smooth((0.13 - z) / 0.2))
        x -= 0.01 * ratio
