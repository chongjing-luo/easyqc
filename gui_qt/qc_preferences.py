"""Per-user QC window preferences kept in Qt settings (like the UI language)."""

from __future__ import annotations

import hashlib
import os

from PySide6.QtCore import QSettings


AUTO_OPEN_VIEWER_ON_START_KEY = "qc/autoOpenViewerOnStart"
# Right-click "仅执行命令"/"调试命令" in the lists: close the viewers opened
# that way before opening the next one. Off by default, so several items can
# be compared side by side; QC windows follow the module's own switch.
ROW_COMMANDS_CLOSE_PREVIOUS_KEY = "qc/rowCommandsClosePrevious"
# Where each module's QC was last (per project folder and module), so the
# next "Start QC" resumes there; the first start begins at the first item.
LAST_QC_ENTRY_GROUP = "qc/lastEntry"


def auto_open_viewer_on_start(settings: QSettings) -> bool:
    """Whether "Start QC" opens the current item's viewer; on by default."""

    if not isinstance(settings, QSettings):
        raise TypeError("auto_open_viewer_on_start requires QSettings")
    return bool(settings.value(AUTO_OPEN_VIEWER_ON_START_KEY, True, type=bool))


def set_auto_open_viewer_on_start(settings: QSettings, enabled: bool) -> None:
    if not isinstance(settings, QSettings):
        raise TypeError("set_auto_open_viewer_on_start requires QSettings")
    if not isinstance(enabled, bool):
        raise TypeError("enabled must be bool")
    settings.setValue(AUTO_OPEN_VIEWER_ON_START_KEY, enabled)
    settings.sync()


def row_commands_close_previous(settings: QSettings) -> bool:
    """Whether a right-click command first closes earlier right-click viewers.

    Off by default: images opened from the lists stay open for comparison,
    whatever the module's "重新启动前关闭" (which applies to QC windows).
    """

    if not isinstance(settings, QSettings):
        raise TypeError("row_commands_close_previous requires QSettings")
    return bool(settings.value(ROW_COMMANDS_CLOSE_PREVIOUS_KEY, False, type=bool))


def set_row_commands_close_previous(settings: QSettings, enabled: bool) -> None:
    if not isinstance(settings, QSettings):
        raise TypeError("set_row_commands_close_previous requires QSettings")
    if not isinstance(enabled, bool):
        raise TypeError("enabled must be bool")
    settings.setValue(ROW_COMMANDS_CLOSE_PREVIOUS_KEY, enabled)
    settings.sync()


def _last_qc_entry_key(project_path: str | os.PathLike[str], module_name: str) -> str:
    # Hashed so any folder or module name is a valid settings key.
    identity = f"{os.fspath(project_path)}\0{module_name}".encode("utf-8")
    return f"{LAST_QC_ENTRY_GROUP}/{hashlib.sha1(identity).hexdigest()}"


def last_qc_entry(
    settings: QSettings,
    project_path: str | os.PathLike[str] | None,
    module_name: str,
) -> str:
    """The easyqcid this module's QC was last on in this project, or ``""``."""

    if not isinstance(settings, QSettings):
        raise TypeError("last_qc_entry requires QSettings")
    if project_path is None or not str(module_name).strip():
        return ""
    value = settings.value(_last_qc_entry_key(project_path, str(module_name)), "")
    return str(value or "").strip()


def remember_qc_entry(
    settings: QSettings,
    project_path: str | os.PathLike[str] | None,
    module_name: str,
    easyqcid: str,
) -> None:
    if not isinstance(settings, QSettings):
        raise TypeError("remember_qc_entry requires QSettings")
    identity = str(easyqcid or "").strip()
    if project_path is None or not str(module_name).strip() or not identity:
        return
    # No sync() here: this runs on every move, and QSettings writes itself
    # out shortly after and when the application quits.
    settings.setValue(_last_qc_entry_key(project_path, str(module_name)), identity)


__all__ = [
    "AUTO_OPEN_VIEWER_ON_START_KEY",
    "ROW_COMMANDS_CLOSE_PREVIOUS_KEY",
    "LAST_QC_ENTRY_GROUP",
    "auto_open_viewer_on_start",
    "last_qc_entry",
    "remember_qc_entry",
    "set_auto_open_viewer_on_start",
]
