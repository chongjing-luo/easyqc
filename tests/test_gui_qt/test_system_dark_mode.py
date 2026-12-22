"""EasyQC keeps its light look on a desktop in dark mode.

A dark desktop lends its white text to whatever the stylesheet does not
colour. Module names in the module list were white on white on a dark Mac.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QGroupBox, QLabel, QLineEdit, QListWidget

from core.app_services import build_app_services
from gui_qt.application import build_product_window
from gui_qt.theme import PALETTE, apply_easyqc_theme, light_palette

ROLE = QPalette.ColorRole


def _dark_palette() -> QPalette:
    palette = QPalette(QColor("#323232"))
    for role in (ROLE.WindowText, ROLE.Text, ROLE.ButtonText, ROLE.ToolTipText):
        palette.setColor(role, QColor("#ffffff"))
    for role in (ROLE.Window, ROLE.Base, ROLE.AlternateBase):
        palette.setColor(role, QColor("#1e1e1e"))
    return palette


@pytest.fixture
def dark_desktop(qapp):
    original_palette = QPalette(qapp.palette())
    original_stylesheet = qapp.styleSheet()
    qapp.setStyleSheet("")
    qapp.setPalette(_dark_palette())
    # macOS gives some controls palettes of their own.
    for name in ("QLabel", "QLineEdit", "QAbstractItemView", "QGroupBox"):
        QApplication.setPalette(_dark_palette(), name)
    yield qapp
    qapp.setPalette(original_palette)
    qapp.setStyleSheet(original_stylesheet)


def _contrast(widget, inside) -> tuple[int, int]:
    """How far apart the lightest and darkest pixels are, and the lightest.

    Read from a picture of the surrounding list: a label drawn by itself has
    another background.
    """

    image = inside.grab(QRect(widget.mapTo(inside, QPoint(0, 0)), widget.size())).toImage()
    grays = [
        image.pixelColor(x, y).lightness()
        for x in range(image.width())
        for y in range(image.height())
    ]
    return max(grays) - min(grays), max(grays)


def test_text_without_a_stylesheet_colour_uses_the_easyqc_text_colour(dark_desktop, qtbot):
    before = QLabel("before")
    qtbot.addWidget(before)
    before.show()
    apply_easyqc_theme(dark_desktop)
    after = QLabel("after")
    box = QGroupBox("box")
    line = QLineEdit("line")
    for widget in (after, box, line):
        qtbot.addWidget(widget)

    text = QColor(PALETTE["text"])
    assert before.palette().color(ROLE.WindowText) == text
    assert after.palette().color(ROLE.WindowText) == text
    assert box.palette().color(ROLE.WindowText) == text
    assert line.palette().color(ROLE.Text) == text
    assert dark_desktop.palette().color(ROLE.Base) == QColor(PALETTE["surface"])


def test_disabled_text_stays_paler_than_text():
    palette = light_palette()
    disabled = palette.color(QPalette.ColorGroup.Disabled, ROLE.WindowText)
    assert disabled == QColor(PALETTE["text_disabled"])
    assert disabled != palette.color(QPalette.ColorGroup.Active, ROLE.WindowText)


def test_module_names_can_be_read_whether_or_not_the_row_is_selected(
    dark_desktop, qtbot, tmp_path
):
    services = build_app_services(tmp_path / "projects.json")
    services.configuration_service.create_project("SAMPLE", tmp_path)
    services.configuration_service.add_module("Rest", "Resting state")
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.resize(1300, 800)
    window.show()
    modules: QListWidget = window.config_workspace.module_list
    qtbot.waitUntil(lambda: modules.count() == 2, timeout=5000)
    window.navigation.setCurrentRow(4)
    modules.setCurrentRow(0)
    qtbot.waitUntil(modules.isVisible, timeout=5000)

    names = [
        modules.itemWidget(modules.item(row)).findChild(QLabel, "moduleRowIdentity")
        for row in range(2)
    ]
    for name in names:
        contrast, background = _contrast(name, modules)
        assert background > 200 and contrast > 120, (name.text(), contrast, background)
