"""What the open project holds, and how far each module has been rated."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.module_progress import ModuleProgress
from gui_qt.i18n import LanguageController, protect_user_text
from gui_qt.theme import PALETTE, configure_data_grid

_SHARE_ROLE = int(Qt.ItemDataRole.UserRole) + 1
_NAME_ROLE = int(Qt.ItemDataRole.UserRole)


class _ProgressDelegate(QStyledItemDelegate):
    """A thin bar for the rated share of a module's list."""

    def paint(self, painter: QPainter, option, index) -> None:
        super().paint(painter, option, index)
        share = index.data(_SHARE_ROLE)
        if share is None:
            return
        area = QRectF(option.rect).adjusted(12, 0, -16, 0)
        bar = QRectF(area.left(), area.center().y() - 2.5, area.width(), 5)
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(PALETTE["border"]))
            painter.drawRoundedRect(bar, 2.5, 2.5)
            if share > 0:
                done = QRectF(bar)
                done.setWidth(max(5.0, bar.width() * min(1.0, share)))
                painter.setBrush(QColor(PALETTE["success" if share >= 1 else "primary"]))
                painter.drawRoundedRect(done, 2.5, 2.5)
        finally:
            painter.restore()


class ProjectOverview(QWidget):
    """Counts of the open project and one progress row per module."""

    moduleActivated = Signal(str)

    def __init__(self, language: LanguageController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("projectOverview")
        self._language = language
        self._counts: dict[str, int | None] | None = None
        self._progress: tuple[ModuleProgress, ...] = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.facts_label = QLabel("", self)
        self.facts_label.setObjectName("projectFacts")
        self.facts_label.setWordWrap(True)
        layout.addWidget(self.facts_label)
        self.table = QTableWidget(0, 4, self)
        self.table.setObjectName("moduleProgressTable")
        protect_user_text(self.table, "items")
        configure_data_grid(self.table)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setItemDelegateForColumn(3, _ProgressDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        for column, mode in enumerate(
            (
                QHeaderView.ResizeMode.Stretch,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.ResizeToContents,
                QHeaderView.ResizeMode.Fixed,
            )
        ):
            header.setSectionResizeMode(column, mode)
        self._fit_progress_column()
        self.table.cellDoubleClicked.connect(
            lambda row, _column: self.moduleActivated.emit(
                str(self.table.item(row, 0).data(_NAME_ROLE))
            )
        )
        layout.addWidget(self.table, 1)
        # Takes the table's place while there is nothing to list.
        self._space = QWidget(self)
        layout.addWidget(self._space, 1)
        language.languageChanged.connect(self.retranslate_ui)
        self.retranslate_ui()

    def _fit_progress_column(self) -> None:
        """A third of a wide table; in a narrow one the names come first."""

        self.table.setColumnWidth(3, max(90, self.width() // 3 - 60))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt virtual API
        super().resizeEvent(event)
        self._fit_progress_column()

    def show_project(
        self,
        *,
        entries: int,
        modules: int,
        constants: int,
        ratings: int | None,
        progress: tuple[ModuleProgress, ...],
    ) -> None:
        """Show the open project; ``ratings`` is None until they are read."""

        self._counts = {
            "entries": entries,
            "modules": modules,
            "constants": constants,
            "ratings": ratings,
        }
        self._progress = tuple(progress)
        self.retranslate_ui()

    def clear(self) -> None:
        """No open project, or another one is selected in the list."""

        self._counts = None
        self._progress = ()
        self.retranslate_ui()

    def retranslate_ui(self, _language: str | None = None) -> None:
        tr = self._language.tr
        if self._counts is None:
            self.facts_label.setProperty("role", "tertiary")
            self.facts_label.setText(tr("overview.closed"))
        else:
            self.facts_label.setProperty("role", "secondary")
            self.facts_label.setText(
                tr(
                    "overview.facts",
                    **{
                        name: "…" if count is None else count
                        for name, count in self._counts.items()
                    },
                )
            )
        self.facts_label.style().unpolish(self.facts_label)
        self.facts_label.style().polish(self.facts_label)
        self.table.setHorizontalHeaderLabels(
            [
                tr("overview.module"),
                tr("overview.rater"),
                tr("overview.rated"),
                tr("overview.progress"),
            ]
        )
        self.table.setRowCount(len(self._progress))
        for row, module in enumerate(self._progress):
            unknown = module.entries is None
            values = (
                module.label,
                module.rater or tr("overview.read_only"),
                tr("overview.filter_problem")
                if unknown
                else f"{module.rated} / {module.entries}",
                "",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(_NAME_ROLE, module.name)
                item.setToolTip(
                    tr("overview.row_tip", name=module.name) if column == 0 else value
                )
                self.table.setItem(row, column, item)
            if not unknown:
                share = module.rated / module.entries if module.entries else 0.0
                self.table.item(row, 3).setData(_SHARE_ROLE, share)
        self.table.setVisible(bool(self._progress))
        self._space.setVisible(not self._progress)


__all__ = ["ProjectOverview"]
