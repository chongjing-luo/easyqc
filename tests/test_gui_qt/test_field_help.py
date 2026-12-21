"""Hover help with examples on input fields and buttons (Patterns R2-1)."""

from __future__ import annotations

import re

import pytest
from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QToolTip

from gui_qt.field_help import (
    FIELD_HELP_PROPERTY,
    field_help_text,
    help_html,
    install_field_help,
)
from gui_qt.i18n import MESSAGES
from tests.test_gui_qt.test_qt_product_shell import _window

_CJK = re.compile(r"[　-〿㐀-鿿＀-￯]")
HELP_KEYS = sorted(key for key in MESSAGES if key.startswith("help."))


def _shown(key: str, language: str = "zh_CN") -> str:
    """The help text as displayed (literal braces are doubled in the table)."""

    return MESSAGES[key][language].replace("{{", "{").replace("}}", "}")


def test_every_help_text_exists_in_both_languages_with_matching_examples() -> None:
    assert len(HELP_KEYS) >= 30
    for key in HELP_KEYS:
        chinese = MESSAGES[key]["zh_CN"]
        english = MESSAGES[key]["en"]
        assert chinese.strip() and english.strip(), key
        assert not _CJK.search(english), key
        if "例如" in chinese:
            assert re.search(r"e\.g\.|for example|such as", english, re.I), key


def _help_widgets(window):
    config = window.config_workspace
    importer = config.subjects_tab
    return {
        "import mode: folder": importer.folder_mode_button,
        "import mode: file": importer.file_mode_button,
        "import mode: text": importer.text_mode_button,
        "import path": importer.source_path_edit,
        "single column name": importer.single_column_name,
        "write mode": importer.write_mode_combo,
        "conflict handling": importer.conflict_policy_combo,
        "unmatched rows": importer.unmatched_combo,
        "folder pattern": importer.folder_pattern_edit,
        "constant name": config.constant_name,
        "constant value": config.constant_value,
        "module name": config.module_name,
        "module label": config.module_label,
        "rater": config.module_rater,
        "module filter": config.set_module_filter_button,
        "rating items": config.score_section_label,
        "add tag": config.tag_editor.add_button,
        "save as template": config.save_module_template_button,
        "start QC": config.module_start_buttons["AnatQC"],
        "find easyqcid": window.table_workspace.find_edit,
    }


def test_main_inputs_and_buttons_carry_help(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    for name, widget in _help_widgets(window).items():
        key = widget.property(FIELD_HELP_PROPERTY)
        assert key in MESSAGES, name
        assert field_help_text(widget, window.language).endswith(_shown(key)), name


def test_help_keeps_the_fields_own_value_and_follows_the_language(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    config = window.config_workspace
    config._refresh_modules("AnatQC")
    name_edit = config.module_name
    assert name_edit.text() == "AnatQC"
    text = field_help_text(name_edit, window.language)
    assert text.startswith("AnatQC\n\n")
    assert "例如 T1_QC" in text

    window.language.set_language("en")
    english = field_help_text(name_edit, window.language)
    assert english.startswith("AnatQC\n\n")
    assert "For example T1_QC" in english
    for name, widget in _help_widgets(window).items():
        assert not _CJK.search(
            field_help_text(widget, window.language).replace(widget.toolTip(), "")
        ), name


def test_hovering_shows_the_help(qtbot) -> None:
    edit = QLineEdit()
    qtbot.addWidget(edit)
    edit.show()
    install_field_help(edit, "help.constant.name")
    event = QHelpEvent(QEvent.Type.ToolTip, QPoint(5, 5), edit.mapToGlobal(QPoint(5, 5)))
    QApplication.sendEvent(edit, event)
    assert event.isAccepted()
    # Shown as rich text, so a long explanation wraps into a paragraph.
    assert QToolTip.text() == help_html(_shown("help.constant.name"))
    assert QToolTip.text().startswith("<qt>")
    QToolTip.hideText()


def test_unknown_help_key_fails_when_installed(qtbot) -> None:
    edit = QLineEdit()
    qtbot.addWidget(edit)
    with pytest.raises(KeyError):
        install_field_help(edit, "help.no_such_field")
