"""调试窗口里的“软件版本（可选）”：第一次填写，以后选择，随模块保存和导出。"""

from __future__ import annotations

import json

import pytest

from core.template_service import TemplateService
from gui_qt.command_debug_dialog import NEW_GROUP, QtCommandDebugDialog
from gui_qt.i18n import LanguageController
from gui_qt.module_command_editor import ModuleCommandGroupsEditor
from gui_qt.software_versions import SoftwareVersionSelector
from models.qcmodule import QCModule, SoftwareVersion, normalize_module_commands
from tests.test_gui_qt.test_qt_project_config_workspace import _workspace

FSLEYES = SoftwareVersion("FSLeyes", "1.13.0")
FREESURFER = SoftwareVersion("FreeSurfer", "7.4.1")


def _language(tmp_path, language="zh_CN") -> LanguageController:
    from PySide6.QtCore import QSettings

    return LanguageController(
        settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), language=language
    )


def _items(selector) -> dict[str, bool]:
    selector.fill_menu()
    return {a.text(): a.isChecked() for a in selector.menu.actions() if a.isCheckable()}


def _toggle(selector, text) -> None:
    selector.fill_menu()
    next(a for a in selector.menu.actions() if a.text() == text).trigger()


def _enter(selector, name, version) -> bool:
    dialog = selector.open_dialog()
    dialog.name_edit.setCurrentText(name)
    dialog.version_edit.setText(version)
    return dialog.add()


def test_entered_once_then_chosen_from_the_list(qtbot, tmp_path):
    library = TemplateService(tmp_path)
    selector = SoftwareVersionSelector(_language(tmp_path), library)
    qtbot.addWidget(selector)
    changes = []
    selector.changed.connect(lambda: changes.append(selector.selected()))
    assert selector.button.text() == "未填写" and _items(selector) == {}

    assert not _enter(selector, "FSLeyes", " ")
    assert "都要填写" in selector.dialog.error_label.text() and changes == []
    assert _enter(selector, "FSLeyes", "1.13.0")
    assert selector.dialog is None and selector.button.text() == "FSLeyes 1.13.0"
    assert library.software_versions() == (FSLEYES,)

    # Another command, in any project: chosen without typing; several can be.
    other = SoftwareVersionSelector(_language(tmp_path), TemplateService(tmp_path))
    qtbot.addWidget(other)
    assert _items(other) == {"FSLeyes 1.13.0": False}
    _toggle(other, "FSLeyes 1.13.0")
    assert _enter(other, "FreeSurfer", "7.4.1")
    assert other.selected() == (FSLEYES, FREESURFER)
    assert other.button.text() == "FSLeyes 1.13.0、FreeSurfer 7.4.1"
    _toggle(other, "FSLeyes 1.13.0")
    assert other.selected() == (FREESURFER,)

    # Off the list, but still what this command states.
    dialog = other.open_dialog()
    for row in range(dialog.list.count()):
        if dialog.list.item(row).text() == "FreeSurfer 7.4.1":
            dialog.list.setCurrentRow(row)
    assert dialog.remove()
    dialog.reject()
    assert library.software_versions() == (FSLEYES,)
    assert _items(other) == {"FreeSurfer 7.4.1": True, "FSLeyes 1.13.0": False}


def test_a_broken_list_file_is_said_in_the_menu(qtbot, tmp_path):
    (tmp_path / "software_versions.json").write_text("{", encoding="utf-8")
    selector = SoftwareVersionSelector(_language(tmp_path), TemplateService(tmp_path))
    qtbot.addWidget(selector)
    selector.fill_menu()
    assert "software_versions.json" in selector.menu.actions()[0].text()


def test_each_group_keeps_its_own_versions_and_nothing_is_required(qtbot, tmp_path):
    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.set_software_library(TemplateService(tmp_path))
    editor.set_module(QCModule.from_legacy_dict({
        "name": "M", "commands": {
            "1": {"code": "fsleyes a", "interper": "direct", "software": [FSLEYES.to_dict()]},
            "2": {"code": "xdg-open b", "interper": "direct"},
        },
    }))
    assert editor.group_software() == ((FSLEYES,), ())
    assert editor.cards[0].software_label.text() == "软件版本：FSLeyes 1.13.0"
    assert editor.cards[1].software_label.isHidden()

    dialog = editor.open_debug(editor.cards[0])
    selector = dialog.software_selector
    assert selector.selected() == (FSLEYES,) and not dialog.is_dirty()
    dialog.focus_group(id(editor.cards[1]))
    assert selector.selected() == () and not dialog.is_dirty()
    assert _enter(selector, "FreeSurfer", "7.4.1")
    assert dialog.is_dirty()
    dialog.focus_group("__all__")
    assert selector.isHidden()
    assert "# 软件版本：FreeSurfer 7.4.1" in dialog.all_view.toPlainText()
    dialog.ensure_new_group()
    assert dialog.current_key() == NEW_GROUP
    dialog.code_edit.setPlainText("freeview c")
    dialog.apply()
    assert [group[0] for group in editor.groups()] == ["fsleyes a", "xdg-open b", "freeview c"]
    assert editor.group_software() == ((FSLEYES,), (FREESURFER,), ())

    # Order and removal move the versions with their command.
    editor._move_card(editor.cards[1], -1)
    payload = editor.command_groups_payload()
    assert [group.software for group in payload.values()] == [(FREESURFER,), (FSLEYES,), ()]


def test_saved_with_the_module_exported_and_counted_as_an_edit(qtbot, tmp_path):
    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.add_module("FuncQC", "功能质控")
    saved = workspace.save_module_commands(
        "FuncQC", (("fsleyes {easyqcid}", "direct"),), software=((FSLEYES,),)
    )
    assert saved.software == (FSLEYES,)
    workspace._refresh_modules("FuncQC")
    editor = workspace.command_editor
    assert editor.group_software() == ((FSLEYES,),) and not workspace.has_unsaved_module_edits()
    editor.cards[0].set_values(*editor.cards[0].values(), (FREESURFER,))
    assert workspace.has_unsaved_module_edits()
    path = tmp_path / "module.json"
    config.export_module("FuncQC", path)
    assert json.loads(path.read_text(encoding="utf-8"))["software"] == [FSLEYES.to_dict()]


@pytest.mark.parametrize("language", ["zh_CN", "en"])
def test_the_debugger_saves_and_runs_with_the_choice(qtbot, tmp_path, language):
    saved = []
    dialog = QtCommandDebugDialog(
        _language(tmp_path, language), groups=[(1, "echo a", "direct"), (2, "echo b", "direct")],
        source=None, software={2: (FSLEYES,)}, software_library=TemplateService(tmp_path),
        save=lambda groups, software: saved.append((groups, software)),
    )
    qtbot.addWidget(dialog)
    dialog.focus_group(1)
    assert _enter(dialog.software_selector, "FreeSurfer", "7.4.1")
    module = dialog._module_for("__all__")
    normalize_module_commands(module)
    assert [group.software for group in module.commands.values()] == [(FREESURFER,), (FSLEYES,)]
    assert dialog.save_to_module() and not dialog.is_dirty()
    assert saved == [((("echo a", "direct"), ("echo b", "direct")), ((FREESURFER,), (FSLEYES,)))]
    dialog.set_saved_groups([("echo a", "direct"), ("echo b", "direct")], [(), (FSLEYES,)])
    assert dialog.group_software() == {1: (), 2: (FSLEYES,)}
    dialog.discard()
