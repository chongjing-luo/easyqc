"""Semantic EasyQC Qt theme: calm clinical palette, native fonts and window chrome.

EasyQC has one, light, look on every system. A desktop in dark mode would
otherwise lend its white text to whatever the stylesheet does not colour, on
the light backgrounds it does: ``apply_easyqc_theme`` therefore also sets the
application palette and asks the system for its light appearance.

The theme is one application stylesheet managed between two marker comments so
host rules survive re-application.  Indicator images (combo arrows, check marks,
radio dots) are painted with QtGui at runtime and cached as PNG files in the
per-user cache directory, so packaged builds need no image assets, no QtSvg and
no image-format plugins.
"""

from __future__ import annotations

import atexit
import hashlib
import re
import shutil
import tempfile
from pathlib import Path
from string import Template

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontInfo,
    QGuiApplication,
    QPalette,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QStyle,
    QWidget,
)

CONTENT_MARGIN = 20
# A table keeps its toolbar near the top and its status line near the bottom.
TABLE_PAGE_MARGINS = (CONTENT_MARGIN, 12, CONTENT_MARGIN, 8)
DIALOG_MARGINS = (18, 16, 18, 14)
SECTION_SPACING = 16
CONTROL_SPACING = 8
CONTROL_HEIGHT = 34
TOOL_HEIGHT = 30
NAVIGATION_ROW_HEIGHT = 42
COMBO_POPUP_MIN_VISIBLE_ITEMS = 5
COMBO_POPUP_MAX_VISIBLE_ITEMS = 8
_THEME_BLOCK_START = "/* EasyQC managed theme: start */"
_THEME_BLOCK_END = "/* EasyQC managed theme: end */"
_THEME_BLOCK_PATTERN = re.compile(
    rf"{re.escape(_THEME_BLOCK_START)}.*?"
    rf"{re.escape(_THEME_BLOCK_END)}",
    re.DOTALL,
)

# Text sizes are shares of the desktop's own text size, so that a heading is
# larger than the text below it whatever size the desktop uses.  Desktop text
# below this many pixels is raised to it: Chinese characters blur below 13.
MINIMUM_TEXT_PIXELS = 13
TYPE_SCALE = {
    "fs_caption": 0.86,
    "fs_meta": 0.93,
    "fs_card": 1.08,
    "fs_heading": 1.24,
    "fs_page": 1.46,
    "fs_brand": 1.46,
    "fs_startup": 2.3,
}

# Design tokens.  Names describe intent, not hue, so pages stay consistent.
PALETTE = {
    "canvas": "#F3F5F9",
    "surface": "#FFFFFF",
    "surface_subtle": "#F8FAFC",
    "surface_sunken": "#EEF2F7",
    "border": "#E0E6EE",
    "border_strong": "#CAD3DF",
    "border_hover": "#9DAABD",
    "text": "#142033",
    "text_secondary": "#5B6678",
    "text_tertiary": "#8A94A6",
    "text_disabled": "#A8B1BF",
    "primary": "#2D6BC4",
    "primary_hover": "#255DAE",
    "primary_pressed": "#1E4E93",
    "primary_soft": "#E8F0FC",
    "primary_soft_strong": "#D6E4F9",
    "accent": "#1FC2AE",
    "success": "#1E8E63",
    "success_soft": "#E3F5EC",
    "warning": "#B7731A",
    "warning_soft": "#FDF1DE",
    "danger": "#C23B3B",
    "danger_soft": "#FDECEC",
    "danger_border": "#E7B4B4",
    "nav_top": "#14223A",
    "nav_bottom": "#0D1727",
    "nav_text": "#C3CEDD",
    "nav_text_muted": "#8796AD",
    "nav_rule": "#22324B",
    "tooltip": "#1A2436",
    # Data grids: hairline row rules instead of a full cell grid.
    "rule": "#E8ECF2",
    "hover_wash": "#E6EBF2",
    "grid_header": "#F7F9FB",
    "grid_selected": "#DCE8FA",
    # The import commit dock echoes the navigation chrome; the commit action
    # is the one place the teal brand accent fills a button.
    "dock": "#15243C",
    "dock_text": "#EAF0F8",
    "dock_muted": "#9AA9BF",
    "dock_line": "#2C3F5D",
    "dock_wash": "#22344F",
    "commit": "#1FC2AE",
    "commit_hover": "#2AD3BF",
    "commit_pressed": "#17A897",
    "commit_ink": "#032C27",
}

_INDICATOR_SPECS = {
    # file stem: (glyph, color, logical size, stroke)
    "chevron-down": ("chevron-down", PALETTE["text_secondary"], 12, 2.2),
    "chevron-down-disabled": ("chevron-down", PALETTE["text_disabled"], 12, 2.2),
    "chevron-up": ("chevron-up", PALETTE["text_secondary"], 10, 2.4),
    "chevron-up-disabled": ("chevron-up", PALETTE["text_disabled"], 10, 2.4),
    "chevron-right": ("chevron-right", PALETTE["text_secondary"], 12, 2.2),
    "check": ("check", "#FFFFFF", 12, 3.0),
    "check-disabled": ("check", "#F4F6F9", 12, 3.0),
    "dash": ("dash", "#FFFFFF", 12, 3.0),
    "dot": ("dot", "#FFFFFF", 12, 0.1),
}

THEME_TEMPLATE = Template(
    """
QMainWindow, QWidget#qtPreviewRoot, QDialog {
    background: $canvas;
    color: $text;
}
QWidget#primaryNavigationPanel {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 $nav_top, stop:1 $nav_bottom);
    border: none;
}
QLabel#productName {
    color: #FFFFFF;
    font-size: $fs_brand;
    font-weight: 700;
}
QLabel#navigationSectionLabel {
    color: $nav_text_muted;
    font-size: $fs_caption;
    font-weight: 600;
    padding: 2px 4px 0 2px;
}
QLabel#brandMark, QLabel#navigationIcon {
    background: transparent;
}
QPushButton#navigationToggle, QToolButton#navigationRailButton {
    background: transparent;
    color: $nav_text;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 0;
}
QPushButton#navigationToggle:hover, QPushButton#navigationToggle:focus,
QToolButton#navigationRailButton:hover {
    background: rgba(255, 255, 255, 0.08);
    border-color: rgba(255, 255, 255, 0.10);
}
QToolButton#navigationRailButton:checked {
    background: rgba(96, 165, 250, 0.20);
    border-color: rgba(96, 165, 250, 0.35);
}
QWidget#navigationRail {
    background: transparent;
}
QListWidget#primaryNavigation {
    background: transparent;
    border: none;
    outline: none;
    color: $nav_text;
}
QListWidget#primaryNavigation::item {
    border: 0;
    border-left: 3px solid transparent;
    border-radius: 7px;
    margin: 1px 0;
    /* The right padding leaves room for the "own window" button. */
    padding: 7px 32px 7px 9px;
}
QListWidget#primaryNavigation::item:hover {
    background: rgba(255, 255, 255, 0.06);
    color: #FFFFFF;
}
QListWidget#primaryNavigation::item:selected {
    background: rgba(96, 165, 250, 0.18);
    border-left: 3px solid $accent;
    color: #FFFFFF;
}
QWidget#projectNavigationContent {
    background: transparent;
}
QLabel#projectNavigationLabel {
    background: transparent;
    color: #F4F7FB;
    font-weight: 600;
}
QLabel#projectNavigationContext {
    background: transparent;
    color: $accent;
    font-size: $fs_meta;
}
QWidget#settingsBar {
    border-top: 1px solid $nav_rule;
}
QToolButton#settingsDetachButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 0px;
}
QToolButton#settingsDetachButton:hover {
    background: rgba(255, 255, 255, 0.12);
}
QPushButton#settingsButton, QPushButton#journalButton, QPushButton#manualButton {
    background: transparent;
    color: $nav_text;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 7px 10px;
    text-align: left;
}
QPushButton#settingsButton:hover,
QPushButton#settingsButton:focus,
QPushButton#journalButton:hover,
QPushButton#journalButton:focus,
QPushButton#manualButton:hover,
QPushButton#manualButton:focus {
    background: rgba(255, 255, 255, 0.07);
    color: #FFFFFF;
}
QPushButton#settingsButton:checked {
    background: rgba(96, 165, 250, 0.18);
    color: #FFFFFF;
}
QStackedWidget#workspaceStack {
    background: $canvas;
    border: none;
}
QFrame#manualNavigation {
    background: $canvas;
    border: none;
    border-right: 1px solid $border;
}
QTreeWidget#manualTree {
    background: transparent;
    border: none;
    border-radius: 0;
}
QTreeWidget#manualTree::item {
    padding: 5px 6px;
    border-radius: 6px;
}
QTreeWidget#manualTree::branch {
    background: transparent;
    border-image: none;
    image: none;
}
QTreeWidget#manualTree::branch:has-children:closed {
    image: url("$asset_chevron_right");
}
QTreeWidget#manualTree::branch:has-children:open {
    image: url("$asset_chevron_down");
}
QToolButton#manualBarButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 0px;
}
QToolButton#manualBarButton:hover {
    background: $surface_sunken;
}
QWidget#manualPage, QTextBrowser#manualBrowser {
    background: $surface;
    color: $text;
    border: none;
}
QToolButton#manualCopyButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 0px;
}
QToolButton#manualCopyButton:hover {
    background: $surface;
    border-color: $border;
}
QFrame#manualBar {
    background: $surface;
    border: none;
    border-bottom: 1px solid $rule;
}
QWidget#journalRoot {
    background: $canvas;
}
QLabel#journalHeading {
    color: $text;
    font-size: $fs_page;
    font-weight: 700;
}
QLabel#journalBanner {
    background: $warning_soft;
    color: $warning;
    border-radius: 8px;
    padding: 7px 12px;
}
QPushButton[matchTag="true"] {
    background: $surface;
    border: 1px solid $border;
    border-radius: 12px;
    padding: 3px 12px;
    min-height: 0px;
    color: $text_secondary;
    font-weight: 600;
}
QPushButton[matchTag="true"]:hover {
    border-color: $border_hover;
    color: $text;
}
QPushButton[matchTag="true"]:checked {
    background: $primary_soft;
    border-color: $primary;
    color: $primary;
}
QPushButton[matchTag="true"]:disabled {
    color: $text_disabled;
    background: $surface_subtle;
}
QPushButton[matchTag="true"][tone="warning"] {
    background: $warning_soft;
    border-color: $warning_soft;
    color: $warning;
}
QPushButton[matchTag="true"][tone="warning"]:checked {
    border-color: $warning;
}
QLabel#journalBanner[tone="info"] {
    background: $primary_soft;
    color: $primary;
}
QListView#journalList {
    background: transparent;
    border: none;
}
QLabel#journalTitle {
    color: $text;
    font-size: $fs_heading;
    font-weight: 650;
}
QLabel#journalCommentsHeading {
    color: $text;
    font-weight: 650;
    border-top: 1px solid $border;
    padding-top: 8px;
}
QLabel#journalEditHeading {
    color: $text;
    font-size: $fs_card;
    font-weight: 650;
}
QPlainTextEdit#journalText, QPlainTextEdit#journalText[readOnly="true"] {
    background: transparent;
    border: none;
    padding: 0;
}
QLabel#journalPlaceholder {
    color: $text_tertiary;
}
QFrame[surface="true"], QWidget[surface="true"] {
    background: $surface;
    border: 1px solid $border;
    border-radius: 12px;
}
QFrame[surface="subtle"], QWidget[surface="subtle"] {
    background: $surface_subtle;
    border: 1px solid $border;
    border-radius: 10px;
}
QFrame#functionCard:hover {
    border-color: $border_strong;
}
QFrame#functionCard[expanded="true"] {
    border: 1px solid $primary;
    background: $surface;
}
QScrollArea#functionScroll, QScrollArea#functionScroll > QWidget,
QScrollArea#functionScroll > QWidget > QWidget#functionCards {
    background: transparent;
}
QFrame[frameShape="4"], QFrame[frameShape="5"] {
    border: none;
    background: $border;
    max-height: 1px;
    min-height: 1px;
}
QFrame[frameShape="5"] {
    max-height: 16777215px;
    max-width: 1px;
    min-width: 1px;
}
QWidget#configModuleCommitRow {
    border-top: 1px solid $border;
}
QScrollArea#qcListImportScroll, QScrollArea#qcListImportScroll > QWidget,
QScrollArea#qcListImportScroll > QWidget > QWidget#qtQcListImportPage {
    background: transparent;
}
QLabel[role="sectionTitle"] {
    color: $text;
    font-weight: 650;
}
QLabel[role="secondary"] {
    color: $text_secondary;
}
QLabel[role="fieldTitle"] {
    color: $text_secondary;
    font-size: $fs_meta;
}
QLabel[role="secondary"][tone="warning"] {
    color: $warning;
    font-weight: 600;
}
QLabel[role="tertiary"] {
    color: $text_tertiary;
}
QLabel[role="error"] {
    color: $danger;
}
QLabel[state="empty"] {
    color: $text_tertiary;
}
QLabel[role="pill"] {
    border-radius: 10px;
    padding: 2px 10px;
    font-weight: 600;
    background: $surface_sunken;
    color: $text_secondary;
}
QLabel[role="pill"][tone="success"] {
    background: $success_soft;
    color: $success;
}
QLabel[role="pill"][tone="warning"] {
    background: $warning_soft;
    color: $warning;
}
QLabel[role="pill"][tone="accent"] {
    background: $primary_soft;
    color: $primary;
}
QLabel[role="pill"][tone="violet"] {
    background: #EDE9FB;
    color: #5B45B0;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QDateTimeEdit,
QPlainTextEdit, QTextEdit {
    background: $surface;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 8px;
    padding: 5px 9px;
    selection-background-color: $primary;
    selection-color: #FFFFFF;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QDateEdit:hover, QDateTimeEdit:hover, QPlainTextEdit:hover, QTextEdit:hover {
    border-color: $border_hover;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QDateEdit:focus, QDateTimeEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border: 2px solid $primary;
    padding: 4px 8px;
}
QLineEdit:read-only, QPlainTextEdit[readOnly="true"], QTextEdit[readOnly="true"] {
    background: $surface_subtle;
    color: $text_secondary;
}
/* A value to read and copy, not to edit: text without a box around it. */
QLineEdit[plain="true"], QLineEdit[plain="true"]:read-only,
QLineEdit[plain="true"]:hover, QLineEdit[plain="true"]:focus {
    background: transparent;
    border: none;
    border-radius: 0;
    padding: 0;
    color: $text_secondary;
}
QLineEdit#projectNamePreview[plain="true"],
QLineEdit#projectNamePreview[plain="true"]:read-only {
    color: $text;
    font-size: $fs_heading;
    font-weight: 700;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
QDoubleSpinBox:disabled, QPlainTextEdit:disabled, QTextEdit:disabled {
    background: $surface_sunken;
    color: $text_disabled;
    border-color: $border;
}
QComboBox {
    padding-right: 30px;
}
QComboBox:focus {
    padding-right: 29px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    width: 26px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    image: url("$asset_chevron_down");
    width: 12px;
    height: 12px;
}
QComboBox::down-arrow:disabled {
    image: url("$asset_chevron_down_disabled");
}
QComboBox QAbstractItemView {
    background: $surface;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 8px;
    padding: 4px;
    outline: none;
    selection-background-color: $primary_soft;
    selection-color: $text;
}
QSpinBox, QDoubleSpinBox {
    padding-right: 24px;
}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border;
    width: 22px;
    border: none;
    background: transparent;
}
QSpinBox::up-button, QDoubleSpinBox::up-button {
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    image: url("$asset_chevron_up");
    width: 10px;
    height: 10px;
}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
    image: url("$asset_chevron_down");
    width: 10px;
    height: 10px;
}
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled {
    image: url("$asset_chevron_up_disabled");
}
QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled {
    image: url("$asset_chevron_down_disabled");
}
QCheckBox, QRadioButton {
    color: $text;
    spacing: 8px;
    background: transparent;
}
QCheckBox:disabled, QRadioButton:disabled {
    color: $text_disabled;
}
QCheckBox::indicator, QRadioButton::indicator,
QTableView::indicator, QListView::indicator, QTreeView::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid $border_hover;
    background: $surface;
}
QCheckBox::indicator, QTableView::indicator, QListView::indicator,
QTreeView::indicator {
    border-radius: 5px;
}
QRadioButton::indicator {
    border-radius: 9px;
}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {
    border-color: $primary;
}
QCheckBox::indicator:checked, QTableView::indicator:checked,
QListView::indicator:checked, QTreeView::indicator:checked {
    background: $primary;
    border-color: $primary;
    image: url("$asset_check");
}
QCheckBox::indicator:indeterminate {
    background: $primary;
    border-color: $primary;
    image: url("$asset_dash");
}
QRadioButton::indicator:checked {
    background: $primary;
    border-color: $primary;
    image: url("$asset_dot");
}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {
    background: $surface_sunken;
    border-color: $border;
}
QCheckBox::indicator:checked:disabled, QRadioButton::indicator:checked:disabled {
    background: $border_hover;
    border-color: $border_hover;
    image: url("$asset_check_disabled");
}
QRadioButton::indicator:checked:disabled {
    image: url("$asset_dot");
}
QPushButton, QToolButton {
    background: $surface;
    color: #243147;
    border: 1px solid $border_strong;
    border-radius: 8px;
    padding: 5px 12px;
}
QPushButton:hover, QToolButton:hover {
    background: #F5F8FC;
    border-color: $border_hover;
    color: $text;
}
QPushButton:focus, QToolButton:focus {
    border-color: $primary;
}
QPushButton:pressed, QToolButton:pressed {
    background: $surface_sunken;
    border-color: $border_hover;
}
QPushButton:checked, QToolButton:checked {
    background: $primary_soft;
    border-color: $primary;
    color: $primary_pressed;
}
QPushButton:disabled, QToolButton:disabled {
    background: #F2F4F7;
    color: $text_disabled;
    border-color: #E1E5EB;
}
QPushButton[role="primary"], QToolButton[role="primary"] {
    background: $primary;
    color: #FFFFFF;
    border-color: $primary;
    font-weight: 600;
}
QPushButton[role="primary"]:hover, QToolButton[role="primary"]:hover {
    background: $primary_hover;
    border-color: $primary_hover;
    color: #FFFFFF;
}
QPushButton[role="primary"]:focus, QToolButton[role="primary"]:focus {
    border-color: $primary_pressed;
}
QPushButton[role="primary"]:pressed, QToolButton[role="primary"]:pressed {
    background: $primary_pressed;
    border-color: $primary_pressed;
}
QPushButton[role="primary"]:disabled, QToolButton[role="primary"]:disabled {
    background: #B9CCE8;
    border-color: #B9CCE8;
    color: #F4F7FB;
}
/* The main action repeated on every row of a list: a column of filled
   buttons would outweigh the names beside them. */
QPushButton[role="soft"] {
    background: $primary_soft;
    color: $primary_pressed;
    border-color: transparent;
    font-weight: 600;
}
QPushButton[role="soft"]:hover, QPushButton[role="soft"]:focus {
    background: $primary;
    border-color: $primary;
    color: #FFFFFF;
}
QPushButton[role="soft"]:pressed {
    background: $primary_pressed;
    border-color: $primary_pressed;
    color: #FFFFFF;
}
QPushButton[role="soft"]:disabled {
    background: $surface_sunken;
    border-color: transparent;
    color: $text_disabled;
}
QPushButton[role="danger"], QToolButton[role="danger"] {
    color: $danger;
    border-color: $danger_border;
    background: $surface;
}
QPushButton[role="danger"]:hover, QToolButton[role="danger"]:hover {
    background: $danger_soft;
    border-color: #D58A8A;
    color: $danger;
}
QPushButton[role="danger"]:disabled, QToolButton[role="danger"]:disabled {
    color: #D9A9A9;
    border-color: #EED7D7;
    background: #FBF6F6;
}
QPushButton[role="quiet"], QToolButton[role="quiet"] {
    background: transparent;
    border-color: transparent;
    color: $text_secondary;
}
QPushButton[role="quiet"]:hover, QToolButton[role="quiet"]:hover {
    background: $surface_sunken;
    color: $text;
}
QPushButton[role="quiet"]:disabled, QToolButton[role="quiet"]:disabled {
    background: transparent;
    border-color: transparent;
    color: $text_disabled;
}
QToolButton::menu-indicator, QPushButton::menu-indicator {
    image: url("$asset_chevron_down");
    width: 10px;
    height: 10px;
    subcontrol-origin: padding;
    right: 6px;
}
QToolButton#listGeneratorTemplatesButton::menu-indicator,
QToolButton#listGeneratorConstantsButton::menu-indicator,
QToolButton#pythonColumnsButton::menu-indicator,
QToolButton#softwareVersionButton::menu-indicator {
    right: 8px;
    bottom: 11px;
}
QListWidget::item {
    padding: 4px 8px;
    border-radius: 6px;
}
QListWidget#listGeneratorTemplateList::item {
    padding: 7px 8px;
    border-radius: 7px;
    margin: 1px 2px;
}
QPushButton#newCustomFunctionButton::menu-indicator,
QPushButton#functionMoreButton::menu-indicator {
    image: none;
    width: 0px;
}
QToolButton[popupMode="1"], QToolButton[popupMode="2"] {
    padding-right: 22px;
}
QTableWidget#constantsTable QPushButton,
QTableWidget#constantTemplatesTable QPushButton {
    min-height: 26px;
    max-height: 28px;
    padding: 2px 9px;
    border-radius: 6px;
}
QTableWidget#constantsTable QPushButton[role="danger"],
QTableWidget#constantTemplatesTable QPushButton[role="danger"] {
    border-color: transparent;
    background: transparent;
}
QTableWidget#constantsTable QPushButton[role="danger"]:hover,
QTableWidget#constantTemplatesTable QPushButton[role="danger"]:hover {
    background: $danger_soft;
}
QTableView, QTableWidget, QListView, QListWidget, QTreeView, QTreeWidget {
    background: $surface;
    alternate-background-color: #F9FAFC;
    color: $text;
    border: 1px solid $border;
    border-radius: 10px;
    gridline-color: #EDF1F6;
    selection-background-color: $primary_soft_strong;
    selection-color: $text;
    outline: none;
}
QTableView::item:hover, QListView::item:hover, QTreeView::item:hover {
    background: #F1F6FD;
}
QTableView::item:selected, QListView::item:selected, QTreeView::item:selected {
    background: $primary_soft_strong;
    color: $text;
}
QListWidget#projectList::item, QListWidget#moduleTemplatesList::item {
    padding: 8px 10px;
    border-radius: 7px;
    margin: 1px 2px;
}
QListWidget#moduleList::item {
    border-radius: 8px;
    margin: 1px 3px;
    padding: 0;
}
QHeaderView {
    background: transparent;
    border: none;
}
QHeaderView::section {
    background: #F5F7FA;
    color: #3D4A5E;
    border: none;
    border-right: 1px solid #EBEFF4;
    border-bottom: 1px solid $border;
    padding: 7px 8px;
    font-weight: 600;
}
QHeaderView::section:vertical {
    background: #FAFBFD;
    color: $text_tertiary;
    font-weight: 500;
    border-right: 1px solid $border;
    border-bottom: 1px solid #F0F3F7;
    padding: 0 6px;
}
QHeaderView::section:hover {
    background: #EDF2F8;
}
QTableCornerButton::section {
    background: #F5F7FA;
    border: none;
    border-right: 1px solid #EBEFF4;
    border-bottom: 1px solid $border;
}
QHeaderView::up-arrow {
    image: url("$asset_chevron_up");
    width: 9px;
    height: 9px;
}
QHeaderView::down-arrow {
    image: url("$asset_chevron_down");
    width: 9px;
    height: 9px;
}
QTabWidget::pane {
    border: none;
    border-top: 1px solid $border;
    top: -1px;
    background: transparent;
}
QTabWidget::tab-bar {
    left: 4px;
}
QTabBar {
    background: transparent;
    qproperty-drawBase: 0;
}
QTabBar::tab {
    background: transparent;
    color: $text_secondary;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 9px 16px 8px 16px;
    margin-right: 4px;
}
QTabBar::tab:hover {
    color: $text;
    border-bottom-color: $border_strong;
}
QTabBar::tab:selected {
    color: $primary;
    border-bottom-color: $primary;
}
QTabBar::tab:disabled {
    color: $text_disabled;
}
QGroupBox {
    background: $surface;
    color: #26344A;
    border: 1px solid $border;
    border-radius: 10px;
    margin-top: 24px;
    padding: 4px 4px 2px 4px;
    font-weight: 650;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 0;
    top: 0;
    padding: 0 0 5px 0;
    color: #26344A;
}
QGroupBox:disabled, QGroupBox::title:disabled {
    color: $text_disabled;
}
QToolBar {
    background: transparent;
    border: none;
    spacing: 6px;
}
QToolBar::separator {
    background: $border;
    width: 1px;
    margin: 6px 4px;
}
QToolBar[compact="true"] QToolButton {
    padding-left: 10px;
    padding-right: 10px;
}
QToolBar#configModuleListToolbar QToolButton {
    padding-left: 8px;
    padding-right: 8px;
}
QToolButton#qt_toolbar_ext_button {
    border: none;
    background: transparent;
    padding: 0;
}
QSplitter::handle {
    background: transparent;
}
QSplitter::handle:hover {
    background: $primary_soft_strong;
}
QSplitter::handle:horizontal {
    width: 6px;
}
QSplitter::handle:vertical {
    height: 6px;
}
QScrollArea {
    background: transparent;
}
QScrollArea > QWidget#qt_scrollarea_viewport,
QScrollArea > QWidget#qt_scrollarea_viewport > QWidget {
    background: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 12px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #C3CCD8;
    min-height: 32px;
    border-radius: 4px;
    margin: 0 2px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 12px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #C3CCD8;
    min-width: 32px;
    border-radius: 4px;
    margin: 2px 0;
}
QScrollBar::handle:hover {
    background: #9FACBD;
}
QScrollBar::handle:pressed {
    background: #8494A9;
}
/* Everything is in view: no handle that cannot be moved. */
QScrollBar::handle:disabled {
    background: transparent;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
}
QScrollBar::add-page, QScrollBar::sub-page {
    background: transparent;
}
QProgressBar {
    background: #E4E9F0;
    border: none;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
    text-align: center;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 $accent, stop:1 $primary);
    border-radius: 3px;
}
QMenu {
    background: $surface;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 10px;
    padding: 6px;
}
QMenu::item {
    background: transparent;
    padding: 7px 28px 7px 12px;
    border-radius: 6px;
}
QMenu::item:selected {
    background: $primary_soft;
    color: $text;
}
QMenu::item:disabled {
    color: $text_disabled;
}
QMenu::separator {
    height: 1px;
    background: $border;
    margin: 5px 8px;
}
QMenu::right-arrow {
    image: url("$asset_chevron_right");
    width: 10px;
    height: 10px;
}
QMenu::indicator {
    width: 14px;
    height: 14px;
}
QToolTip {
    background: $tooltip;
    color: #F2F5F9;
    border: 1px solid $tooltip;
    border-radius: 6px;
    padding: 5px 8px;
}
QMessageBox QLabel {
    color: $text;
}
QWidget#startupCard {
    background: $surface;
    border: 1px solid #D3DBE6;
    border-radius: 0;
}
QWidget#startupAccent {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 $accent, stop:1 $primary);
    border: none;
    min-height: 4px;
    max-height: 4px;
}
QLabel#startupProductName {
    color: #14263F;
    font-size: $fs_startup;
    font-weight: 700;
}
QLabel#startupSubtitle {
    color: $text_secondary;
}
QLabel#startupStatus {
    color: #40516A;
}
QLabel#startupMeta {
    color: $text_tertiary;
    font-size: $fs_caption;
}
QLabel#qcShortcutHint {
    color: $text_tertiary;
    font-size: $fs_caption;
}
QGroupBox#scoreGroup, QGroupBox#tagGroup, QGroupBox#notesGroup {
    background: transparent;
    border: none;
    border-radius: 0;
    margin-top: 20px;
    padding: 0;
}
QGroupBox#scoreGroup::title, QGroupBox#tagGroup::title, QGroupBox#notesGroup::title {
    subcontrol-origin: margin;
    left: 0;
    top: 0;
    padding: 0 0 2px 0;
    color: $text_secondary;
    font-weight: 600;
}
QGroupBox#scoreGroup QPushButton {
    min-width: 48px;
    border-radius: 8px;
    font-weight: 600;
    padding: 5px 14px;
}
QGroupBox#scoreGroup QPushButton:checked {
    background: $primary;
    border-color: $primary;
    color: #FFFFFF;
}
QGroupBox#scoreGroup QPushButton:checked:disabled {
    background: #B9CCE8;
    border-color: #B9CCE8;
    color: #FFFFFF;
}
QGroupBox#scoreGroup QPushButton[scoreChoice="unrated"] {
    font-weight: 500;
    color: $text_secondary;
}
QGroupBox#scoreGroup QPushButton[scoreChoice="unrated"]:checked {
    background: $surface_sunken;
    border-color: $border_hover;
    color: #3B4658;
}
QWidget#qcActionColumn QPushButton {
    font-weight: 600;
}
QWidget#commandOutputHeader {
    background: $surface_subtle;
    border: none;
    border-top: 1px solid $border;
    border-radius: 0;
}
QWidget#commandOutputHeader:hover {
    background: #F1F5FA;
}
QWidget#commandOutputHeader QToolButton[role="quiet"] {
    padding: 0;
    border-radius: 6px;
}
QLabel#commandOutputSummary[role="secondary"] {
    color: $text_secondary;
}
QLabel#commandOutputSummary[role="error"] {
    color: $danger;
    font-weight: 600;
}
QLabel#commandOutputRunningCount {
    font-size: $fs_caption;
    padding: 1px 8px;
}
QWidget#commandOutputBody {
    background: $canvas;
}
QWidget#commandOutputBody QLabel#commandOutputStatus {
    color: $text_tertiary;
    font-size: $fs_caption;
    padding: 0 12px;
}
QWidget#commandOutputBody QLabel#commandOutputStatus[role="error"] {
    color: $danger;
}
QPlainTextEdit#commandOutputTimeline {
    border-radius: 0;
    border-left: none;
    border-right: none;
    border-bottom: none;
}
/* ---- Data grids: row rules, quiet header, numbers aligned like a ledger ---- */
QTableView[dataGrid="true"] {
    background: $surface;
    alternate-background-color: $surface;
    gridline-color: $rule;
    selection-background-color: $grid_selected;
    selection-color: $text;
}
QTableView[dataGrid="true"]::item {
    border: none;
    border-bottom: 1px solid $rule;
    padding: 0 10px;
}
/* Rows of several lines, with their text at the top. */
QTableView#ratingHistoryTable::item {
    padding: 7px 10px;
}
QTableView[dataGrid="true"]::item:hover {
    background: #F3F7FD;
}
QTableView[dataGrid="true"]::item:selected {
    background: $grid_selected;
    color: $text;
}
QTableView[dataGrid="true"] QHeaderView::section:horizontal {
    background: $grid_header;
    color: $text_secondary;
    font-weight: 600;
    border: none;
    border-right: 1px solid $rule;
    border-bottom: 1px solid $border_strong;
    /* A cell draws its text 3px inside its padding; the header does not. */
    padding: 0 13px;
}
QTableView[dataGrid="true"] QHeaderView::section:horizontal:hover {
    background: #EEF2F7;
    color: $text;
}
QTableView[dataGrid="true"] QHeaderView::section:vertical {
    background: $surface;
    color: $text_tertiary;
    font-weight: 400;
    border: none;
    border-right: 1px solid $rule;
    border-bottom: 1px solid $rule;
    padding: 0 8px 0 6px;
}
QTableView[dataGrid="true"] QTableCornerButton::section {
    background: $grid_header;
    border: none;
    border-right: 1px solid $rule;
    border-bottom: 1px solid $border_strong;
}
QTableView[dataGrid="true"] QAbstractScrollArea::corner, QAbstractScrollArea::corner {
    background: transparent;
    border: none;
}
QFrame#tableSurface QTableView[dataGrid="true"] {
    border: none;
    border-radius: 0;
}
QFrame#tableSurface QTableView#pinnedIdentityTable {
    border-right: 1px solid $border_strong;
}
QFrame#tableFooter QLabel {
    color: $text_tertiary;
}
/* ---- Quiet tool buttons: icon + label, no chrome until hovered ---- */
QToolBar[toolbarStyle="quiet"] QToolButton, QPushButton[role="tool"] {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 4px 6px 4px 5px;
    color: #34425A;
}
QToolBar[toolbarStyle="quiet"] QToolButton:hover, QPushButton[role="tool"]:hover {
    background: $hover_wash;
    border-color: transparent;
    color: $text;
}
QToolBar[toolbarStyle="quiet"] QToolButton:pressed, QPushButton[role="tool"]:pressed {
    background: #DCE3EC;
}
QToolBar[toolbarStyle="quiet"] QToolButton:checked, QPushButton[role="tool"]:checked {
    background: $primary_soft;
    color: $primary_pressed;
}
QToolBar[toolbarStyle="quiet"] QToolButton:focus, QPushButton[role="tool"]:focus {
    border-color: $primary_soft_strong;
}
QToolBar[toolbarStyle="quiet"] QToolButton:disabled, QPushButton[role="tool"]:disabled {
    background: transparent;
    border-color: transparent;
    color: $text_disabled;
}
QToolBar[toolbarStyle="quiet"] QToolButton[active="true"], QPushButton[role="tool"][active="true"] {
    color: $primary_pressed;
    font-weight: 600;
}
QToolBar[toolbarStyle="quiet"] QLineEdit {
    min-width: 160px;
}
QFrame[role="toolDivider"] {
    background: $border_strong;
    border: none;
    min-width: 1px;
    max-width: 1px;
    min-height: 18px;
    max-height: 18px;
}
/* ---- Segmented choice: one sunken track, the chosen option lifts ---- */
QFrame[role="segmented"] {
    background: $surface_sunken;
    border: 1px solid $border;
    border-radius: 9px;
}
QFrame[role="segmented"] QPushButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 4px 14px;
    color: $text_secondary;
    min-height: 0px;
}
QFrame[role="segmented"] QPushButton:hover {
    color: $text;
    background: transparent;
}
QFrame[role="segmented"] QPushButton:checked {
    background: $surface;
    border-color: $border_strong;
    color: $text;
    font-weight: 600;
}
QFrame[role="segmented"] QPushButton:disabled {
    color: $text_disabled;
}
/* ---- Cards with a title row ---- */
QLabel[role="cardTitle"] {
    color: $text;
    font-size: $fs_card;
    font-weight: 650;
}
QLabel[role="meta"] {
    color: $text_tertiary;
    font-size: $fs_meta;
}
QLabel[role="meta"][tone="warning"] {
    color: $warning;
    font-weight: 600;
}
QLabel[role="meta"][tone="danger"] {
    color: $danger;
    font-weight: 600;
}
/* ---- Import commit dock: light while idle, navy once a draft waits ---- */
QFrame#qcListImportDock {
    background: $surface;
    border: 1px solid $border;
    border-radius: 12px;
}
QFrame#qcListImportDock QLabel#qcListImportDockTitle {
    color: $text_secondary;
    font-weight: 650;
}
QFrame#qcListImportDock QLabel#qcListImportStats,
QFrame#qcListImportDock QLabel#qcListImportMatchSummary {
    font-size: $fs_meta;
}
QFrame#qcListImportDock[state="ready"] {
    background: $dock;
    border-color: $dock;
}
QFrame#qcListImportDock[state="ready"] QLabel {
    color: $dock_muted;
}
QFrame#qcListImportDock[state="ready"] QLabel#qcListImportDockTitle {
    color: #FFFFFF;
}
QFrame#qcListImportDock[state="ready"] QLabel#qcListImportMatchSummary {
    color: $dock_text;
}
QFrame#qcListImportDock[state="ready"] QLabel[tone="warning"] {
    color: #F2B45A;
}
QFrame#qcListImportDock[state="ready"] QPushButton {
    background: transparent;
    border: 1px solid $dock_line;
    color: $dock_text;
}
QFrame#qcListImportDock[state="ready"] QPushButton:hover {
    background: $dock_wash;
    border-color: #3C5275;
    color: #FFFFFF;
}
QFrame#qcListImportDock[state="ready"] QPushButton:checked {
    background: $dock_wash;
    border-color: $commit;
    color: #FFFFFF;
}
QFrame#qcListImportDock[state="ready"] QPushButton:disabled {
    color: #5F6F87;
    border-color: #24364F;
    background: transparent;
}
QFrame#qcListImportDock[state="ready"] QPushButton[role="primary"] {
    background: $commit;
    border-color: $commit;
    color: $commit_ink;
    font-weight: 700;
}
QFrame#qcListImportDock[state="ready"] QPushButton[role="primary"]:hover {
    background: $commit_hover;
    border-color: $commit_hover;
}
QFrame#qcListImportDock[state="ready"] QPushButton[role="primary"]:pressed {
    background: $commit_pressed;
    border-color: $commit_pressed;
}
QFrame#qcListImportDock[state="ready"] QPushButton[role="primary"]:disabled {
    background: #2A3C57;
    border-color: #2A3C57;
    color: #7C8BA3;
}
/* ---- Dialog chrome: content above, a footer bar for the decision ---- */
QFrame[role="dialogFooter"] {
    background: $surface_subtle;
    border: none;
    border-top: 1px solid $border;
}
QSplitter[role="paneDivider"]::handle:vertical {
    background: transparent;
}
QSplitter[role="paneDivider"]::handle:vertical:hover {
    background: $primary_soft_strong;
}
QFrame[role="paneBelow"] {
    background: transparent;
    border: none;
    border-top: 1px solid $border;
}
QGroupBox[groupStyle="flat"] {
    background: transparent;
    border: none;
    border-radius: 0;
    margin-top: 22px;
    padding: 0;
}
QGroupBox[groupStyle="flat"]::title {
    subcontrol-origin: margin;
    left: 0;
    top: 0;
    padding: 0 0 4px 0;
    color: $text;
    font-weight: 650;
}
QLabel#formulaFunctionSignature {
    color: $text;
    font-weight: 650;
}
QLabel#formulaFunctionExample {
    color: $text_secondary;
}
QGroupBox[panel="subtle"] {
    background: $surface_subtle;
    border: 1px solid $border;
    border-radius: 10px;
    margin-top: 22px;
    padding: 6px 4px 2px 4px;
}
QGroupBox[panel="subtle"]::title {
    subcontrol-origin: margin;
    left: 0;
    top: 0;
    padding: 0 0 4px 0;
    color: $text;
    font-weight: 650;
}
"""
)


def _asset_digest() -> str:
    return hashlib.sha256(
        repr(sorted(_INDICATOR_SPECS.items())).encode("utf-8")
    ).hexdigest()[:12]


def _asset_directory_candidates():
    """Yield ``(directory, created_here)`` pairs for generated theme images.

    ``created_here`` is True only for the temporary directory this generator
    just made, which no other process relies on.
    """

    digest = _asset_digest()
    try:
        from platformdirs import PlatformDirs

        yield (
            Path(PlatformDirs("EasyQC", appauthor=False).user_cache_path)
            / "theme"
            / digest,
            False,
        )
    except Exception:  # pragma: no cover - platformdirs is a hard dependency
        pass
    try:
        yield Path(tempfile.mkdtemp(prefix=f"easyqc-theme-{digest}-")), True
    except OSError:  # pragma: no cover - no writable temporary directory
        return


def _write_assets(directory: Path) -> dict[str, str]:
    from gui_qt.icons import render_glyph_image

    directory.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for stem, (glyph, color, size, stroke) in _INDICATOR_SPECS.items():
        for suffix, scale in (("", 1), ("@2x", 2), ("@3x", 3)):
            target = directory / f"{stem}{suffix}.png"
            if target.is_file() and target.stat().st_size > 0:
                continue
            image = render_glyph_image(glyph, color, size * scale, stroke=stroke)
            partial = directory / f".{stem}{suffix}.png.partial"
            if not image.save(str(partial), "PNG"):
                raise OSError(f"EasyQC could not write theme asset: {target}")
            partial.replace(target)
        paths[stem] = (directory / f"{stem}.png").as_posix()
    return paths


_ASSET_CACHE: dict[str, str] | None = None


def theme_asset_paths() -> dict[str, str]:
    """Render indicator PNGs once per process and return their URL paths.

    Theme images are cosmetic: when no location is writable the theme still
    applies, with Qt's default arrows and check marks.
    """

    global _ASSET_CACHE
    if _ASSET_CACHE is not None:
        return _ASSET_CACHE
    paths: dict[str, str] = {}
    for directory, created_here in _asset_directory_candidates():
        try:
            paths = _write_assets(directory)
        except OSError:
            if created_here:
                # Deliberately best effort: tidying away a rejected temporary
                # directory is not worth failing the theme for.
                shutil.rmtree(directory, ignore_errors=True)
            continue
        if created_here:
            # Deliberately best effort: a leftover temporary directory is not
            # worth a traceback while the interpreter shuts down.
            atexit.register(shutil.rmtree, directory, ignore_errors=True)
        break
    _ASSET_CACHE = paths
    return paths


def font_pixels(font: QFont) -> int:
    """The pixel size of ``font``, as it is drawn.

    Windows matches a font asked for in pixels as one in points, so there
    ``QFontInfo.pixelSize()`` is -1: the pixels are in its points.
    """

    info = QFontInfo(font)
    pixels = info.pixelSize()
    if pixels > 0:
        return pixels
    points = info.pointSizeF()
    if points > 0:
        return round(points * font.dpi() / 72)
    return font.pixelSize()


def text_pixels(app: QApplication | None = None) -> int:
    """The pixel size of ordinary text (13 without an application)."""

    app = app or QApplication.instance()
    if not isinstance(app, QGuiApplication):
        return MINIMUM_TEXT_PIXELS
    return max(MINIMUM_TEXT_PIXELS, font_pixels(app.font()))


def code_font() -> QFont:
    """The desktop's fixed-width font, no smaller than the text around it."""

    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    text = QApplication.font()
    if font_pixels(font) < font_pixels(text):
        if text.pointSizeF() > 0:
            font.setPointSizeF(text.pointSizeF())
        else:
            font.setPixelSize(text.pixelSize())
    return font


def _use_readable_text(app: QApplication) -> None:
    """Raise a desktop font that is too small for Chinese; keep its family."""

    font = app.font()
    pixels = font_pixels(font)
    if not 0 < pixels < MINIMUM_TEXT_PIXELS:
        return
    if font.pointSizeF() > 0:
        font.setPointSizeF(font.pointSizeF() * MINIMUM_TEXT_PIXELS / pixels)
    else:
        font.setPixelSize(MINIMUM_TEXT_PIXELS)
    app.setFont(font)


def build_theme_stylesheet() -> str:
    available = theme_asset_paths()
    base = text_pixels()
    sizes = {name: f"{round(base * share)}px" for name, share in TYPE_SCALE.items()}
    assets = {
        f"asset_{stem.replace('-', '_')}": available.get(stem, "")
        for stem in _INDICATOR_SPECS
    }
    return THEME_TEMPLATE.substitute(**PALETTE, **assets, **sizes).strip()


THEME_STYLESHEET = THEME_TEMPLATE.template
_PALETTE_ROLES = (
    QPalette.ColorRole.Window,
    QPalette.ColorRole.WindowText,
    QPalette.ColorRole.Base,
    QPalette.ColorRole.Text,
    QPalette.ColorRole.Button,
    QPalette.ColorRole.ButtonText,
    QPalette.ColorRole.PlaceholderText,
    QPalette.ColorRole.Highlight,
    QPalette.ColorRole.HighlightedText,
)


def configure_application_identity(app: QApplication) -> None:
    """Set stable metadata and the window icon without touching fonts or chrome."""

    app.setApplicationName("EasyQC")
    app.setOrganizationName("EasyQC")
    if isinstance(app, QGuiApplication):
        # Wayland desktops find the window's icon through easyqc.desktop.
        app.setDesktopFileName("easyqc")
    if isinstance(app, QGuiApplication) and app.windowIcon().isNull():
        from gui_qt.brand import application_icon

        app.setWindowIcon(application_icon())


def configure_combo_box_presentation(combo: QComboBox) -> None:
    """Give one combo a readable, platform-derived popup viewport."""

    if not isinstance(combo, QComboBox):
        raise TypeError("configure_combo_box_presentation requires QComboBox")
    count = combo.count()
    if count <= 0:
        return

    visible_items = (
        count
        if count < COMBO_POPUP_MIN_VISIBLE_ITEMS
        else min(count, COMBO_POPUP_MAX_VISIBLE_ITEMS)
    )
    combo.setMaxVisibleItems(visible_items)
    view = combo.view()
    row_height = max(
        (
            view.sizeHintForRow(index)
            for index in range(min(count, visible_items))
        ),
        default=-1,
    )
    row_height = max(
        row_height,
        view.fontMetrics().lineSpacing() + CONTROL_SPACING,
    )
    frame_width = view.style().pixelMetric(
        QStyle.PixelMetric.PM_DefaultFrameWidth,
        None,
        view,
    )
    view.setMinimumHeight(
        visible_items * row_height + 2 * max(0, frame_width)
    )

    text_width = max(
        view.fontMetrics().horizontalAdvance(combo.itemText(index))
        for index in range(count)
    )
    icon_width = max(
        (
            combo.iconSize().width()
            for index in range(count)
            if not combo.itemIcon(index).isNull()
        ),
        default=0,
    )
    scrollbar_width = (
        view.style().pixelMetric(
            QStyle.PixelMetric.PM_ScrollBarExtent,
            None,
            view,
        )
        if count > visible_items
        else 0
    )
    desired_width = (
        text_width
        + icon_width
        + scrollbar_width
        + 2 * CONTROL_SPACING
        + 2 * max(0, frame_width)
    )
    screen = combo.screen()
    if screen is not None:
        desired_width = min(
            desired_width,
            max(
                combo.width(),
                screen.availableGeometry().width() - 2 * CONTENT_MARGIN,
            ),
        )
    view.setMinimumWidth(max(combo.width(), desired_width))


class MessageLabel(QLabel):
    """A line for messages that takes no space while it has nothing to say."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setVisible(bool(text))

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        super().setText(text)
        self.setVisible(bool(text))


class _ComboBoxPresentationFilter(QObject):
    """Apply the shared popup policy to existing and future combo boxes."""

    _CONFIGURE_EVENTS = frozenset(
        {
            QEvent.Type.Polish,
            QEvent.Type.Show,
            QEvent.Type.FocusIn,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.KeyPress,
        }
    )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            isinstance(watched, QComboBox)
            and event.type() in self._CONFIGURE_EVENTS
        ):
            configure_combo_box_presentation(watched)
        return False


def _install_combo_box_presentation(app: QApplication) -> None:
    existing = getattr(app, "_easyqc_combo_box_presentation_filter", None)
    if not isinstance(existing, _ComboBoxPresentationFilter):
        existing = _ComboBoxPresentationFilter(app)
        app.installEventFilter(existing)
        setattr(app, "_easyqc_combo_box_presentation_filter", existing)
    for widget in app.allWidgets():
        if isinstance(widget, QComboBox):
            configure_combo_box_presentation(widget)


def light_palette() -> QPalette:
    """The colours of everything the stylesheet leaves to the palette."""

    role = QPalette.ColorRole
    palette = QPalette(QColor(PALETTE["canvas"]))
    for target, token in (
        (role.Window, "canvas"),
        (role.WindowText, "text"),
        (role.Base, "surface"),
        (role.AlternateBase, "surface_subtle"),
        (role.Text, "text"),
        (role.PlaceholderText, "text_tertiary"),
        (role.Button, "surface"),
        (role.ButtonText, "text"),
        (role.ToolTipBase, "surface"),
        (role.ToolTipText, "text"),
        (role.Highlight, "primary_soft_strong"),
        (role.HighlightedText, "text"),
        (role.Link, "primary"),
        (role.LinkVisited, "primary"),
        (role.Accent, "primary"),
    ):
        palette.setColor(target, QColor(PALETTE[token]))
    for target in (role.WindowText, role.Text, role.ButtonText, role.HighlightedText):
        palette.setColor(
            QPalette.ColorGroup.Disabled, target, QColor(PALETTE["text_disabled"])
        )
    return palette


def _use_light_colors(app: QApplication) -> None:
    """Keep the system's dark mode out of EasyQC.

    The colour scheme covers what the system draws (title bars, file dialogs)
    but some Linux desktops ignore the request, so the palette is set as well.
    Unchanged colours are not set again: that would repolish every widget.
    """

    hints = app.styleHints()
    if hints.colorScheme() != Qt.ColorScheme.Light:
        hints.setColorScheme(Qt.ColorScheme.Light)
    palette = light_palette()
    current = app.palette()
    if any(
        current.color(group, role) != palette.color(group, role)
        for group in (
            QPalette.ColorGroup.Active,
            QPalette.ColorGroup.Inactive,
            QPalette.ColorGroup.Disabled,
        )
        for role in _PALETTE_ROLES
    ):
        app.setPalette(palette)


def apply_easyqc_theme(app: QApplication) -> None:
    """Apply the focused EasyQC widget theme once per application."""

    _install_combo_box_presentation(app)
    _use_light_colors(app)
    _use_readable_text(app)
    theme = build_theme_stylesheet()
    managed_theme = (
        f"{_THEME_BLOCK_START}\n{theme}\n{_THEME_BLOCK_END}"
    )
    existing = app.styleSheet()
    previous = app.property("_easyqc_theme_stylesheet")
    managed_blocks = _THEME_BLOCK_PATTERN.findall(existing)
    if managed_blocks == [managed_theme]:
        if previous != theme:
            app.setProperty("_easyqc_theme_stylesheet", theme)
        return
    existing = _THEME_BLOCK_PATTERN.sub("", existing).strip()
    combined = f"{existing}\n{managed_theme}".strip()
    app.setStyleSheet(combined)
    app.setProperty("_easyqc_theme_stylesheet", theme)


def set_button_role(button: QAbstractButton, role: str = "secondary") -> None:
    """Assign one visual action role while retaining native button behavior."""

    if role not in {"primary", "secondary", "soft", "danger", "quiet", "tool"}:
        raise ValueError(f"Unsupported EasyQC button role: {role!r}")
    button.setProperty("role", role)
    button.setMinimumHeight(TOOL_HEIGHT if role == "tool" else CONTROL_HEIGHT)
    button.style().unpolish(button)
    button.style().polish(button)


def tool_icon(name: str, *, size: int = 16):
    """Return a toolbar glyph that follows the quiet tool-button palette."""

    from gui_qt.icons import glyph_icon

    return glyph_icon(
        name,
        PALETTE["text_secondary"],
        active_color=PALETTE["text"],
        disabled_color=PALETTE["text_disabled"],
        size=size,
    )


def set_tool_button(button: QAbstractButton, glyph: str | None = None) -> None:
    """Make a compact icon-and-label button for a toolbar row."""

    set_button_role(button, "tool")
    if glyph:
        button.setIcon(tool_icon(glyph))
        button.setIconSize(QSize(16, 16))


def repolish(widget) -> None:
    """Re-evaluate property selectors on a widget and all of its descendants."""

    style = widget.style()
    for current in (widget, *widget.findChildren(QWidget)):
        style.unpolish(current)
        style.polish(current)
        current.update()


def segmented_control(parent, buttons, *, object_name: str = "") -> QFrame:
    """Group exclusive choice buttons on one sunken track (macOS-style)."""

    track = QFrame(parent)
    track.setProperty("role", "segmented")
    if object_name:
        track.setObjectName(object_name)
    track.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    layout = QHBoxLayout(track)
    layout.setContentsMargins(2, 2, 2, 2)
    layout.setSpacing(2)
    for button in buttons:
        button.setParent(track)
        button.setCheckable(True)
        button.setMinimumHeight(TOOL_HEIGHT - 4)
        layout.addWidget(button)
    return track


def configure_data_grid(view, *, row_height: int = 30, header_height: int = 34) -> None:
    """Give a table view the shared data-grid look: row rules, left headers."""

    view.setProperty("dataGrid", "true")
    view.setShowGrid(False)
    view.setWordWrap(False)
    font = view.font()
    try:  # tabular figures keep digits in columns aligned (Qt 6.7+)
        font.setFeature(QFont.Tag("tnum"), 1)
    except (AttributeError, TypeError):
        pass
    else:
        view.setFont(font)
    horizontal = view.horizontalHeader()
    horizontal.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    horizontal.setHighlightSections(False)
    horizontal.setMinimumHeight(header_height)
    horizontal.setFixedHeight(header_height)
    vertical = view.verticalHeader()
    vertical.setDefaultAlignment(Qt.AlignRight | Qt.AlignVCenter)
    vertical.setHighlightSections(False)
    vertical.setDefaultSectionSize(row_height)
    vertical.setMinimumSectionSize(min(row_height, 22))
    for widget in (view, horizontal, vertical):
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def size_window_to_screen(
    window,
    *,
    width_ratio: float = 0.8,
    height_ratio: float = 0.85,
    max_width: int | None = None,
    min_width: int = 640,
    min_height: int = 480,
) -> None:
    """Resize a top-level window to a share of its screen and allow maximizing.

    Fixed sizes either overflow small laptop screens or waste large ones; the
    window may still be resized or maximized afterwards.
    """

    window.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
    window.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
    screen = window.screen() or QGuiApplication.primaryScreen()
    if screen is None:
        return
    available = screen.availableGeometry()
    width = int(available.width() * width_ratio)
    if max_width is not None:
        width = min(width, int(max_width))
    height = int(available.height() * height_ratio)
    window.resize(
        max(min(min_width, available.width()), width),
        max(min(min_height, available.height()), height),
    )


def set_label_tone(label, role: str, tone: str | None = None) -> None:
    """Assign a semantic label role/tone and repolish only when it changed."""

    changed = label.property("role") != role or label.property("tone") != tone
    if not changed:
        return
    label.setProperty("role", role)
    label.setProperty("tone", tone)
    label.style().unpolish(label)
    label.style().polish(label)


__all__ = [
    "MessageLabel",
    "code_font",
    "configure_data_grid",
    "repolish",
    "segmented_control",
    "set_tool_button",
    "tool_icon",
    "TOOL_HEIGHT",
    "size_window_to_screen",
    "COMBO_POPUP_MAX_VISIBLE_ITEMS",
    "COMBO_POPUP_MIN_VISIBLE_ITEMS",
    "CONTROL_HEIGHT",
    "CONTROL_SPACING",
    "CONTENT_MARGIN",
    "NAVIGATION_ROW_HEIGHT",
    "PALETTE",
    "SECTION_SPACING",
    "TABLE_PAGE_MARGINS",
    "DIALOG_MARGINS",
    "THEME_STYLESHEET",
    "apply_easyqc_theme",
    "build_theme_stylesheet",
    "configure_combo_box_presentation",
    "configure_application_identity",
    "set_button_role",
    "set_label_tone",
    "theme_asset_paths",
]
