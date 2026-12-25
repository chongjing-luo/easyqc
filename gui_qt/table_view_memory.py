"""What a person set in the tables of a project, kept between runs.

Columns (order, hidden, pinned, widths), filter and sorting of the QC list and
of the QC results. They belong to the person, not to the project: stored in the
person's own Qt settings, like the interface language, so people who share a
project do not change each other's tables.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings

from models.table_view_state import (
    TableViewState,
    TableViewStateContractError,
    normalize_table_view_state_payload,
)
from utils.logger import log_warning

# Not "qc_list": views kept under that name show the ratings beside the list.
QC_LIST = "master_list"
RESULTS = {"wide": "results_wide", "long": "results_long"}
_RESULTS_MODE = "results_mode"


@dataclass(frozen=True)
class SavedTableView:
    """``hide_empty``: columns that a filter leaves blank are not shown."""

    state: TableViewState
    hide_empty: bool = True


class TableViewMemory:
    """Reads and writes the views of one person, by project folder."""

    def __init__(self, settings: QSettings) -> None:
        self._settings = settings

    @staticmethod
    def _key(project: Path, name: str) -> str:
        # A path is no settings key: its "/" would make groups.
        folder = hashlib.sha256(str(project).encode("utf-8")).hexdigest()[:16]
        return f"tableViews/{folder}/{name}"

    def save(self, project: Path, table: str, view: SavedTableView) -> None:
        try:
            state = view.state.to_json_object()
        except TableViewStateContractError as exc:
            log_warning(f"The view of table {table} was not kept: {exc}")
            return
        text = json.dumps({"state": state, "hide_empty": view.hide_empty}, ensure_ascii=False)
        key = self._key(project, table)
        if self._settings.value(key) != text:
            self._settings.setValue(key, text)

    def load(self, project: Path, table: str) -> SavedTableView | None:
        """The kept view; None when there is none or it cannot be read."""

        text = self._settings.value(self._key(project, table))
        if not text:
            return None
        try:
            record = json.loads(text)
            return SavedTableView(
                normalize_table_view_state_payload(record["state"]),
                record["hide_empty"] is not False,
            )
        except (KeyError, TypeError, ValueError) as exc:
            log_warning(f"The kept view of table {table} cannot be read and is not used: {exc}")
            return None

    def save_results_mode(self, project: Path, mode: str) -> None:
        self._settings.setValue(self._key(project, _RESULTS_MODE), mode)

    def results_mode(self, project: Path) -> str:
        mode = self._settings.value(self._key(project, _RESULTS_MODE))
        return mode if mode in RESULTS else "wide"


__all__ = ["QC_LIST", "RESULTS", "SavedTableView", "TableViewMemory"]
