"""Dialog that collects one project-clone request and previews its outcome."""

from __future__ import annotations

from pathlib import Path
from string import Formatter

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.project_clone_service import (
    CloneIssue,
    CloneSourceSummary,
    ProjectCloneOptions,
    ProjectClonePlan,
    ProjectCloneService,
)
from gui_qt.independent_windows import make_independent
from gui_qt.i18n import (
    MESSAGES,
    LanguageController,
    get_or_create_language_controller,
    protect_user_text,
)
from gui_qt.theme import configure_data_grid, set_button_role, set_label_tone

_PREVIEW_DELAY_MS = 150


def format_size(size_bytes: int) -> str:
    """Return a compact, language-neutral size such as ``820 KB``."""

    value = float(max(0, int(size_bytes)))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit in {"B", "KB"} else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"  # pragma: no cover


def describe_clone_issue(language: LanguageController, issue: CloneIssue) -> str:
    """Translate one service finding into user-facing text."""

    params = dict(issue.params)
    for key in ("required", "available"):
        if key in params:
            params[key] = format_size(params[key])
    key = f"clone.issue.{issue.code}"
    template = MESSAGES.get(key, {}).get(language.language)
    if template is None:
        return language.tr("clone.issue.failed", error=f"{issue.code} {issue.params}")
    used = {field for _text, field, _spec, _conv in Formatter().parse(template) if field}
    try:
        return language.tr(key, **{name: params.get(name, "") for name in used})
    except Exception:
        return language.tr("clone.issue.failed", error=f"{issue.code} {issue.params}")


def grouped_warning_lines(
    language: LanguageController,
    warnings: tuple[CloneIssue, ...],
) -> list[str]:
    """One line per warning kind, so many similar findings stay readable."""

    lines: list[str] = []
    by_code: dict[str, list[CloneIssue]] = {}
    for issue in warnings:
        by_code.setdefault(issue.code, []).append(issue)
    for code, issues in by_code.items():
        if len(issues) == 1:
            lines.append(describe_clone_issue(language, issues[0]))
        elif code == "constant_path_missing":
            lines.append(
                language.tr(
                    "clone.issue.constant_path_missing_many",
                    count=len(issues),
                    names=", ".join(str(issue.params["name"]) for issue in issues),
                )
            )
        elif code == "filter_columns_missing":
            lines.append(
                language.tr(
                    "clone.issue.filter_columns_missing_many",
                    count=len(issues),
                    items=", ".join(
                        f"{issue.params['module']} ({issue.params['columns']})"
                        for issue in issues
                    ),
                )
            )
        else:
            lines.extend(describe_clone_issue(language, issue) for issue in issues)
    return lines


def _suggest_name(source: str, taken: set[str]) -> str:
    base = f"{source}_copy"
    candidate = base
    number = 2
    while candidate in taken:
        candidate = f"{base}{number}"
        number += 1
    return candidate


class ProjectCloneDialog(QDialog):
    """Collect options; the caller runs the clone with :meth:`options`."""

    def __init__(
        self,
        service: ProjectCloneService,
        source_name: str,
        *,
        language: LanguageController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        make_independent(self)
        self.setObjectName("projectCloneDialog")
        self.service = service
        self.source_name = source_name
        self.language = language or get_or_create_language_controller()
        self.summary: CloneSourceSummary = service.inspect(source_name)
        self.plan: ProjectClonePlan | None = None
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(_PREVIEW_DELAY_MS)
        self._preview_timer.timeout.connect(self.refresh_preview)
        self._build_ui()
        self._populate()
        self.retranslate_ui()
        self.language.languageChanged.connect(self.retranslate_ui)
        self.refresh_preview()
        self.resize(720, 760)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 16)
        outer.setSpacing(12)

        self.intro_label = QLabel("", self)
        self.intro_label.setObjectName("projectCloneIntro")
        self.intro_label.setWordWrap(True)
        protect_user_text(self.intro_label, "text")
        outer.addWidget(self.intro_label)

        scroll = QScrollArea(self)
        scroll.setObjectName("projectCloneScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget(scroll)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 6, 0)
        body_layout.setSpacing(12)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # New project ---------------------------------------------------
        self.target_box = QGroupBox("", body)
        target_form = QFormLayout(self.target_box)
        target_form.setContentsMargins(10, 10, 10, 10)
        target_form.setSpacing(8)
        self.name_label = QLabel("", self.target_box)
        self.name_edit = QLineEdit(self.target_box)
        self.name_edit.setObjectName("projectCloneName")
        protect_user_text(self.name_edit, "text")
        target_form.addRow(self.name_label, self.name_edit)
        self.location_label = QLabel("", self.target_box)
        location_row = QHBoxLayout()
        location_row.setSpacing(6)
        self.location_edit = QLineEdit(self.target_box)
        self.location_edit.setObjectName("projectCloneLocation")
        protect_user_text(self.location_edit, "text")
        self.browse_button = QPushButton("", self.target_box)
        self.browse_button.setObjectName("projectCloneBrowse")
        location_row.addWidget(self.location_edit, 1)
        location_row.addWidget(self.browse_button)
        target_form.addRow(self.location_label, location_row)
        self.target_path_label = QLabel("", self.target_box)
        self.target_path_label.setObjectName("projectCloneTargetPath")
        self.target_path_label.setProperty("role", "tertiary")
        self.target_path_label.setWordWrap(True)
        protect_user_text(self.target_path_label, "text")
        target_form.addRow("", self.target_path_label)
        body_layout.addWidget(self.target_box)

        # Constants -----------------------------------------------------
        self.constants_box = QGroupBox("", body)
        constants_layout = QVBoxLayout(self.constants_box)
        constants_layout.setContentsMargins(10, 10, 10, 10)
        self.constants_hint = QLabel("", self.constants_box)
        self.constants_hint.setProperty("role", "secondary")
        self.constants_hint.setWordWrap(True)
        constants_layout.addWidget(self.constants_hint)
        self.constants_table = QTableWidget(0, 2, self.constants_box)
        configure_data_grid(self.constants_table, row_height=32)
        self.constants_table.setObjectName("projectCloneConstants")
        self.constants_table.verticalHeader().setVisible(False)
        self.constants_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.constants_table.horizontalHeader().setStretchLastSection(True)
        self.constants_table.setAlternatingRowColors(True)
        constants_layout.addWidget(self.constants_table)
        body_layout.addWidget(self.constants_box)

        # Modules -------------------------------------------------------
        self.modules_box = QGroupBox("", body)
        modules_layout = QVBoxLayout(self.modules_box)
        modules_layout.setContentsMargins(10, 10, 10, 10)
        self.modules_list = QListWidget(self.modules_box)
        self.modules_list.setObjectName("projectCloneModules")
        protect_user_text(self.modules_list, "items")
        modules_layout.addWidget(self.modules_list)
        module_options = QHBoxLayout()
        self.keep_raters_box = QCheckBox("", self.modules_box)
        self.keep_raters_box.setChecked(True)
        self.keep_filters_box = QCheckBox("", self.modules_box)
        self.keep_filters_box.setChecked(True)
        module_options.addWidget(self.keep_raters_box)
        module_options.addWidget(self.keep_filters_box)
        module_options.addStretch(1)
        modules_layout.addLayout(module_options)
        self.ratings_box = QCheckBox("", self.modules_box)
        self.ratings_box.setObjectName("projectCloneRatings")
        modules_layout.addWidget(self.ratings_box)
        body_layout.addWidget(self.modules_box)

        # Tables --------------------------------------------------------
        self.tables_box = QGroupBox("", body)
        tables_layout = QVBoxLayout(self.tables_box)
        tables_layout.setContentsMargins(10, 10, 10, 10)
        self.master_group = QButtonGroup(self)
        self.master_none = QRadioButton("", self.tables_box)
        self.master_structure = QRadioButton("", self.tables_box)
        self.master_full = QRadioButton("", self.tables_box)
        for mode, button in (
            ("none", self.master_none),
            ("structure", self.master_structure),
            ("full", self.master_full),
        ):
            button.setProperty("cloneMode", mode)
            self.master_group.addButton(button)
            tables_layout.addWidget(button)
        self.other_tables_label = QLabel("", self.tables_box)
        self.other_tables_label.setProperty("role", "secondary")
        tables_layout.addWidget(self.other_tables_label)
        self.other_tables_list = QListWidget(self.tables_box)
        self.other_tables_list.setObjectName("projectCloneOtherTables")
        protect_user_text(self.other_tables_list, "items")
        tables_layout.addWidget(self.other_tables_list)
        self.other_settings_box = QCheckBox("", self.tables_box)
        self.other_settings_box.setChecked(True)
        tables_layout.addWidget(self.other_settings_box)
        body_layout.addWidget(self.tables_box)
        body_layout.addStretch(1)

        # Check + buttons ----------------------------------------------
        self.check_label = QLabel("", self)
        self.check_label.setObjectName("projectCloneCheck")
        self.check_label.setWordWrap(True)
        self.check_label.setTextFormat(Qt.TextFormat.PlainText)
        protect_user_text(self.check_label, "text")
        outer.addWidget(self.check_label)
        bottom = QHBoxLayout()
        self.open_after_box = QCheckBox("", self)
        self.open_after_box.setChecked(True)
        bottom.addWidget(self.open_after_box)
        bottom.addStretch(1)
        self.buttons = QDialogButtonBox(self)
        self.cancel_button = self.buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.clone_button = self.buttons.addButton(
            "", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.clone_button.setObjectName("projectCloneSubmit")
        set_button_role(self.clone_button, "primary")
        set_button_role(self.cancel_button, "secondary")
        bottom.addWidget(self.buttons)
        outer.addLayout(bottom)

        self.buttons.accepted.connect(self._accept_if_valid)
        self.buttons.rejected.connect(self.reject)
        self.browse_button.clicked.connect(self._browse_location)
        for edit in (self.name_edit, self.location_edit):
            edit.textChanged.connect(self._schedule_preview)
        self.constants_table.itemChanged.connect(self._schedule_preview)
        self.modules_list.itemChanged.connect(self._schedule_preview)
        self.other_tables_list.itemChanged.connect(self._schedule_preview)
        for box in (
            self.keep_raters_box,
            self.keep_filters_box,
            self.ratings_box,
            self.other_settings_box,
        ):
            box.toggled.connect(self._schedule_preview)
        self.master_group.buttonToggled.connect(lambda *_args: self._schedule_preview())

    def _populate(self) -> None:
        summary = self.summary
        self.name_edit.setText(
            _suggest_name(summary.project_name, set(self.service.project_service.registry.projects))
        )
        self.location_edit.setText(str(summary.project_path.parent))

        self.constants_table.blockSignals(True)
        self.constants_table.setRowCount(len(summary.constants))
        for row, (name, value) in enumerate(summary.constants.items()):
            name_item = QTableWidgetItem(name)
            name_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            name_item.setCheckState(Qt.CheckState.Checked)
            name_item.setData(Qt.ItemDataRole.UserRole, name)
            value_item = QTableWidgetItem("" if value is None else str(value))
            value_item.setData(Qt.ItemDataRole.UserRole, value)
            self.constants_table.setItem(row, 0, name_item)
            self.constants_table.setItem(row, 1, value_item)
        self.constants_table.blockSignals(False)
        self.constants_table.resizeColumnToContents(0)
        self.constants_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Interactive
        )
        self.constants_table.setColumnWidth(
            0, self.constants_table.columnWidth(0) + 28
        )
        visible_rows = max(1, min(len(summary.constants), 6))
        self.constants_table.setFixedHeight(
            self.constants_table.horizontalHeader().sizeHint().height()
            + visible_rows * (self.fontMetrics().height() + 14)
            + 2 * self.constants_table.frameWidth()
            + 2
        )
        self.constants_box.setVisible(bool(summary.constants))

        self.modules_list.blockSignals(True)
        for module in summary.modules:
            rater = module.rater or "—"
            item = QListWidgetItem(f"{module.label} · {module.name} · {rater}")
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, module.module_id)
            self.modules_list.addItem(item)
        self.modules_list.blockSignals(False)
        self._fit_list(self.modules_list, 8)

        has_master = summary.master_list is not None
        self.master_structure.setEnabled(has_master)
        self.master_full.setEnabled(has_master)
        (self.master_full if has_master else self.master_none).setChecked(True)

        self.other_tables_list.blockSignals(True)
        for table in summary.other_tables:
            item = QListWidgetItem(f"{table.file_name}  ({format_size(table.size_bytes)})")
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, table.file_name)
            self.other_tables_list.addItem(item)
        self.other_tables_list.blockSignals(False)
        has_others = bool(summary.other_tables)
        self.other_tables_label.setVisible(has_others)
        self.other_tables_list.setVisible(has_others)
        self._fit_list(self.other_tables_list, 5)
        self.ratings_box.setEnabled(summary.rating_bytes > 0)
        self.other_settings_box.setVisible(
            any(value not in (None, {}, [], "") for value in summary.other_settings.values())
        )

    def _row_height(self) -> int:
        return self.fontMetrics().height() + 12

    def _fit_list(self, widget: QListWidget, max_rows: int) -> None:
        row_height = self._row_height()
        for row in range(widget.count()):
            widget.item(row).setSizeHint(QSize(0, row_height))
        rows = max(1, min(widget.count(), max_rows))
        widget.setFixedHeight(rows * row_height + 2 * widget.frameWidth() + 4)

    def retranslate_ui(self, _language: str | None = None) -> None:
        tr = self.language.tr
        self.setWindowTitle(tr("clone.title"))
        self.intro_label.setText(tr("clone.intro", source=self.source_name))
        self.target_box.setTitle(tr("clone.section.target"))
        self.name_label.setText(tr("clone.name"))
        self.location_label.setText(tr("clone.location"))
        self.browse_button.setText(tr("clone.browse"))
        self.constants_box.setTitle(tr("clone.constants"))
        self.constants_hint.setText(tr("clone.constants_hint"))
        self.constants_table.setHorizontalHeaderLabels(
            [tr("clone.constants.name"), tr("clone.constants.value")]
        )
        self.modules_box.setTitle(tr("clone.modules"))
        self.keep_raters_box.setText(tr("clone.keep_raters"))
        self.keep_filters_box.setText(tr("clone.keep_filters"))
        self.tables_box.setTitle(tr("clone.tables"))
        self.master_none.setText(tr("clone.master.none"))
        self.master_structure.setText(tr("clone.master.structure"))
        master_size = (
            format_size(self.summary.master_list.size_bytes)
            if self.summary.master_list is not None
            else "0 B"
        )
        self.master_full.setText(tr("clone.master.full", size=master_size))
        self.other_tables_label.setText(tr("clone.other_tables"))
        self.other_settings_box.setText(tr("clone.other_settings"))
        self.open_after_box.setText(tr("clone.open_after"))
        self.clone_button.setText(tr("clone.submit"))
        self.cancel_button.setText(tr("clone.cancel"))
        self._update_ratings_text()
        self._render_plan()

    def _update_ratings_text(self) -> None:
        self.ratings_box.setText(
            self.language.tr(
                "clone.ratings",
                size=format_size(self._selected_rating_bytes()),
            )
        )

    def _selected_rating_bytes(self) -> int:
        selected = set(self.options().module_ids)
        return sum(
            module.rating_bytes
            for module in self.summary.modules
            if module.module_id in selected
        )

    # --------------------------------------------------------------- state
    def _browse_location(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self,
            self.language.tr("clone.location"),
            self.location_edit.text(),
        )
        if directory:
            self.location_edit.setText(directory)

    def options(self) -> ProjectCloneOptions:
        constants: dict[str, object] = {}
        for row in range(self.constants_table.rowCount()):
            name_item = self.constants_table.item(row, 0)
            value_item = self.constants_table.item(row, 1)
            if name_item is None or name_item.checkState() != Qt.CheckState.Checked:
                continue
            name = str(name_item.data(Qt.ItemDataRole.UserRole))
            original = value_item.data(Qt.ItemDataRole.UserRole) if value_item else None
            text = value_item.text() if value_item is not None else ""
            # Keep the original value (and its JSON type) unless it was edited.
            constants[name] = (
                original
                if original is not None and str(original) == text
                else text
            )
        module_ids = tuple(
            str(self.modules_list.item(row).data(Qt.ItemDataRole.UserRole))
            for row in range(self.modules_list.count())
            if self.modules_list.item(row).checkState() == Qt.CheckState.Checked
        )
        other_tables = tuple(
            str(self.other_tables_list.item(row).data(Qt.ItemDataRole.UserRole))
            for row in range(self.other_tables_list.count())
            if self.other_tables_list.item(row).checkState() == Qt.CheckState.Checked
        )
        checked = self.master_group.checkedButton()
        master_mode = str(checked.property("cloneMode")) if checked is not None else "none"
        return ProjectCloneOptions(
            new_name=self.name_edit.text().strip(),
            location=Path(self.location_edit.text().strip() or "."),
            constants=constants,
            copy_other_settings=self.other_settings_box.isChecked()
            or not self.other_settings_box.isVisible(),
            module_ids=module_ids,
            keep_raters=self.keep_raters_box.isChecked(),
            keep_module_filters=self.keep_filters_box.isChecked(),
            master_list=master_mode,
            other_tables=other_tables,
            copy_ratings=self.ratings_box.isEnabled() and self.ratings_box.isChecked(),
        )

    @property
    def open_after(self) -> bool:
        return self.open_after_box.isChecked()

    def _schedule_preview(self, *_args) -> None:
        self._update_ratings_text()
        self._preview_timer.start()

    def refresh_preview(self) -> None:
        self._preview_timer.stop()
        options = self.options()
        self.target_path_label.setText(
            self.language.tr(
                "clone.target_path",
                path=str(self.service.target_path(options)),
            )
        )
        try:
            self.plan = self.service.plan(
                self.source_name,
                options,
                summary=self.summary,
            )
        except Exception as exc:  # unexpected read failure: show, block submit
            self.plan = None
            self.check_label.setText(
                self.language.tr("clone.issue.failed", error=str(exc))
            )
            set_label_tone(self.check_label, "error")
            self.clone_button.setEnabled(False)
            return
        self._render_plan()

    def _render_plan(self) -> None:
        plan = self.plan
        if plan is None:
            return
        lines: list[str] = []
        for issue in plan.errors:
            lines.append("✕ " + describe_clone_issue(self.language, issue))
        for text in grouped_warning_lines(self.language, plan.warnings):
            lines.append("! " + text)
        if not plan.errors:
            lines.append(
                self.language.tr(
                    "clone.summary",
                    files=plan.file_count,
                    size=format_size(plan.total_bytes),
                )
            )
        self.check_label.setText("\n".join(lines))
        set_label_tone(
            self.check_label,
            "error" if plan.errors else "secondary",
        )
        self.clone_button.setEnabled(plan.can_clone)

    def _accept_if_valid(self) -> None:
        self.refresh_preview()
        if self.plan is not None and self.plan.can_clone:
            self.accept()


__all__ = [
    "ProjectCloneDialog",
    "describe_clone_issue",
    "format_size",
    "grouped_warning_lines",
]
