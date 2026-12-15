import pytest
from PIL import Image

from xce.layers import inspect, split


def pair():
    im = Image.new("RGBA", (8, 4))
    labels = Image.new("L", im.size)
    for x in range(1, 6):
        im.putpixel((x, 2), (110, 81, x, x * 48))
        labels.putpixel((x, 2), x)
    return im, labels


def test_visible_coverage_preserved():
    im, labels = pair()
    result = Image.new("RGBA", im.size)
    parts = list(split(im, labels, "jade"))
    assert len(parts) == 5
    for name, layer, meta in parts:
        assert meta["bbox"] == list(layer.getbbox())
        assert meta["pivot"] == [4, 2]
        result.alpha_composite(layer)
    assert result.tobytes() == im.tobytes()


@pytest.mark.parametrize("bad", ["labels", "alpha", "outfit", "size", "crop", "tag", "empty"])
def test_reject_dirty_layers(bad):
    im, labels = pair()
    if bad == "labels":
        labels.putpixel((6, 2), 1)
    if bad == "alpha":
        im.putpixel((6, 2), (0, 0, 0, 1))
    if bad == "size":
        labels = labels.crop((0, 0, 6, 3))
    if bad == "crop":
        im.putpixel((0, 2), (1, 2, 3, 4))
    if bad == "tag":
        labels.putpixel((3, 2), 12)
    if bad == "empty":
        im = Image.new("RGBA", im.size)
    with pytest.raises(ValueError):
        inspect(im, labels, "indigo" if bad == "outfit" else "jade")
