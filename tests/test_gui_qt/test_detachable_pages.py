"""Pages in their own windows, and windows that do not block the main window."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication

from gui_qt.detachable_pages import DetachedPagePlaceholder, DetachedPageWindow
from gui_qt.i18n import get_or_create_language_controller
from core.app_services import build_app_services
from gui_qt.application import build_product_window
from tests.test_gui_qt.test_qt_product_shell import _add_project, _window

GUI = Path(__file__).resolve().parents[2] / "gui_qt"


@pytest.fixture(autouse=True)
def _chinese():
    language = get_or_create_language_controller()
    previous = language.language
    language.set_language("zh_CN")
    yield
    language.set_language(previous)


def _two_project_window(qtbot, tmp_path):
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "OTHER")
    _add_project(services, tmp_path, "SAMPLE")
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    _settle(qtbot, window)
    return window


def _settle(qtbot, window) -> None:
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    qtbot.waitUntil(
        lambda: not window.config_workspace.module_filter_task_controller.busy,
        timeout=3000,
    )


def _button_point(window, row: int) -> QPoint:
    item = window.navigation.item(row)
    rect = window.navigation.visualItemRect(item)
    return window.navigation_detach_delegate.button_rect(rect).center()


def _click_detach_button(qtbot, window, row: int) -> None:
    qtbot.mouseClick(
        window.navigation.viewport(),
        Qt.MouseButton.LeftButton,
        pos=_button_point(window, row),
    )


# ---- detaching pages ------------------------------------------------------


def test_row_button_moves_the_page_into_its_own_window(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    index = window.pre_qc_list_page_index
    page = window.pre_qc_list_page
    window.navigation.setCurrentRow(window.constants_page_index)

    _click_detach_button(qtbot, window, index)

    detached = window.page_detacher.window(index)
    assert isinstance(detached, DetachedPageWindow)
    assert detached.isVisible()
    assert detached.centralWidget() is page
    assert page.window() is detached
    # An ordinary window, not kept above the main window.
    assert not detached.isModal()
    assert detached.windowHandle().transientParent() is None
    assert detached.windowTitle() == "质控总名单 · SAMPLE — EasyQC"
    # The click did not change the page shown in the main window.
    assert window.navigation.currentRow() == window.constants_page_index
    # The main window keeps a placeholder at the same place.
    placeholder = window.workspace_stack.widget(index)
    assert isinstance(placeholder, DetachedPagePlaceholder)
    assert "「质控总名单」已在单独窗口中打开" == placeholder.message_label.text()
    assert window.workspace_stack.count() == 7


def test_choosing_a_detached_page_shows_the_placeholder_and_raises_it(qtbot, tmp_path, monkeypatch) -> None:
    window, _services = _window(qtbot, tmp_path)
    index = window.modules_page_index
    window.page_detacher.detach(index)
    raised = []
    monkeypatch.setattr(window.page_detacher, "bring_to_front", lambda target: raised.append(target))

    window.navigation.setCurrentRow(index)
    assert isinstance(window.workspace_stack.currentWidget(), DetachedPagePlaceholder)
    assert raised == [index]
    # Clicking the already chosen entry raises it again.
    item = window.navigation.item(index)
    rect = window.navigation.visualItemRect(item)
    qtbot.mouseClick(window.navigation.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert raised == [index, index]
    # The collapsed rail does the same.
    window.set_navigation_collapsed(True)
    window.navigation_rail_buttons[index].click()
    assert raised[-1] == index


def test_closing_the_page_window_puts_the_page_back(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    index = window.qc_list_import_page_index
    page = window.page_detacher.page(index)
    window.navigation.setCurrentRow(index)
    detached = window.page_detacher.detach(index)
    changes = []
    window.page_detacher.changed.connect(lambda row, state: changes.append((row, state)))

    detached.close()

    assert window.page_detacher.window(index) is None
    assert not window.page_detacher.is_detached(index)
    assert window.workspace_stack.widget(index) is page
    assert window.workspace_stack.currentWidget() is page
    assert page.window() is window
    assert page.isVisible()
    assert changes == [(index, False)]
    # The row button puts it back too.
    window.page_detacher.detach(index)
    _click_detach_button(qtbot, window, index)
    assert window.workspace_stack.widget(index) is page


def test_putting_back_a_page_while_another_is_shown_keeps_it_hidden(qtbot, tmp_path) -> None:
    """Detach a page, switch to another, put the first back: no overlap."""

    window, _services = _window(qtbot, tmp_path)
    index = window.pre_qc_list_page_index
    page = window.pre_qc_list_page
    window.navigation.setCurrentRow(index)
    window.page_detacher.detach(index)
    other = window.constants_page_index
    window.navigation.setCurrentRow(other)
    shown = window.workspace_stack.widget(other)
    assert shown.isVisible()

    window.page_detacher.dock(index)

    assert window.workspace_stack.widget(index) is page
    assert window.workspace_stack.currentIndex() == other
    assert window.workspace_stack.currentWidget() is shown
    assert shown.isVisible()
    assert not page.isVisible()
    visible = [
        window.workspace_stack.widget(i)
        for i in range(window.workspace_stack.count())
        if window.workspace_stack.widget(i).isVisible()
    ]
    assert visible == [shown]
    # Choosing it again shows it alone.
    window.navigation.setCurrentRow(index)
    assert page.isVisible() and not shown.isVisible()


def test_placeholder_buttons_raise_and_put_back(qtbot, tmp_path, monkeypatch) -> None:
    window, _services = _window(qtbot, tmp_path)
    index = window.results_page_index
    window.page_detacher.detach(index)
    placeholder = window.page_detacher.placeholder(index)
    assert placeholder.raise_button.text() == "切换到该窗口"
    assert placeholder.dock_button.text() == "放回主窗口"
    raised = []
    monkeypatch.setattr(window.page_detacher, "bring_to_front", lambda target: raised.append(target))
    placeholder.raise_button.click()
    assert raised == [index]
    placeholder.dock_button.click()
    assert window.workspace_stack.widget(index) is window.results_page


def test_each_page_window_remembers_its_size(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    index = window.constants_page_index
    first = window.page_detacher.detach(index)
    first.resize(611, 477)
    first.close()
    second = window.page_detacher.detach(index)
    assert (second.width(), second.height()) == (611, 477)
    assert window.settings.value("detachedPages/nav.constants/geometry") is not None


def test_settings_page_has_its_own_button(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    index = window.cross_project_settings_page_index
    button = window.settings_detach_button
    assert button.toolTip() == "在单独窗口中打开这一页"
    button.click()
    assert window.page_detacher.is_detached(index)
    assert window.page_detacher.window(index).centralWidget() is window.cross_project_settings_page
    assert window.page_detacher.window(index).windowTitle() == "设置 — EasyQC"
    assert button.toolTip() == "这一页已在单独窗口中；点击放回主窗口"
    window.settings_button.click()
    assert window.workspace_stack.currentIndex() == index
    assert window.settings_button.isChecked()
    button.click()
    assert window.workspace_stack.widget(index) is window.cross_project_settings_page


def test_texts_and_titles_follow_language(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    index = window.pre_qc_list_page_index
    detached = window.page_detacher.detach(index)
    language = get_or_create_language_controller()
    language.set_language("en")
    placeholder = window.page_detacher.placeholder(index)
    assert placeholder.dock_button.text() == "Put back"
    assert detached.windowTitle().endswith("— EasyQC")
    assert "SAMPLE" in detached.windowTitle()
    assert not re.search(r"[一-鿿]", detached.windowTitle())
    language.set_language("zh_CN")
    assert placeholder.dock_button.text() == "放回主窗口"


def test_closing_the_main_window_brings_every_page_home(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    first = window.page_detacher.detach(window.constants_page_index)
    second = window.page_detacher.detach(window.modules_page_index)
    window.close()
    assert not first.isVisible() and not second.isVisible()
    assert window.page_detacher.detached_indexes() == ()
    assert window.workspace_stack.widget(window.modules_page_index) is window.modules_page


def test_detached_page_follows_project_changes(qtbot, tmp_path) -> None:
    window = _two_project_window(qtbot, tmp_path)
    index = window.constants_page_index
    detached = window.page_detacher.detach(index)
    assert detached.windowTitle() == "常量设置 · SAMPLE — EasyQC"
    assert window.load_project("OTHER")
    _settle(qtbot, window)
    assert detached.windowTitle() == "常量设置 · OTHER — EasyQC"


# ---- windows that do not block --------------------------------------------


def test_editing_windows_leave_the_main_window_usable(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    window.navigation.setCurrentRow(window.pre_qc_list_page_index)
    workspace = window.table_workspace
    for opener in (
        workspace.open_filter_dialog,
        workspace.open_sort_dialog,
        workspace.open_columns_dialog,
        workspace.open_derived_column_dialog,
    ):
        dialog = opener()
        assert dialog.isVisible()
        assert not dialog.isModal()
        assert dialog.windowModality() == Qt.WindowModality.NonModal
        assert dialog.windowHandle().transientParent() is None
        assert QApplication.activeModalWidget() is None
    # Other pages can be visited while they stay open.
    window.navigation.setCurrentRow(window.constants_page_index)
    assert workspace.filter_dialog.isVisible()
    assert workspace.derived_column_dialog.isVisible()


def test_switching_project_closes_windows_bound_to_the_old_one(qtbot, tmp_path) -> None:
    window = _two_project_window(qtbot, tmp_path)
    config = window.config_workspace
    config._open_constant_template_dialog()
    dialog = config.constant_template_dialog
    assert dialog.isVisible() and not dialog.isModal()
    # Refreshing the same project keeps it open.
    assert window.refresh_context()
    _settle(qtbot, window)
    assert dialog.isVisible()
    assert window.load_project("OTHER")
    _settle(qtbot, window)
    assert not dialog.isVisible()
    assert config.constant_template_dialog is None


_ALLOWED_MODAL = {
    ("qc_workspace.py", "box.exec()"),  # which of two ratings to keep
    # Short questions answered at once (kept modal on purpose).
    ("missing_rater_dialog.py", "self.setModal(True)"),
    ("main_window.py", "dialog.exec()"),  # the "no rater yet" question at QC start
    ("unsaved_changes.py", "answer = box.exec()"),  # save, do not save, keep editing
    ("application.py", "return int(app.exec())"),
}


def test_no_editing_window_is_opened_modally() -> None:
    """Windows open through show_window(); only short questions stay modal."""

    found = []
    for path in sorted(GUI.glob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            text = line.strip()
            if text.startswith("#"):
                continue
            if re.search(r"\.open\(\)\s*$|setModal\(True\)|\.exec\(\)", text):
                if "QMessageBox" in text or "menu" in text.lower():
                    continue
                if (path.name, text) in _ALLOWED_MODAL:
                    continue
                found.append(f"{path.name}:{number}: {text}")
    assert found == []
