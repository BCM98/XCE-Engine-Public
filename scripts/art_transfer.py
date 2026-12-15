"""Offline, opt-in mapped artwork for Studio v1. No inference or filesystem discovery."""

import hashlib
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

RECIPE = Path(__file__).resolve().parents[1] / "recipes/art-transfer-v1.json"
RULES = json.loads(RECIPE.read_text())


def panel_uv(rows, cols):
    """Same index order as portrait.surface, with split vertices at the wrap seam."""
    row, col = np.indices((rows - 1, cols)).reshape(2, -1, 1)
    u = (col + [0, 1, 1, 0, 1, 0]) / cols
    v = 1 - (row + [0, 0, 1, 0, 1, 1]) / (rows - 1)
    return np.stack([u, v], axis=-1).reshape(-1, 2).astype("f4")


def face_map(anchors, size):
    """Left/right are in image order. Pixel coordinates start at the upper left edge."""
    points = np.asarray(anchors, dtype=float)
    if points.shape != (3, 2) or not np.isfinite(points).all():
        raise ValueError("three finite face landmarks required")
    left, right, mouth = points
    if (
        (points < 0).any()
        or (points >= size).any()
        or right[0] <= left[0]
        or mouth[1] <= max(left[1], right[1])
        or np.linalg.det([right - left, mouth - left]) < np.prod(size) * 0.001
    ):
        raise ValueError("invalid landmark orientation, area or bounds")
    src = np.column_stack([RULES["head_xz_m"], np.ones(3)])
    return np.linalg.solve(src, points / size).T.astype("f4")


def checked(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("invalid artwork file")
    data = path.read_bytes()
    return data, hashlib.sha256(data).hexdigest()


class Artwork:
    def __init__(self, folder):
        raw, sha = checked(folder / "art.json", 16384)
        spec = json.loads(raw)
        keys = {"version", "license", "source", "eyes_mouth_px", "sha256"}
        if (
            set(spec) != keys
            or spec["version"] != 1
            or type(spec["version"]) is not int
            or not all(isinstance(spec[k], str) and spec[k].strip() for k in ["license", "source"])
        ):
            raise ValueError("version and provenance required")
        self.images = {}
        hashes = {}
        for stem in ["face", "cloth"]:
            name = stem + ".png"
            data, hashes[name] = checked(folder / name, 32 << 20)
            with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
                if im.mode != "RGBA" or im.n_frames != 1 or max(im.size) > 4096:
                    raise ValueError("single RGBA PNG up to 4096 required")
                if im.getchannel("A").getextrema()[0] or not im.getbbox():
                    raise ValueError("transparent and visible pixels required")
                self.images[stem] = im.convert("RGBa")
        if hashes != spec["sha256"]:
            raise ValueError("art hash mismatch")
        self.matrix = face_map(spec["eyes_mouth_px"], self.images["face"].size)
        self.receipt = dict(spec, manifest_sha256=sha, recipe=RULES, art="ART_REVIEW_REQUIRED")

    def bind(self, ctx, shader):
        shader["face_u"].value, shader["face_v"].value = self.matrix.tolist()
        shader["repeats"].value = RULES["panels"]
        textures = []
        for slot, (name, im) in enumerate(self.images.items(), 2):
            tex = ctx.texture(im.size, 4, im.tobytes())
            tex.repeat_x = name == "cloth"
            tex.repeat_y = False
            tex.build_mipmaps()
            tex.use(slot)
            shader[name + "_art"].value = slot
            textures.append(tex)
        return textures
