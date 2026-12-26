"""Where the interface settings are kept."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_WRITE = """
from PySide6.QtCore import QCoreApplication, QSettings
from utils.ui_language import application_settings, saved_language
application_settings().setValue("ui/language", "en")
QCoreApplication.setOrganizationName("EasyQC")
QCoreApplication.setApplicationName("EasyQC")
plain = QSettings()
print(plain.fileName(), plain.value("ui/language"), saved_language())
"""


def test_a_test_can_keep_the_interface_settings_in_its_own_folder(tmp_path) -> None:
    folder = tmp_path / "settings"
    printed = subprocess.run(
        [sys.executable, "-c", _WRITE],
        cwd=ROOT,
        env={**os.environ, "EASYQC_SETTINGS_DIR": str(folder)},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()

    assert Path(printed[0]) == folder / "EasyQC" / "EasyQC.ini"
    assert Path(printed[0]).is_file()
    assert printed[1:] == ["en", "en"]
