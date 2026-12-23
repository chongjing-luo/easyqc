"""调试窗口里的“软件版本（可选）”：第一次填写，以后选择，随模块保存和导出。"""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import Qt

from core.app_services import build_app_services
from core.template_service import TemplateService
from gui_qt.application import build_product_window
from gui_qt.command_debug_dialog import NEW_GROUP, QtCommandDebugDialog
from gui_qt.i18n import LanguageController
from gui_qt.module_command_editor import ModuleCommandGroupsEditor
from gui_qt.software_versions import SoftwareVersionSelector, this_system
from models.qcmodule import QCModule, SoftwareVersion, normalize_module_commands
from tests.test_gui_qt.test_qt_product_shell import _add_project, _module_payload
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


def _enter(selector, name, version, system="") -> bool:
    dialog = selector.open_dialog()
    dialog.name_edit.setCurrentText(name)
    dialog.version_edit.setCurrentText(version)
    dialog.system_edit.setCurrentText(system)
    return dialog.add()


def _choices(combo) -> list[str]:
    return [combo.itemText(row) for row in range(combo.count())]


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


def test_program_version_and_system_are_offered_from_what_was_used(qtbot, tmp_path):
    library = TemplateService(tmp_path)
    mac = SoftwareVersion("FSLeyes", "1.12.0", "macOS Sonoma (14.5)")
    library.add_software_versions((FSLEYES, mac, FREESURFER))
    selector = SoftwareVersionSelector(_language(tmp_path), library)
    qtbot.addWidget(selector)
    selector.set_selected((FSLEYES,))
    dialog = selector.open_dialog()
    # Nothing is filled in; the system of this computer comes with its button.
    fields = (dialog.name_edit, dialog.version_edit, dialog.system_edit)
    assert [field.currentText() for field in fields] == ["", "", ""]
    assert _choices(dialog.name_edit) == ["FreeSurfer", "FSLeyes"]
    assert _choices(dialog.version_edit) == []
    assert _choices(dialog.system_edit) == ["macOS Sonoma (14.5)"]
    dialog.system_edit.setCurrentText("typed by hand")
    qtbot.mouseClick(dialog.system_button, Qt.MouseButton.LeftButton)
    assert dialog.system_edit.currentText() == this_system() != ""
    assert dialog.isVisible() and selector.selected() == (FSLEYES,)  # nothing added yet
    # The versions offered are those of the program; what is typed stays.
    dialog.version_edit.setCurrentText("1.13.0")
    dialog.name_edit.setCurrentText("fsleyes")
    assert _choices(dialog.version_edit) == ["1.12.0", "1.13.0"]
    assert dialog.version_edit.currentText() == "1.13.0"
    assert dialog.add()

    # Entered with its system it replaces the bare entry, here and in the list.
    (chosen,) = selector.selected()
    assert chosen == SoftwareVersion("fsleyes", "1.13.0", this_system())
    assert selector.button.toolTip() == f"fsleyes 1.13.0 on {this_system()}"
    assert library.software_versions() == (FREESURFER, mac, chosen)


def _double_click(qtbot, dialog, text) -> None:
    (row,) = dialog.list.findItems(text, Qt.MatchFlag.MatchExactly)
    spot = dialog.list.visualItemRect(row).center()
    qtbot.mouseClick(dialog.list.viewport(), Qt.MouseButton.LeftButton, pos=spot)
    qtbot.mouseDClick(dialog.list.viewport(), Qt.MouseButton.LeftButton, pos=spot)


def test_double_click_corrects_the_list_and_no_command(qtbot, tmp_path):
    library = TemplateService(tmp_path)
    library.add_software_versions((FSLEYES, FREESURFER))
    selector = SoftwareVersionSelector(_language(tmp_path), library)
    qtbot.addWidget(selector)
    selector.set_selected((FSLEYES,))
    changes = []
    selector.changed.connect(lambda: changes.append(1))
    dialog = selector.open_dialog()
    fields = (dialog.name_edit, dialog.version_edit, dialog.system_edit)

    _double_click(qtbot, dialog, "FSLeyes 1.13.0")
    assert [field.currentText() for field in fields] == ["FSLeyes", "1.13.0", ""]
    assert dialog.add_button.text() == "保存修改" and dialog.cancel_button.isVisible()
    assert "FSLeyes 1.13.0" in dialog.edit_label.text()
    assert not dialog.remove_button.isEnabled()
    qtbot.mouseClick(dialog.cancel_button, Qt.MouseButton.LeftButton)
    assert [field.currentText() for field in fields] == ["", "", ""]
    assert dialog.add_button.text() == "添加并选用" and dialog.cancel_button.isHidden()
    assert library.software_versions() == (FREESURFER, FSLEYES)

    _double_click(qtbot, dialog, "FSLeyes 1.13.0")
    dialog.version_edit.setCurrentText("")
    qtbot.mouseClick(dialog.add_button, Qt.MouseButton.LeftButton)
    assert "都要填写" in dialog.error_label.text() and dialog.cancel_button.isVisible()
    dialog.version_edit.setCurrentText("1.14.0")
    qtbot.mouseClick(dialog.add_button, Qt.MouseButton.LeftButton)
    corrected = SoftwareVersion("FSLeyes", "1.14.0")
    assert library.software_versions() == (FREESURFER, corrected)
    assert dialog.isVisible() and dialog.cancel_button.isHidden()
    assert dialog.list.currentItem().text() == "FSLeyes 1.14.0"

    # The command still states what was chosen for it.
    assert selector.selected() == (FSLEYES,) and changes == []
    assert _items(selector) == {
        "FreeSurfer 7.4.1": False, "FSLeyes 1.13.0": True, "FSLeyes 1.14.0": False,
    }


def test_the_versions_of_an_opened_project_are_remembered(qtbot, tmp_path, monkeypatch):
    """A module from elsewhere names versions nobody typed on this computer."""

    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "ALPHA")
    services.configuration_service.save_module(
        _module_payload() | {"software": [FSLEYES.to_dict()]}, original_name="AnatQC"
    )
    library = services.template_service
    assert library.software_versions() == ()
    window = build_product_window(services)
    qtbot.addWidget(window)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)
    assert library.software_versions() == (FSLEYES,)

    # The list is a convenience: the project opens without it as well.
    logged = []
    monkeypatch.setattr("gui_qt.main_window.log_warning", lambda text, *_: logged.append(text))
    library.software_path.write_text("{", encoding="utf-8")
    assert window.load_project("ALPHA")
    qtbot.waitUntil(lambda: bool(logged), timeout=5000)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)
    assert "software_versions.json" in logged[0]
    assert window.current_context.project_name == "ALPHA" and window.shell_error_label.isHidden()
    assert library.software_path.read_text(encoding="utf-8") == "{"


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
