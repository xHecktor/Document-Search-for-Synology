"""Verify that all five shipped status assets still have the agreed semantics.

Run from anywhere with: python verify_icons.py
Pillow is needed for validating PNG pixels, not by the Windows application.
"""

from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent
NAMES = (
    "online_cloud", "local_available", "synology_pinned",
    "smb_network", "app_cache",
)


def pixels(name, size=48):
    im = Image.open(ROOT / "png" / str(size) / f"{name}.png").convert("RGBA")
    assert im.size == (size, size), (name, im.size)
    assert im.getpixel((0, 0))[3] == 0, name
    return tuple(im.getdata())


def solid(p, rgb):
    return sum(1 for r, g, b, a in p if (r, g, b) == rgb and a == 255)


def verify():
    for name in NAMES:
        assert (ROOT / "svg" / f"{name}.svg").is_file(), name
        for size in (16, 24, 32, 48):
            pixels(name, size)

    pinned = pixels("synology_pinned")
    outlined = pixels("local_available")
    cached = pixels("app_cache")
    cloud = pixels("online_cloud")
    network = pixels("smb_network")

    # A mere green outline must NOT pass this test for 'synology_pinned'.
    assert solid(pinned, (0, 134, 53)) > 850, "Filled green disk missing"
    assert solid(pinned, (255, 255, 255)) >= 50, "White check missing"
    assert solid(outlined, (0, 162, 64)) < 500, "Local must remain an outline"
    assert solid(outlined, (0, 162, 64)) >= 200, "Green outline missing"

    # The application's temporary cache icon is gray, never green/blue.
    assert solid(cached, (93, 93, 93)) >= 200, "Gray outline missing"
    for name, p in (("cache", cached), ("cloud", cloud), ("network", network)):
        assert not any(g > 120 and g > r + 40 for r, g, b, a in p if a > 200), name

    # The original NAS/SMB symbol has a horizontal crossbar, NOT diagonal
    # triangular branches. This failed in the first submitted icon pack.
    net = Image.open(ROOT / "png" / "48" / "smb_network.png").convert("RGBA")
    assert net.getpixel((18, 23))[:3] == (93, 93, 93)
    assert net.getpixel((29, 23))[:3] == (93, 93, 93)
    assert net.getpixel((17, 29))[3] == 0
    assert net.getpixel((30, 29))[3] == 0

    return True


if __name__ == "__main__":
    verify()
    print("5 status icons, 20 PNGs: OK; filled-green pin check: OK")
