"""Static raster import. Work only in the job's staging directory."""

from pathlib import Path

from PIL import Image, ImageOps

from .contracts import JobSpec, QAReport


def read(path: Path) -> Image.Image:
    with Image.open(path, formats=["PNG", "WEBP", "JPEG", "TIFF"]) as src:
        if max(src.size) > 8192 or getattr(src, "n_frames", 1) != 1:
            raise ValueError("single image up to 8192 per axis required")
        if src.info.get("icc_profile") or src.mode not in ("1", "L", "LA", "P", "RGB", "RGBA"):
            raise ValueError("supply an untagged sRGB-compatible 8-bit source")
        return ImageOps.exif_transpose(src).convert("RGBA")


def output(src: Image.Image, spec: JobSpec, stage: Path, mask_path: Path | None):
    if spec.scale != 1 or spec.key or spec.mask:
        raise ValueError("normalize does not accept transforms")
    src.save(stage / "rgba.png")
    return src.size


def inspect(stage: Path, size: tuple[int, int]) -> QAReport:
    with Image.open(stage / "rgba.png") as im:
        im.load()
        box = im.getchannel("A").getbbox()
        checks = {
            "png": im.format == "PNG",
            "rgba": im.mode == "RGBA",
            "dimensions": im.size == size,
            "nonempty": bool(box),
        }
        if (stage / "mask.png").exists():
            from PIL import ImageChops

            with Image.open(stage / "mask.png") as mask:
                checks["alpha_match"] = (
                    mask.mode == "L"
                    and mask.size == size
                    and ImageChops.difference(mask, im.getchannel("A")).getbbox() is None
                )
    return QAReport(
        version="1.0",
        technical="TECH_PASS" if all(checks.values()) else "TECH_FAIL",
        art="ART_REVIEW_REQUIRED",
        checks=checks,
    )


def tiled(src: Image.Image, scale: int, tile: int) -> Image.Image:
    """Integer-aligned source tiles, four-pixel halo for radius-three Lanczos."""
    if scale == 1:
        return src
    w, h = src.size
    if max(w, h) * scale > 8192:
        raise ValueError("output exceeds 8192 per axis")
    result = Image.new("RGBA", (w * scale, h * scale))
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            r, b = min(w, x + tile), min(h, y + tile)
            left, top = max(0, x - 4), max(0, y - 4)
            region = src.crop((left, top, min(w, r + 4), min(h, b + 4)))
            part = region.resize(
                (region.width * scale, region.height * scale), Image.Resampling.LANCZOS
            )
            result.paste(
                part.crop(
                    ((x - left) * scale, (y - top) * scale, (r - left) * scale, (b - top) * scale)
                ),
                (x * scale, y * scale),
            )
    return result


def suppress_key_spill(src: Image.Image, alpha: Image.Image, key: tuple[int, ...]):
    """Correct the dominant key channel only near the exterior/partly transparent pixels."""
    from PIL import ImageChops, ImageFilter

    primary = max(range(3), key=key.__getitem__)
    other = [i for i in range(3) if i != primary]
    if key[primary] - max(key[i] for i in other) < 48:
        return src, "skipped-weak-chroma"
    if primary != 1:
        return src, "skipped-non-green-key"

    red, green, blue = src.convert("RGB").split()
    channels = [red, green, blue]
    strongest_other = ImageChops.lighter(channels[other[0]], channels[other[1]])
    excess = ImageChops.subtract(channels[primary], strongest_other, offset=-6)
    # Keep fully opaque interiors and fully invisible pixels unchanged. Include opaque
    # overshoot pixels beside the boundary, which the color-key ramp can saturate.
    opaque = alpha.point([0] * 254 + [255, 255]).filter(ImageFilter.MinFilter(5))
    visible = alpha.point([0] + [255] * 255)
    boundary = ImageChops.subtract(visible, opaque)
    correction = ImageChops.multiply(excess, boundary)
    channels[primary] = ImageChops.subtract(channels[primary], correction)
    # Replace a portion of the removed green energy in the less illuminated channels.
    # Without compensation, suppressing green can leave an overly dark rim on light plates.
    for i in range(3):
        strength = 0.2 if i == primary else 0.7 * (1 - key[i] / key[primary])
        lift = correction.point([round(value * strength) for value in range(256)])
        channels[i] = ImageChops.add(channels[i], lift)
    return Image.merge("RGBA", (*channels, alpha)), "green-boundary-balanced"


def matte(src: Image.Image, spec: JobSpec, stage: Path, mask_path: Path | None):
    import json

    from PIL import ImageChops, ImageColor, ImageFilter, ImageStat

    if src.width * spec.scale > 8192 or src.height * spec.scale > 8192:
        raise ValueError("output exceeds 8192 per axis")
    method = "existing-alpha"
    alpha = src.getchannel("A")
    despill = "not-applicable"
    if mask_path:
        with Image.open(mask_path, formats=["PNG", "TIFF", "WEBP"]) as m:
            if m.mode not in ("L", "1") or getattr(m, "n_frames", 1) != 1:
                raise ValueError("single matching grayscale mask required")
            if sorted(m.size) != sorted(src.size):
                raise ValueError("single matching grayscale mask required")
            with ImageOps.exif_transpose(m) as oriented:
                if oriented.size != src.size:
                    raise ValueError("single matching grayscale mask required")
                alpha = ImageChops.multiply(alpha, oriented.convert("L"))
            method = "supplied-grayscale"
    elif spec.key:
        key = ImageColor.getrgb(spec.key)
        # Maximum channel distance, with a short continuous transition at the boundary.
        diff = ImageChops.difference(src.convert("RGB"), Image.new("RGB", src.size, key))
        r, g, b = diff.split()
        distance = ImageChops.lighter(ImageChops.lighter(r, g), b)
        if spec.revision == "1.1.0":
            # A key is meaningful only if it appears on the outside of the image.
            # This guard cannot certify difficult foreground or an otherwise mixed background.
            w, h = distance.size
            edges = (
                [
                    distance.crop((0, 0, w, 1)),
                    distance.crop((0, h - 1, w, h)),
                    distance.crop((0, 1, 1, h - 1)),
                    distance.crop((w - 1, 1, w, h - 1)),
                ]
                if h > 2 and w > 1
                else [distance]
            )
            edge_count = sum(p.width * p.height for p in edges)
            keyed = sum(sum(p.histogram()[:9]) for p in edges)
            if keyed * 2 < edge_count:
                raise ValueError(
                    "BLOCKED: key color not found on half the outside edge; supply mask"
                )
        alpha = ImageChops.multiply(
            alpha, distance.point([min(255, max(0, (v - 8) * 16)) for v in range(256)])
        )
        method = "color-key"
    elif alpha.getextrema()[0] == 255:
        raise ValueError("BLOCKED: supply alpha, mask or key")
    box = alpha.getbbox()
    if not box:
        raise ValueError("TECH_FAIL: empty matte")
    if spec.revision == "1.1.0" and spec.key:
        src, despill = suppress_key_spill(src, alpha, ImageColor.getrgb(spec.key))
    src.putalpha(alpha)
    gray = src.convert("L")
    sample = gray.crop(box)
    sample.thumbnail((1024, 1024))
    detail = ImageStat.Stat(sample.filter(ImageFilter.FIND_EDGES)).var[0]
    residual = ImageStat.Stat(
        ImageChops.difference(sample, sample.filter(ImageFilter.MedianFilter(3)))
    ).mean[0]
    result = tiled(src, spec.scale, spec.tile)
    mask = result.getchannel("A")
    mask.save(stage / "mask.png")
    result.save(stage / "rgba.png")
    bounds = mask.getbbox()
    if not bounds:
        raise ValueError("empty scaled mask")
    l, t, rgt, bot = bounds
    report = {
        "source_size": src.size,
        "output_size": result.size,
        "scale": spec.scale,
        "tile_input": spec.tile,
        "method": method,
        "bbox_exclusive": bounds,
        "anchor_bottom": [(l + rgt) / 2, bot],
        "touches_edge": l == 0 or t == 0 or rgt == result.width or bot == result.height,
        "analysis_size": sample.size,
        "edge_variance_proxy": detail,
        "median_residual_proxy": residual,
        "confidence": None,
        "semantics": "foreground only",
        "unseen_regions": "unknown",
        "art": "ART_REVIEW_REQUIRED",
    }
    if spec.revision == "1.1.0":
        report["despill"] = despill
    (stage / "analysis.json").write_text(json.dumps(report, sort_keys=True) + "\n")
    return result.size
