"""QC-list import validation errors must be fully English in the English UI.

Patterns reviewer R2-8 saw two of these messages untranslated.  Each case
raises the real error from production code and checks the English
presentation contains no Han characters.
"""

from __future__ import annotations

import re

import pytest
from PySide6.QtCore import QSettings

from core.configuration_service import ConfigurationService
from gui_qt.i18n import LanguageController
from models.folder_match import FolderMatchRequest


_HAN = re.compile(r"[㐀-鿿]")


def _folder_request(**changes):
    values = {
        "target_kind": "both",
        "match_kind": "contains",
        "pattern": "T1",
        "scope": "all",
        "exact_depth": 1,
        "item_column": "matched_item",
        "parent_column": "relative_parent",
    }
    values.update(changes)
    return FolderMatchRequest(**values)


@pytest.fixture
def english(tmp_path):
    settings = QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat)
    return LanguageController(settings=settings, language="en")


@pytest.mark.parametrize(
    "changes",
    [
        {"target_kind": "link"},
        {"match_kind": "python"},
        {"pattern": ""},
        {"scope": "nearby"},
        {"exact_depth": 0},
        {"exact_depth": 1.5},
        {"item_column": "not a field"},
        {"item_column": 3},
        {"parent_column": "class"},
        {"parent_column": 3},
        {"item_column": "same_name", "parent_column": "same_name"},
    ],
)
def test_folder_match_errors_are_english(english, changes):
    with pytest.raises((TypeError, ValueError)) as caught:
        _folder_request(**changes)

    translated = english.translate_source(str(caught.value))

    assert translated != str(caught.value)
    assert not _HAN.search(translated), translated


@pytest.mark.parametrize("name", ["", "Head Motion", "1st_scan"])
def test_single_column_field_name_error_is_english_and_explains_rule(
    english,
    name,
):
    with pytest.raises(Exception) as caught:
        ConfigurationService._import_column_name(name)

    translated = english.translate_source(str(caught.value))

    assert not _HAN.search(translated), translated
    assert repr(name) in translated
    assert "letters, digits and underscores" in translated
