from __future__ import annotations

from copy import deepcopy

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog, QMessageBox, QTableWidgetItem

from core.configuration_service import ConfigurationService
from core.project_service import ProjectService
from core.project_template_service import ProjectTemplateService
from core.table_service import TableService
from core.template_service import TemplateService
from gui_qt.i18n import LanguageController
from gui_qt.template_copy_dialogs import ModuleTemplateCopyDialog
from models.qcmodule import CommandGroup, QCModule


def test_module_copy_dialog_preserves_multi_group_template(qtbot, tmp_path):
    templates, copier, configuration, language = _services(tmp_path)
    templates.add_module(
        QCModule(
            name="MixedQC",
            label="混合模式",
            code=None,
            interper="direct",
            commands={
                "1": CommandGroup("1", "viewer {image}", "direct"),
                "2": CommandGroup("2", "echo ok | tee log", "shell"),
            },
        ),
        display_order=10,
    )

    dialog = ModuleTemplateCopyDialog(
        templates, copier, configuration, language
    )
    qtbot.addWidget(dialog)
    assert len(dialog.editor.command_editor.cards) == 2
    assert dialog.editor.command_editor.cards[0].values()[1] == "direct"
    assert dialog.editor.command_editor.cards[1].values()[1] == "shell"

    dialog._copy()

    stored = next(
        m for m in configuration.modules() if m.name == "MixedQC"
    )
    assert [(g.code, g.interper) for g in stored.commands.values()] == [
        ("viewer {image}", "direct"),
        ("echo ok | tee log", "shell"),
    ]


def _template_module(name: str, label: str | None = None) -> QCModule:
    return QCModule(
        name=name,
        label=label or name,
        code="viewer {image_path}",
    )


def _services(tmp_path):
    templates = TemplateService(tmp_path / "install")
    configuration = ConfigurationService(
        ProjectService(tmp_path / "projects.json"),
        TableService(),
    )
    configuration.create_project("SAMPLE", tmp_path)
    language = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat)
    )
    return templates, ProjectTemplateService(templates), configuration, language


def test_module_copy_dialog_suggests_free_name_on_collision_and_copies_after_confirm(
    qtbot,
    tmp_path,
) -> None:
    templates, copier, configuration, language = _services(tmp_path)
    source = templates.add_module(_template_module("AnatQC"), display_order=10)
    # 模板已按原名复制过一次，再次添加必然同名冲突
    copier.copy_module_to_project(source.module_id, configuration)
    assert [m.name for m in configuration.modules()] == ["example", "AnatQC"]

    dialog = ModuleTemplateCopyDialog(
        templates,
        copier,
        configuration,
        language,
    )
    qtbot.addWidget(dialog)

    dialog._copy()
    assert not dialog.result()
    assert dialog.copied_name is None
    assert dialog.editor.module_name.text() == "AnatQC_2"
    assert dialog.error_label.text() != ""
    assert [m.name for m in configuration.modules()] == ["example", "AnatQC"]

    dialog._copy()
    assert dialog.copied_name == "AnatQC_2"
    assert [m.name for m in configuration.modules()] == [
        "example",
        "AnatQC",
        "AnatQC_2",
    ]
    # 原模块与安装模板都未被改动
    assert next(
        m for m in configuration.modules() if m.name == "AnatQC"
    ).code == "viewer {image_path}"
    assert templates.module(source.module_id).module.name == "AnatQC"


def test_module_copy_dialog_copies_edited_name_and_label_directly(
    qtbot,
    tmp_path,
) -> None:
    templates, copier, configuration, language = _services(tmp_path)
    source = templates.add_module(
        _template_module("AnatQC", "模板标签"), display_order=10
    )

    dialog = ModuleTemplateCopyDialog(
        templates,
        copier,
        configuration,
        language,
    )
    qtbot.addWidget(dialog)
    dialog.editor.module_name.setText("AnatQC_r2")
    dialog.editor.module_label.setText("第二轮解剖质控")

    dialog._copy()

    assert dialog.copied_name == "AnatQC_r2"
    copied = next(
        m for m in configuration.modules() if m.name == "AnatQC_r2"
    )
    assert copied.label == "第二轮解剖质控"
    assert copied.code == "viewer {image_path}"
    assert templates.module(source.module_id).module.label == "模板标签"


_DIRECT_SHELL_WARNING = (
    "直接执行不支持 Shell 分隔符 「;」：多命令请改用 MULTICMD 与 ;| 分隔，"
    "或改用 Shell 或批处理执行（该字符放入引号内可作普通字符）"
)
# 模板库确认后收下的模板：第二组是带 ; 的直接模式命令
_DIRECT_SHELL_TEMPLATE_GROUPS = [
    ("viewer {image}", "direct"),
    ('echo "${site}"; printf "%s\\n" "${easyqcid}"', "direct"),
]


class _QuestionRecorder:
    """Answer every QMessageBox.question with ``answer``; log the prompts.

    在第一条断言之前装好：断言失败时也不会留下真正阻塞的模态框。
    """

    def __init__(self, monkeypatch, answer) -> None:
        self.answer = answer
        self.prompts: list[tuple] = []
        monkeypatch.setattr(QMessageBox, "question", self)

    def __call__(self, *args, **kwargs):
        self.prompts.append(args)
        return self.answer


def _zh_dialog(qtbot, tmp_path, groups):
    """A copy dialog in Chinese whose template holds ``groups``."""

    templates, copier, configuration, language = _services(tmp_path)
    language.set_language("zh_CN")
    templates.add_module(
        QCModule(
            name="MixedQC",
            label="混合模式",
            code=None,
            commands={
                str(index): CommandGroup(str(index), code, mode)
                for index, (code, mode) in enumerate(groups, start=1)
            },
        ),
        display_order=10,
    )
    dialog = ModuleTemplateCopyDialog(templates, copier, configuration, language)
    qtbot.addWidget(dialog)
    return dialog, templates


def _stored_groups(configuration: ConfigurationService, name: str):
    stored = next(m for m in configuration.modules() if m.name == name)
    return [(g.code, g.interper) for g in stored.commands.values()]


def test_module_copy_dialog_asks_before_copying_direct_shell_syntax(
    qtbot, tmp_path, monkeypatch,
) -> None:
    dialog, templates = _zh_dialog(qtbot, tmp_path, _DIRECT_SHELL_TEMPLATE_GROUPS)
    recorder = _QuestionRecorder(monkeypatch, QMessageBox.No)
    before = [m.name for m in dialog.configuration.modules()]

    # 选「否」：弹过 Shell 语法警告并列出命令组序号；对话框还在、不报错，项目不变
    dialog._copy()

    # 用户拒绝不是错误：不能像修复前那样把保存门的拒绝消息当成错误显示出来
    assert dialog.error_label.text() == ""
    assert len(recorder.prompts) == 1
    assert "Shell 语法警告" in recorder.prompts[0][1]
    assert (
        f"命令组 2: {_DIRECT_SHELL_WARNING}\n\n仍要保存该模块吗？"
        == recorder.prompts[0][2]
    )
    assert dialog.result() != QDialog.Accepted
    assert dialog.copied_name is None
    assert [m.name for m in dialog.configuration.modules()] == before

    # 选「是」：模块进入项目，命令与模板逐字相同
    recorder.answer = QMessageBox.Yes
    dialog._copy()

    assert len(recorder.prompts) == 2
    assert dialog.copied_name == "MixedQC"
    assert dialog.result() == QDialog.Accepted
    # 项目里的命令与模板逐字相同；模板库里的模板没有被改动
    assert _stored_groups(dialog.configuration, "MixedQC") == [
        ("viewer {image}", "direct"),
        ('echo "${site}"; printf "%s\\n" "${easyqcid}"', "direct"),
    ]
    template = templates.modules().records[0].module
    assert [(g.code, g.interper) for g in template.commands.values()] == [
        ("viewer {image}", "direct"),
        ('echo "${site}"; printf "%s\\n" "${easyqcid}"', "direct"),
    ]


def test_module_copy_dialog_reports_when_the_project_modules_cannot_be_read(
    qtbot, tmp_path, monkeypatch,
) -> None:
    # 模板第 2 组是带 ; 的直接模式命令：只要重名检查过得去，下一步就会弹 Shell 语法确认
    dialog, _templates = _zh_dialog(qtbot, tmp_path, _DIRECT_SHELL_TEMPLATE_GROUPS)
    before = [m.name for m in dialog.configuration.modules()]
    recorder = _QuestionRecorder(monkeypatch, QMessageBox.Yes)

    def unreadable():
        raise OSError("project settings unreadable")

    with monkeypatch.context() as broken:
        broken.setattr(dialog.configuration, "modules", unreadable)
        copied = dialog._copy()

    # 原因在对话框的错误区；没有弹 Shell 语法的确认框；项目没有多出模块
    assert dialog.error_label.text() == (
        "读取项目模块失败: project settings unreadable"
    )
    assert recorder.prompts == []
    assert copied is False
    assert dialog.copied_name is None
    assert dialog.result() != QDialog.Accepted
    assert [m.name for m in dialog.configuration.modules()] == before


def test_module_copy_dialog_does_not_ask_without_direct_shell_syntax(
    qtbot, tmp_path, monkeypatch,
) -> None:
    # 第一组直接模式但不含 Shell 语法；第二组是 Shell 模式，分号与管道都合法
    dialog, _ = _zh_dialog(
        qtbot,
        tmp_path,
        [("viewer {image}", "direct"), ("echo ok; echo done | tee log", "shell")],
    )
    recorder = _QuestionRecorder(monkeypatch, QMessageBox.No)

    dialog._copy()

    assert recorder.prompts == []
    assert dialog.copied_name == "MixedQC"
    assert dialog.result() == QDialog.Accepted
    assert _stored_groups(dialog.configuration, "MixedQC") == [
        ("viewer {image}", "direct"),
        ("echo ok; echo done | tee log", "shell"),
    ]


@pytest.mark.parametrize(
    ("template_groups", "edits", "flagged"),
    [
        # 模板本身干净：对话框里把第 1 组改成带 ; 的直接命令
        (
            [("viewer {image}", "direct"), ("echo ok", "direct")],
            {0: ('echo "${site}"; printf done', "direct")},
            [1],
        ),
        # 模板第 2 组带 ;：对话框里把它改干净，不再需要确认
        (
            [
                ("viewer {image}", "direct"),
                ('echo "${site}"; printf done', "direct"),
            ],
            {1: ("echo ok", "direct")},
            [],
        ),
        # 模板第 2 组带 ;：对话框里把它改干净，并把管道写到第 1 组
        (
            [
                ("viewer {image}", "direct"),
                ('echo "${site}"; printf done', "direct"),
            ],
            {0: ("echo ok | tee log", "direct"), 1: ("echo ok", "direct")},
            [1],
        ),
    ],
)
def test_module_copy_dialog_confirms_the_edited_command_groups(
    qtbot, tmp_path, monkeypatch, template_groups, edits, flagged,
) -> None:
    dialog, _ = _zh_dialog(qtbot, tmp_path, template_groups)
    cards = dialog.editor.command_editor.cards
    for position, (code, mode) in edits.items():
        cards[position].set_values(code, mode)
    recorder = _QuestionRecorder(monkeypatch, QMessageBox.Yes)
    expected = list(template_groups)
    for position, (code, mode) in edits.items():
        expected[position] = (code, mode)

    dialog._copy()

    if flagged:
        assert len(recorder.prompts) == 1
        title, body = recorder.prompts[0][1], recorder.prompts[0][2]
        assert "Shell 语法警告" in title
        # 确认针对的是改过的命令组：列出的是改动后含 Shell 语法的组号
        assert [number for number in (1, 2) if f"命令组 {number}: " in body] == flagged
        assert "「;」" in body or "「|」" in body
    else:
        assert recorder.prompts == []
    assert dialog.copied_name == "MixedQC"
    assert _stored_groups(dialog.configuration, "MixedQC") == expected


# T67：复制对话框里调试窗口的「应用并保存模块」＝回填之后直接“复制到项目”，
# 复制成功才关窗（对话框的保存就是复制，复制成功时对话框照旧关闭）。
def _ends_of(dialog) -> tuple[list, list]:
    """``finished`` 的结果与 ``runner.close`` 被调用的次数（结束一次只关一次）。"""

    results = []
    closes = []
    close_runner = dialog.runner.close
    dialog.runner.close = lambda: (closes.append("close"), close_runner())
    dialog.finished.connect(results.append)
    return results, closes


def _copy_dialog_with_debug(qtbot, tmp_path):
    """A copy dialog whose debug window is about to apply an edited command."""

    templates, copier, configuration, language = _services(tmp_path)
    templates.add_module(_template_module("AnatQC"), display_order=10)
    dialog = ModuleTemplateCopyDialog(templates, copier, configuration, language)
    qtbot.addWidget(dialog)
    editor = dialog.editor
    debug = editor.command_editor.open_debug(editor.command_editor.cards[0])
    assert debug.apply_button.text() == "应用并保存模块"
    debug.code_edit.setPlainText("viewer --edited {image_path}")
    return dialog, editor, debug


def test_module_copy_dialog_debug_apply_and_save_copies_to_project_and_ends_once(
    qtbot,
    tmp_path,
) -> None:
    dialog, editor, debug = _copy_dialog_with_debug(qtbot, tmp_path)
    editor.module_label.setText("和命令组一起复制的标签")
    results, closes = _ends_of(debug)

    qtbot.mouseClick(debug.apply_button, Qt.LeftButton)

    assert dialog.copied_name == "AnatQC"
    assert dialog.result() == QDialog.DialogCode.Accepted
    copied = next(m for m in dialog.configuration.modules() if m.name == "AnatQC")
    assert copied.code == "viewer --edited {image_path}"
    assert copied.label == "和命令组一起复制的标签"
    assert editor.command_editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert closes == ["close"]
    assert dialog.error_label.text() == ""


def test_module_copy_dialog_debug_apply_and_save_keeps_the_dialog_while_the_form_is_invalid(
    qtbot,
    tmp_path,
) -> None:
    dialog, editor, debug = _copy_dialog_with_debug(qtbot, tmp_path)
    table = editor.score_table
    table.setRowCount(1)
    table.setItem(0, 0, QTableWidgetItem("Quality"))
    table.setItem(0, 1, QTableWidgetItem("5-1"))
    results, _closes = _ends_of(debug)

    qtbot.mouseClick(debug.apply_button, Qt.LeftButton)

    # 不复制；对话框和调试窗口都留着、调试内容还在；原因在编辑器的错误行
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert dialog.copied_name is None
    assert [m.name for m in dialog.configuration.modules()] == ["example"]
    assert editor.command_editor.debug_window() is debug and debug.isVisible()
    assert debug.code_edit.toPlainText() == "viewer --edited {image_path}"
    assert "第 1 行" in editor.error_label.text()
    assert "“5-1”" in editor.error_label.text()
    assert results == []

    # 修好评分后再点一次：复制，对话框和调试窗口都关
    table.item(0, 1).setText("1-5")
    qtbot.mouseClick(debug.apply_button, Qt.LeftButton)

    assert dialog.copied_name == "AnatQC"
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert next(
        m for m in dialog.configuration.modules() if m.name == "AnatQC"
    ).code == "viewer --edited {image_path}"
    assert editor.command_editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]


def test_module_copy_dialog_debug_apply_and_save_keeps_the_window_on_a_name_collision(
    qtbot,
    tmp_path,
) -> None:
    templates, copier, configuration, language = _services(tmp_path)
    source = templates.add_module(_template_module("AnatQC"), display_order=10)
    copier.copy_module_to_project(source.module_id, configuration)
    dialog = ModuleTemplateCopyDialog(templates, copier, configuration, language)
    qtbot.addWidget(dialog)
    editor = dialog.editor
    debug = editor.command_editor.open_debug(editor.command_editor.cards[0])
    debug.code_edit.setPlainText("viewer --edited {image_path}")
    results, _closes = _ends_of(debug)

    qtbot.mouseClick(debug.apply_button, Qt.LeftButton)

    # 名字与项目里的模块重复：建议了副本名，等用户确认；窗口留着
    assert dialog.copied_name is None
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert editor.module_name.text() == "AnatQC_2"
    assert "AnatQC_2" in dialog.error_label.text()
    assert editor.command_editor.debug_window() is debug and debug.isVisible()
    assert results == []

    # 确认建议的名字后再点一次：复制并关窗
    qtbot.mouseClick(debug.apply_button, Qt.LeftButton)

    assert dialog.copied_name == "AnatQC_2"
    assert editor.command_editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]


def test_module_copy_dialog_copy_button_still_copies_the_form(qtbot, tmp_path) -> None:
    templates, copier, configuration, language = _services(tmp_path)
    templates.add_module(_template_module("AnatQC"), display_order=10)
    dialog = ModuleTemplateCopyDialog(templates, copier, configuration, language)
    qtbot.addWidget(dialog)
    dialog.editor.module_name.setText("Renamed")

    # 对话框自己的“复制到项目”按钮照旧从表单取内容
    qtbot.mouseClick(dialog.copy_button, Qt.LeftButton)

    assert dialog.copied_name == "Renamed"
    assert dialog.result() == QDialog.DialogCode.Accepted
