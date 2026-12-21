"""A new project starts without modules (user 2026-12-17: 去掉 example 模块)."""

from __future__ import annotations

import pandas as pd
import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from gui_qt.application import build_app_services, build_product_window

pytestmark = pytest.mark.empty_new_project


def test_main_window_opens_an_empty_new_project_and_creates_the_first_module(
    qtbot, tmp_path
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    configuration = services.configuration_service
    configuration.create_project("demo", tmp_path)
    assert configuration.modules() == ()

    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)
    workspace = window.config_workspace
    assert workspace.module_list.count() == 0
    window.navigation.setCurrentRow(window.NAVIGATION_KEYS.index("nav.modules"))
    qtbot.waitUntil(lambda: workspace.module_list_empty_state.isVisible(), timeout=3000)

    window.refresh_results()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)

    configuration.replace_subjects(pd.DataFrame({"easyqcid": ["sub-01_ses-01"]}))
    workspace.new_module_action.trigger()
    workspace.module_name.setText("T1_QC")
    workspace.module_label.setText("T1")
    workspace.module_rater.setText("rater1")
    workspace.save_module_action.trigger()
    qtbot.waitUntil(lambda: workspace.module_list.count() == 1, timeout=5000)
    assert [module.name for module in configuration.modules()] == ["T1_QC"]
    # The tag editor rebuilds its chips with deleteLater(); the removed chips
    # are parentless until the event loop deletes them. Delete them now so no
    # stray top-level widget outlives this test and becomes the active window
    # of the next one.
    window.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_new_project_opens_without_a_missing_module_notice(qtbot, tmp_path) -> None:
    """R-8：新项目本来就没有模块，设置里也没记录过，打开时没有提示。"""
    services = build_app_services(tmp_path / "projects.json")
    services.configuration_service.create_project("demo", tmp_path)
    reopened = build_app_services(tmp_path / "projects.json")
    window = build_product_window(reopened)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)

    assert window.current_context.project_name == "demo"
    assert window.module_combo.count() == 0
    assert window.current_context.load_warnings == ()
    assert window.shell_error_label.text() == ""
    window.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
