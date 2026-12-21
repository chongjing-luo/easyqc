"""Per-test isolation for process-global Qt presentation settings."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from core.code_executor import CodeExecutor


def _detach_language_controller(application) -> None:
    controller = getattr(application, "_easyqc_language_controller", None)
    if controller is None:
        return
    application.removeEventFilter(controller)
    translator = getattr(controller, "_qt_translator", None)
    if translator is not None:
        application.removeTranslator(translator)
        translator.deleteLater()
        controller._qt_translator = None
    delattr(application, "_easyqc_language_controller")


@pytest.fixture(autouse=True)
def isolate_default_qt_settings(qapp, tmp_path: Path):
    """Keep QSettings and the session QApplication from leaking across tests."""

    _detach_language_controller(qapp)
    previous_format = QSettings.defaultFormat()
    settings_root = tmp_path / "qt-settings"
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(
        QSettings.IniFormat,
        QSettings.UserScope,
        str(settings_root),
    )
    QSettings.setPath(
        QSettings.IniFormat,
        QSettings.SystemScope,
        str(settings_root / "system"),
    )
    yield
    _detach_language_controller(qapp)
    QSettings.setDefaultFormat(previous_format)


@pytest.fixture(autouse=True)
def chinese_system_language(monkeypatch):
    """Qt tests are written against the Chinese source strings.

    With no stored choice EasyQC follows the system language (Patterns
    R2-8), so without this a test machine with an English system would start
    every window in English. Tests of the detection itself override this.
    """

    monkeypatch.setattr("gui_qt.i18n.system_language", lambda: "zh_CN")


@pytest.fixture(autouse=True)
def viewer_launches(monkeypatch):
    """Qt tests never start real viewer processes; launches are recorded.

    QC start opens the first item's viewer (Patterns R2-10a), so product
    shell tests would otherwise run module commands such as ``freeview`` on
    the developer's machine.  Tests that need to see launches request this
    fixture and read the recorded ``(commands, control)`` pairs.
    """

    launches: list[tuple[dict, bool]] = []

    def record(self, commands, control=False, **_kwargs):
        launches.append((dict(commands), bool(control)))
        return []

    monkeypatch.setattr(CodeExecutor, "start_commands", record)
    return launches
