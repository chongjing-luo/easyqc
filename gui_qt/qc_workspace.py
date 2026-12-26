"""Compact Qt controller for one toolkit-neutral interactive QC session."""

from __future__ import annotations

import heapq
import sys
from collections.abc import Callable

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPoint,
    QSettings,
    Qt,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QFont,
    QFontMetrics,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableView,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.code_executor import viewer_startup_window
from core.qc_workflow_service import PATH_TOO_LONG_REASON, QcWorkflowService
from core.rating_service import RatingChangedElsewhereError
from gui_qt.independent_windows import show_window
from gui_qt.command_output_panel import QtCommandOutputPanel
from gui_qt.running_commands_dialog import QtRunningCommandsDialog
from gui_qt.i18n import (
    LanguageController,
    get_or_create_language_controller,
    protect_user_text,
)
from gui_qt.qc_row_context_menu import QcRowContextMenu
from gui_qt.rating_history_dialog import QtRatingHistoryDialog
from gui_qt.table_clipboard import (
    copy_selected_cells, create_copy_menu, install_table_copy_shortcut,
    prepare_cell_context_selection, selected_cell_count,
)
from gui_qt.unsaved_changes import ask_unsaved
from gui_qt.theme import CONTROL_HEIGHT, PALETTE, configure_data_grid, set_button_role
from models.qc_row_context import QcModuleMenuEntry, QcRecordMenuEntry, QcRowContext


DEFAULT_VISIBLE_QUEUE_ROWS = 8
# Queue column widths are computed from what the columns can hold (the
# queue's size, its identities, the module's score options and its number of
# tags), never by asking the model for rows: with ResizeToContents Qt reads up
# to 1000 rows on every change, which made opening a large queue and each Next
# take seconds. easyqcid takes the remaining width; every column can be
# resized by hand.
QUEUE_HEADER_PADDING = 28
QUEUE_CELL_PADDING = 28
QUEUE_TEXT_COLUMN_MAX_WIDTH = 320
# The tag column shows one mark per module tag, in tag order.
QUEUE_TAG_ON = "✓"
QUEUE_TAG_OFF = "·"
QUEUE_TAG_GAP = " "
# Identities measured for the easyqcid column's minimum width (the longest).
QUEUE_IDENTITY_SAMPLE = 64


def queue_tag_marks(flags: tuple[bool, ...]) -> str:
    """One mark per tag (checked or not), or ``""`` when none is checked."""

    if not any(flags):
        return ""
    return QUEUE_TAG_GAP.join(QUEUE_TAG_ON if flag else QUEUE_TAG_OFF for flag in flags)
DEFAULT_CONTROLLER_WIDTH = 560
DEFAULT_CONTROLLER_HEIGHT = 720
SCREEN_EDGE_MARGIN = 48


MAX_POSITIONAL_SCORE_KEYS = 9
# Score, tag and notes groups are drawn flat (title above, no frame), so their
# controls line up with the title instead of sitting in a white card.
GROUP_CONTENT_MARGINS = (0, 4, 0, 2)
_SHORTCUT_KEY_NAMES = (("Return", "Enter"), ("Left", "←"), ("Right", "→"))


class _AdaptiveLabel(QLabel):
    """One-line label that shows the longest variant fitting its width.

    Variants are ordered from most to least informative.  When even the last
    variant does not fit it is middle-elided (``elide=True``) or hidden.
    The full first variant is always available as the tooltip.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        elide: bool = True,
        minimum_chars: int = 6,
    ) -> None:
        super().__init__(parent)
        self._variants: tuple[str, ...] = ("",)
        self._elide = elide
        self._minimum_chars = minimum_chars
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.setTextFormat(Qt.TextFormat.PlainText)

    def full_text(self) -> str:
        return self._variants[0]

    def set_full_text(self, text: str) -> None:
        self.set_variants(str(text))

    def set_variants(self, *variants: str) -> None:
        cleaned = tuple(str(variant) for variant in variants) or ("",)
        changed = cleaned != self._variants
        self._variants = cleaned
        self.setToolTip(cleaned[0])
        if changed:
            self.updateGeometry()
        self._apply_fit()

    def _text_width(self, text: str) -> int:
        margins = self.contentsMargins()
        return (
            self.fontMetrics().horizontalAdvance(text)
            + margins.left()
            + margins.right()
            + 2
        )

    def sizeHint(self):  # noqa: N802
        hint = super().sizeHint()
        hint.setWidth(self._text_width(self._variants[0]))
        return hint

    def minimumSizeHint(self):  # noqa: N802
        hint = super().minimumSizeHint()
        floor = self.fontMetrics().averageCharWidth() * self._minimum_chars
        hint.setWidth(min(self._text_width(self._variants[-1]), floor))
        return hint

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_fit()

    def _apply_fit(self) -> None:
        available = max(0, self.contentsRect().width())
        metrics = self.fontMetrics()
        chosen = next(
            (
                variant
                for variant in self._variants
                if metrics.horizontalAdvance(variant) <= available
            ),
            None,
        )
        if chosen is None:
            chosen = (
                metrics.elidedText(
                    self._variants[-1],
                    Qt.TextElideMode.ElideMiddle,
                    available,
                )
                if self._elide
                else ""
            )
        if chosen != self.text():
            self.setText(chosen)


class _QcEditorScrollArea(QScrollArea):
    """Prefer the full editor height while retaining a scrollable zero minimum."""

    def sizeHint(self):  # noqa: N802
        hint = super().sizeHint()
        editor = self.widget()
        if editor is not None:
            hint.setHeight(editor.sizeHint().height() + 2 * self.frameWidth())
        return hint


class QtQcQueueModel(QAbstractTableModel):
    """Virtual read-only projection of one ordered QC queue."""

    HEADERS = ("序号", "easyqcid", "评分", "标签")

    def __init__(
        self,
        workflow: QcWorkflowService,
        language: LanguageController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.workflow = workflow
        self.language = language or get_or_create_language_controller()
        self.language.languageChanged.connect(self._retranslate_headers)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.workflow.subject_ids)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.HEADERS)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        position = index.row()
        identity = self.workflow.subject_ids[position]
        if index.column() == 3:
            return self._tag_data(identity, role)
        score, tags = self.workflow.queue_summary(identity)
        values = (position + 1, identity, score, tags)
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            return str(values[index.column()])
        if role == Qt.UserRole:
            return identity
        if role == Qt.TextAlignmentRole:
            horizontal = Qt.AlignLeft if index.column() == 1 else Qt.AlignCenter
            return horizontal | Qt.AlignVCenter
        if role == Qt.ForegroundRole and index.column() == 2 and score:
            return QColor(PALETTE["success"])
        if role == Qt.FontRole and index.column() == 2 and score:
            font = QFont()
            font.setBold(True)
            return font
        return None

    def tag_labels(self) -> tuple[str, ...]:
        return tuple(
            str(tag.label).strip()
            for tag in self.workflow.current_module.tags.values()
        )

    def _tag_data(self, identity: str, role: int):
        """The tag column: one mark per tag (✓ checked, · not), in tag order."""

        if role == Qt.UserRole:
            return identity
        if role == Qt.TextAlignmentRole:
            return Qt.AlignCenter | Qt.AlignVCenter
        if role not in (Qt.DisplayRole, Qt.ToolTipRole, Qt.ForegroundRole, Qt.FontRole):
            return None
        flags = self.workflow.queue_tag_flags(identity)
        marks = queue_tag_marks(flags)
        if role == Qt.DisplayRole:
            return marks
        if not marks:
            return None if role != Qt.ToolTipRole else ""
        if role == Qt.ToolTipRole:
            return "\n".join(
                f"{QUEUE_TAG_ON if flag else QUEUE_TAG_OFF} {label}"
                for flag, label in zip(flags, self.tag_labels())
            )
        if role == Qt.ForegroundRole:
            return QColor(PALETTE["primary"])
        font = QFont()
        font.setBold(True)
        return font

    def headerData(  # noqa: N802
        self,
        section: int,
        orientation,
        role: int = Qt.DisplayRole,
    ):
        if (
            orientation == Qt.Horizontal
            and role == Qt.DisplayRole
            and 0 <= section < len(self.HEADERS)
        ):
            return self.language.translate_source(self.HEADERS[section])
        if orientation == Qt.Horizontal and role == Qt.TextAlignmentRole:
            # As the cells below: easyqcid at the left, short marks centred.
            horizontal = Qt.AlignLeft if section == 1 else Qt.AlignCenter
            return horizontal | Qt.AlignVCenter
        if orientation == Qt.Horizontal and role == Qt.ToolTipRole and section == 3:
            # The marks' order: which tag each position stands for.
            return " / ".join(self.tag_labels()) or None
        return None

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.NoItemFlags
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable

    def identity_at(self, visible_row: int) -> str:
        if visible_row < 0 or visible_row >= self.rowCount():
            raise IndexError("QC queue row is outside the visible list")
        return self.workflow.subject_ids[visible_row]

    def visible_row_for(self, identity: str) -> int | None:
        normalized = str(identity).strip()
        if normalized == self.workflow.current_easyqcid:
            return self.workflow.current_index
        return next(
            (
                visible_row
                for visible_row, identity in enumerate(self.workflow.subject_ids)
                if identity == normalized
            ),
            None,
        )

    def current_visible_row(self) -> int | None:
        return self.workflow.current_index

    def neighbor_identity(self, identity: str, delta: int) -> str | None:
        normalized = str(identity).strip()
        row = (
            self.workflow.current_index
            if normalized == self.workflow.current_easyqcid
            else self.visible_row_for(normalized)
        )
        if row is None:
            return None
        target = row + int(delta)
        return self.identity_at(target) if 0 <= target < self.rowCount() else None

    def refresh_identity(self, identity: str) -> None:
        normalized = str(identity).strip()
        row = (
            self.workflow.current_index
            if normalized == self.workflow.current_easyqcid
            else self.visible_row_for(normalized)
        )
        if row is not None:
            self.dataChanged.emit(
                self.index(row, 2),
                self.index(row, 3),
                [Qt.DisplayRole, Qt.ToolTipRole],
            )

    def _retranslate_headers(self, _language: str) -> None:
        self.headerDataChanged.emit(
            Qt.Horizontal,
            0,
            len(self.HEADERS) - 1,
        )


class QtQcWorkspace(QWidget):
    """Render one compact QC draft; Core owns viewer and rating side effects."""

    draftStateChanged = Signal(bool)
    # The session moved to another entry (the command debugger follows it).
    currentEntryChanged = Signal(str)
    # (easyqcid, module name): write a work-journal entry about this item.
    journalRequested = Signal(str, str)

    def __init__(
        self,
        workflow: QcWorkflowService,
        parent: QWidget | None = None,
        *,
        language: LanguageController | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(workflow, QcWorkflowService):
            raise TypeError("QtQcWorkspace requires QcWorkflowService")
        self.workflow = workflow
        self.language = language or get_or_create_language_controller()
        self._loading = False
        self._manual_read_only = workflow.initial_read_only
        self._filter_busy = False
        self._score_groups: dict[str, QButtonGroup] = {}
        self.score_buttons: dict[str, dict[str | None, QPushButton]] = {}
        self._legacy_score_buttons: dict[str, QPushButton] = {}
        self.tag_boxes: dict[str, QCheckBox] = {}
        self.score_key_hint_label: QLabel | None = None
        self.row_context_provider: Callable[[str], QcRowContext] | None = None
        self.on_open_qc_module: (
            Callable[[str, QcModuleMenuEntry], None] | None
        ) = None
        self.on_open_qc_record: Callable[[QcRecordMenuEntry], None] | None = None
        self.on_execute_qc_module: Callable[[str, QcModuleMenuEntry], None] | None = None
        self.on_open_execute_qc_module: Callable[[str, QcModuleMenuEntry], None] | None = None
        self.on_debug_qc_module: Callable[[str, QcModuleMenuEntry], None] | None = None
        self.active_row_context_menu: QMenu | None = None
        self.history_dialog: QtRatingHistoryDialog | None = None
        self._history_identity: str | None = None
        self.setObjectName("qtQcWorkspace")
        self.setAccessibleName("EasyQC 质控控制器")
        # Moving to another item starts its viewer without waiting for the
        # startup window; this timer checks afterwards for one that failed.
        self._startup_check_timer = QTimer(self)
        self._startup_check_timer.setSingleShot(True)
        self._startup_check_timer.timeout.connect(self._check_viewer_startup)
        self._context_scroll_timer = QTimer(self)
        self._context_scroll_timer.setSingleShot(True)
        self._context_scroll_timer.timeout.connect(self._keep_current_row_in_context)
        self._build_ui()
        self._refresh()
        workflow.record_visits(not self._effective_read_only())
        self.language.languageChanged.connect(self.retranslate_ui)
        self.language.register_root(self)
        self.retranslate_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        # Why this session cannot save (e.g. no rater), shown for as long as
        # it applies instead of only greying out the rating controls
        #.
        self.read_only_banner = QLabel("", self)
        self.read_only_banner.setObjectName("qcReadOnlyBanner")
        self.read_only_banner.setProperty("role", "secondary")
        self.read_only_banner.setProperty("tone", "warning")
        self.read_only_banner.setWordWrap(True)
        self.read_only_banner.hide()
        layout.addWidget(self.read_only_banner)

        top = QWidget(self)
        top.setObjectName("qcQueueAndActions")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(10)

        self.queue_model = QtQcQueueModel(
            self.workflow,
            self.language,
            self,
        )
        self.queue_table = QTableView(top)
        self.queue_table.setObjectName("qcQueueTable")
        self.queue_table.setAccessibleName("质控名单")
        self.queue_table.setModel(self.queue_model)
        self.queue_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.queue_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._copy_views = (self.queue_table,)
        self._copy_shortcut = install_table_copy_shortcut(self.queue_table, self._copy_views)
        configure_data_grid(self.queue_table)
        self.queue_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.queue_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.queue_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.queue_table.verticalHeader().hide()
        header = self.queue_table.horizontalHeader()
        # Every column can be dragged; easyqcid is kept at the remaining width
        # (fit_identity_column) whenever the table or another column changes.
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(False)
        self._fitting_columns = False
        self._identity_min_width = 0
        header.sectionResized.connect(self._queue_section_resized)
        header.installEventFilter(self)
        self.queue_table.viewport().installEventFilter(self)
        self.apply_queue_column_widths()
        queue_row_height = self.queue_table.verticalHeader().defaultSectionSize()
        self._reserve_queue_rows()
        self.queue_table.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Expanding,
        )
        top_layout.addWidget(self.queue_table, 1)

        self.action_column = QWidget(top)
        self.action_column.setObjectName("qcActionColumn")
        action_layout = QVBoxLayout(self.action_column)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(7)
        self.read_only_box = QCheckBox("只读", self.action_column)
        self.read_only_box.setAccessibleName("只读模式")
        action_layout.addWidget(self.read_only_box)
        self.previous_action, self.previous_button = self._add_action_button(
            "上一个",
            QKeySequence("Alt+Left"),
            lambda: self._navigate_visible(-1),
        )
        self.next_action, self.next_button = self._add_action_button(
            "下一个",
            QKeySequence("Alt+Right"),
            lambda: self._navigate_visible(1),
        )
        self.save_action, self.save_button = self._add_action_button(
            "保存",
            QKeySequence("Ctrl+S"),
            self._save,
        )
        self.save_next_action, self.save_next_button = self._add_action_button(
            "保存并下一个",
            QKeySequence("Ctrl+Return"),
            self._save_next,
        )
        self.save_next_button.setObjectName("primaryAction")
        set_button_role(self.save_next_button, "primary")
        self.action_controls = (
            self.read_only_box,
            self.previous_button,
            self.next_button,
            self.save_button,
            self.save_next_button,
        )
        widest = max(
            control.fontMetrics().horizontalAdvance(control.text())
            for control in self.action_controls
        )
        self.action_column.setMinimumWidth(widest + 40)
        action_control_height = max(CONTROL_HEIGHT, queue_row_height)
        for index, control in enumerate(self.action_controls):
            control.setMinimumHeight(action_control_height)
            if control is self.read_only_box:
                control.setMaximumHeight(action_control_height)
                control.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            else:
                control.setSizePolicy(
                    QSizePolicy.Preferred,
                    QSizePolicy.Expanding,
                )
                action_layout.setStretch(index, 1)
        top_layout.addWidget(self.action_column)
        top.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(top, 1)

        self.editor_scroll = _QcEditorScrollArea(self)
        self.editor_scroll.setObjectName("qcEditorScroll")
        self.editor_scroll.setWidgetResizable(True)
        self.editor_scroll.setFrameShape(QFrame.NoFrame)
        self.editor_scroll.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Preferred,
        )
        editor = QWidget(self.editor_scroll)
        editor.setObjectName("qcEditor")
        editor_layout = QVBoxLayout(editor)
        editor_layout.setContentsMargins(0, 2, 0, 2)
        editor_layout.setSpacing(6)

        module = self.workflow.current_module
        for key, score in module.scores.items():
            group_box = QGroupBox(score.label, editor)
            group_box.setObjectName("scoreGroup")
            group_box.setToolTip(score.label)
            protect_user_text(group_box, "title", "toolTip")
            group_layout = QHBoxLayout(group_box)
            group_layout.setContentsMargins(*GROUP_CONTENT_MARGINS)
            group_layout.setSpacing(6)
            button_group = QButtonGroup(group_box)
            button_group.setExclusive(True)
            self._score_groups[key] = button_group
            self.score_buttons[key] = {}
            choices = [(None, "未评"), *((value, value) for value in score.allowed_values)]
            for value, label in choices:
                button = QPushButton(label, group_box)
                if value is None:
                    button.setProperty("scoreChoice", "unrated")
                else:
                    protect_user_text(
                        button,
                        "accessibleName",
                        "text",
                        "toolTip",
                    )
                button.setCheckable(True)
                button.setMinimumHeight(CONTROL_HEIGHT)
                button.setMinimumWidth(72)
                button.setAccessibleName(f"{score.label}: {label}")
                button.setToolTip(label)
                button_group.addButton(button)
                self.score_buttons[key][value] = button
                group_layout.addWidget(button)
                button.toggled.connect(
                    lambda checked, score_key=key, score_value=value: self._score_changed(
                        score_key,
                        score_value,
                        checked,
                    )
                )
            legacy_button = QPushButton("", group_box)
            legacy_button.setCheckable(True)
            legacy_button.setEnabled(False)
            legacy_button.hide()
            button_group.addButton(legacy_button)
            self._legacy_score_buttons[key] = legacy_button
            group_layout.addWidget(legacy_button)
            group_layout.addStretch(1)
            if len(module.scores) == 1:
                self.score_key_hint_label = _AdaptiveLabel(
                    group_box,
                    elide=False,
                    minimum_chars=0,
                )
                self.score_key_hint_label.setObjectName("qcShortcutHint")
                self.score_key_hint_label.setSizePolicy(
                    QSizePolicy.Ignored,
                    QSizePolicy.Preferred,
                )
                self.score_key_hint_label.setAlignment(
                    Qt.AlignRight | Qt.AlignVCenter
                )
                protect_user_text(self.score_key_hint_label, "text", "toolTip")
                group_layout.addWidget(self.score_key_hint_label, 1)
            editor_layout.addWidget(group_box)

        if module.tags:
            tags_box = QGroupBox("标签", editor)
            tags_box.setObjectName("tagGroup")
            tags_box_layout = QVBoxLayout(tags_box)
            tags_box_layout.setContentsMargins(*GROUP_CONTENT_MARGINS)
            self.tags_scroll = QScrollArea(tags_box)
            self.tags_scroll.setObjectName("qcTagsScroll")
            self.tags_scroll.setAccessibleName("质控标签")
            self.tags_scroll.setFrameShape(QFrame.NoFrame)
            self.tags_scroll.setWidgetResizable(True)
            self.tags_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.tags_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)

            tags_content = QWidget(self.tags_scroll)
            tags_layout = QHBoxLayout(tags_content)
            tags_layout.setContentsMargins(0, 0, 0, 0)
            tags_layout.setSpacing(18)
            for key, tag in module.tags.items():
                checkbox = QCheckBox(tag.label, tags_content)
                protect_user_text(
                    checkbox,
                    "text",
                    "toolTip",
                )
                checkbox.setAccessibleName(f"质控标签: {tag.label}")
                checkbox.setToolTip(tag.label)
                checkbox.toggled.connect(
                    lambda checked, tag_key=key: self._tag_changed(tag_key, checked)
                )
                self.tag_boxes[key] = checkbox
                tags_layout.addWidget(checkbox)
            tags_layout.addStretch(1)
            tags_layout.activate()
            tags_content.setMinimumSize(tags_content.sizeHint())
            self.tags_scroll.setWidget(tags_content)
            tags_scroll_height = (
                tags_content.sizeHint().height()
                + self.tags_scroll.horizontalScrollBar().sizeHint().height()
                + 2 * self.tags_scroll.frameWidth()
            )
            self.tags_scroll.setFixedHeight(tags_scroll_height)
            tags_box_layout.addWidget(self.tags_scroll)
            editor_layout.addWidget(tags_box)

        self._install_score_shortcuts(module)

        notes_box = QGroupBox("备注", editor)
        notes_box.setObjectName("notesGroup")
        notes_layout = QVBoxLayout(notes_box)
        notes_layout.setContentsMargins(*GROUP_CONTENT_MARGINS)
        self.notes_edit = QTextEdit(notes_box)
        self.notes_edit.setObjectName("qcNotes")
        self.notes_edit.setAccessibleName("质控备注")
        self.notes_edit.setPlaceholderText("填写简短备注…")
        self.notes_edit.setMinimumHeight(90)
        notes_layout.addWidget(self.notes_edit)
        editor_layout.addWidget(notes_box)
        editor_layout.addStretch(1)
        self.editor_scroll.setWidget(editor)
        layout.addWidget(self.editor_scroll)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("qcError")
        self.error_label.setProperty("role", "error")
        self.error_label.setAccessibleName("质控操作错误")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.queue_table.doubleClicked.connect(self._queue_double_clicked)
        self.queue_table.customContextMenuRequested.connect(
            self._open_queue_context_menu
        )
        self.read_only_box.toggled.connect(self._read_only_changed)
        self.notes_edit.textChanged.connect(self._notes_changed)

    def _install_score_shortcuts(self, module) -> None:
        """Bind number keys to the options of a single-score module.

        Single-character numeric options use their own digit (``0``–``4``);
        other option sets use positional digits ``1``–``9``.  Text editors keep
        typed digits because they accept the shortcut override for printable
        characters.
        """

        self.score_shortcut_actions: list[QAction] = []
        self.score_shortcut_keys: tuple[str, ...] = ()
        if len(module.scores) != 1:
            return
        score_key, score = next(iter(module.scores.items()))
        values = tuple(str(value) for value in score.allowed_values)
        if not values:
            return
        if all(len(value) == 1 and value in "0123456789" for value in values) and len(
            set(values)
        ) == len(values):
            mapping = tuple((value, value) for value in values)
        else:
            mapping = tuple(
                (str(position + 1), value)
                for position, value in enumerate(values[:MAX_POSITIONAL_SCORE_KEYS])
            )
        for key_text, value in mapping:
            action = QAction(self)
            action.setShortcut(QKeySequence(key_text))
            action.setShortcutContext(Qt.WindowShortcut)
            action.triggered.connect(
                lambda _checked=False, target_key=score_key, target_value=value: (
                    self._choose_score_from_key(target_key, target_value)
                )
            )
            self.addAction(action)
            self.score_shortcut_actions.append(action)
        self.score_shortcut_keys = tuple(key_text for key_text, _value in mapping)

    def _choose_score_from_key(self, score_key: str, value: str) -> None:
        button = self.score_buttons.get(score_key, {}).get(value)
        if button is None or not button.isEnabled() or button.isChecked():
            return
        button.click()

    @staticmethod
    def _shortcut_text(action: QAction) -> str:
        """Render a shortcut compactly and identically in every UI language."""

        sequence = action.shortcut()
        if sys.platform == "darwin":
            return sequence.toString(QKeySequence.SequenceFormat.NativeText)
        text = sequence.toString(QKeySequence.SequenceFormat.PortableText)
        for portable, compact in _SHORTCUT_KEY_NAMES:
            text = text.replace(portable, compact)
        return text

    def _score_key_summary(self) -> str:
        keys = self.score_shortcut_keys
        if not keys:
            return ""
        numbers = [int(key) for key in keys]
        if numbers == list(range(numbers[0], numbers[0] + len(numbers))) and len(keys) > 2:
            return f"{keys[0]}–{keys[-1]}"
        return "/".join(keys)

    def window_title_text(self) -> str:
        """Window title: EasyQC, module, rater, then the current item.

        ``[*]`` is Qt's placeholder that shows an unsaved-changes marker
        while the window is flagged as modified.
        """

        workflow = self.workflow
        module = workflow.current_module
        rater = str(module.rater).strip() if module.rater is not None else ""
        identity = str(workflow.current_easyqcid or "").strip() or "—"
        return f"EasyQC · {module.name} · {rater or '—'} · {identity}[*]"

    def _update_shortcut_presentation(self) -> None:
        navigation_keys = {
            "save_next": self._shortcut_text(self.save_next_action),
            "previous": self._shortcut_text(self.previous_action),
            "next": self._shortcut_text(self.next_action),
        }
        if self.score_shortcut_keys:
            summary = self.language.tr(
                "qc.header.shortcuts_scores",
                keys=self._score_key_summary(),
                **navigation_keys,
            )
        else:
            summary = self.language.tr("qc.header.shortcuts", **navigation_keys)
        if self.score_key_hint_label is not None:
            if self.score_shortcut_keys:
                self.score_key_hint_label.set_variants(
                    self.language.tr(
                        "qc.score.key_hint",
                        keys=self._score_key_summary(),
                    ),
                    self._score_key_summary(),
                )
                self.score_key_hint_label.setToolTip(summary)
            self.score_key_hint_label.setVisible(bool(self.score_shortcut_keys))
        for action, button, source in (
            (self.previous_action, self.previous_button, "上一个"),
            (self.next_action, self.next_button, "下一个"),
            (self.save_action, self.save_button, "保存"),
            (self.save_next_action, self.save_next_button, "保存并下一个"),
        ):
            button.setToolTip(
                f"{self.language.translate_source(source)} · {self._shortcut_text(action)}"
            )

    def recommended_initial_height(self) -> int:
        """Return content-led height before the controller applies screen bounds."""

        editor = self.editor_scroll.widget()
        editor.layout().activate()
        own_layout = self.layout()
        margins = own_layout.contentsMargins()
        visible_error_height = (
            self.error_label.sizeHint().height()
            if self.error_label.isVisible()
            else 0
        )
        return (
            margins.top()
            + self.queue_table.minimumHeight()
            + own_layout.spacing()
            + editor.sizeHint().height()
            + visible_error_height
            + margins.bottom()
        )

    def _add_action_button(
        self,
        text: str,
        shortcut: QKeySequence,
        callback,
    ) -> tuple[QAction, QPushButton]:
        action = QAction(text, self)
        action.setShortcut(shortcut)
        action.setShortcutContext(Qt.WindowShortcut)
        action.triggered.connect(callback)
        self.addAction(action)
        button = QPushButton(text, self.action_column)
        button.setAccessibleName(text)
        button.clicked.connect(callback)
        self.action_column.layout().addWidget(button)
        return action, button

    def retranslate_ui(self, _language: str | None = None) -> None:
        self._update_shortcut_presentation()
        self.refresh_status_banners()
        self.language.localize_widget_tree(self)
        self.queue_model._retranslate_headers(self.language.language)
        self.apply_queue_column_widths()

    def queue_column_widths(self) -> tuple[int, int, int, int]:
        """Return the (number, easyqcid minimum, score, tags) column widths.

        Each comes from what the column can hold, without reading rows: the
        number of rows, the longest identities, the longest option of each
        score, and one mark per tag. Never narrower than the header text.
        """

        header = self.queue_table.horizontalHeader()
        header_font = QFont(header.font())
        header_font.setWeight(QFont.DemiBold)
        header_metrics = QFontMetrics(header_font)
        cell_metrics = QFontMetrics(self.queue_table.font())
        bold_font = QFont(self.queue_table.font())
        bold_font.setBold(True)
        bold_metrics = QFontMetrics(bold_font)

        def header_width(section: int) -> int:
            text = self.queue_model.headerData(section, Qt.Horizontal, Qt.DisplayRole)
            return header_metrics.horizontalAdvance(str(text or "")) + (
                QUEUE_HEADER_PADDING
            )

        def cell_width(metrics: QFontMetrics, text: str) -> int:
            if not text:
                return 0
            return min(
                metrics.horizontalAdvance(text) + QUEUE_CELL_PADDING,
                QUEUE_TEXT_COLUMN_MAX_WIDTH,
            )

        identities = self.workflow.subject_ids
        rows = max(len(identities), 1)
        number = max(
            header_width(0),
            cell_metrics.horizontalAdvance("8" * len(str(rows))) + QUEUE_CELL_PADDING,
        )
        longest = heapq.nlargest(QUEUE_IDENTITY_SAMPLE, identities, key=len)
        identity = max(
            [header_width(1)]
            + [
                cell_metrics.horizontalAdvance(text) + QUEUE_CELL_PADDING
                for text in longest
            ]
        )
        module = self.workflow.current_module
        score_text = " / ".join(
            max(score.allowed_values, key=bold_metrics.horizontalAdvance)
            for score in module.scores.values()
            if score.allowed_values
        )
        tag_text = queue_tag_marks((True,) * len(module.tags))
        return (
            number,
            identity,
            max(header_width(2), cell_width(bold_metrics, score_text)),
            max(header_width(3), cell_width(bold_metrics, tag_text)),
        )

    def apply_queue_column_widths(self) -> None:
        """Size every column from its content; easyqcid gets the rest."""

        number, identity, score, tags = self.queue_column_widths()
        self._identity_min_width = identity
        header = self.queue_table.horizontalHeader()
        self._fitting_columns = True
        try:
            for section, width in ((0, number), (2, score), (3, tags)):
                header.resizeSection(section, width)
        finally:
            self._fitting_columns = False
        self.fit_identity_column()

    def fit_identity_column(self) -> None:
        """Give easyqcid the table's remaining width, at least its content.

        When the identities need more than is left, the table scrolls
        sideways; widening the window gives easyqcid the extra width.
        """

        header = self.queue_table.horizontalHeader()
        others = sum(header.sectionSize(section) for section in (0, 2, 3))
        width = max(
            self._identity_min_width,
            self.queue_table.viewport().width() - others,
        )
        if header.sectionSize(1) == width:
            return
        self._fitting_columns = True
        try:
            header.resizeSection(1, width)
        finally:
            self._fitting_columns = False

    def _queue_section_resized(self, section: int, _old: int, _new: int) -> None:
        # A column dragged by hand hands its change to (or takes it from)
        # easyqcid; a hand-sized easyqcid stays until the table is resized.
        if self._fitting_columns or section == 1:
            return
        self.fit_identity_column()

    def _reserve_queue_rows(self, header_height: int | None = None) -> None:
        """Keep ``DEFAULT_VISIBLE_QUEUE_ROWS`` rows of the queue visible.

        Qt gives a horizontal header the height of its tallest section as soon
        as it has a model, as a fixed height: that is ``minimumHeight``. Its
        ``sizeHint`` is a smaller default that ignores the sections.
        """

        header = self.queue_table.horizontalHeader()
        if header_height is None:
            header_height = header.minimumHeight() or header.sizeHint().height()
        self.queue_table.setMinimumHeight(
            header_height
            + DEFAULT_VISIBLE_QUEUE_ROWS
            * self.queue_table.verticalHeader().defaultSectionSize()
            + self.queue_table.horizontalScrollBar().sizeHint().height()
            + 2 * self.queue_table.frameWidth()
        )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Resize and watched is self.queue_table.horizontalHeader():
            self._reserve_queue_rows(watched.height())
        if (
            event.type() == QEvent.Resize
            and watched is self.queue_table.viewport()
        ):
            self.fit_identity_column()
            # The first layout (and any resize) can leave the current row at
            # an edge: show it with the items around it, once the resize is
            # done (scrolling inside it would swallow the next resize).
            self._context_scroll_timer.start(0)
        return super().eventFilter(watched, event)

    def _keep_current_row_in_context(self) -> None:
        """Keep the rows before and after the current one in view.

        When the current row is outside the view or in its first or last
        row, it is scrolled to the middle (resuming at item 120 shows 117-123,
        not 120 alone at the top); otherwise the table does not move.
        """

        row = self.queue_model.current_visible_row()
        if row is None:
            return
        table = self.queue_table
        index = self.queue_model.index(row, 1)
        row_height = table.rowHeight(row) or table.verticalHeader().defaultSectionSize()
        height = table.viewport().height()
        if height < 3 * row_height:
            return  # not laid out yet; the first resize centers it
        rect = table.visualRect(index)
        if rect.top() < row_height or rect.bottom() > height - row_height:
            table.scrollTo(index, QAbstractItemView.PositionAtCenter)

    @property
    def error_text(self) -> str:
        return self.error_label.text()

    @property
    def filter_busy(self) -> bool:
        return self._filter_busy

    def _effective_read_only(self) -> bool:
        return self.workflow.watch_mode or self._manual_read_only

    def _set_action_enabled(
        self,
        action: QAction,
        button: QPushButton,
        enabled: bool,
    ) -> None:
        action.setEnabled(enabled)
        button.setEnabled(enabled)

    def _refresh(self) -> None:
        self._loading = True
        try:
            module = self.workflow.current_module
            for key, score in module.scores.items():
                legacy_button = self._legacy_score_buttons[key]
                button = self.score_buttons[key].get(score.value)
                if score.value is None:
                    legacy_button.hide()
                    self.score_buttons[key][None].setChecked(True)
                elif button is not None:
                    legacy_button.hide()
                    button.setChecked(True)
                else:
                    legacy_button.setText(f"{score.value}（旧评分值，不在当前选项中）")
                    legacy_button.setAccessibleName(
                        f"{score.label}: {score.value}，旧评分值，不在当前选项中"
                    )
                    legacy_button.setToolTip(legacy_button.text())
                    legacy_button.setEnabled(False)
                    legacy_button.show()
                    legacy_button.setChecked(True)
            for key, tag in module.tags.items():
                self.tag_boxes[key].setChecked(tag.value)
            self.notes_edit.setPlainText(module.notes or "")
            self._apply_interaction_state()
            self.queue_model.refresh_identity(self.workflow.current_easyqcid)
            current_identity = str(self.workflow.current_easyqcid)
            if current_identity != getattr(self, "_announced_entry", None):
                self._announced_entry = current_identity
                self.currentEntryChanged.emit(current_identity)
            current_row = self.queue_model.current_visible_row()
            if current_row is None:
                self.queue_table.clearSelection()
            else:
                current = self.queue_model.index(current_row, 1)
                # Not setCurrentIndex(): with Ctrl still down from Ctrl+Enter
                # it adds this row to the selection and leaves the last one lit.
                self.queue_table.selectionModel().setCurrentIndex(
                    current, QItemSelectionModel.ClearAndSelect
                )
                self._keep_current_row_in_context()
            self.refresh_status_banners()
        finally:
            self._loading = False
        if self.history_dialog is not None and self.history_dialog.isVisible():
            self._load_history()
        self.draftStateChanged.emit(self.workflow.dirty)

    def _apply_interaction_state(self) -> None:
        """Enable or disable the controls for read-only and busy states.

        Touches no value and no queue row, so a busy toggle (for example
        while the viewer starts) costs nothing however long the queue is.
        """

        loading = self._loading
        self._loading = True
        try:
            core_read_only = self.workflow.watch_mode
            self.read_only_box.blockSignals(True)
            self.read_only_box.setChecked(core_read_only or self._manual_read_only)
            self.read_only_box.setEnabled(not core_read_only and not self._filter_busy)
            self.read_only_box.setToolTip(
                self._read_only_banner_text() if core_read_only else "仅查看，不修改评分"
            )
            self.read_only_box.blockSignals(False)
            read_only = self._effective_read_only()
            for buttons in self.score_buttons.values():
                for button in buttons.values():
                    button.setEnabled(not read_only and not self._filter_busy)
            for checkbox in self.tag_boxes.values():
                checkbox.setEnabled(not read_only and not self._filter_busy)
            self.notes_edit.setReadOnly(read_only or self._filter_busy)

            previous_identity = self.queue_model.neighbor_identity(
                self.workflow.current_easyqcid,
                -1,
            )
            next_identity = self.queue_model.neighbor_identity(
                self.workflow.current_easyqcid,
                1,
            )
            self._set_action_enabled(
                self.previous_action,
                self.previous_button,
                previous_identity is not None and not self._filter_busy,
            )
            self._set_action_enabled(
                self.next_action,
                self.next_button,
                next_identity is not None and not self._filter_busy,
            )
            self._set_action_enabled(
                self.save_action,
                self.save_button,
                not read_only and not self._filter_busy,
            )
            self._set_action_enabled(
                self.save_next_action,
                self.save_next_button,
                not read_only and not self._filter_busy and next_identity is not None,
            )
        finally:
            self._loading = loading

    def _read_only_changed(self, checked: bool) -> None:
        if self._loading:
            return
        if self.workflow.watch_mode:
            self._refresh()
            return
        if checked and self.workflow.dirty:
            self._set_error("请先保存当前修改，再进入只读模式")
            self._refresh()
            return
        self._manual_read_only = bool(checked)
        self.workflow.record_visits(not checked)
        self._set_error("")
        self._refresh()

    def _score_changed(self, key: str, value: str | None, checked: bool) -> None:
        if self._loading or not checked:
            return
        if self._effective_read_only():
            self._refresh()
            return
        try:
            self.workflow.set_score(key, value)
        except Exception as exc:
            self._set_error(str(exc))
            self._refresh()
            return
        self._set_error("")
        self.queue_model.refresh_identity(self.workflow.current_easyqcid)
        self.draftStateChanged.emit(True)

    def _tag_changed(self, key: str, checked: bool) -> None:
        if self._loading:
            return
        if self._effective_read_only():
            self._refresh()
            return
        try:
            self.workflow.set_tag(key, checked)
        except Exception as exc:
            self._set_error(str(exc))
            self._refresh()
            return
        self._set_error("")
        self.queue_model.refresh_identity(self.workflow.current_easyqcid)
        self.draftStateChanged.emit(True)

    def _notes_changed(self) -> None:
        if self._loading:
            return
        if self._effective_read_only():
            self._refresh()
            return
        try:
            self.workflow.set_notes(self.notes_edit.toPlainText())
        except Exception as exc:
            self._set_error(str(exc))
            self._refresh()
            return
        self._set_error("")
        self.draftStateChanged.emit(True)

    def rating_saved_elsewhere(self, easyqcid: str) -> None:
        """Another window saved a rating of this module and rater."""

        if self.workflow.rating_saved_elsewhere(easyqcid):
            self._refresh()
        else:
            self.queue_model.refresh_identity(easyqcid)

    def _store_rating(self, *, leaving: bool = False) -> bool:
        """Save the current item. False: the user chose to keep it unsaved.

        ``leaving``: the caller moves on to another item right after this.

        The same module can be rated in several windows. When another one has
        saved this item since it was shown here, an untouched window shows the
        saved rating instead of overwriting it; with changes here, the user
        chooses. Other failures raise.
        """

        try:
            self.workflow.save(leaving=leaving)
            return True
        except RatingChangedElsewhereError:
            if not self.workflow.dirty:
                self.workflow.reload_current()
                return True
        choice = self._ask_about_saved_rating()
        if choice == "mine":
            self.workflow.save(overwrite=True, leaving=leaving)
        elif choice == "saved":
            self.workflow.reload_current()
        else:
            return False
        return True

    def _ask_about_saved_rating(self) -> str:
        """``mine``, ``saved`` or "" (go back) for an item saved elsewhere."""

        tr = self.language.tr
        blank = tr("qc.saved_elsewhere.blank")
        stored = self.workflow.stored_summary()
        scores, tags = self.workflow.queue_summary(self.workflow.current_easyqcid)
        mine = (scores, tags, self.notes_edit.toPlainText())

        def described(values) -> str:
            return tr(
                "qc.saved_elsewhere.rating",
                **{key: value or blank for key, value in zip(("scores", "tags", "notes"), values)},
            )

        time = stored[3] if stored is not None else None
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("qc.saved_elsewhere.title"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            tr("qc.saved_elsewhere.text", easyqcid=self.workflow.current_easyqcid)
        )
        box.setInformativeText(
            tr(
                "qc.saved_elsewhere.detail",
                time=time.strftime("%Y-%m-%d %H:%M:%S") if time is not None else blank,
                saved=described(stored[:3] if stored is not None else ("", "", "")),
                mine=described(mine),
            )
        )
        protect_user_text(box, "text")
        keep = box.addButton(
            tr("qc.saved_elsewhere.keep"), QMessageBox.ButtonRole.DestructiveRole
        )
        replace = box.addButton(
            tr("qc.saved_elsewhere.replace"), QMessageBox.ButtonRole.AcceptRole
        )
        back = box.addButton(tr("qc.saved_elsewhere.back"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(back)
        box.setEscapeButton(back)
        box.exec()
        return {keep: "saved", replace: "mine"}.get(box.clickedButton(), "")

    def _save(self) -> None:
        self.save_current()

    def save_current(self) -> bool:
        """Save the current item; False leaves it unsaved, with the reason shown."""

        try:
            stored = self._store_rating()
        except Exception as exc:
            self._set_error(str(exc))
            return False
        if not stored:
            self._set_error(self.language.tr("qc.saved_elsewhere.unsaved"))
            return False
        self._set_error("")
        self._refresh()
        return True

    def _save_next(self) -> None:
        next_identity = self.queue_model.neighbor_identity(
            self.workflow.current_easyqcid,
            1,
        )
        try:
            if not self._store_rating(leaving=next_identity is not None):
                self._set_error(self.language.tr("qc.saved_elsewhere.unsaved"))
                return
            if next_identity is not None:
                self.workflow.navigate_to(next_identity)
                if self.workflow.has_viewer_command:
                    self.workflow.launch_viewer(wait_for_startup=False)
        except Exception as exc:
            self._set_error(str(exc))
            self._refresh()
            return
        self._set_error(self._visit_problem_text())
        self._refresh()
        self._schedule_startup_check()

    def _visit_problem_text(self) -> str:
        """Said once an item was left whose times could not be written."""

        problem = self.workflow.visit_problem
        if not problem:
            return ""
        return self.language.tr(
            "qc.history.not_written", reason=self.language.translate_source(problem)
        )

    def show_rating_history(self, identity: str | None = None) -> None:
        """Open the history of one item; without one, of the current item.

        The window then follows the current item and shows new saves.
        """

        self._history_identity = identity or None
        if self.history_dialog is None:
            self.history_dialog = QtRatingHistoryDialog(language=self.language, parent=self)
        if self._load_history():
            show_window(self.history_dialog)

    def _load_history(self) -> bool:
        assert self.history_dialog is not None
        identity = self._history_identity or str(self.workflow.current_easyqcid)
        module = self.workflow.current_module
        try:
            history = self.workflow.rating_history(identity)
        except (OSError, RuntimeError, ValueError) as exc:
            self._set_error(str(exc))
            return False
        self.history_dialog.show_history(
            identity, str(module.name), str(module.rater or ""), history
        )
        return True

    def _navigate_visible(self, delta: int) -> None:
        identity = self.queue_model.neighbor_identity(
            self.workflow.current_easyqcid,
            delta,
        )
        if identity is not None:
            self._open_identity(identity)

    def request_journal(self, identity: str | None = None) -> None:
        """Ask the owner to open the work journal about one queue item."""

        target = identity if isinstance(identity, str) else None
        if target is None:
            target = str(self.workflow.current_easyqcid or "")
        self.journalRequested.emit(target, str(self.workflow.current_module.name))

    def _queue_double_clicked(self, index: QModelIndex) -> None:
        if index.isValid():
            self._open_identity(self.queue_model.identity_at(index.row()))

    def set_row_context_actions(
        self,
        provider: Callable[[str], QcRowContext] | None,
        on_module: Callable[[str, QcModuleMenuEntry], None] | None,
        on_record: Callable[[QcRecordMenuEntry], None] | None,
        *,
        on_execute: Callable[[str, QcModuleMenuEntry], None] | None = None,
        on_open_execute: Callable[[str, QcModuleMenuEntry], None] | None = None,
        on_debug: Callable[[str, QcModuleMenuEntry], None] | None = None,
    ) -> None:
        supplied = (provider, on_module, on_record)
        if any(item is not None for item in supplied) and not all(
            callable(item) for item in supplied
        ):
            raise TypeError("QC row context actions must be all callable or all None")
        if any(callback is not None and not callable(callback) for callback in (on_execute, on_open_execute, on_debug)):
            raise TypeError("QC execution callbacks must be callable or None")
        self.row_context_provider = provider
        self.on_open_qc_module = on_module
        self.on_open_qc_record = on_record
        self.on_execute_qc_module = on_execute
        self.on_open_execute_qc_module = on_open_execute
        self.on_debug_qc_module = on_debug
        if self.active_row_context_menu is not None:
            self.active_row_context_menu.close()
            self.active_row_context_menu.deleteLater()
            self.active_row_context_menu = None

    def _open_queue_context_menu(self, point: QPoint) -> None:
        index = self.queue_table.indexAt(point)
        if not index.isValid():
            return
        prepare_cell_context_selection(self.queue_table, index)
        if selected_cell_count(self._copy_views) > 1 or self.row_context_provider is None:
            menu = create_copy_menu(self._copy_views, self.queue_table, language=self.language)
            self._show_queue_context_menu(menu, point)
            return
        identity = self.queue_model.identity_at(index.row())
        try:
            if (
                self.row_context_provider is None
                or self.on_open_qc_module is None
                or self.on_open_qc_record is None
            ):
                raise ValueError("当前质控表格不能打开质控菜单")
            provider = self.row_context_provider
            module_callback = self.on_open_qc_module
            record_callback = self.on_open_qc_record
            context = provider(identity)
            menu = QcRowContextMenu(
                context,
                on_module=lambda entry: module_callback(identity, entry),
                on_record=record_callback,
                on_copy=lambda: copy_selected_cells(self._copy_views),
                on_execute=(lambda entry, callback=self.on_execute_qc_module: callback(identity, entry))
                if self.on_execute_qc_module is not None else None,
                on_open_execute=(lambda entry, callback=self.on_open_execute_qc_module: callback(identity, entry))
                if self.on_open_execute_qc_module is not None else None,
                on_debug=(lambda entry, callback=self.on_debug_qc_module: callback(identity, entry))
                if self.on_debug_qc_module is not None else None,
                on_history=lambda: self.show_rating_history(identity),
                on_journal=lambda: self.request_journal(identity),
                parent=self.queue_table,
                language=self.language,
            )
        except (ArithmeticError, RuntimeError, TypeError, ValueError) as exc:
            self._set_error(str(exc).strip() or type(exc).__name__)
            return
        self._show_queue_context_menu(menu, point)

    def _show_queue_context_menu(self, menu: QMenu, point: QPoint) -> None:
        if self.active_row_context_menu is not None:
            self.active_row_context_menu.close()
            self.active_row_context_menu.deleteLater()
        self.active_row_context_menu = menu
        self._set_error("")
        menu.popup(self.queue_table.viewport().mapToGlobal(point))

    def open_current_viewer(self) -> None:
        """Open the current item's viewer, as a double click on it does."""

        self._open_identity(self.workflow.current_easyqcid)

    def _open_identity(self, identity: str) -> None:
        if self._filter_busy:
            self._set_error("质控名单筛选事务正在完成，请稍候")
            return
        try:
            # 切换病例（队列双击/上一例下一例）时先自动保存当前草稿：
            # 保存失败则停在原病例并显示原因，绝不丢草稿。
            if self.workflow.dirty and not self._effective_read_only():
                if not self._store_rating(
                    leaving=identity != self.workflow.current_easyqcid
                ):
                    self._set_error(self.language.tr("qc.saved_elsewhere.unsaved"))
                    self._refresh()
                    return
            moved = self.workflow.navigate_to(identity)
            if self.workflow.has_viewer_command:
                if moved:
                    self.workflow.launch_viewer(wait_for_startup=False)
                else:
                    # Double-clicking the current item reopens its viewer
                    # (closed by mistake, or a command was fixed); like a
                    # move, the module's switch decides whether the old
                    # windows are closed first.
                    self.workflow.relaunch_viewer(wait_for_startup=False)
        except Exception as exc:
            self._set_error(str(exc))
            self._refresh()
            return
        self._set_error(self._visit_problem_text())
        self._refresh()
        self._schedule_startup_check()

    def _schedule_startup_check(self) -> None:
        if not self.workflow.viewer_startup_pending:
            return
        self._startup_check_timer.start(int(viewer_startup_window() * 1000) + 30)

    @Slot()
    def _check_viewer_startup(self) -> None:
        """Show the error of a viewer that failed right after it started."""

        try:
            messages = self.workflow.check_viewer_startup()
        except Exception as exc:  # a closed session or a broken executor
            messages = (str(exc).strip() or type(exc).__name__,)
        if messages:
            # One message per failed command, each in the interface language.
            self._set_error(
                "\n".join(self.language.translate_source(text) for text in messages)
            )
        if self.workflow.viewer_startup_pending:
            self._schedule_startup_check()

    def refresh_status_banners(self) -> None:
        """Re-read the read-only reasons from the workflow."""

        read_only_text = self._read_only_banner_text()
        self.read_only_banner.setText(read_only_text)
        self.read_only_banner.setVisible(bool(read_only_text))

    def _read_only_banner_text(self) -> str:
        if not self.workflow.watch_mode:
            return ""
        keys = {
            "Rater is not configured": "qc.read_only.rater_missing",
            "Module is configured for watch mode": "qc.read_only.watch_mode",
            "Historical rating record": "qc.read_only.historical",
            PATH_TOO_LONG_REASON: "qc.read_only.path_too_long",
        }
        lines = []
        for reason in self.workflow.read_only_reasons:
            key = keys.get(reason)
            lines.append(
                self.language.tr(key)
                if key is not None
                else self.language.tr("qc.read_only.other", reason=reason)
            )
        return "\n".join(lines)

    def set_filter_busy(self, busy: bool) -> None:
        busy = bool(busy)
        if busy == self._filter_busy:
            return
        self._filter_busy = busy
        self._apply_interaction_state()

    def show_filter_error(self, message: str) -> None:
        self._set_error(str(message))

    def _set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))

    def close_workflow(self) -> None:
        self.workflow.close()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.language.unregister_root(self)
        self.close_workflow()
        super().closeEvent(event)


class QtQcControllerWindow(QMainWindow):
    """Own one separate compact QC window and its dirty-close decision.

    Below the workspace sits one status line for the viewer commands of this
    session (running count, last result) with a Debug button. The full output,
    the running commands and re-running live in the command debugger, which
    this window opens bound to its session (``open_command_debug``).
    """

    closed = Signal()

    def __init__(
        self,
        workflow: QcWorkflowService,
        *,
        language: LanguageController | None = None,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__(None)
        if not isinstance(workflow, QcWorkflowService):
            raise TypeError("QtQcControllerWindow requires QcWorkflowService")
        self._force_discard_close = False
        self.language = language or get_or_create_language_controller()
        self.settings = settings if settings is not None else QSettings()
        # Set by the main window: save((code, mode), …) for this module, or None,
        # and the software versions entered on this computer.
        self.command_debug_save: Callable[..., object] | None = None
        self.software_library = None
        self.command_debug_dialog = None
        self.running_commands_dialog = None
        self.setObjectName("qtQcControllerWindow")
        self.setAccessibleName("EasyQC 质控控制器窗口")
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.workspace = QtQcWorkspace(
            workflow,
            self,
            language=self.language,
        )
        self._update_window_title()
        self.workspace.draftStateChanged.connect(self._update_window_title)
        self.workspace.currentEntryChanged.connect(self._follow_current_entry)
        self.command_output_panel = QtCommandOutputPanel(
            workflow,
            language=self.language,
            parent=self,
        )
        self.command_output_panel.set_status_only(True)
        # Bound slots, not lambdas: a lambda holding self would keep a closed
        # window alive.
        self.journal_button = self._add_bottom_button(
            "qcJournalButton", self._journal_requested
        )
        self.history_button = self._add_bottom_button(
            "qcHistoryButton", self._history_requested
        )
        self.debug_button = self._add_bottom_button(
            "qcCommandDebugButton", self._debug_requested
        )
        self.journal_action = QAction(self)
        self.journal_action.setShortcut(QKeySequence("Ctrl+J"))
        self.journal_action.setShortcutContext(Qt.WindowShortcut)
        self.journal_action.triggered.connect(self._journal_requested)
        self.addAction(self.journal_action)
        self.command_output_panel.statusActivated.connect(self._debug_requested)
        self.command_output_panel.runningCommandsRequested.connect(
            self.show_running_commands
        )
        self.debug_action = QAction(self)
        self.debug_action.setShortcut(QKeySequence("Ctrl+Shift+D"))
        self.debug_action.setShortcutContext(Qt.WindowShortcut)
        self.debug_action.triggered.connect(self._debug_requested)
        self.addAction(self.debug_action)

        central = QWidget(self)
        central.setObjectName("qcControllerCentral")
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.workspace, 1)
        layout.addWidget(self.command_output_panel, 0)
        self.setCentralWidget(central)
        available = self.screen().availableGeometry()
        width_cap = max(1, available.width() - SCREEN_EDGE_MARGIN)
        height_cap = max(1, available.height() - SCREEN_EDGE_MARGIN)
        target_width = min(DEFAULT_CONTROLLER_WIDTH, width_cap)
        target_height = min(
            max(
                DEFAULT_CONTROLLER_HEIGHT,
                self.workspace.recommended_initial_height(),
            ),
            height_cap,
        )
        self.resize(target_width, target_height)
        self.language.languageChanged.connect(self._retranslate_debug)
        self._retranslate_debug()
        self.language.register_root(self)

    def _add_bottom_button(self, name: str, slot) -> QPushButton:
        button = QPushButton(self.command_output_panel)
        button.setObjectName(name)
        set_button_role(button, "secondary")
        button.setAutoDefault(False)
        button.clicked.connect(slot)
        self.command_output_panel.add_header_widget(button)
        return button

    @Slot()
    def _retranslate_debug(self, *_args) -> None:
        tr = self.language.tr
        self.journal_button.setText(tr("journal.qc.button"))
        self.journal_action.setText(tr("journal.qc.button"))
        self.journal_button.setToolTip(
            f"{self.language.translate_source('为当前条目写工作日志')} · "
            f"{QtQcWorkspace._shortcut_text(self.journal_action)}"
        )
        self.history_button.setText(tr("qc.history.open"))
        self.history_button.setToolTip(tr("qc.history.open_hint"))
        self.debug_button.setText(self.language.tr("qc.debug_commands"))
        self.debug_button.setToolTip(self.language.tr("qc.debug_commands_hint"))
        self.debug_action.setText(self.language.tr("qc.debug_commands"))

    @Slot()
    @Slot(bool)
    def _update_window_title(self, *_args) -> None:
        self.setWindowTitle(self.workspace.window_title_text())
        self.setWindowModified(bool(self.workspace.workflow.dirty))

    @Slot()
    def show_running_commands(self) -> None:
        """List this QC session's running commands and stop chosen ones.

        Ended viewers are detected automatically; this dialog is the fallback
        for programs that really are still running (or, on Windows, cannot be
        inspected once their launch command has exited).
        """

        current = self.running_commands_dialog
        if current is not None and current.isVisible():
            show_window(current)
            return
        dialog = QtRunningCommandsDialog(
            self.workspace.workflow,
            language=self.language,
            parent=self,
        )
        # A bound slot and an explicit deleteLater(): a lambda that keeps
        # the dialog alive together with WA_DeleteOnClose crashed PySide.
        dialog.finished.connect(self._running_commands_closed)
        self.running_commands_dialog = dialog
        show_window(dialog)

    @Slot(int)
    def _running_commands_closed(self, _result: int = 0) -> None:
        dialog, self.running_commands_dialog = self.running_commands_dialog, None
        if dialog is not None:
            dialog.deleteLater()
        self.command_output_panel.refresh_output()

    @Slot()
    def _journal_requested(self, *_args) -> None:
        self.workspace.request_journal()

    def _history_requested(self, *_args) -> None:
        self.workspace.show_rating_history()

    def _debug_requested(self, *_args) -> None:
        self.open_command_debug()

    def open_command_debug(self, easyqcid: str | None = None):
        """Open (or raise) the command debugger bound to this QC session.

        Entries are this window's queue; ``easyqcid`` (default: the current
        entry) is selected. Runs and output are this session's own.
        """

        from gui_qt.command_debug_dialog import (
            CommandDebugSource,
            QtCommandDebugDialog,
            SessionRunner,
        )
        from gui_qt.module_command_editor import (
            module_command_groups,
            module_command_software,
        )

        identity = easyqcid or self.workflow.current_easyqcid
        dialog = self.command_debug_dialog
        if dialog is None:
            module = self.workflow.current_module
            subjects, constants = self.workflow.debug_variables()
            save = self.command_debug_save
            dialog = QtCommandDebugDialog(
                self.language,
                groups=[
                    (index, code, mode)
                    for index, (code, mode) in enumerate(
                        module_command_groups(module), start=1
                    )
                ],
                software=dict(enumerate(module_command_software(module), start=1)),
                software_library=self.software_library,
                source=CommandDebugSource(
                    subjects=subjects,
                    constants=constants,
                    module_name=module.name,
                    module_label=module.label or module.name,
                    session_queue=True,
                ),
                runner=SessionRunner(self.workflow),
                save=(
                    (lambda groups, software: save(module.name, groups, dialog, software))
                    if save else None
                ),
                entry=identity,
                parent=self,
            )
            dialog.finished.connect(self._forget_command_debug)
            self.command_debug_dialog = dialog
            dialog.show()
        elif easyqcid:
            dialog._select_programmatically(identity)
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    @Slot()
    def _forget_command_debug(self, *_args) -> None:
        self.command_debug_dialog = None

    @Slot(str)
    def _follow_current_entry(self, easyqcid: str) -> None:
        if self.command_debug_dialog is not None:
            self.command_debug_dialog.follow_entry(easyqcid)

    def set_command_output_paused(self, paused: bool) -> None:
        """Stop reading command output while a launch runs in another thread."""

        panel = self.command_output_panel
        if paused:
            panel.timer.stop()
        else:
            panel.timer.start()
            panel.refresh_output()
        panel.clear_button.setEnabled(not paused)
        if self.command_debug_dialog is not None:
            self.command_debug_dialog.pause_output(paused)

    @property
    def workflow(self) -> QcWorkflowService:
        return self.workspace.workflow

    def confirm_leaving_draft(self) -> bool:
        """Ask about an unsaved rating; False keeps the window open."""

        if not self.workflow.dirty:
            return True
        self.raise_()
        answer = ask_unsaved(self, self.language, self.workflow.current_easyqcid)
        if answer == "save":
            return self.workspace.save_current()
        return answer == "discard"

    def close_discarding_draft(self) -> bool:
        self._force_discard_close = True
        return self.close()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.workspace.filter_busy and not self._force_discard_close:
            self.workspace.show_filter_error("质控名单筛选事务正在完成，请稍候")
            event.ignore()
            return
        if not self._force_discard_close and not self.confirm_leaving_draft():
            event.ignore()
            return
        if self.command_debug_dialog is not None:
            dialog, self.command_debug_dialog = self.command_debug_dialog, None
            dialog.discard()
        if self.workspace.history_dialog is not None:
            self.workspace.history_dialog.close()
        self.command_output_panel.timer.stop()
        self.workspace.close_workflow()
        self.language.unregister_root(self)
        self.closed.emit()
        super().closeEvent(event)


__all__ = [
    "DEFAULT_VISIBLE_QUEUE_ROWS",
    "QtQcControllerWindow",
    "QtQcQueueModel",
    "QtQcWorkspace",
]
