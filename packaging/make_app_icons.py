#!/usr/bin/env python3
"""Render the EasyQC logo into the icon files that the installers carry.

The logo itself is drawn in ``gui_qt/brand.py``. Run this after changing that
drawing, look at the files, and commit them:

    QT_QPA_PLATFORM=offscreen python packaging/make_app_icons.py

``packaging/icons`` then holds the program icon of each platform
(``easyqc.ico``, ``easyqc.icns``, ``easyqc-<size>.png``), the pictures of the
Windows setup wizard and the logo for the documentation.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
)

from gui_qt.brand import TILE_BOTTOM, TILE_TOP, brand_image, paint_brand_mark  # noqa: E402

LINUX_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
WINDOWS_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
# icns member -> pixels; members below 32 pixels are left to the system.
MACOS_MEMBERS = (
    (b"ic11", 32),
    (b"ic12", 64),
    (b"ic07", 128),
    (b"ic13", 256),
    (b"ic08", 256),
    (b"ic14", 512),
    (b"ic09", 512),
    (b"ic10", 1024),
)
WIZARD_SMALL_SIZES = ((55, 55), (110, 110))
WIZARD_LARGE_SIZES = ((164, 314), (328, 628))


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise OSError("Qt could not write a PNG image")
    return bytes(data)


def _icon_bitmap(image: QImage) -> bytes:
    """One icon image as the 32-bit bitmap that every Windows program reads."""

    side = image.width()
    straight = image.convertToFormat(QImage.Format.Format_ARGB32)
    rows = bytes(straight.constBits())
    stride = straight.bytesPerLine()
    pixels = b"".join(
        rows[y * stride : y * stride + side * 4] for y in range(side - 1, -1, -1)
    )
    mask = bytes(((side + 31) // 32) * 4 * side)
    header = struct.pack(
        "<IiiHHIIiiII", 40, side, side * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0
    )
    return header + pixels + mask


def ico_bytes(sizes=WINDOWS_SIZES) -> bytes:
    images = [
        png_bytes(brand_image(size)) if size >= 256 else _icon_bitmap(brand_image(size))
        for size in sizes
    ]
    offset = 6 + 16 * len(images)
    entries = b""
    for size, data in zip(sizes, images):
        entries += struct.pack(
            "<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset
        )
        offset += len(data)
    return struct.pack("<HHH", 0, 1, len(images)) + entries + b"".join(images)


def _macos_image(size: int) -> QImage:
    """The tile with the empty margin that macOS icons keep around it."""

    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    margin = size * 0.098
    painter = QPainter(image)
    try:
        paint_brand_mark(
            painter, QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
        )
    finally:
        painter.end()
    return image


def icns_bytes(members=MACOS_MEMBERS) -> bytes:
    body = b""
    for name, size in members:
        data = png_bytes(_macos_image(size))
        body += name + struct.pack(">I", len(data) + 8) + data
    return b"icns" + struct.pack(">I", len(body) + 8) + body


def wizard_small_image(width: int, height: int) -> QImage:
    """The picture in the corner of every page of the Windows setup."""

    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#FFFFFF"))
    side = min(width, height) * 0.94
    painter = QPainter(image)
    try:
        paint_brand_mark(
            painter, QRectF((width - side) / 2, (height - side) / 2, side, side)
        )
    finally:
        painter.end()
    return image


def wizard_large_image(width: int, height: int) -> QImage:
    """The picture beside the last page of the Windows setup."""

    image = QImage(width, height, QImage.Format.Format_RGB32)
    gradient = QLinearGradient(0, 0, width * 0.35, height)
    gradient.setColorAt(0.0, QColor(TILE_TOP))
    gradient.setColorAt(1.0, QColor(TILE_BOTTOM))
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(0, 0, width, height, gradient)
        side = width * 0.72
        paint_brand_mark(
            painter, QRectF((width - side) / 2, height * 0.24, side, side), tile=False
        )
        font = QFont("Inter")
        font.setPixelSize(round(width * 0.16))
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(
            QRectF(0, height * 0.24 + side * 1.12, width, width * 0.24),
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
            "EasyQC",
        )
    finally:
        painter.end()
    return image


def write_icons(directory: Path) -> tuple[Path, ...]:
    directory.mkdir(parents=True, exist_ok=True)
    written = []

    def write(name: str, content: bytes) -> None:
        target = directory / name
        target.write_bytes(content)
        written.append(target)

    write("easyqc.ico", ico_bytes())
    write("easyqc.icns", icns_bytes())
    for size in LINUX_SIZES:
        write(f"easyqc-{size}.png", png_bytes(brand_image(size)))
    for kind, sizes, draw in (
        ("small", WIZARD_SMALL_SIZES, wizard_small_image),
        ("large", WIZARD_LARGE_SIZES, wizard_large_image),
    ):
        for width, height in sizes:
            target = directory / f"setup-{kind}-{width}x{height}.bmp"
            if not draw(width, height).save(str(target), "BMP"):
                raise OSError(f"Qt could not write {target}")
            written.append(target)
    return tuple(written)


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    for path in write_icons(PROJECT_ROOT / "packaging" / "icons"):
        print(f"{path.relative_to(PROJECT_ROOT)}  {path.stat().st_size} bytes")
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
