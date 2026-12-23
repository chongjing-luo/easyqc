from __future__ import annotations

import json

import pandas as pd
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QMessageBox

from core.custom_functions import custom_function_registry
from core.template_service import TemplateService
from gui_qt.custom_function_panel import CATEGORY_ORDER, STARTER_KEYS, CustomFunctionPanel
from gui_qt.derived_column_dialog import DerivedColumnDialog
from gui_qt.formula_editor import FormulaEditorWidget
from gui_qt.i18n import LanguageController
from models.formula_function import FORMULA_FUNCTION_CATALOG
from tests.test_gui_qt.table_text import cell, cols, header


SITE = '''def SITE(text):
    """从 easyqcid 开头取站点字母"""
    m = re.match(r"^([A-Z]+)", text)
    if m is None:
        raise ValueError("没有站点字母")
    return m.group(1)
'''


@pytest.fixture(autouse=True)
def _clean_registry():
    custom_function_registry.clear()
    yield
    custom_function_registry.clear()


def _panel(qtbot, tmp_path, language="zh_CN"):
    settings = QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat)
    lang = LanguageController(settings=settings, language=language)
    templates = TemplateService(tmp_path / "install")
    panel = CustomFunctionPanel(templates, lang)
    qtbot.addWidget(panel)
    panel.resize(900, 700)
    panel.show()
    return panel, templates, lang


def _visible_sections(panel):
    return [
        category
        for category, label in panel._section_labels.items()
        if not label.isHidden()
    ]


def test_library_lists_builtin_cards_and_filters(qtbot, tmp_path):
    panel, _templates, _lang = _panel(qtbot, tmp_path)
    builtin = {key[1] for key in panel.cards if key[0] == "builtin"}
    assert builtin == {spec.name for spec in FORMULA_FUNCTION_CATALOG}
    assert panel.expanded_key is None
    assert _visible_sections(panel) == list(CATEGORY_ORDER)
    assert panel._section_labels["custom"].text() == "自定义 · 0"
    value = panel.cards[("builtin", "VALUE")]
    assert value.name_label.text() == "VALUE"
    assert value.kind_badge.text() == "内置"
    assert value.mode_badge.isHidden()
    assert value.signature_label.text() == "VALUE(value)"
    assert value.summary_label.text() == "使用固定小数点规则将文本转换为数值。"

    panel.search_edit.setText("regex")
    shown = panel.visible_function_names()
    assert shown and set(shown) == {name for name in builtin if name.startswith("REGEX")}
    panel.search_edit.setText("没有这个函数")
    assert panel.visible_function_names() == ()
    assert not panel.no_match_label.isHidden()
    panel.search_edit.clear()
    panel.category_combo.setCurrentIndex(panel.category_combo.findData("path"))
    assert set(panel.visible_function_names()) == {
        spec.name for spec in FORMULA_FUNCTION_CATALOG if spec.category == "path"
    }
    assert _visible_sections(panel) == ["path"]


def test_builtin_card_only_edits_the_note(qtbot, tmp_path):
    panel, templates, _lang = _panel(qtbot, tmp_path)
    card = panel.cards[("builtin", "VALUE")]
    with qtbot.waitSignal(card.editRequested):
        qtbot.mouseClick(card.edit_button, Qt.LeftButton)
    assert panel.expanded_key == ("builtin", "VALUE")
    assert card.property("expanded") == "true"
    assert panel.builtin_editor.parent() is card
    assert panel.custom_editor.isHidden()
    assert panel.builtin_example.text() == "示例：VALUE([raw])"
    assert "只能修改备注" in panel.builtin_locked.text()
    assert card.edit_button.text() == "收起"

    panel.builtin_note_edit.setPlainText("raw 列有逗号小数时先用 REPLACE")
    with qtbot.waitSignal(panel.functionsChanged):
        assert panel.save_note()
    assert templates.builtin_function_notes() == {"VALUE": "raw 列有逗号小数时先用 REPLACE"}
    assert custom_function_registry.builtin_note("VALUE") == "raw 列有逗号小数时先用 REPLACE"
    assert panel.expanded_key is None
    card = panel.cards[("builtin", "VALUE")]
    assert card.summary_label.text().endswith("\n备注：raw 列有逗号小数时先用 REPLACE")
    panel.search_edit.setText("逗号")
    assert panel.visible_function_names() == ("VALUE",)
    panel.search_edit.clear()

    panel.expand(("builtin", "VALUE"))
    assert panel.builtin_note_edit.toPlainText() == "raw 列有逗号小数时先用 REPLACE"
    assert panel.clear_note()
    assert templates.builtin_function_notes() == {}
    assert custom_function_registry.builtin_note("VALUE") == ""


def test_only_one_card_is_open_and_editors_move(qtbot, tmp_path):
    panel, templates, _lang = _panel(qtbot, tmp_path)
    templates.save_custom_function(SITE, note="站点字母")
    panel.refresh()
    panel.expand(("builtin", "LEN"))
    panel.expand(("custom", "SITE"))
    assert panel.cards[("builtin", "LEN")].property("expanded") == "false"
    assert panel.cards[("builtin", "LEN")].edit_button.text() == "编辑"
    assert panel.custom_editor.parent() is panel.cards[("custom", "SITE")]
    assert panel.builtin_editor.isHidden()
    assert panel.cards[("custom", "SITE")].summary_label.isHidden()
    panel.collapse()
    assert panel.expanded_key is None
    assert panel.custom_editor.isHidden()
    assert panel.cards[("custom", "SITE")].summary_label.text() == "站点字母"
    # The open card stays visible even when the search no longer matches it.
    panel.expand(("custom", "SITE"))
    panel.search_edit.setText("LEN")
    assert "SITE" in panel.visible_function_names()


def test_new_function_from_example_saves_name_note_and_code(qtbot, tmp_path):
    panel, templates, _lang = _panel(qtbot, tmp_path)
    assert panel.new_button.text() == "新建函数 ▾"
    assert len(panel.new_menu.actions()) == len(STARTER_KEYS)
    panel.new_menu.actions()[STARTER_KEYS.index("tonumber")].trigger()
    assert panel.expanded_key == ("new", "")
    card = panel.cards[("new", "")]
    assert card.kind_badge.text() == "未保存"
    assert panel.name_edit.text() == "TONUMBER"
    assert panel.note_edit.toPlainText().startswith("Turn text with units into a number")
    assert panel.delete_button.isHidden()
    assert panel.status_label.text() == "公式中写作 TONUMBER(text) · 逐行"
    panel.trial_edit.setText('"0.35mm"')
    assert panel.run_trial()
    assert panel.trial_result.text() == 'TONUMBER("0.35mm") → 0.35'
    panel.trial_edit.setText('"abc"')
    assert not panel.run_trial()
    assert "ValueError: no number" in panel.trial_result.text()

    with qtbot.waitSignal(panel.functionsChanged):
        qtbot.mouseClick(panel.save_button, Qt.LeftButton)
    (entry,) = templates.custom_function_entries()
    assert (entry.name, entry.mode) == ("TONUMBER", "row")
    assert entry.note.startswith("Turn text with units into a number")
    assert custom_function_registry.get("TONUMBER").summary == entry.note
    assert ("new", "") not in panel.cards
    assert panel.expanded_key == ("custom", "TONUMBER")
    assert panel.notice_label.text() == "已保存 TONUMBER，所有项目的高级公式都可以使用"
    assert panel._section_labels["custom"].text() == "自定义 · 1"


def test_cancelled_new_card_disappears(qtbot, tmp_path):
    panel, templates, _lang = _panel(qtbot, tmp_path)
    panel.new_function("blank_row")
    assert ("new", "") in panel.cards
    panel.cancel_button.click()
    assert ("new", "") not in panel.cards
    assert templates.custom_function_entries() == ()


def test_name_field_and_def_stay_in_sync(qtbot, tmp_path):
    panel, templates, _lang = _panel(qtbot, tmp_path)
    panel.new_function("blank_row")
    qtbot.keyClicks(panel.name_edit, "x")  # appended to MYFUNC
    assert panel.name_edit.text() == "MYFUNCX"
    assert panel.code_edit.toPlainText().startswith("def MYFUNCX(text):")
    panel.name_edit.clear()
    qtbot.keyClicks(panel.name_edit, "site")
    assert panel.name_edit.text() == "SITE"
    assert panel.code_edit.toPlainText().startswith("def SITE(text):")
    assert panel.cards[("new", "")].signature_label.text() == "SITE(text)"

    panel.code_edit.setPlainText(SITE.replace("def SITE", "def SITE_CODE"))
    assert panel.name_edit.text() == "SITE_CODE"
    assert panel.save_current()

    # Renaming a saved function through the name field.
    panel.name_edit.selectAll()
    qtbot.keyClicks(panel.name_edit, "site2")
    assert panel.code_edit.toPlainText().startswith("def SITE2(text):")
    assert panel.save_current()
    assert custom_function_registry.names() == {"SITE2"}
    assert [e.name for e in templates.custom_function_entries()] == ["SITE2"]

    # A def the name field cannot follow is reported instead of saved.
    panel.name_edit.setText("OTHER")
    assert "不一致" in panel.status_label.text()
    assert panel.status_label.property("role") == "error"
    assert not panel.save_current()
    assert "不一致" in panel.error_label.text()
    panel.code_edit.setPlainText("def lower_only(x):\n    return x")
    assert "没有找到函数" in panel.status_label.text()


def test_column_function_trial_uses_lists_as_columns(qtbot, tmp_path):
    panel, _templates, _lang = _panel(qtbot, tmp_path)
    panel.new_function("zscore_by")
    assert panel.column_check.isChecked()
    assert panel.cards[("new", "")].mode_badge.text() == "整列"
    panel.trial_edit.setText('[1.0, 3.0, 5.0, 7.0], ["a", "a", "b", "b"]')
    assert panel.run_trial()
    assert panel.trial_result.text().endswith("→ [-0.7071067811865475, 0.7071067811865475, -0.7071067811865475, 0.7071067811865475]")
    panel.trial_edit.setText("[1, 2")
    assert not panel.run_trial()
    assert "参数写法不对" in panel.trial_result.text()
    panel.column_check.setChecked(False)
    assert panel.cards[("new", "")].mode_badge.text() == "逐行"
    panel.column_check.setChecked(True)
    assert panel.save_current()
    assert custom_function_registry.get("ZSCORE_BY").mode == "column"


def test_broken_stored_function_is_marked_and_delete_import_export(qtbot, tmp_path, monkeypatch):
    install = tmp_path / "install"
    install.mkdir()
    (install / "custom_functions.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "functions": [
                    {"name": "GOOD", "mode": "row", "source": "def GOOD(x):\n    return x", "note": "原样返回"},
                    {"name": "BROKEN", "mode": "row", "source": "import nope_module\ndef BROKEN(x):\n    return x"},
                ],
            }
        ),
        encoding="utf-8",
    )
    panel, templates, _lang = _panel(qtbot, tmp_path)
    assert [key[1] for key in panel.cards if key[0] == "custom"] == ["GOOD", "BROKEN"]
    broken = panel.cards[("custom", "BROKEN")]
    assert not broken.warning_badge.isHidden()
    assert "ModuleNotFoundError" in broken.summary_label.text()
    assert panel.cards[("custom", "GOOD")].warning_badge.isHidden()
    assert panel.cards[("custom", "GOOD")].summary_label.text() == "原样返回"
    panel.expand(("custom", "BROKEN"))
    assert "ModuleNotFoundError" in panel.error_label.text()
    assert not panel.delete_button.isHidden()

    exported = templates.export_custom_functions(tmp_path / "share.json", ("GOOD",))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    qtbot.mouseClick(panel.delete_button, Qt.LeftButton)
    assert [e.name for e in templates.custom_function_entries()] == ["GOOD"]
    assert panel.delete_function("GOOD")
    assert templates.custom_function_entries() == ()
    assert not any(key[0] == "custom" for key in panel.cards)

    imported, skipped = panel.import_file(exported, replace=False)
    assert imported == ("GOOD",) and skipped == ()
    assert custom_function_registry.names() == {"GOOD"}
    assert ("custom", "GOOD") in panel.cards


def test_refresh_by_name_opens_that_card(qtbot, tmp_path):
    panel, templates, _lang = _panel(qtbot, tmp_path)
    templates.save_custom_function(SITE)
    panel.refresh("SITE")
    assert panel.expanded_key == ("custom", "SITE")
    panel.refresh("value")
    assert panel.expanded_key == ("builtin", "VALUE")


def test_english_texts(qtbot, tmp_path):
    panel, templates, lang = _panel(qtbot, tmp_path, language="en")
    templates.set_builtin_function_note("VALUE", "备注保持原文")
    panel.refresh()
    assert panel.new_button.text() == "New function ▾"
    assert panel.category_combo.itemText(0) == "All categories"
    assert panel._section_labels["control"].text().startswith("Conditions and blanks · ")
    assert panel.cards[("builtin", "VALUE")].summary_label.text() == (
        "Convert text to a number using locale-stable decimal syntax.\nNote: 备注保持原文"
    )
    panel.new_function("blank_row")
    assert panel.column_check.text() == "Whole-column function"
    assert panel.status_label.text() == "Use in formulas as MYFUNC(text) · per row"
    assert panel.cards[("new", "")].kind_badge.text() == "Unsaved"
    lang.set_language("zh_CN")
    assert panel.new_button.text() == "新建函数 ▾"
    assert panel.status_label.text() == "公式中写作 MYFUNC(text) · 逐行"
    assert panel.cards[("builtin", "VALUE")].summary_label.text() == "使用固定小数点规则将文本转换为数值。\n备注：备注保持原文"


def test_formula_editor_and_new_column_dialog_use_custom_functions(qtbot, tmp_path):
    templates = TemplateService(tmp_path / "install")
    templates.save_custom_function(SITE)
    templates.set_builtin_function_note("UPPER", "统一站点大小写")
    templates.activate_custom_functions()
    frame = pd.DataFrame({"easyqcid": ["ABC1", "XY2", "007"], "fd": [0.1, 0.2, 0.3]})

    editor = FormulaEditorWidget(frame)
    qtbot.addWidget(editor)
    index = editor.function_combo.findData("SITE")
    assert index == editor.function_combo.count() - 1
    assert editor.function_combo.itemText(index) == "SITE（自定义）"
    editor.function_combo.setCurrentIndex(index)
    assert editor.function_signature.text() == "SITE(text)"
    assert editor.function_description.text() == "从 easyqcid 开头取站点字母"
    assert editor.function_note.text() == ""
    editor.function_combo.setCurrentIndex(editor.function_combo.findData("UPPER"))
    assert editor.function_note.text() == "备注：统一站点大小写"

    dialog = DerivedColumnDialog(frame, lambda request, overwrite=False: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("site")
    dialog.editor.set_formula('IFERROR(SITE([easyqcid]), "未知")')
    assert dialog.preview()
    # The preview is computed in the background: wait for its rows.
    qtbot.waitUntil(lambda: not dialog.preview_controller.busy, timeout=5000)
    column = [
        header(dialog.preview_table, i)
        for i in range(cols(dialog.preview_table))
    ].index("site")
    assert [cell(dialog.preview_table, r, column) for r in range(3)] == ["ABC", "XY", "未知"]


def _builtin_key(panel):
    return next(key for key in panel.cards if key[0] == "builtin")


def test_unsaved_code_is_not_lost_when_another_card_is_opened(qtbot, tmp_path, monkeypatch):
    panel, templates, _lang = _panel(qtbot, tmp_path)
    templates.save_custom_function(SITE)
    panel.refresh()
    answers = []
    monkeypatch.setattr(panel, "_ask_unsaved", lambda: answers.pop(0))

    panel.expand(("custom", "SITE"))
    assert not panel.has_unsaved_changes()
    edited = SITE.replace('return m.group(1)', 'return m.group(1).lower()')
    panel.code_edit.setPlainText(edited)
    assert panel.has_unsaved_changes()

    # Keep editing: nothing changes.
    answers.append("cancel")
    panel._toggle(_builtin_key(panel))
    assert panel.expanded_key == ("custom", "SITE")
    assert "lower()" in panel.code_edit.toPlainText()

    # Reopening Settings re-reads the library but keeps the edit.
    panel.refresh()
    assert panel.expanded_key == ("custom", "SITE")
    assert "lower()" in panel.code_edit.toPlainText()

    # Save, then the other card opens.
    answers.append("save")
    panel._toggle(_builtin_key(panel))
    assert panel.expanded_key == _builtin_key(panel)
    assert "lower()" in templates.custom_function_entries()[0].source
    assert answers == []


def test_discarding_unsaved_edits_and_new_cards(qtbot, tmp_path, monkeypatch):
    panel, templates, _lang = _panel(qtbot, tmp_path)
    templates.save_custom_function(SITE)
    panel.refresh()
    asked = []

    def answer():
        asked.append(panel.expanded_key)
        return "discard"

    monkeypatch.setattr(panel, "_ask_unsaved", answer)

    # An untouched card never asks.
    panel._toggle(("custom", "SITE"))
    panel._toggle(_builtin_key(panel))
    assert asked == []

    panel.expand(("custom", "SITE"))
    panel.note_edit.setPlainText("新的备注")
    panel._toggle(("custom", "SITE"))  # collapse the edited card
    assert asked == [("custom", "SITE")]
    assert panel.expanded_key is None
    assert templates.custom_function_entries()[0].note == ""

    # A new card left as it started is dropped silently; an edited one asks.
    panel.new_function("blank_row")
    panel.new_function("tonumber")
    assert len(asked) == 1
    panel.code_edit.setPlainText(panel.code_edit.toPlainText() + "\n# draft\n")
    panel.new_function("blank_row")
    assert asked[-1] == ("new", "")
    assert "# draft" not in panel.code_edit.toPlainText()


def test_unsaved_builtin_note_asks_before_leaving(qtbot, tmp_path, monkeypatch):
    panel, templates, _lang = _panel(qtbot, tmp_path)
    monkeypatch.setattr(panel, "_ask_unsaved", lambda: "save")
    key = ("builtin", "LEN")
    panel.expand(key)
    panel.builtin_note_edit.setPlainText("数字符")
    assert panel.has_unsaved_changes()
    assert panel.confirm_leave()
    assert templates.builtin_function_notes() == {"LEN": "数字符"}
    assert not panel.has_unsaved_changes()


def test_unsaved_dialog_buttons_are_localized(qtbot, tmp_path, monkeypatch):
    panel, templates, _lang = _panel(qtbot, tmp_path)
    templates.save_custom_function(SITE)
    panel.refresh(("custom", "SITE"))
    seen = {}

    def fake_exec(box):
        seen["text"] = box.text()
        seen["buttons"] = sorted(button.text() for button in box.buttons())
        return QMessageBox.StandardButton.Cancel

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    panel.code_edit.setPlainText(SITE + "\n# x\n")
    assert panel._ask_unsaved() == "cancel"
    assert seen["text"] == "SITE 的修改还没有保存。要保存吗？"
    assert seen["buttons"] == sorted(["保存", "不保存", "继续编辑"])
