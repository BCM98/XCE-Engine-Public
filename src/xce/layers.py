"""Visible instance labels, in the camera plane, with edge coverage preserved."""

from PIL import Image, ImageChops

PARTS = {1: "base", 2: "head_face", 3: "hair", 4: "circlet", 5: "jade", 6: "indigo"}


def inspect(image: Image.Image, labels: Image.Image, outfit: str) -> dict:
    if image.mode != "RGBA" or labels.mode != "L" or image.size != labels.size:
        raise ValueError("unaligned RGBA/label pair")
    alpha = image.getchannel("A")
    bbox = alpha.getbbox()
    if not bbox or min(*bbox[:2], image.width - bbox[2], image.height - bbox[3]) < 1:
        raise ValueError("empty or cropped silhouette")
    if outfit not in ("jade", "indigo"):
        raise ValueError("unknown outfit")
    hist = labels.histogram()
    expected = {0, 1, 2, 3, 4, 5 if outfit == "jade" else 6}
    if {i for i, n in enumerate(hist) if n} != expected:
        raise ValueError("unexpected or missing visible part for technical rig")
    lut = [0] + [255] * 255
    if ImageChops.difference(alpha.point(lut), labels.point(lut)).getbbox():
        raise ValueError("mask coverage mismatch")
    return {
        "bbox": list(bbox),
        "visible_pixels": {name: hist[i] for i, name in PARTS.items() if hist[i]},
    }


def split(image: Image.Image, labels: Image.Image, outfit: str):
    """Yield independent visible layers. No completion beneath occluders."""
    inspect(image, labels, outfit)
    yield from _visible(image, labels)


def split_rear(image: Image.Image, labels: Image.Image, outfit: str, revealed: Image.Image):
    """Only allow a missing head if a matching hair-off pass proves its occlusion."""
    if (
        outfit not in ("jade", "indigo")
        or image.mode != "RGBA"
        or labels.mode != "L"
        or revealed.mode != "L"
        or image.size != labels.size
        or revealed.size != image.size
    ):
        raise ValueError("unaligned reveal")
    hist = labels.histogram()
    expected = {0, 1, 3, 4, 5 if outfit == "jade" else 6}
    if {i for i, n in enumerate(hist) if n} != expected or revealed.histogram()[2] < 10:
        raise ValueError("missing head or unexpected layer")
    head = revealed.point([255 if i == 2 else 0 for i in range(256)])
    cover = labels.point([255 if i in (3, 4) else 0 for i in range(256)])
    if ImageChops.subtract(head, cover).getbbox():
        raise ValueError("unexplained missing head")
    lut = [0] + [255] * 255
    if ImageChops.difference(image.getchannel("A").point(lut), labels.point(lut)).getbbox():
        raise ValueError("uncovered pixels")
    yield from _visible(image, labels)


def _visible(image: Image.Image, labels: Image.Image):
    alpha = image.getchannel("A")
    for i, name in PARTS.items():
        mask = ImageChops.multiply(alpha, labels.point([255 if k == i else 0 for k in range(256)]))
        if bbox := mask.getbbox():
            layer = Image.new("RGBA", image.size)
            layer.paste(image, mask=mask.point([0] + [255] * 255))
            layer.putalpha(mask)
            yield name, layer, {"bbox": list(bbox), "pivot": [image.width / 2, image.height / 2]}
