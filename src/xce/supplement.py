"""Repair visibility with a newly rendered material pass, never with a test image."""

from PIL import Image, ImageChops, ImageFilter


def resolve(
    projected: Image.Image, unknown: Image.Image, rendered: Image.Image
) -> tuple[Image.Image, Image.Image]:
    if (projected.mode, unknown.mode, rendered.mode) != ("RGBA", "L", "RGBA") or len(
        {i.size for i in (projected, unknown, rendered)}
    ) != 1:
        raise ValueError("misaligned material pass")
    # The rasterizer samples 4 times. Recompute the 1px boundary with Cycles' film filter.
    alpha = projected.getchannel("A")
    low = alpha.filter(ImageFilter.MinFilter(3))
    high = alpha.filter(ImageFilter.MaxFilter(3))
    edges = ImageChops.subtract(high, low)
    mask = ImageChops.lighter(edges, unknown).point([0] + [255] * 255)
    return Image.composite(rendered, projected, mask), mask
