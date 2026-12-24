"""Actual Qt layout and editing-state regressions for command cards."""
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from core.code_executor import default_command_mode
from gui_qt.i18n import LanguageController
from gui_qt.module_command_editor import ModuleCommandGroupsEditor
from gui_qt.theme import apply_easyqc_theme
from models.qcmodule import QCModule


def make_editor(qtbot, tmp_path, language="zh_CN", width=768):
    controller = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
        language=language,
    )
    apply_easyqc_theme(QApplication.instance())
    editor = ModuleCommandGroupsEditor(controller)
    qtbot.addWidget(editor)
    editor.set_groups([
        ('freeview -v "${data_dir}/${easyqcid}/mri/T1.mgz"', "direct"),
        ('TEMP_SCENE="${data_dir}/${easyqcid}/qc.scene"\n'
         'sed "s/template/${easyqcid}/g" "${scene_template}" > "$TEMP_SCENE"\n'
         'wb_view -scene-load-hd "$TEMP_SCENE" 1', "shell"),
    ])
    editor.resize(width, 640)
    editor.show()
    qtbot.wait(30)
    return editor


@pytest.mark.parametrize("language", ["zh_CN", "en"])
@pytest.mark.parametrize("width", [320, 768])
def test_rows_fit_requested_width_and_keep_all_controls(qtbot, tmp_path, language, width):
    editor = make_editor(qtbot, tmp_path, language, width)
    # 字体度量随平台不同：组件永远可以缩到自身最小宽度，但绝不小于它。
    assert editor.width() == max(width, editor.minimumSizeHint().width())
    for card in editor.cards:
        controls = [card.index_label, card.mode_label, card.summary_label,
                    card.debug_button, card.up_button, card.down_button, card.remove_button]
        rects = []
        for control in controls:
            rect = control.rect().translated(control.mapTo(card, control.rect().topLeft()))
            assert card.rect().contains(rect)
            if control is not card.summary_label:
                assert control.width() >= control.minimumSizeHint().width()
            assert all(not rect.intersects(other) for other in rects)
            rects.append(rect)
        assert card.summary_label.accessibleName()
        assert card.debug_button.accessibleName()
    # 窄宽度时命令摘要换到第二行，宽时与按钮同一行。字体度量随平台不同（Windows 上
    # 英文按钮更宽，768 像素也放不下），所以宽时放不放得下以卡片自己的判断为准。
    first = editor.cards[0]
    same_line = abs(first.summary_label.y() - first.debug_button.y()) < first.debug_button.height()
    assert isinstance(first._stacked, bool)
    if width < 768:
        assert first._stacked is True and not same_line
    else:
        assert same_line == (not first._stacked)


def test_one_debug_window_per_module_tabs_follow_the_rows(qtbot, tmp_path):
    editor = make_editor(qtbot, tmp_path)
    card = editor.cards[0]
    dialog = editor.open_debug(card)
    assert dialog.windowTitle() == "调试命令"
    assert dialog.current_key() == id(card)
    # 每个模块只有一个调试窗口，另一行的「调试」切到它的标签页
    assert editor.open_debug(editor.cards[1]) is dialog
    assert dialog.current_key() == id(editor.cards[1])
    dialog.focus_group(id(card))
    dialog.code_edit.selectAll()
    dialog.code_edit.insertPlainText("viewer changed")
    editor.add_group()
    assert dialog.group_tabs.tabText(2) == "命令组 3"
    assert editor.cards[0] is card
    editor._move_card(card, 1)
    assert editor.cards[1] is card
    # 标签页随行重排，未应用的修改和撤销记录都还在
    assert [dialog.group_tabs.tabText(i) for i in range(dialog.group_tabs.count())] == [
        "命令组 1", "命令组 2 *", "命令组 3", "全部"
    ]
    dialog.focus_group(id(card))
    assert dialog.code_edit.toPlainText() == "viewer changed"
    assert dialog.code_edit.document().isUndoAvailable()
    # 删除该行时它的标签页一起去掉，未应用的修改不写回
    editor._confirm_remove = lambda _card, _number: True  # answered: remove
    editor._remove_card(card)
    assert editor.debug_window(card) is None
    assert editor.debug_window() is dialog
    assert len(dialog.group_values()) == 2
    assert all(group[0] != "viewer changed" for group in editor.groups())


def test_delete_last_group_focuses_add_and_retranslation_preserves_input(qtbot, tmp_path):
    editor = make_editor(qtbot, tmp_path)
    card = editor.cards[1]
    values = card.values()
    editor.language.set_language("en")
    assert card.values() == values
    assert card.mode_label.text() == editor.language.tr("cross.command_mode_shell")
    assert editor.cards[0].mode_label.text() == "Direct"
    while editor.cards:
        editor._confirm_remove = lambda _card, _number: True  # answered: remove
        editor._remove_card(editor.cards[0])
    assert editor.empty_label.isVisible()
    assert editor.add_button.hasFocus()
    # 「添加命令组」在调试窗口里加一个新命令组标签页；应用后才加行，空命令不加
    qtbot.keyClick(editor.add_button, Qt.Key_Space)
    dialog = editor.debug_window()
    assert dialog is not None and dialog.windowTitle() == "Debug commands"
    assert dialog.group_tabs.tabText(dialog.group_tabs.currentIndex()) == "New group"
    assert editor.cards == []
    dialog.code_edit.setPlainText("viewer {image}")
    dialog.apply()
    assert editor.groups() == (("viewer {image}", default_command_mode()),)
    assert editor.cards[0].debug_button.hasFocus()
    qtbot.mouseClick(editor.add_button, Qt.LeftButton)
    editor.debug_window().apply()
    assert len(editor.cards) == 1


def test_long_script_shows_first_line_and_line_count(qtbot, tmp_path):
    editor = make_editor(qtbot, tmp_path)
    card = editor.cards[0]
    script = "\n".join("echo " + "x" * 200 for _ in range(30))
    card.set_values(script, "shell")
    qtbot.waitUntil(lambda: card.summary_label.text().endswith("…"))
    assert card.summary_label.toolTip() == script
    editor.resize(4000, 640)
    qtbot.waitUntil(lambda: "（共 30 行）" in card.summary_label.text())
    dialog = editor.open_debug(card)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.code_edit.horizontalScrollBar().maximum() > 0)
    assert dialog.code_edit.verticalScrollBar().maximum() > 0
    dialog.discard()


def test_legacy_split_keeps_a_literal_keyword_in_a_path_as_plain_text(qtbot, tmp_path):
    # 关键字两侧必须是空白，路径里的字面量 "/data/MULTICMD/image.nii" 不再是关键字，
    # 所以旧式模块可以安全拆组：路径逐字保留在第一组里。
    editor = make_editor(qtbot, tmp_path)
    code = 'MULTICMD viewer "/data/MULTICMD/image.nii";|echo ready'
    editor.set_module(QCModule(name="Anat", label="Anat", code=code))
    assert editor.groups() == (
        ('viewer "/data/MULTICMD/image.nii"', "direct"),
        ("echo ready", "direct"),
    )


def test_capture_command_editor_review(qtbot, tmp_path):
    """Opt-in review evidence, otherwise normal tests write only tmp_path."""
    import os
    output = Path(os.environ.get("EASYQC_COMMAND_REVIEW_DIR", str(tmp_path)))
    output.mkdir(parents=True, exist_ok=True)
    for language in ("zh_CN", "en"):
        for width in (320, 768):
            editor = make_editor(qtbot, tmp_path, language, width)
            assert editor.grab().save(str(output / f"commands_{language}_{width}.png"))
            editor.close()


@pytest.mark.parametrize("language", ["zh_CN", "en"])
@pytest.mark.parametrize("width", [980, 1280])
def test_integrated_forms_keep_commands_inside_scroll_viewport(qtbot, tmp_path, language, width):
    import os
    from core.configuration_service import ConfigurationService
    from core.project_service import ProjectService
    from core.table_service import TableService
    from gui_qt.project_config_workspace import QtProjectConfigWorkspace
    from gui_qt.module_template_editor import QtModuleTemplateEditor
    from PySide6.QtWidgets import QScrollArea

    output = Path(os.environ.get("EASYQC_COMMAND_REVIEW_DIR", str(tmp_path)))
    output.mkdir(parents=True, exist_ok=True)
    sample = make_editor(qtbot, tmp_path, language)
    groups = sample.groups()
    controller = sample.language
    sample.close()
    configuration = ConfigurationService(ProjectService(tmp_path / "projects.json"), TableService())
    configuration.create_project("SAMPLE", tmp_path)
    workspace = QtProjectConfigWorkspace(configuration, language=controller)
    qtbot.addWidget(workspace)
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy)
    qtbot.waitUntil(lambda: not workspace.module_filter_task_controller.busy)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    workspace.command_editor.set_groups(groups)
    workspace.resize(width, 800)
    controller.register_root(workspace)
    workspace.show()
    workspace.module_splitter.setSizes([240, width - 240])
    workspace.module_editor_scroll.ensureWidgetVisible(workspace.command_editor)
    qtbot.wait(40)
    # 平台字体不同，内容最小宽度不同：必要时放大到"内容恰好放下"的宽度
    # 再断言无横向滚动（上限保证常见桌面分辨率内必须放得下）。
    content = workspace.module_editor_scroll.widget()
    needed = content.minimumSizeHint().width() + (
        workspace.width() - workspace.module_editor_scroll.viewport().width()
    ) + 40
    if needed > width:
        assert needed <= 1680, f"表单最小宽度超出常规桌面: {needed}"
        workspace.resize(needed, 800)
        workspace.module_splitter.setSizes([240, needed - 240])
        workspace.module_editor_scroll.ensureWidgetVisible(
            workspace.command_editor
        )
    qtbot.waitUntil(
        lambda: (
            workspace.module_editor_scroll.horizontalScrollBar().maximum()
            == 0
        ),
        timeout=3000,
    )
    assert workspace.grab().save(
        str(output / f"project_{language}_{width}.png")
    )
    workspace.close()

    scroll = QScrollArea()
    qtbot.addWidget(scroll)
    form = QtModuleTemplateEditor(controller)
    form.command_editor.set_groups(groups)
    form.retranslate_ui()
    controller.register_root(form)
    scroll.setWidgetResizable(True)
    scroll.setWidget(form)
    scroll.resize(width - 280, 800)
    scroll.show()
    scroll.ensureWidgetVisible(form.command_editor)
    qtbot.wait(40)
    form_needed = form.minimumSizeHint().width() + (
        scroll.width() - scroll.viewport().width()
    ) + 8
    if form_needed > scroll.width():
        assert form_needed <= 1680, f"模板表单最小宽度超出常规桌面: {form_needed}"
        scroll.resize(form_needed, 800)
        scroll.ensureWidgetVisible(form.command_editor)
    qtbot.waitUntil(
        lambda: scroll.horizontalScrollBar().maximum() == 0,
        timeout=3000,
    )
    assert scroll.grab().save(str(output / f"template_{language}_{width}.png"))
    scroll.close()


def test_registered_root_language_switch_after_reordering_preserves_card_numbers(qtbot, tmp_path):
    editor = make_editor(qtbot, tmp_path)
    editor.language.register_root(editor)
    editor.language.set_language("en")
    editor._move_card(editor.cards[1], -1)
    text = editor.groups()
    editor.language.set_language("zh_CN")
    editor.language.set_language("en")
    assert [card.index_label.text() for card in editor.cards] == ["Command group 1", "Command group 2"]
    assert editor.groups() == text


@pytest.mark.parametrize("code", ["echo first; echo second", "echo first\necho second", "cd /tmp; MULTICMD viewer a;|viewer b"])
def test_english_warning_body_is_translated(qtbot, tmp_path, monkeypatch, code):
    from gui_qt.module_command_editor import confirm_command_group_syntax
    from PySide6.QtWidgets import QMessageBox
    editor = make_editor(qtbot, tmp_path, "en")
    messages = []
    monkeypatch.setattr(QMessageBox, "question", lambda parent, title, message: messages.append(message) or QMessageBox.No)
    assert confirm_command_group_syntax(editor, editor.language, ((code, "direct"),)) is None
    assert len(messages) == 1
    assert not any("\u4e00" <= char <= "\u9fff" for char in messages[0])
    assert "Shell" in messages[0]
