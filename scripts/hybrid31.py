"""Visible cutouts and orthographic parallax probes, not reconstructed hidden surfaces."""

import cv2 as cv
import numpy as np
from pair31 import CFG
from PIL import Image


def save(path, pixels):
    Image.fromarray(pixels).save(path)
    with Image.open(path) as im:
        if not np.array_equal(np.asarray(im), pixels):
            raise ValueError("PNG roundtrip")


def matte(frame):
    if frame["alpha"].min() < 255:
        return frame["alpha"].copy(), {"method": "native"}
    from pymatting import estimate_alpha_cf

    image = frame["rgb"]
    initial = 255 - frame["masks"]["background"]
    h, w = initial.shape
    n = max(4, w // 25)
    left = np.median(image[:, 2:n], axis=1)
    right = np.median(image[:, -n:-2], axis=1)
    trimap = np.full(initial.shape, 0.5)
    trimap[cv.erode(initial, np.ones((9, 9), np.uint8)) >= 182] = 1
    trimap[cv.dilate(initial, np.ones((15, 15), np.uint8)) < 60] = 0
    # Estimate a background only if both edge strips agree and are clear.
    clear = (
        np.mean(initial[:, np.r_[2:n, w - n : w - 2]] < 64) > 0.95
        and np.quantile(np.linalg.norm(left - right, axis=1), 0.9) < 16
    )
    if clear and (initial <= 8).any():
        known = initial <= 8
        smooth = cv.medianBlur(image, 5)
        _, idx = cv.distanceTransformWithLabels(
            np.uint8(~known), cv.DIST_L2, 5, labelType=cv.DIST_LABEL_PIXEL
        )
        bg = np.zeros((idx.max() + 1, 3), np.float32)
        bg[idx[known]] = smooth[known]
        background = bg[idx]
        delta = np.linalg.norm(image - background, axis=2)
        trimap = np.full(initial.shape, 0.5)
        trimap[
            (cv.erode(initial, np.ones((9, 9), np.uint8)) >= 165) | ((initial > 105) & (delta > 55))
        ] = 1
        trimap[
            (cv.dilate(initial, np.ones((11, 11), np.uint8)) < 68)
            | ((initial < 180) & (delta < 5.5))
            | (initial < 16)
        ] = 0
    else:
        clear = False
    unknown = int((trimap == 0.5).sum())
    if not (trimap == 0).any() or not (trimap == 1).any() or not 0 < unknown <= 350000:
        raise ValueError("trimap insufficient or over budget")
    raw = estimate_alpha_cf(image / 255.0, trimap)
    if not np.isfinite(raw).all():
        raise ValueError("invalid alpha")
    soft = cv.ximgproc.guidedFilter(image, raw.astype("f4"), 2, 6.0)
    alpha = np.clip(soft, 0, 1)
    if clear:
        alpha = np.minimum(
            alpha,
            np.maximum(
                np.clip((initial.astype("f4") - 80) / 175.0, 0, 1),
                np.clip((delta - 4) / 17.0, 0, 1),
            ),
        )
        alpha = np.maximum(alpha, np.clip((delta - 9) / 50, 0, 1) * (initial > 70))
        alpha *= np.clip((initial.astype("f4") - 12) / 80.0, 0, 1)
    alpha[trimap == 0] = 0
    alpha[trimap == 1] = 1
    if clear and (initial > 127).any():
        # Foot contact in a standing image with studio floor.
        _, _, _, bottom = cv.boundingRect(np.uint8(initial > 127))
        top = np.where((initial > 127).any(axis=1))[0].min()
        yy = np.arange(h)[:, None]
        floor = yy >= top + bottom * 0.962
        gray = cv.cvtColor(image, cv.COLOR_RGB2GRAY).astype("f4")
        grad = cv.dilate(gray, np.ones((5, 5), np.uint8)) - cv.erode(
            gray, np.ones((5, 5), np.uint8)
        )
        toes = np.uint8(((initial > 42) & (grad > 21)) | (initial > 135))
        support = cv.morphologyEx(
            toes, cv.MORPH_CLOSE, cv.getStructuringElement(cv.MORPH_ELLIPSE, (13, 9))
        ).astype("f4")
        alpha = np.where(
            floor,
            np.maximum(alpha * np.clip((initial.astype(float) - 20) / 85, 0, 1), support),
            alpha,
        )
        alpha = cv.morphologyEx(
            alpha.astype("f4"), cv.MORPH_CLOSE, cv.getStructuringElement(cv.MORPH_ELLIPSE, (3, 3))
        )
    # The nearest seed can sit on the wrong side of a floor-lighting gradient.
    # Limit low-texture spill only where a matching exterior is visible on that scanline.
    if clear:
        horizontal = np.minimum(
            np.linalg.norm(image - left[:, None, :], axis=2),
            np.linalg.norm(image - right[:, None, :], axis=2),
        )
        local = cv.cvtColor(image, cv.COLOR_RGB2GRAY)
        patch = np.ones((5, 5), np.uint8)
        contrast = cv.dilate(local, patch) - cv.erode(local, patch)
        exterior = (contrast < 8) & (horizontal < 8) & (initial < 150)
        alpha[exterior] *= np.clip((horizontal[exterior] - 3) / 5, 0, 1)
    count, ids, stats, _ = cv.connectedComponentsWithStats(np.uint8(alpha > 0.045))
    seeds = np.bincount(ids[trimap == 1], minlength=count)
    remove = (seeds == 0) & (stats[:, cv.CC_STAT_AREA] < h * w * 0.001)
    remove[0] = True
    alpha[remove[ids]] = 0
    return np.uint8(alpha * 255 + 0.5), {
        "method": "PyMatting CF + guided filter",
        "edge_model": bool(clear),
        "unknown_trimap_px": unknown,
        "alpha_delta_mean": float(np.abs(alpha - initial / 255.0).mean()),
    }


def assign(frame, alpha):
    # Last visible semantic proposal wins. Leave any unclaimed silhouette explicitly unknown.
    ids = np.zeros(alpha.shape, np.uint8)
    keys = list(CFG["relative_depth"])
    for key in ("cloth", "skin", "face", "hands", "hair", "accessories"):
        ids[frame["masks"][key] > 0] = keys.index(key) + 1
    ids[(alpha > 0) & (ids == 0)] = keys.index("unknown") + 1
    ids[alpha == 0] = 0
    return ids


def split(folder, frame, output):
    folder.mkdir()
    alpha, info = matte(frame)
    native = assign(frame, alpha)
    h, w = output.shape[:2]
    ids = cv.resize(native, (w, h), interpolation=cv.INTER_NEAREST_EXACT)
    a = cv.resize(alpha, (w, h), interpolation=cv.INTER_LINEAR)
    ids[(a != 0) & (ids == 0)] = len(CFG["relative_depth"])
    ids[a == 0] = 0
    rgba = np.dstack([output, a])
    rgba[a == 0] = 0
    save(folder / "cutout.png", rgba)
    save(folder / "ids.png", ids)
    depth = np.zeros_like(ids)
    layers = {}
    check = np.zeros_like(rgba)
    for i, (key, z) in enumerate(CFG["relative_depth"].items(), 1):
        select = ids == i
        x, y, b, c = cv.boundingRect(np.uint8(select))
        if not b:
            layers[key] = {"state": "UNKNOWN"}
            continue
        depth[select] = round(255 * z)
        mask = select[y : y + c, x : x + b]
        crop = rgba[y : y + c, x : x + b].copy()
        crop[~mask] = 0
        save(folder / (key + ".png"), crop)
        check[y : y + c, x : x + b][mask] = crop[mask]
        layers[key] = {
            "state": "ESTIMATED",
            "xywh": [x, y, b, c],
            "z": z,
            "pixels": int(select.sum()),
        }
    if not np.array_equal(check, rgba):
        raise ValueError("layer loss")
    save(folder / "depth.png", depth)
    return (
        rgba,
        depth,
        {
            "layers": layers,
            "matte": info,
            "rgba_roundtrip_max_error": 0,
            "depth": "ordinal layer preset, not measured depth",
            "edge_rgb": "observed composite; may contain background spill",
        },
    )


def parallax(rgba, depth, offset):
    """Forward splat with near-over-far visibility. Never fabricate disoccluded pixels."""
    if rgba.shape[:2] != depth.shape or not -32 <= offset <= 32:
        raise ValueError("invalid shift")
    w = depth.shape[1]
    view = np.zeros_like(rgba)
    overlap = clipped = 0
    for z in np.unique(depth[depth > 0]):
        x, y, b, c = cv.boundingRect(np.uint8(depth == z))
        dx = round((float(z) / 255 - 0.5) * offset)
        start = max(x, -dx)
        stop = min(x + b, w - dx)
        if start >= stop:
            clipped += int((depth == z).sum())
            continue
        hit = depth[y : y + c, start:stop] == z
        if start != x or stop != x + b:
            clipped += int((depth == z).sum() - hit.sum())
        target = view[y : y + c, start + dx : stop + dx]
        overlap += int(((target[:, :, 3] > 0) & hit).sum())
        target[hit] = rgba[y : y + c, start:stop][hit]
    lost = (rgba[:, :, 3] > 0) & (view[:, :, 3] == 0)
    return view, {
        "offset": offset,
        "vacated_pixels": int(lost.sum()),
        "overlap_pixels": overlap,
        "clipped_pixels": clipped,
    }


def surface_probe(rgba, depth, offset):
    """Small, continuous depth displacement. No surface behind the observed layer."""
    if rgba.shape[:2] != depth.shape or abs(offset) > 32:
        raise ValueError("invalid probe")
    if not offset:
        return rgba.copy(), 1.0
    h, w = depth.shape
    z = np.where(depth == 0, 0, depth.astype(np.float32) / 255 - 0.5)
    displacement = cv.GaussianBlur(z, (0, 0), max(1, abs(offset) * 0.7)) * offset
    rows, cols = np.indices((h, w), dtype="f4")
    mx = cols - displacement
    jacobian = float(np.min(np.diff(mx, axis=1)))
    if jacobian <= 0:
        raise ValueError("folded surface")
    pixels = rgba.astype("f4")
    pixels[:, :, :3] *= pixels[:, :, 3:4] / 255
    projected = cv.remap(pixels, mx, rows, cv.INTER_LINEAR)
    alpha = projected[:, :, 3:4]
    projected[:, :, :3] *= 255 / np.maximum(alpha, 1.0e-6)
    projected[alpha[:, :, 0] < 0.5] = 0
    return np.uint8(np.clip(np.rint(projected), 0, 255)), jacobian
