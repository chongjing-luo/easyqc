"""The EasyQC logo, painted with QtGui: a Q made of a brain slice and a tick.

The ring is the outline of a head in an axial slice, the folded line inside it
the cortex, and the tick that passed quality control is the tail of the letter.
This drawing is the only source of the logo: the window icon and the start-up
screen paint it at run time, and ``packaging/make_app_icons.py`` renders it into
the icon files that the installers carry.

Coordinates are thousandths of the icon's side.  Below ``DETAIL_SIZE`` pixels the
cortex would only blur, so small icons show the ring and the tick, drawn bolder.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPixmap,
)

from gui_qt.icons import device_pixel_ratio

DETAIL_SIZE = 44
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)

TILE_TOP = "#2C5288"
TILE_BOTTOM = "#101D33"
RING = "#FFFFFF"
CORTEX_LINE = "#8FB0D8"
CORTEX_FILL = "#26436F"
TICK = "#1FC2AE"

_SIDE = 1000.0
_TILE_RADIUS = 225
_LOBES = 6  # gyri on each side of the midline


def _stroke(path: QPainterPath, width: float) -> QPainterPath:
    stroker = QPainterPathStroker()
    stroker.setWidth(width)
    stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
    stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return stroker.createStroke(path).simplified()


def _head(center: tuple[float, float], angle: float, size: tuple[float, float]) -> QPointF:
    """A point of the head outline; angle 0 is the forehead, clockwise."""

    x, y = math.sin(angle), -math.cos(angle)
    # Slightly wider at the back, as a head is.
    return QPointF(
        center[0] + x * size[0] * (1 + 0.09 * y),
        center[1] + y * size[1],
    )


def _ring(center, size, start: float, stop: float) -> QPainterPath:
    path = QPainterPath(_head(center, math.radians(start), size))
    steps = 72
    for step in range(1, steps + 1):
        angle = math.radians(start + (stop - start) * step / steps)
        path.lineTo(_head(center, angle, size))
    return path


def _cortex(center, size) -> QPainterPath:
    path = QPainterPath()
    steps = 360
    for step in range(steps):
        angle = 2 * math.pi * step / steps
        half = angle if angle <= math.pi else 2 * math.pi - angle
        position = half / math.pi * _LOBES
        bump = abs(math.sin(math.pi * position)) ** 0.55
        nearest = round(position)
        depth = 0.17 if nearest in (0, _LOBES) else 0.13 * (
            1 + 0.25 * math.sin(2.3 * position + 1)
        )
        shrink = 1 - depth * (1 - bump)
        point = _head(center, angle, (size[0] * shrink, size[1] * shrink))
        # The midline notches follow the shrunken outline as well.
        if step == 0:
            path.moveTo(point)
        else:
            path.lineTo(point)
    path.closeSubpath()
    return path


def _tick(center: tuple[float, float], size: float) -> QPainterPath:
    x, y = center
    path = QPainterPath(QPointF(x - 0.52 * size, y + 0.02 * size))
    path.lineTo(x - 0.14 * size, y + 0.40 * size)
    path.lineTo(x + 0.62 * size, y - 0.46 * size)
    return path


def paint_brand_mark(
    painter: QPainter,
    rect: QRectF,
    *,
    tile: bool = True,
    detailed: bool | None = None,
) -> None:
    """Paint the logo into ``rect``; ``tile=False`` leaves out the dark tile."""

    side = min(rect.width(), rect.height())
    if detailed is None:
        detailed = side >= DETAIL_SIZE
    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.translate(
            rect.center().x() - side / 2, rect.center().y() - side / 2
        )
        painter.scale(side / _SIDE, side / _SIDE)
        painter.setPen(Qt.PenStyle.NoPen)
        if tile:
            gradient = QLinearGradient(0, 0, 0.35 * _SIDE, _SIDE)
            gradient.setColorAt(0.0, QColor(TILE_TOP))
            gradient.setColorAt(1.0, QColor(TILE_BOTTOM))
            shape = QPainterPath()
            shape.addRoundedRect(QRectF(0, 0, _SIDE, _SIDE), _TILE_RADIUS, _TILE_RADIUS)
            painter.fillPath(shape, gradient)
        else:
            # Without the tile's margin the mark itself fills the space.
            painter.translate(_SIDE / 2, _SIDE / 2)
            painter.scale(1.25, 1.25)
            painter.translate(-523.5, -482.5)
        if detailed:
            center, size, ring_width = (462, 462), (302, 340), 54
            tick, tick_width, gap = _tick((712, 722), 245), 100, 44
            ring_path = _ring(center, size, 189, 467)
        else:
            center, size, ring_width = (445, 450), (290, 320), 105
            tick, tick_width, gap = _tick((712, 722), 270), 130, 50
            ring_path = _ring(center, size, 195, 462)
        clearance = _stroke(tick, tick_width + 2 * gap)
        if detailed:
            cortex = _cortex((center[0], center[1] + 4), (226, 262))
            painter.fillPath(cortex.subtracted(clearance), QColor(CORTEX_FILL))
            midline = QPainterPath(QPointF(center[0], center[1] - 205))
            midline.lineTo(center[0], center[1] + 215)
            folds = _stroke(cortex, 21).united(_stroke(midline, 21))
            painter.fillPath(folds.subtracted(clearance), QColor(CORTEX_LINE))
        painter.fillPath(_stroke(ring_path, ring_width), QColor(RING))
        painter.fillPath(_stroke(tick, tick_width), QColor(TICK))
    finally:
        painter.restore()


def brand_image(size: int, *, tile: bool = True) -> QImage:
    """The logo as a square image of ``size`` pixels with a clear background."""

    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        paint_brand_mark(painter, QRectF(0, 0, size, size), tile=tile)
    finally:
        painter.end()
    return image


def brand_pixmap(size: int, *, dpr: float | None = None, tile: bool = True) -> QPixmap:
    ratio = device_pixel_ratio(dpr)
    pixmap = QPixmap.fromImage(brand_image(max(1, round(size * ratio)), tile=tile))
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def application_icon() -> QIcon:
    """Return the multi-resolution window/taskbar icon."""

    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(brand_pixmap(size, dpr=1.0))
    return icon


__all__ = [
    "ICON_SIZES",
    "application_icon",
    "brand_image",
    "brand_pixmap",
    "paint_brand_mark",
]
