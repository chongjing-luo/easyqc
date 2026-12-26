"""Debug a module's viewer commands: pick an entry, expand, run, keep the edit.

One window per module. Tabs switch between the command groups (editable)
and "All" (read-only: everything QC runs). The window is opened from three
places, which differ only in where a run goes and how an edit leaves:

* the module page ("Debug" on a group row): runs go to an executor owned by
  the window; "Apply" hands the edits back to the page's unsaved form;
* a QC window: bound to that QC session. Entries are its queue (following
  its current entry), runs and output are the session's own, and "Save to
  module" writes the commands to the module configuration;
* the list's context menu: runs and output are those of the executor shared
  by "Run command only"; "Save to module" as above.

Expansion is ``core.qc_workflow_service.render_viewer_commands``, the function
a QC session uses, so the window shows exactly what QC would run.

A run starts the viewers without waiting for the startup window, as QC does
when moving to an item; the window checks afterwards and reports a viewer
that failed right after starting.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from PySide6.QtCore import QEvent, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.code_executor import (
    CodeExecutor,
    CodeExecutorError,
    default_command_mode,
    direct_mode_shell_syntax_warning,
    template_variable_names,
    viewer_startup_window,
)
from core.command_output import ViewerExecutionContext
from core.constant_values import PROJECT_DIR
from core.script_command import (
    DEFAULT_PROGRAMS,
    LANGUAGES,
    NAMES as LANGUAGE_NAMES,
    PYTHON,
    SCRIPT_FILE,
    ScriptCommand,
    parse_script,
)
from core.qc_workflow_service import is_empty_cell, render_viewer_commands
from gui_qt.independent_windows import make_independent, show_window
from gui_qt.command_output_panel import QtCommandOutputPanel
from gui_qt.i18n import LanguageController, protect_user_text
from gui_qt.terminal_environment_panel import (
    TerminalEnvironmentDialog,
    programs_found_through_terminal,
)
from gui_qt.software_versions import (
    SoftwareLibrary,
    SoftwareVersionSelector,
    software_text,
)
from gui_qt.theme import (
    CONTROL_SPACING,
    PALETTE,
    code_font,
    configure_data_grid,
    set_button_role,
    set_label_tone,
)
from models.qcmodule import CommandGroup, QCModule, SoftwareVersion, unique_software
from utils.logger import log_error
from utils.record_text import english_text

# Searching shows at most this many entries; typing narrows the list.
MAX_LISTED_ENTRIES = 500
# Tab keys besides the caller's group keys.
ALL_GROUPS = "__all__"
NEW_GROUP = "__new__"
_RENDER_DELAY_MS = 150
_SOURCE_MASTER = "master"
_SOURCE_MODULE = "module"
_SOURCE_QUEUE = "queue"
# The third way to run a group. It is stored as "direct" (core.script_command).
_SCRIPT = "script"
_MODES = ("shell", "direct", _SCRIPT)
_SHELL_ASSIGNMENT = re.compile(r"(?:^|[\s;&|(])([A-Za-z_]\w*)=")


@dataclass(frozen=True)
class CommandDebugSource:
    """What the debug window may fill into a command.

    ``subjects`` is the list to pick entries from and ``constants`` the
    project constants. With ``session_queue`` the subjects are one QC
    window's queue, listed as the only source. Otherwise they are the
    master QC list, and ``module_identities`` the module's own QC list (its
    saved QC-list filter applied) in list order, or None when the module has
    no list of its own; ``module_list_reason`` then says why.
    """

    subjects: pd.DataFrame
    constants: Mapping[str, Any] = field(default_factory=dict)
    module_identities: tuple[str, ...] | None = None
    module_list_reason: str = ""
    module_name: str = ""
    module_label: str = ""
    session_queue: bool = False


def _contexts(module_name: str, rater: str, identity: str, rendered) -> dict:
    return {
        key: ViewerExecutionContext(
            module_name=module_name or "EasyQC",
            rater=rater,
            easyqcid=identity,
            command_index=key,
        )
        for key in rendered.commands
    }


def _startup_pending(executor) -> bool:
    """Whether an executor has starts whose check was deferred."""

    return bool(getattr(executor, "startup_check_pending", False))


def _check_startup(executor) -> tuple[str, ...]:
    """Errors of an executor's deferred starts that are due (never waits)."""

    confirm = getattr(executor, "confirm_pending_startup", None)
    return tuple(confirm()) if confirm is not None else ()


class DraftRunner:
    """Module page: a CodeExecutor owned by the window, made on the first run."""

    kind = "draft"

    def __init__(self, executor_factory: Callable[[], Any] = CodeExecutor) -> None:
        self._factory = executor_factory
        self.executor = None

    def provider(self, *, create: bool = False):
        if self.executor is None and create:
            self.executor = self._factory()
        return self.executor

    def run(self, identity: str, module: QCModule, rendered) -> None:
        executor = self.provider(create=True)
        executor.start_commands(
            rendered.commands,
            control=True,
            output_contexts=_contexts(module.name, "", identity, rendered),
            shell=module.interper == "shell",
            shells=rendered.shells,
            defer_startup_check=True,
        )

    def startup_pending(self) -> bool:
        return _startup_pending(self.executor)

    def check_startup(self) -> tuple[str, ...]:
        return _check_startup(self.executor)

    def running(self) -> tuple:
        return tuple(self.executor.running_commands()) if self.executor is not None else ()

    def has_running(self) -> bool:
        return self.executor is not None and self.executor.has_running_commands()

    def stop(self) -> None:
        if self.executor is not None:
            self.executor.close_current_processes()

    def close(self) -> None:
        if self.executor is not None:
            self.executor.close()


class SessionRunner:
    """QC window: the session's executor, output and close-before-launch rule."""

    kind = "session"

    def __init__(self, workflow) -> None:
        self.workflow = workflow

    def provider(self, *, create: bool = False):
        return self.workflow

    def run(self, identity: str, module: QCModule, rendered) -> None:
        self.workflow.debug_launch(identity, module, wait_for_startup=False)

    def startup_pending(self) -> bool:
        return bool(self.workflow.viewer_startup_pending)

    def check_startup(self) -> tuple[str, ...]:
        return tuple(self.workflow.check_viewer_startup())

    def running(self) -> tuple:
        return tuple(self.workflow.running_commands())

    def has_running(self) -> bool:
        return self.workflow.has_running_commands()

    def stop(self) -> None:
        self.workflow.close_viewers()

    def close(self) -> None:
        """The session owns its viewers; closing the window leaves them."""


class SharedRunner:
    """List context menu: the executor shared by "Run command only"."""

    kind = "shared"

    def __init__(self, executor, *, control, rater: str = "") -> None:
        # ``control`` is a bool or a function read at each run (the
        # right-click preference may change while the window is open).
        if not (isinstance(control, bool) or callable(control)):
            raise TypeError("control must be a bool or a callable")
        self.executor = executor
        self._control = control
        self.rater = rater
        # The executor is shared by every window opened this way. This
        # window's starts are tagged with its own token, so it checks (and
        # is told about) only the starts it made itself.
        self._startup_owner = object()

    @property
    def control(self) -> bool:
        return bool(self._control() if callable(self._control) else self._control)

    def provider(self, *, create: bool = False):
        return self.executor

    def run(self, identity: str, module: QCModule, rendered) -> None:
        self.executor.start_commands(
            rendered.commands,
            control=self.control,
            output_contexts=_contexts(module.name, self.rater, identity, rendered),
            shell=module.interper == "shell",
            shells=rendered.shells,
            defer_startup_check=True,
            startup_owner=self._startup_owner,
        )

    def startup_pending(self) -> bool:
        return bool(self.executor.startup_check_pending_for(self._startup_owner))

    def check_startup(self) -> tuple[str, ...]:
        return tuple(
            self.executor.confirm_pending_startup(
                startup_owner=self._startup_owner
            )
        )

    def running(self) -> tuple:
        return tuple(self.executor.running_commands())

    def has_running(self) -> bool:
        return self.executor.has_running_commands()

    def stop(self) -> None:
        self.executor.close_current_processes()

    def close(self) -> None:
        """Programs started here belong to the shared executor and stay."""


class _WrappingFrame(QFrame):
    """A pane of the splitter with texts that wrap.

    The splitter keeps a pane's least height but does not ask how much its
    wrapped texts need at this width; without that the widgets would overlap.
    """

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() in {QEvent.Type.Resize, QEvent.Type.LayoutRequest}:
            # -1 while nothing in the pane wraps.
            self.setMinimumHeight(
                max(0, self.layout().minimumHeightForWidth(self.width()))
            )
        return handled


class _VariablesTable(QTableWidget):
    """Name, value and origin. Every column can be dragged; together they fill the table."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(0, 3, parent)
        self._fitting = False
        self._dragged = False
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setMinimumSectionSize(48)
        header.sectionResized.connect(self._section_resized)

    def fit_columns(self) -> None:
        """Name and origin as wide as their contents, until someone drags a column."""

        name, origin = self.columnWidth(0), self.columnWidth(2)
        if not self._dragged:
            self._fitting = True
            try:
                self.resizeColumnToContents(0)
                self.resizeColumnToContents(2)
            finally:
                self._fitting = False
            name = min(self.columnWidth(0), int(self.viewport().width() * 0.45))
            origin = self.columnWidth(2)
        self._set_widths(name, origin)

    def _set_widths(self, name: int, origin: int) -> None:
        """The value gets the width that name and origin leave, and at least a little."""

        least = self.horizontalHeader().minimumSectionSize()
        width = max(self.viewport().width(), 3 * least)
        origin = max(least, min(origin, width - 2 * least))
        name = max(least, min(name, width - origin - least))
        self._fitting = True
        try:
            for column, size in enumerate((name, width - name - origin, origin)):
                self.setColumnWidth(column, size)
        finally:
            self._fitting = False

    @Slot(int, int, int)
    def _section_resized(self, column: int, _old: int, new: int) -> None:
        if self._fitting:
            return
        self._dragged = True
        name, origin = self.columnWidth(0), self.columnWidth(2)
        if column == 1:  # its right edge is the left one of the origin
            origin = self.viewport().width() - name - new
        self._set_widths(name, origin)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self.fit_columns()


class _CommandEditor(QPlainTextEdit):
    """Tells when text was pasted: it may be a whole stored script."""

    pasted = Signal()

    def insertFromMimeData(self, source) -> None:  # noqa: N802 - Qt virtual API
        super().insertFromMimeData(source)
        self.pasted.emit()


class QtCommandDebugDialog(QDialog):
    """Edit and try a module's command groups.

    ``groups`` is ``[(key, code, mode), …]`` in order; keys are the caller's.
    Without ``save`` the window ends with "Apply", which emits
    ``applied((key, code, mode), …)`` (a non-empty ``NEW_GROUP`` tab is
    included). With ``save`` it has "Save to module", which calls
    ``save(((code, mode), …), (software, …))`` and stays open; ``save`` raises
    on failure and may return False when the user cancelled. With ``apply_save`` (and no
    ``save``) "Apply and save module" emits ``applied``, then calls
    ``apply_save()`` without arguments, which saves the form the edits went
    to; the window closes unless that returns False (the form shows why).

    ``software`` gives each key's software versions, ``software_library`` the
    ones to choose from; ``group_software()`` has the present choice.
    """

    applied = Signal(object)

    def __init__(
        self,
        language: LanguageController,
        *,
        groups: Sequence[tuple[Any, str, str]],
        source: CommandDebugSource | None,
        runner=None,
        focus: Any = None,
        software: Mapping[Any, Sequence[SoftwareVersion]] | None = None,
        software_library: SoftwareLibrary | None = None,
        save: Callable[..., Any] | None = None,
        apply_save: Callable[[], Any] | None = None,
        entry: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(language, LanguageController):
            raise TypeError("QtCommandDebugDialog requires LanguageController")
        if source is not None and not isinstance(source, CommandDebugSource):
            raise TypeError("command debug source must be CommandDebugSource")
        if apply_save is not None and not callable(apply_save):
            raise TypeError("apply_save must be callable")
        if save is not None and apply_save is not None:
            raise ValueError("a command debug window takes either save or apply_save")
        self.language = language
        self.source = source
        self.runner = runner if runner is not None else DraftRunner()
        self._save = save
        self._apply_save = apply_save
        self._preview_executor = CodeExecutor()
        self._keys: list[Any] = []
        # A command and a script are kept apart: a script left in the box when
        # the mode changes would be run by the Shell line by line.
        self._editors: dict[Any, QPlainTextEdit] = {}
        self._script_editors: dict[Any, QPlainTextEdit] = {}
        self._languages: dict[Any, str] = {}
        self._programs: dict[Any, str] = {}
        self._modes: dict[Any, str] = {}
        self._software: dict[Any, tuple[SoftwareVersion, ...]] = {}
        self._software_library = software_library
        self._initial: dict[Any, tuple[str, str, tuple[SoftwareVersion, ...]]] = {}
        self._applying = False
        self._closing = False
        self._selecting = False
        self._frames: dict[str, pd.DataFrame] = {}
        self._haystacks: dict[str, pd.Series] = {}
        self._rendered = None
        self.output_panel: QtCommandOutputPanel | None = None
        self.running_commands_dialog = None

        self.setObjectName("commandDebugDialog")
        make_independent(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(_RENDER_DELAY_MS)
        self._render_timer.timeout.connect(self.refresh_result)
        self._build_ui()
        for key, code, mode in groups:
            self._add_group(key, code, mode, (software or {}).get(key, ()))
        self._rebuild_tabs()
        self._prepare_sources()
        if self.runner.provider() is not None:
            self._ensure_output_panel()
        # A run starts the viewers without waiting for the startup window;
        # this timer checks afterwards for one that failed (as the QC window does).
        self._startup_check_timer = QTimer(self)
        self._startup_check_timer.setSingleShot(True)
        self._startup_check_timer.timeout.connect(self._check_viewer_startup)
        self.retranslate_ui()
        self.language.languageChanged.connect(self.retranslate_ui)

        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        self.language_combo.currentIndexChanged.connect(self._script_language_changed)
        self.program_edit.textChanged.connect(self._script_program_changed)
        self.group_tabs.currentChanged.connect(self._tab_changed)
        self.search_edit.textChanged.connect(self._refill_entries)
        self.source_combo.currentIndexChanged.connect(self._refill_entries)
        self.entry_list.currentItemChanged.connect(self._entry_changed)
        self.run_button.clicked.connect(self.run)
        self.stop_button.clicked.connect(self.stop)
        self.apply_button.clicked.connect(self.apply)
        self.cancel_button.clicked.connect(self.reject)
        self._refill_entries()
        if entry:
            self._select_programmatically(entry)
        if focus is None:
            focus = ALL_GROUPS if self.runner.kind != "draft" else (self._keys[0] if self._keys else ALL_GROUPS)
        self.focus_group(focus)
        self.resize(1040, 820)

    # ---- layout -----------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        self.module_label = QLabel("", self)
        self.module_label.setObjectName("commandDebugModule")
        self.module_label.setProperty("role", "secondary")
        protect_user_text(self.module_label, "text")
        layout.addWidget(self.module_label)

        splitter = QSplitter(Qt.Orientation.Vertical, self)
        splitter.setObjectName("commandDebugSplitter")
        splitter.setChildrenCollapsible(False)
        layout.addWidget(splitter, 1)

        # Entry: where it comes from in one line, then the list and the variables of
        # the entry side by side. One grid row, so that both are equally high.
        self.entry_frame = QFrame(splitter)
        entry_layout = QGridLayout(self.entry_frame)
        entry_layout.setContentsMargins(0, 0, 0, 0)
        entry_layout.setHorizontalSpacing(12)
        entry_layout.setVerticalSpacing(6)
        source_row = QHBoxLayout()
        source_row.setSpacing(CONTROL_SPACING)
        self.source_label = QLabel("", self.entry_frame)
        self.source_combo = QComboBox(self.entry_frame)
        self.source_combo.setObjectName("commandDebugSource")
        self.source_combo.setMinimumWidth(240)
        self.search_edit = QLineEdit(self.entry_frame)
        self.search_edit.setObjectName("commandDebugSearch")
        self.search_edit.setClearButtonEnabled(True)
        self.follow_check = QCheckBox(self.entry_frame)
        self.follow_check.setObjectName("commandDebugFollow")
        self.follow_check.setChecked(True)
        self.follow_check.setVisible(self.runner.kind == "session")
        source_row.addWidget(self.source_label)
        source_row.addWidget(self.source_combo)
        source_row.addWidget(self.search_edit, 1)
        source_row.addWidget(self.follow_check)
        entry_layout.addLayout(source_row, 0, 0, 1, 2)
        title_row = QHBoxLayout()
        self.entry_title = QLabel("", self.entry_frame)
        self.entry_title.setProperty("role", "sectionTitle")
        self.match_label = QLabel("", self.entry_frame)
        self.match_label.setObjectName("commandDebugMatches")
        self.match_label.setProperty("role", "meta")
        title_row.addWidget(self.entry_title)
        title_row.addStretch(1)
        title_row.addWidget(self.match_label)
        entry_layout.addLayout(title_row, 1, 0)
        self.entry_stack = QStackedWidget(self.entry_frame)
        self.entry_list = QListWidget(self.entry_stack)
        self.entry_list.setObjectName("commandDebugEntries")
        self.entry_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.entry_list.setUniformItemSizes(True)
        self.no_entry_label = QLabel("", self.entry_stack)
        self.no_entry_label.setObjectName("commandDebugNoEntry")
        self.no_entry_label.setWordWrap(True)
        self.no_entry_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_entry_label.setProperty("state", "empty")
        self.entry_stack.addWidget(self.entry_list)
        self.entry_stack.addWidget(self.no_entry_label)
        entry_layout.addWidget(self.entry_stack, 2, 0)

        self.variables_title = QLabel("", self.entry_frame)
        self.variables_title.setProperty("role", "sectionTitle")
        entry_layout.addWidget(self.variables_title, 1, 1)
        self.variables_table = _VariablesTable(self.entry_frame)
        configure_data_grid(self.variables_table, row_height=30)
        self.variables_table.setObjectName("commandDebugVariables")
        self.variables_table.verticalHeader().hide()
        self.variables_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.variables_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.variables_table.setWordWrap(False)
        self.variables_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        entry_layout.addWidget(self.variables_table, 2, 1)
        for box in (self.entry_stack, self.variables_table):
            box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
            box.setMinimumHeight(66)  # the header and one variable
        entry_layout.setColumnStretch(0, 2)
        entry_layout.setColumnStretch(1, 3)
        entry_layout.setRowStretch(2, 1)

        # Command: group tabs, execution mode, one editor per group.
        self.command_frame = _WrappingFrame(splitter)
        command_layout = QVBoxLayout(self.command_frame)
        command_layout.setContentsMargins(0, 0, 0, 0)
        command_layout.setSpacing(6)
        # The tabs have a line of their own: a module can have many groups.
        self.group_tabs = QTabBar(self.command_frame)
        self.group_tabs.setObjectName("commandDebugGroups")
        self.group_tabs.setExpanding(False)
        self.group_tabs.setDocumentMode(True)
        command_layout.addWidget(self.group_tabs)
        self.mode_row = QWidget(self.command_frame)
        mode_layout = QHBoxLayout(self.mode_row)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.setSpacing(CONTROL_SPACING)
        self.mode_label = QLabel("", self.mode_row)
        self.mode_combo = QComboBox(self.mode_row)
        self.mode_combo.setObjectName("commandDebugMode")
        for mode in _MODES:
            self.mode_combo.addItem("", mode)
        # Temporary script: its language and the program that runs it.
        self.script_row = QWidget(self.mode_row)
        script_layout = QHBoxLayout(self.script_row)
        script_layout.setContentsMargins(0, 0, 0, 0)
        script_layout.setSpacing(CONTROL_SPACING)
        self.language_label = QLabel("", self.script_row)
        self.language_combo = QComboBox(self.script_row)
        self.language_combo.setObjectName("commandDebugLanguage")
        for name in LANGUAGES:
            self.language_combo.addItem(LANGUAGE_NAMES[name], name)
        protect_user_text(self.language_combo, "items")
        self.program_label = QLabel("", self.script_row)
        self.program_edit = QLineEdit(self.script_row)
        self.program_edit.setObjectName("commandDebugProgram")
        self.program_edit.setFont(code_font())
        for widget in (self.language_label, self.language_combo, self.program_label):
            script_layout.addWidget(widget)
        script_layout.addWidget(self.program_edit, 1)
        mode_layout.addWidget(self.mode_label)
        mode_layout.addWidget(self.mode_combo)
        mode_layout.addWidget(self.script_row, 1)
        mode_layout.addStretch()
        command_layout.addWidget(self.mode_row)
        self.mode_hint = QLabel("", self.command_frame)
        self.mode_hint.setObjectName("commandDebugModeHint")
        self.mode_hint.setProperty("role", "meta")
        self.mode_hint.setWordWrap(True)
        command_layout.addWidget(self.mode_hint)
        self.code_stack = QStackedWidget(self.command_frame)
        self.all_view = self._new_editor(read_only=True)
        self.all_view.setObjectName("commandDebugAllGroups")
        self.code_stack.addWidget(self.all_view)
        # Small enough for a small window (a screenshot, a laptop); the stretch
        # below gives it the room there is.
        self.code_stack.setMinimumHeight(44)
        command_layout.addWidget(self.code_stack, 1)
        self.software_selector = SoftwareVersionSelector(
            self.language, self._software_library, self.command_frame
        )
        self.software_selector.changed.connect(self._software_changed)
        command_layout.addWidget(self.software_selector)

        # Result: status line, then the expanded command and the run output.
        self.result_frame = _WrappingFrame(splitter)
        result_layout = QVBoxLayout(self.result_frame)
        result_layout.setContentsMargins(0, 0, 0, 0)
        result_layout.setSpacing(6)
        self.status_label = QLabel("", self.result_frame)
        self.status_label.setObjectName("commandDebugStatus")
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        protect_user_text(self.status_label, "text")
        result_layout.addWidget(self.status_label)
        self.result_tabs = QTabWidget(self.result_frame)
        self.result_tabs.setObjectName("commandDebugTabs")
        self.result_edit = QPlainTextEdit(self.result_tabs)
        self.result_edit.setObjectName("commandDebugResult")
        self.result_edit.setReadOnly(True)
        self.result_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.result_edit.setFont(code_font())
        self.output_stack = QStackedWidget(self.result_tabs)
        self.output_stack.setObjectName("commandDebugOutput")
        self.output_placeholder = QLabel("", self.output_stack)
        self.output_placeholder.setWordWrap(True)
        self.output_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.output_placeholder.setProperty("state", "empty")
        self.output_stack.addWidget(self.output_placeholder)
        self.result_tabs.addTab(self.result_edit, "")
        self.result_tabs.addTab(self.output_stack, "")
        self.result_tabs.setMinimumHeight(70)
        result_layout.addWidget(self.result_tabs, 1)

        splitter.addWidget(self.entry_frame)
        splitter.addWidget(self.command_frame)
        splitter.addWidget(self.result_frame)
        # The command is what is worked on: it gets most of the height.
        splitter.setSizes([180, 400, 160])
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        splitter.setStretchFactor(2, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(CONTROL_SPACING)
        self.run_button = QPushButton(self)
        self.run_button.setObjectName("commandDebugRun")
        self.stop_button = QPushButton(self)
        self.stop_button.setObjectName("commandDebugStop")
        self.environment_button = QPushButton(self)
        self.environment_button.setObjectName("commandDebugEnvironment")
        self.environment_button.clicked.connect(self._show_environment)
        self.cancel_button = QPushButton(self)
        self.cancel_button.setObjectName("commandDebugCancel")
        self.apply_button = QPushButton(self)
        self.apply_button.setObjectName("commandDebugApply")
        set_button_role(self.run_button, "secondary")
        set_button_role(self.stop_button, "secondary")
        set_button_role(self.environment_button, "secondary")
        set_button_role(self.cancel_button, "secondary")
        set_button_role(self.apply_button, "primary")
        for button in (
            self.run_button, self.stop_button, self.environment_button,
            self.cancel_button, self.apply_button,
        ):
            button.setAutoDefault(False)
        self.stop_button.setEnabled(False)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.stop_button)
        buttons.addWidget(self.environment_button)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.apply_button)
        layout.addLayout(buttons)

    def _new_editor(self, *, read_only: bool = False) -> QPlainTextEdit:
        editor = _CommandEditor(self.code_stack)
        editor.setFont(code_font())
        editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        editor.setReadOnly(read_only)
        return editor

    # ---- groups -----------------------------------------------------

    def _add_group(
        self, key: Any, code: str, mode: str, software: Sequence[SoftwareVersion] = (),
    ) -> None:
        if mode not in ("direct", "shell"):
            raise ValueError(f"invalid command group interper: {mode!r}")
        if key in self._editors:
            raise ValueError(f"duplicate command group key: {key!r}")
        for editors, name in (
            (self._editors, "commandDebugCode"), (self._script_editors, "commandDebugScript"),
        ):
            editor = self._new_editor()
            editor.setObjectName(name)
            self.code_stack.addWidget(editor)
            editors[key] = editor
        self._languages[key], self._programs[key] = PYTHON, ""
        self._load_group(key, code, mode)
        for editor in (self._editors[key], self._script_editors[key]):
            editor.textChanged.connect(self._schedule_render)
            editor.textChanged.connect(self._update_tab_titles)
            editor.pasted.connect(self._adopt_pasted_script)
        self._software[key] = unique_software(software)
        self._initial[key] = self._group_state(key)
        if key == NEW_GROUP:
            self._keys.append(key)
        else:
            position = self._keys.index(NEW_GROUP) if NEW_GROUP in self._keys else len(self._keys)
            self._keys.insert(position, key)

    def _remove_group(self, key: Any) -> None:
        editors = self._editors.pop(key), self._script_editors.pop(key)
        self._languages.pop(key, None)
        self._programs.pop(key, None)
        self._modes.pop(key, None)
        self._software.pop(key, None)
        self._initial.pop(key, None)
        self._keys.remove(key)
        for editor in editors:
            self.code_stack.removeWidget(editor)
            editor.deleteLater()

    def _load_group(self, key: Any, code: str, mode: str) -> None:
        """Show one stored command: as a script when it is one."""

        script = parse_script(code)
        self._modes[key] = mode if script is None else _SCRIPT
        if script is None:
            self._editors[key].setPlainText(code)
            return
        self._languages[key] = script.language
        self._programs[key] = script.program
        self._script_editors[key].setPlainText(script.body)

    def _rebuild_tabs(self) -> None:
        current = self.current_key() if self.group_tabs.count() else None
        self.group_tabs.blockSignals(True)
        while self.group_tabs.count():
            self.group_tabs.removeTab(0)
        for key in [*self._keys, ALL_GROUPS]:
            index = self.group_tabs.addTab("")
            self.group_tabs.setTabData(index, key)
        self.group_tabs.blockSignals(False)
        self._update_tab_titles()
        if current is not None:
            self.focus_group(current if current in self._keys or current == ALL_GROUPS else ALL_GROUPS)

    def _group_number(self, key: Any) -> int:
        return [item for item in self._keys if item != NEW_GROUP].index(key) + 1

    @Slot()
    def _update_tab_titles(self, *_args) -> None:
        tr = self.language.tr
        for index in range(self.group_tabs.count()):
            key = self.group_tabs.tabData(index)
            if key == ALL_GROUPS:
                text = tr("debug.group.all")
            elif key == NEW_GROUP:
                text = tr("debug.group.new")
            else:
                text = tr("debug.group.numbered", index=self._group_number(key))
            if key in self._editors and self._group_dirty(key):
                text += " *"
            self.group_tabs.setTabText(index, text)

    def current_key(self) -> Any:
        index = self.group_tabs.currentIndex()
        return self.group_tabs.tabData(index) if index >= 0 else ALL_GROUPS

    def focus_group(self, key: Any) -> None:
        """Show one group's tab (or ``ALL_GROUPS``)."""

        for index in range(self.group_tabs.count()):
            if self.group_tabs.tabData(index) == key:
                if self.group_tabs.currentIndex() == index:
                    self._tab_changed(index)
                else:
                    self.group_tabs.setCurrentIndex(index)
                return
        raise KeyError(key)

    def ensure_new_group(self) -> None:
        """Add the "New group" tab (module page) and show it."""

        if NEW_GROUP not in self._editors:
            self._add_group(NEW_GROUP, "", default_command_mode())
            self._rebuild_tabs()
        self.focus_group(NEW_GROUP)

    def sync_groups(
        self,
        groups: Sequence[tuple[Any, str, str]],
        software: Mapping[Any, Sequence[SoftwareVersion]] | None = None,
    ) -> None:
        """Follow the module page after rows were added, moved or removed.

        Tabs of kept rows keep their (possibly unapplied) edits; removed
        rows lose theirs; new rows start from the given values.
        """

        wanted = [key for key, _code, _mode in groups]
        for key in [key for key in self._keys if key != NEW_GROUP and key not in wanted]:
            self._remove_group(key)
        for key, code, mode in groups:
            if key not in self._editors:
                self._add_group(key, code, mode, (software or {}).get(key, ()))
        new = [NEW_GROUP] if NEW_GROUP in self._keys else []
        self._keys = [*wanted, *new]
        self._rebuild_tabs()
        self.refresh_result()

    def set_saved_groups(
        self,
        groups: Sequence[tuple[str, str]],
        software: Sequence[Sequence[SoftwareVersion]] = (),
    ) -> None:
        """The module's commands were saved elsewhere: take them where unedited."""

        keys = [key for key in self._keys if key != NEW_GROUP]
        for index, (key, (code, mode)) in enumerate(zip(keys, groups)):
            if not self._group_dirty(key):
                self._load_group(key, code, mode)
                self._software[key] = unique_software(
                    software[index] if index < len(software) else ()
                )
                self._initial[key] = self._group_state(key)
        self._tab_changed(self.group_tabs.currentIndex())

    @property
    def code_edit(self) -> QPlainTextEdit:
        """The editor of the shown group (the read-only overview for All)."""

        key = self.current_key()
        editors = self._script_editors if self._modes.get(key) == _SCRIPT else self._editors
        return editors.get(key, self.all_view)

    def _stored(self, key: Any) -> tuple[str, str]:
        """One group's command and mode as a module stores them."""

        if self._modes[key] == _SCRIPT:
            return self._script(key).text.strip(), "direct"
        return self._editors[key].toPlainText().strip(), self._modes[key]

    def _script(self, key: Any) -> ScriptCommand:
        return ScriptCommand(
            self._programs[key], self._script_editors[key].toPlainText(), self._languages[key]
        )

    def group_values(self) -> tuple[tuple[Any, str, str], ...]:
        return tuple((key, *self._stored(key)) for key in self._keys)

    def group_software(self) -> dict[Any, tuple[SoftwareVersion, ...]]:
        """The software versions chosen for each group, by key."""

        return {key: self._software[key] for key in self._keys}

    def values(self) -> tuple[str, str]:
        """The shown group's command and mode."""

        key = self.current_key()
        if key not in self._editors:
            raise ValueError("the overview of all groups has no single value")
        return self._stored(key)

    def mode(self) -> str:
        """How the shown group runs: "direct", "shell" or "script"."""

        return self._modes.get(self.current_key(), "direct")

    def _group_state(self, key: Any) -> tuple[str, str, tuple[SoftwareVersion, ...]]:
        return (*self._stored(key), self._software[key])

    def _group_dirty(self, key: Any) -> bool:
        return self._group_state(key) != self._initial.get(key)

    def is_dirty(self) -> bool:
        return any(self._group_dirty(key) for key in self._keys)

    def has_unapplied_changes(self, key: Any) -> bool:
        """Whether one group's tab has edits not yet applied (unknown: no)."""

        return key in self._editors and self._group_dirty(key)

    @Slot(int)
    def _tab_changed(self, index: int) -> None:
        key = self.current_key()
        editable = key in self._editors
        self.mode_row.setVisible(editable)
        self.mode_hint.setVisible(editable)
        self.software_selector.close_dialog()
        self.software_selector.setVisible(editable)
        if editable:
            self.software_selector.set_selected(self._software[key])
        else:
            self._fill_overview()
        self._show_mode()
        self.refresh_result()

    def _show_mode(self) -> None:
        """Show the shown group's mode, its box and what belongs to a script."""

        key = self.current_key()
        self.code_stack.setCurrentWidget(self.code_edit)
        scripted = self._modes.get(key) == _SCRIPT
        self.script_row.setVisible(scripted)
        if key not in self._modes:
            return
        controls = (self.mode_combo, self.language_combo, self.program_edit)
        for control in controls:
            control.blockSignals(True)
        self.mode_combo.setCurrentIndex(self.mode_combo.findData(self._modes[key]))
        language = self._languages[key]
        self.language_combo.setCurrentIndex(self.language_combo.findData(language))
        if self.program_edit.text() != self._programs[key]:
            self.program_edit.setText(self._programs[key])
        for control in controls:
            control.blockSignals(False)
        tr = self.language.tr
        self.program_edit.setPlaceholderText(tr(f"debug.script.program.{language}"))
        # On Windows also how a path is written: the rules are the language's.
        windows = self._preview_executor.system == "Windows"
        name = language if scripted else self._modes[key]
        hint = tr(f"debug.script.hint.{name}" if scripted else f"cross.command_{name}_hint")
        self.mode_hint.setText(f"{hint}\n{tr(f'debug.windows_paths.{name}')}" if windows else hint)
        self._script_editors[key].setPlaceholderText(tr(f"debug.script.example.{language}"))

    def _group_edited(self) -> None:
        self._update_tab_titles()
        self._schedule_render()

    @Slot(int)
    def _mode_changed(self, _index: int) -> None:
        key = self.current_key()
        if key not in self._editors:
            return
        self._modes[key] = self.mode_combo.currentData()
        self._show_mode()
        self._group_edited()

    @Slot(int)
    def _script_language_changed(self, _index: int) -> None:
        key = self.current_key()
        if key not in self._languages:
            return
        before, language = self._languages[key], self.language_combo.currentData()
        self._languages[key] = language
        if self._programs[key].strip() in ("", DEFAULT_PROGRAMS[before]):
            self._programs[key] = DEFAULT_PROGRAMS[language]
        self._show_mode()
        self._group_edited()

    @Slot(str)
    def _script_program_changed(self, text: str) -> None:
        key = self.current_key()
        if key in self._programs:
            self._programs[key] = text
            self._group_edited()

    @Slot()
    def _adopt_pasted_script(self) -> None:
        """A pasted ``SCRIPT program`` text goes where its parts belong."""

        key = self.current_key()
        code = self.code_edit.toPlainText()
        if key not in self._editors or parse_script(code) is None:
            return
        if self._modes[key] != _SCRIPT:
            self._editors[key].clear()
        self._load_group(key, code, "direct")
        self._show_mode()
        self._group_edited()

    @Slot()
    def _software_changed(self) -> None:
        key = self.current_key()
        if key in self._editors:
            self._software[key] = self.software_selector.selected()
            self._update_tab_titles()
            self._schedule_render()  # a run records it with the command

    def _fill_overview(self) -> None:
        tr = self.language.tr
        lines: list[str] = []
        for key in self._keys:
            code, _mode = self._stored(key)
            if not code:
                continue
            title = tr("debug.group.new") if key == NEW_GROUP else tr(
                "cross.command_group", index=self._group_number(key)
            )
            mode = tr(f"debug.result.mode.{self._modes[key]}")
            if self._modes[key] == _SCRIPT:
                script = self._script(key)
                mode = tr(
                    "debug.script.run_with",
                    language=LANGUAGE_NAMES[script.language], program=script.program or "?",
                )
                code = script.body.strip("\n")
            lines.append("# " + tr("debug.overview_heading", title=title, mode=mode))
            if self._software[key]:
                lines.append("# " + tr(
                    "software.overview", text=software_text(self.language, self._software[key])
                ))
            lines += code.splitlines()
            lines.append("")
        self.all_view.setPlainText("\n".join(lines).rstrip())

    def _module_for(self, key: Any) -> QCModule | None:
        """The module as QC would run it for one tab, or None if it is empty."""

        keys = [item for item in self._keys if item != NEW_GROUP] if key == ALL_GROUPS else [key]
        groups = [state for state in map(self._group_state, keys) if state[0]]
        if not groups:
            return None
        return QCModule(
            name=(self.source.module_name if self.source else "") or "debug",
            label=(self.source.module_label if self.source else "") or "debug",
            commands={
                str(index): CommandGroup(str(index), *state)
                for index, state in enumerate(groups, start=1)
            },
        )

    # ---- entries ----------------------------------------------------

    def _prepare_sources(self) -> None:
        """Freeze the frames each source lists and their search text."""

        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        if self.source is not None:
            subjects = self.source.subjects
            if self.source.session_queue:
                self._frames[_SOURCE_QUEUE] = subjects
                self.source_combo.addItem("", _SOURCE_QUEUE)
            else:
                self._frames[_SOURCE_MASTER] = subjects
                self.source_combo.addItem("", _SOURCE_MASTER)
                if self.source.module_identities is not None and "easyqcid" in subjects.columns:
                    wanted = set(self.source.module_identities)
                    frame = subjects.loc[subjects["easyqcid"].astype(str).isin(wanted)]
                    self._frames[_SOURCE_MODULE] = frame
                self.source_combo.addItem("", _SOURCE_MODULE)
                module_item = self.source_combo.model().item(1)
                if _SOURCE_MODULE not in self._frames:
                    module_item.setEnabled(False)
                else:
                    self.source_combo.setCurrentIndex(1)
        self.source_combo.blockSignals(False)

    def _haystack(self, key: str) -> pd.Series:
        """One text per row to search in, made when something is searched."""

        if key not in self._haystacks:
            frame = self._frames[key]
            text = pd.Series([""] * len(frame), dtype=object)
            for column in range(frame.shape[1]):
                text = text + frame.iloc[:, column].astype(str).reset_index(drop=True) + " "
            self._haystacks[key] = text.str.lower()
        return self._haystacks[key]

    def _source_key(self) -> str | None:
        if self.source is None:
            return None
        return self.source_combo.currentData()

    @Slot()
    def _refill_entries(self, *_args) -> None:
        key = self._source_key()
        frame = self._frames.get(key) if key else None
        previous = self.current_entry_id()
        self.entry_list.blockSignals(True)
        self.entry_list.clear()
        total = 0 if frame is None else len(frame)
        shown = 0
        if frame is not None and total:
            query = self.search_edit.text().strip().lower()
            if query:
                haystack = self._haystack(key)
                positions = haystack.index[haystack.str.contains(query, regex=False)]
            else:
                positions = pd.RangeIndex(total)
            matched = len(positions)
            identities = frame["easyqcid"].astype(str).tolist() if "easyqcid" in frame.columns else []
            for position in positions[:MAX_LISTED_ENTRIES]:
                identity = identities[position] if identities else str(position)
                item = QListWidgetItem(identity, self.entry_list)
                item.setData(Qt.ItemDataRole.UserRole, int(position))
                item.setToolTip(self._entry_tooltip(frame.iloc[int(position)]))
            shown = min(matched, MAX_LISTED_ENTRIES)
            total = matched if query else total
        self._update_entry_state(total, shown)
        restored = False
        if previous is not None:
            for row in range(self.entry_list.count()):
                if self.entry_list.item(row).text() == previous:
                    self.entry_list.setCurrentRow(row)
                    restored = True
                    break
        if not restored and self.entry_list.count():
            self.entry_list.setCurrentRow(0)
        self.entry_list.blockSignals(False)
        self.refresh_result()

    def _update_entry_state(self, total: int, shown: int) -> None:
        tr = self.language.tr
        has_list = self.source is not None
        self.source_combo.setEnabled(has_list and self.source_combo.count() > 1)
        self.search_edit.setEnabled(has_list)
        if not has_list:
            self.no_entry_label.setText(tr("debug.no_project"))
            self.entry_stack.setCurrentWidget(self.no_entry_label)
            self.match_label.setText("")
            return
        if self.entry_list.count():
            self.entry_stack.setCurrentWidget(self.entry_list)
        else:
            self.no_entry_label.setText(
                tr("debug.no_matches") if self.search_edit.text().strip() else tr("debug.no_entries")
            )
            self.entry_stack.setCurrentWidget(self.no_entry_label)
        if shown < total:
            self.match_label.setText(tr("debug.matches_capped", shown=shown, total=total))
        else:
            self.match_label.setText(tr("debug.matches", count=total))

    @staticmethod
    def _entry_tooltip(row: pd.Series) -> str:
        lines = [f"{name}: {value}" for name, value in list(row.items())[:8]]
        if len(row) > 8:
            lines.append("…")
        return "\n".join(lines)

    def current_entry_id(self) -> str | None:
        item = self.entry_list.currentItem()
        return None if item is None else item.text()

    def _current_row_values(self) -> dict[str, Any] | None:
        key = self._source_key()
        item = self.entry_list.currentItem()
        if key is None or item is None or key not in self._frames:
            return None
        row = self._frames[key].iloc[int(item.data(Qt.ItemDataRole.UserRole))]
        return row.to_dict()

    def select_entry(self, easyqcid: str) -> bool:
        """Select one listed entry by easyqcid (clears the search if needed)."""

        for attempt in range(2):
            for row in range(self.entry_list.count()):
                if self.entry_list.item(row).text() == easyqcid:
                    self.entry_list.setCurrentRow(row)
                    return True
            if attempt == 0:
                self.search_edit.setText(easyqcid)
        return False

    def _select_programmatically(self, easyqcid: str) -> bool:
        self._selecting = True
        try:
            return self.select_entry(easyqcid)
        finally:
            self._selecting = False

    def follow_entry(self, easyqcid: str) -> None:
        """The QC window moved: show its new current entry while following."""

        if self.follow_check.isVisible() and self.follow_check.isChecked():
            if self.current_entry_id() != easyqcid:
                self._select_programmatically(easyqcid)

    @Slot()
    def _entry_changed(self, *_args) -> None:
        if not self._selecting and self.follow_check.isVisible():
            # Picking another entry by hand stops following the QC window.
            self.follow_check.setChecked(False)
        self.refresh_result()

    # ---- rendering --------------------------------------------------

    @Slot()
    def _schedule_render(self, *_args) -> None:
        self._render_timer.start()

    def _codes_shown(self, key: Any) -> list[tuple[str, str]]:
        keys = [item for item in self._keys if item != NEW_GROUP] if key == ALL_GROUPS else [key]
        return [self._stored(item) for item in keys]

    @Slot()
    def refresh_result(self) -> None:
        """Expand the shown tab's commands for the selected entry."""

        if self._closing or not hasattr(self, "result_edit"):
            return
        tr = self.language.tr
        key = self.current_key()
        if key == ALL_GROUPS:
            self._fill_overview()
        codes = [(code, mode) for code, mode in self._codes_shown(key) if code]
        used: set[str] = set()
        for code, _mode in codes:
            used |= template_variable_names(code)
        row_values = self._current_row_values()
        constants = dict(self.source.constants) if self.source is not None else {}
        self._fill_variables(row_values, constants, used)
        self._rendered = None
        notes: list[str] = []
        for code, mode in codes:
            warning = direct_mode_shell_syntax_warning(code, mode)
            if warning:
                notes.append(self.language.translate_source(warning))
        if not codes:
            self._show_status("secondary", tr("debug.status.empty"))
            self.result_edit.setPlainText("")
            self._update_run_state()
            return
        if row_values is None:
            lines = [
                tr("debug.result.used", names=", ".join(sorted(used)))
                if used
                else tr("debug.result.no_variables")
            ]
            if notes:
                lines += ["", tr("debug.result.notes"), *(f"  · {note}" for note in notes)]
            self.result_edit.setPlainText("\n".join(lines))
            self._show_status(
                "secondary",
                tr("debug.status.template" if self.source is None else "debug.status.no_entry"),
            )
            self._update_run_state()
            return
        module = self._module_for(key)
        try:
            rendered = render_viewer_commands(
                module, row_values, constants, code_executor=self._preview_executor
            )
        except Exception as exc:  # the same errors QC would show
            detail = self.language.translate_source(str(exc).strip() or type(exc).__name__)
            self.result_edit.setPlainText("")
            self._show_status("error", tr("debug.status.error", detail=detail))
            self._update_run_state()
            return
        unknown = used - set(map(str, row_values)) - set(map(str, constants))
        for code, mode in codes:
            if mode == "shell":
                # A name the script assigns itself (TMP=...) is the Shell's own.
                unknown -= set(_SHELL_ASSIGNMENT.findall(code))
        notes = [tr("debug.result.unknown", name=name) for name in sorted(unknown)] + notes
        lines: list[str] = []
        errors: list[str] = []
        number = 0
        for group_index, (code, mode) in enumerate(codes, start=1):
            part = render_viewer_commands(
                QCModule(name="debug", label="debug", commands={"1": CommandGroup("1", code, mode)}),
                row_values,
                constants,
                code_executor=self._preview_executor,
            )
            if key == ALL_GROUPS and len(codes) > 1:
                lines.append(f"## {tr('cross.command_group', index=group_index)}")
            for command in part.commands.values():
                number += 1
                preview = self._preview_executor.preview_command(command, shell=mode == "shell")
                lines += self._describe_command(number, command, preview)
                if preview.error:
                    errors.append(self.language.translate_source(preview.error))
                lines.append("")
        if notes:
            lines += [tr("debug.result.notes"), *(f"  · {note}" for note in notes)]
        self.result_edit.setPlainText("\n".join(lines).rstrip() + "\n")
        if errors:
            self._show_status("error", tr("debug.status.error", detail=errors[0]))
        else:
            self._rendered = (module, rendered)
            if notes:
                self._show_status("warning", tr("debug.status.ready_notes", count=len(notes)))
            else:
                self._show_status("secondary", tr("debug.status.ready", count=len(rendered.commands)))
        self._update_run_state()

    def _describe_command(self, number: int, command: str, preview) -> list[str]:
        tr = self.language.tr
        mode_text = tr(f"debug.result.mode.{preview.mode}")
        lines = [tr("debug.result.command", index=number, mode=mode_text)]
        if preview.error:
            lines += [f"  {line}" for line in command.splitlines() or [""]]
            lines.append("  ! " + self.language.translate_source(preview.error))
            return lines
        if preview.mode == "shell":
            lines += [f"  {line}" for line in preview.shell_text.splitlines() or [""]]
            lines.append("  " + tr("debug.result.shell_note"))
            return lines + self._describe_terminal_programs(preview.shell_text, shell=True)
        script_file = tr("debug.result.script_file")
        arguments = [part.replace(SCRIPT_FILE, script_file) for part in preview.arguments]
        lines.append("  " + " ".join(_quote_for_display(part) for part in arguments))
        lines.append("  " + tr("debug.result.arguments"))
        lines += [f"    [{position}] {part}" for position, part in enumerate(arguments)]
        lines += self._describe_terminal_programs(arguments[0], shell=False)
        if preview.mode == "script":
            lines.append("  " + tr("debug.result.script_body"))
            lines += [f"    {line}" for line in preview.script_text.splitlines()]
        return lines

    def _describe_terminal_programs(self, text: str, *, shell: bool) -> list[str]:
        """One line per program that only the terminal's PATH finds."""

        return [
            "  " + self.language.tr("debug.result.terminal_program", name=name, path=path)
            for name, path in programs_found_through_terminal(text, shell=shell)
        ]

    @Slot()
    def _show_environment(self) -> None:
        show_window(TerminalEnvironmentDialog(self.language, self))

    def _fill_variables(
        self,
        row_values: Mapping[str, Any] | None,
        constants: Mapping[str, Any],
        used: set[str],
    ) -> None:
        tr = self.language.tr
        entries: list[tuple[str, Any, str]] = []
        if row_values is not None:
            entries += [(str(name), value, tr("debug.origin.column")) for name, value in row_values.items()]
        entries += [
            (
                str(name),
                value,
                tr("debug.origin.builtin" if name == PROJECT_DIR else "debug.origin.constant"),
            )
            for name, value in constants.items()
        ]
        entries.sort(key=lambda entry: (entry[0] not in used,))
        self.variables_table.setRowCount(len(entries))
        bold = QFont(self.variables_table.font())
        bold.setBold(True)
        for row, (name, value, origin) in enumerate(entries):
            empty = is_empty_cell(value)
            shown = tr("debug.value_empty") if empty else str(value)
            cells = (QTableWidgetItem(name), QTableWidgetItem(shown), QTableWidgetItem(origin))
            cells[1].setToolTip(shown)
            if empty:
                cells[1].setForeground(QColor(PALETTE["text_secondary"]))
            for column, cell in enumerate(cells):
                if name in used:
                    cell.setFont(bold)
                self.variables_table.setItem(row, column, cell)
        self.variables_table.fit_columns()

    def _show_status(self, kind: str, text: str) -> None:
        if kind == "error":
            set_label_tone(self.status_label, "error")
        elif kind == "warning":
            set_label_tone(self.status_label, "secondary", "warning")
        else:
            set_label_tone(self.status_label, "secondary")
        self.status_label.setText(text)

    def _update_run_state(self) -> None:
        self.run_button.setEnabled(self._rendered is not None)
        self._sync_stop_button()

    @Slot()
    def _sync_stop_button(self) -> None:
        try:
            running = bool(self.runner.has_running())
        except Exception:
            running = False
        self.stop_button.setEnabled(running)

    # ---- running ----------------------------------------------------

    def _ensure_output_panel(self) -> None:
        if self.output_panel is not None:
            return
        provider = self.runner.provider(create=True)
        self.output_panel = QtCommandOutputPanel(
            provider,
            language=self.language,
            parent=self.output_stack,
        )
        self.output_panel.setObjectName("commandDebugOutputPanel")
        self.output_panel.set_expanded(True)
        self.output_panel.toggle_button.hide()
        self.output_panel.runningCommandsRequested.connect(self._show_running)
        self.output_panel.timer.timeout.connect(self._sync_stop_button)
        self.output_stack.addWidget(self.output_panel)
        self.output_stack.setCurrentWidget(self.output_panel)

    def pause_output(self, paused: bool) -> None:
        """Stop polling while the owner starts commands in another thread."""

        if self.output_panel is not None:
            if paused:
                self.output_panel.timer.stop()
            else:
                self.output_panel.timer.start()
                self.output_panel.refresh_output()
        # The startup check reads the same executor, so it also waits.
        if paused:
            self._startup_check_timer.stop()
        elif self.runner.startup_pending():
            self._check_viewer_startup()

    def show_output(self) -> None:
        self.result_tabs.setCurrentWidget(self.output_stack)

    @Slot()
    def run(self) -> None:
        """Run the shown tab's expanded commands once for the selected entry."""

        self._render_timer.stop()
        self.refresh_result()
        if self._rendered is None:
            return
        module, rendered = self._rendered
        tr = self.language.tr
        identity = self.current_entry_id() or ""
        self._ensure_output_panel()
        self.show_output()
        try:
            self.runner.run(identity, module, rendered)
        except Exception as exc:
            detail = self.language.translate_source(str(exc).strip() or type(exc).__name__)
            self._show_status("error", tr("debug.status.run_failed", detail=detail))
        else:
            self._show_status(
                "secondary",
                tr("debug.status.started", count=len(rendered.commands), entry=identity),
            )
        if self.output_panel is not None:
            self.output_panel.refresh_output()
        self._update_run_state()
        self._schedule_startup_check()

    def _schedule_startup_check(self) -> None:
        if self.runner.startup_pending():
            self._startup_check_timer.start(int(viewer_startup_window() * 1000) + 30)

    @Slot()
    def _check_viewer_startup(self) -> None:
        """Show the error of a viewer that failed right after it started."""

        if self._closing:
            return
        try:
            messages = self.runner.check_startup()
        except Exception as exc:  # a closed session or a broken executor
            messages = (str(exc).strip() or type(exc).__name__,)
        if messages:
            detail = "\n".join(self.language.translate_source(text) for text in messages)
            self._show_status("error", self.language.tr("debug.status.run_failed", detail=detail))
            if self.output_panel is not None:
                self.output_panel.refresh_output()
            self._update_run_state()
        self._schedule_startup_check()

    @Slot()
    def stop(self) -> None:
        try:
            self.runner.stop()
        except Exception as exc:
            detail = self.language.translate_source(str(exc).strip() or type(exc).__name__)
            self._show_status("error", self.language.tr("debug.status.run_failed", detail=detail))
        else:
            self._show_status("secondary", self.language.tr("debug.status.stopped"))
        if self.output_panel is not None:
            self.output_panel.refresh_output()
        self._update_run_state()

    @Slot()
    def _show_running(self) -> None:
        from gui_qt.running_commands_dialog import QtRunningCommandsDialog

        current = self.running_commands_dialog
        if current is not None and current.isVisible():
            show_window(current)
            return
        dialog = QtRunningCommandsDialog(
            self.runner.provider(), language=self.language, parent=self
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
        if self.output_panel is not None:
            self.output_panel.refresh_output()

    # ---- closing ----------------------------------------------------

    @Slot()
    def apply(self) -> None:
        if self._save is not None:
            self.save_to_module()
            return
        self._applying = True
        keys = tuple(self._keys)
        self.applied.emit(self.group_values())
        if self._apply_save is None:
            self.accept()
            return
        try:
            saved = self._apply_save() is not False
        except Exception as exc:
            saved = False
            detail = self.language.translate_source(str(exc).strip() or type(exc).__name__)
            self._show_status("error", self.language.tr("debug.status.save_failed", detail=detail))
        if saved:
            self.accept()
            return
        # Not saved: the form says why, and this window stays with what was typed.
        # The edits are in the form now, so its tabs start from them (closing asks
        # nothing); a new group, now a row, loses its tab lest applying again add
        # the row twice.
        self._applying = False
        for key in self._keys:
            self._initial[key] = self._group_state(key)
        added = [key for key in self._keys if key not in keys and key != NEW_GROUP]
        if added and NEW_GROUP in self._editors:
            self.focus_group(added[-1])
            self._remove_group(NEW_GROUP)
            self._rebuild_tabs()
        self._update_tab_titles()

    def save_to_module(self) -> bool:
        """Write the groups to the module configuration; the window stays open."""

        groups = tuple((code, mode) for key, code, mode in self.group_values() if key != NEW_GROUP)
        try:
            result = self._save(
                groups,
                tuple(chosen for key, chosen in self.group_software().items() if key != NEW_GROUP),
            )
        except Exception as exc:
            detail = self.language.translate_source(str(exc).strip() or type(exc).__name__)
            self._show_status("error", self.language.tr("debug.status.save_failed", detail=detail))
            return False
        if result is False:
            return False
        for key in self._keys:
            self._initial[key] = self._group_state(key)
        self._update_tab_titles()
        self._show_status("secondary", self.language.tr("debug.status.saved"))
        return True

    def reject(self) -> None:
        if not self._applying and self.is_dirty() and not self._closing:
            answer = QMessageBox.question(
                self,
                self.language.tr("debug.discard_title"),
                self.language.tr(
                    "debug.discard_message_save" if self._save is not None else "debug.discard_message"
                ),
            )
            if answer != QMessageBox.Yes:
                return
        super().reject()

    def discard(self) -> None:
        """Close without asking, dropping unapplied edits (module switched)."""

        self._closing = True
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if not self._closing and not self._applying and self.is_dirty():
            event.ignore()
            self.reject()
            return
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._closing = True
        self._render_timer.stop()
        self._startup_check_timer.stop()
        if self.output_panel is not None:
            self.output_panel.timer.stop()
        try:
            self.runner.close()
        except CodeExecutorError as exc:
            # The window closes all the same; what was left running is in the
            # error log (the message names the viewer's PID). Any other error
            # is a fault and goes up as it is.
            log_error(
                f"Debug window closed, but a viewer process was not cleaned up: {english_text(exc)}",
                "CommandDebugDialog",
                show_popup=False,
            )
        super().done(result)

    # ---- language ---------------------------------------------------

    @Slot()
    def retranslate_ui(self, *_args) -> None:
        tr = self.language.tr
        module = ""
        if self.source is not None:
            module = self.source.module_label or self.source.module_name
        self.setWindowTitle(tr("debug.title_module", module=module) if module else tr("debug.title_plain"))
        binding = self.runner.kind
        if binding == "draft" and self._apply_save is not None:
            binding = "draft_save"
        self.module_label.setText(
            tr(f"debug.binding.{binding}", module=module) if module else ""
        )
        self.module_label.setVisible(bool(module))
        self.entry_title.setText(tr("debug.entry"))
        self.follow_check.setText(tr("debug.follow"))
        self.follow_check.setToolTip(tr("debug.follow_hint"))
        self.source_label.setText(tr("debug.source"))
        if self.source is not None:
            if self.source.session_queue:
                self.source_combo.setItemText(
                    0, tr("debug.source.queue", count=len(self._frames.get(_SOURCE_QUEUE, ())))
                )
            else:
                self.source_combo.setItemText(
                    0, tr("debug.source.master", count=len(self._frames.get(_SOURCE_MASTER, ())))
                )
                if _SOURCE_MODULE in self._frames:
                    self.source_combo.setItemText(
                        1, tr("debug.source.module", count=len(self._frames[_SOURCE_MODULE]))
                    )
                    self.source_combo.setItemData(1, None, Qt.ItemDataRole.ToolTipRole)
                else:
                    self.source_combo.setItemText(1, tr("debug.source.module_unavailable"))
                    self.source_combo.setItemData(
                        1, self.language.translate_source(self.source.module_list_reason),
                        Qt.ItemDataRole.ToolTipRole,
                    )
        self.search_edit.setPlaceholderText(tr("debug.search"))
        self.variables_title.setText(tr("debug.variables"))
        self.variables_table.setHorizontalHeaderLabels(
            [tr("debug.column.name"), tr("debug.column.value"), tr("debug.column.origin")]
        )
        self.variables_table.fit_columns()
        self.mode_label.setText(tr("debug.mode"))
        self.mode_combo.setAccessibleName(tr("debug.mode"))
        for index, mode in enumerate(_MODES):
            self.mode_combo.setItemText(index, tr(f"debug.mode.{mode}"))
            self.mode_combo.setItemData(
                index, tr(f"cross.command_{mode}_hint"), Qt.ItemDataRole.ToolTipRole
            )
        self.language_label.setText(tr("debug.script.language"))
        self.program_label.setText(tr("debug.script.program"))
        self.language_combo.setAccessibleName(tr("debug.script.language"))
        self.program_edit.setAccessibleName(tr("debug.script.program"))
        for editor in self._editors.values():
            editor.setPlaceholderText(tr("cross.viewer_placeholder"))
            editor.setAccessibleName(tr("debug.command"))
        for editor in self._script_editors.values():
            editor.setAccessibleName(tr("debug.mode.script"))
        self._show_mode()
        self.all_view.setPlaceholderText(tr("debug.group.all_empty"))
        self.software_selector.retranslate_ui()
        self._update_tab_titles()
        self.result_tabs.setTabText(0, tr("debug.tab.result"))
        self.result_tabs.setTabText(1, tr("debug.tab.output"))
        self.output_placeholder.setText(tr("debug.output_empty"))
        self.run_button.setText(tr("debug.run"))
        self.run_button.setToolTip(tr(f"debug.run_hint.{self.runner.kind}"))
        self.stop_button.setText(tr("debug.stop"))
        self.stop_button.setToolTip(tr(f"debug.stop_hint.{self.runner.kind}"))
        self.environment_button.setText(tr("debug.environment"))
        self.environment_button.setToolTip(tr("debug.environment_hint"))
        self.cancel_button.setText(tr("debug.close") if self._save is not None else tr("debug.cancel"))
        if self._save is not None:
            self.apply_button.setText(tr("debug.save"))
            self.apply_button.setToolTip(tr("debug.save_hint"))
        elif self._apply_save is not None:
            self.apply_button.setText(tr("debug.apply_save"))
            self.apply_button.setToolTip(tr("debug.apply_save_hint"))
        else:
            self.apply_button.setText(tr("debug.apply"))
            self.apply_button.setToolTip(tr("debug.apply_hint"))
        if self.source_combo.count() or self.source is None:
            self._refill_entries()


def _quote_for_display(part: str) -> str:
    """Quote one argument for the one-line view when it has spaces or is empty."""

    if part == "" or any(character.isspace() for character in part):
        return '"' + part.replace('"', '\\"') + '"'
    return part


__all__ = [
    "ALL_GROUPS",
    "CommandDebugSource",
    "DraftRunner",
    "MAX_LISTED_ENTRIES",
    "NEW_GROUP",
    "QtCommandDebugDialog",
    "SessionRunner",
    "SharedRunner",
]
