"""The project page shows what the open project holds and how far it is rated."""

from __future__ import annotations

from PySide6.QtCore import Qt

from core.module_progress import ModuleProgress
from gui_qt.i18n import get_or_create_language_controller
from gui_qt.project_overview import ProjectOverview
from tests.test_gui_qt.test_qt_product_shell import _window
from tests.test_gui_qt.test_qt_project_config_workspace import _workspace


def _rows(overview: ProjectOverview) -> list[list[str]]:
    table = overview.table
    return [
        [table.item(row, column).text() for column in range(3)]
        for row in range(table.rowCount())
    ]


def test_overview_lists_every_module_with_its_progress(qtbot):
    language = get_or_create_language_controller()
    language.set_language("zh_CN")
    overview = ProjectOverview(language)
    qtbot.addWidget(overview)
    overview.show()
    opened = []
    overview.moduleActivated.connect(opened.append)

    overview.show_project(
        entries=10,
        modules=3,
        constants=2,
        ratings=4,
        progress=(
            ModuleProgress("anat", "结构像", "r1", entries=10, rated=4),
            ModuleProgress("rest", "静息态", "", entries=0, rated=0),
            ModuleProgress("dwi", "扩散像", "r1", entries=None, rated=0),
        ),
    )

    assert overview.facts_label.text() == "10 个条目，3 个模块，2 个常量，4 条评分"
    assert _rows(overview) == [
        ["结构像", "r1", "4 / 10"],
        ["静息态", "只读", "0 / 0"],
        ["扩散像", "r1", "筛选无法应用"],
    ]
    overview.table.cellDoubleClicked.emit(1, 0)
    assert opened == ["rest"]

    language.set_language("en")
    assert overview.facts_label.text() == "10 items, 3 modules, 2 constants, 4 ratings"
    # The labels are the project's own and stay as written.
    assert _rows(overview)[1] == ["静息态", "Read only", "0 / 0"]

    overview.clear()
    assert not overview.table.isVisible()
    assert overview.facts_label.text().startswith("Open this project")
    language.set_language("zh_CN")


def test_project_page_counts_the_open_project_and_opens_a_module(qtbot, tmp_path):
    window, services = _window(qtbot, tmp_path)
    overview = window.config_workspace.project_overview
    config = services.configuration_service
    names = [module.name for module in config.modules()]

    assert overview.facts_label.text().startswith(
        f"{len(config.subjects())} 个条目，{len(names)} 个模块"
    )
    assert overview.table.rowCount() == len(names)

    last = overview.table.rowCount() - 1
    overview.table.cellDoubleClicked.emit(last, 0)

    assert window.workspace_stack.currentIndex() == window.modules_page_index
    selected = window.config_workspace.module_list.currentItem()
    assert selected.data(Qt.UserRole) == names[-1]


def test_a_project_that_is_only_selected_shows_no_counts(qtbot, tmp_path):
    workspace, config = _workspace(qtbot, tmp_path)
    config.create_project("OTHER", tmp_path)
    config.load_project("SAMPLE")
    workspace.refresh()
    overview = workspace.project_overview
    assert overview.facts_label.text().startswith("2 个条目")
    # Settings alone do not tell the number of ratings.
    assert overview.facts_label.text().endswith("… 条评分")
    (other,) = workspace.project_list.findItems("OTHER", Qt.MatchExactly)

    workspace.project_list.setCurrentItem(other)

    assert workspace.project_state_preview.text() == "已登记"
    assert overview.table.rowCount() == 0
    assert "打开这个项目后" in overview.facts_label.text()
