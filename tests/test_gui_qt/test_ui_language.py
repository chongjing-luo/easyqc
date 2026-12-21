"""The language EasyQC starts in, shared by the window and the command line."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QLocale, QSettings

from utils import ui_language


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("zh_CN.UTF-8", "zh_CN"),
        ("zh-Hant-TW", "zh_CN"),
        ("zh", "zh_CN"),
        ("en_US.UTF-8", "en"),
        ("de_DE", "en"),
        ("zh_CN:en_US", "zh_CN"),
        ("C", None),
        ("POSIX", None),
        ("", None),
    ],
)
def test_language_for_tag(tag, expected):
    assert ui_language.language_for_tag(tag) == expected


def test_environment_language_follows_gettext_order(monkeypatch):
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)
    assert ui_language.environment_language() == "en"

    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    assert ui_language.environment_language() == "zh_CN"
    monkeypatch.setenv("LC_ALL", "C")  # no language: keep looking
    assert ui_language.environment_language() == "zh_CN"
    monkeypatch.setenv("LANGUAGE", "en_GB:zh_CN")
    assert ui_language.environment_language() == "en"


def test_locale_uses_the_preferred_ui_language():
    assert ui_language.language_for_locale(QLocale("zh_TW")) == "zh_CN"
    assert ui_language.language_for_locale(QLocale("fr_FR")) == "en"
    assert ui_language.language_for_locale(QLocale("C")) == "en"


def test_saved_choice_wins_and_nothing_is_written(tmp_path, monkeypatch):
    path = tmp_path / "EasyQC.ini"
    monkeypatch.setattr(ui_language, "system_language", lambda: "en")

    settings = QSettings(str(path), QSettings.IniFormat)
    assert ui_language.startup_language(settings) == "en"
    assert settings.value(ui_language.LANGUAGE_SETTING_KEY) is None

    settings.setValue(ui_language.LANGUAGE_SETTING_KEY, "zh_CN")
    assert ui_language.startup_language(settings) == "zh_CN"

    settings.setValue(ui_language.LANGUAGE_SETTING_KEY, "xx")
    assert ui_language.startup_language(settings) == "en"
