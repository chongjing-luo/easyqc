"""The icon files the installers carry hold the sizes each platform asks for."""

from __future__ import annotations

import struct
from pathlib import Path

ICONS = Path(__file__).resolve().parents[2] / "packaging" / "icons"
PNG = b"\x89PNG\r\n\x1a\n"


def _png_size(data: bytes) -> tuple[int, int]:
    assert data.startswith(PNG)
    return struct.unpack(">II", data[16:24])


def test_linux_icons_have_the_size_in_their_name() -> None:
    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        assert _png_size((ICONS / f"easyqc-{size}.png").read_bytes()) == (size, size)


def test_windows_icon_holds_every_size_and_ends_where_it_says() -> None:
    data = (ICONS / "easyqc.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)
    sizes, end = [], 6 + 16 * count
    for index in range(count):
        width, _height, _colors, _zero, _planes, bits, length, offset = struct.unpack(
            "<BBBBHHII", data[6 + 16 * index : 22 + 16 * index]
        )
        assert offset == end
        end += length
        sizes.append(width or 256)
        image = data[offset : offset + length]
        if image.startswith(PNG):
            assert _png_size(image) == (sizes[-1], sizes[-1])
        else:  # a bitmap states twice its height: the picture and its mask
            assert struct.unpack("<Iii", image[:12]) == (40, sizes[-1], 2 * sizes[-1])
            assert bits == 32
    assert end == len(data)
    assert {16, 24, 32, 48, 256} <= set(sizes)


def test_macos_icon_members_have_the_size_their_type_means() -> None:
    data = (ICONS / "easyqc.icns").read_bytes()
    assert data[:4] == b"icns" and struct.unpack(">I", data[4:8])[0] == len(data)
    pixels = {
        b"ic11": 32, b"ic12": 64, b"ic07": 128, b"ic13": 256,
        b"ic08": 256, b"ic14": 512, b"ic09": 512, b"ic10": 1024,
    }
    seen, offset = set(), 8
    while offset < len(data):
        name = data[offset : offset + 4]
        length = struct.unpack(">I", data[offset + 4 : offset + 8])[0]
        size = pixels[name]
        assert _png_size(data[offset + 8 : offset + length]) == (size, size)
        seen.add(name)
        offset += length
    assert offset == len(data) and seen == set(pixels)


def test_windows_setup_pictures_are_bitmaps_of_the_stated_size() -> None:
    pictures = sorted(ICONS.glob("setup-*.bmp"))
    assert len(pictures) == 4
    for path in pictures:
        width, height = map(int, path.stem.rsplit("-", 1)[1].split("x"))
        data = path.read_bytes()
        assert data[:2] == b"BM"
        assert struct.unpack("<ii", data[18:26]) == (width, height)
