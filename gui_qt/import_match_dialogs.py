"""Small dialogs of the QC-list import page: columns to write, values that change."""

from __future__ import annotations

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.subject_import import ImportChanges
from gui_qt.independent_windows import make_independent
from gui_qt.i18n import list_separator, protect_user_text, translate_ui_text
from gui_qt.theme import configure_data_grid, set_button_role

MAX_CHANGE_ROWS = 2000


class ImportColumnsDialog(QDialog):
    """Choose which draft columns are written; the match column is not listed."""

    def __init__(
        self,
        columns: tuple[str, ...],
        excluded: set[str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("importColumnsDialog")
        self.setWindowTitle(translate_ui_text("写入的列"))
        make_independent(self)
        layout = QVBoxLayout(self)
        hint = QLabel(translate_ui_text("只写入勾选的列；不勾选的列留在导入表中，不写入质控总名单。"), self)
        hint.setWordWrap(True)
        hint.setProperty("role", "secondary")
        layout.addWidget(hint)
        self.list_widget = QListWidget(self)
        self.list_widget.setObjectName("importColumnsList")
        protect_user_text(self.list_widget, "items")
        for column in columns:
            item = QListWidgetItem(column, self.list_widget)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Unchecked if column in excluded else Qt.CheckState.Checked
            )
        layout.addWidget(self.list_widget, 1)
        row = QHBoxLayout()
        self.all_button = QPushButton(translate_ui_text("全选"), self)
        self.none_button = QPushButton(translate_ui_text("全不选"), self)
        row.addWidget(self.all_button)
        row.addWidget(self.none_button)
        row.addStretch(1)
        layout.addLayout(row)
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.button_box.button(QDialogButtonBox.StandardButton.Ok).setText(translate_ui_text("确定"))
        self.button_box.button(QDialogButtonBox.StandardButton.Cancel).setText(translate_ui_text("取消"))
        set_button_role(self.button_box.button(QDialogButtonBox.StandardButton.Ok), "primary")
        layout.addWidget(self.button_box)
        self.all_button.clicked.connect(lambda: self._set_all(Qt.CheckState.Checked))
        self.none_button.clicked.connect(lambda: self._set_all(Qt.CheckState.Unchecked))
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        self.resize(360, 420)

    def _set_all(self, state: Qt.CheckState) -> None:
        for index in range(self.list_widget.count()):
            self.list_widget.item(index).setCheckState(state)

    def excluded(self) -> set[str]:
        return {
            self.list_widget.item(index).text()
            for index in range(self.list_widget.count())
            if self.list_widget.item(index).checkState() != Qt.CheckState.Checked
        }


def _cell(value: object) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value)


class ImportChangesDialog(QDialog):
    """Every existing list value the import would change."""

    def __init__(self, changes: ImportChanges, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        make_independent(self)
        self.setObjectName("importChangesDialog")
        self.setWindowTitle(translate_ui_text("会改动的已有值"))
        layout = QVBoxLayout(self)
        table = changes.table
        if changes.total:
            summary = translate_ui_text("共 {count} 处：{columns}").format(
                count=f"{changes.total:,}",
                columns=list_separator().join(
                    translate_ui_text("{column} {count} 处").format(
                        column=change.column, count=f"{change.count:,}"
                    )
                    for change in changes.columns
                ),
            )
        else:
            summary = translate_ui_text("写入不会改动质控总名单中已有的值。")
        self.summary_label = QLabel(summary, self)
        self.summary_label.setObjectName("importChangesSummary")
        self.summary_label.setWordWrap(True)
        protect_user_text(self.summary_label, "text")
        layout.addWidget(self.summary_label)
        shown = table.head(MAX_CHANGE_ROWS)
        self.table = QTableWidget(len(shown), 4, self)
        configure_data_grid(self.table, row_height=36)
        self.table.setObjectName("importChangesTable")
        self.table.setHorizontalHeaderLabels(
            ["easyqcid", translate_ui_text("列"), translate_ui_text("原来的值"), translate_ui_text("导入后的值")]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        for row, record in enumerate(shown.itertuples(index=False)):
            for column, value in enumerate(record):
                self.table.setItem(row, column, QTableWidgetItem(_cell(value)))
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.resizeColumnsToContents()
        self.table.setVisible(bool(len(shown)))
        layout.addWidget(self.table, 1)
        self.more_label = QLabel(
            translate_ui_text("只显示前 {count} 处").format(count=f"{MAX_CHANGE_ROWS:,}"), self
        )
        self.more_label.setProperty("role", "secondary")
        self.more_label.setVisible(len(table) > MAX_CHANGE_ROWS)
        layout.addWidget(self.more_label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(translate_ui_text("关闭"))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(640, 460)


__all__ = ["ImportChangesDialog", "ImportColumnsDialog", "MAX_CHANGE_ROWS"]
