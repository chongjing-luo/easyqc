"""Which language EasyQC speaks before any window exists.

Shared by the Qt interface (``gui_qt.i18n``) and the command line
(``easyqc.py``), so both use the same language. Only QtCore is imported here:
importing ``gui_qt`` would load the whole interface, which ``easyqc.py
--help`` and ``--version`` must not do.

The rule: the language the user picked in the main window,
stored in the Qt settings; otherwise the system language, Chinese for a
Chinese system and English for any other.
"""

from __future__ import annotations

import os

FALLBACK_LANGUAGE = "en"
SUPPORTED_LANGUAGES = ("zh_CN", "en")
LANGUAGE_SETTING_KEY = "ui/language"
# QSettings() inside the application resolves to this organization and name
# (gui_qt.theme.configure_application_identity).
SETTINGS_ORGANIZATION = "EasyQC"
SETTINGS_APPLICATION = "EasyQC"
# A folder for these settings instead of the usual place of the system, so
# that a test neither sees nor changes what the user has set.
SETTINGS_FOLDER_ENV = "EASYQC_SETTINGS_DIR"


def application_settings():
    """The interface settings; every ``QSettings()`` made afterwards is the same."""

    from PySide6.QtCore import QSettings

    folder = os.environ.get(SETTINGS_FOLDER_ENV, "").strip()
    if not folder:
        return QSettings(SETTINGS_ORGANIZATION, SETTINGS_APPLICATION)
    ini, user = QSettings.Format.IniFormat, QSettings.Scope.UserScope
    QSettings.setDefaultFormat(ini)
    QSettings.setPath(ini, user, folder)
    return QSettings(ini, user, SETTINGS_ORGANIZATION, SETTINGS_APPLICATION)


def language_for_tag(tag: str) -> str | None:
    """``zh_CN`` for a Chinese language tag, ``en`` for any other, None if empty."""

    normalized = str(tag or "").replace("_", "-").strip().lower()
    normalized = normalized.split(":", 1)[0].split(".", 1)[0]
    if not normalized or normalized in {"c", "posix"}:
        return None
    return "zh_CN" if normalized.split("-", 1)[0] == "zh" else "en"


def language_for_locale(locale) -> str:
    """Chinese for a Chinese locale, otherwise English.

    The first preferred UI language decides (``uiLanguages`` lists the
    system's language order on macOS and honours ``LANGUAGE`` on Linux), so a
    Chinese-language system with a non-Chinese region format still starts in
    Chinese. Traditional Chinese also maps to the Chinese interface.
    """

    for tag in [*locale.uiLanguages(), locale.name()]:
        language = language_for_tag(tag)
        if language is not None:
            return language
    return FALLBACK_LANGUAGE


def environment_language() -> str:
    """The system language from the usual variables, for when Qt is missing."""

    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        language = language_for_tag(os.environ.get(name, ""))
        if language is not None:
            return language
    return FALLBACK_LANGUAGE


def system_language() -> str:
    """The interface language to start with when the user has not chosen one."""

    try:
        from PySide6.QtCore import QLocale
    except ImportError:
        return environment_language()
    return language_for_locale(QLocale.system())


def saved_language(settings=None) -> str | None:
    """The language the user picked in the main window, if any."""

    if settings is None:
        try:
            settings = application_settings()
        except ImportError:
            return None
    stored = settings.value(LANGUAGE_SETTING_KEY)
    return str(stored) if stored is not None and str(stored) in SUPPORTED_LANGUAGES else None


def startup_language(settings=None) -> str:
    """The saved choice, otherwise the system language (nothing is written)."""

    return saved_language(settings) or system_language()


__all__ = [
    "FALLBACK_LANGUAGE",
    "LANGUAGE_SETTING_KEY",
    "SETTINGS_FOLDER_ENV",
    "SUPPORTED_LANGUAGES",
    "application_settings",
    "environment_language",
    "language_for_locale",
    "language_for_tag",
    "saved_language",
    "startup_language",
    "system_language",
]
