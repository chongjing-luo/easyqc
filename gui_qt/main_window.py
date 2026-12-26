"""Qt product shell exposing seven direct workflow/settings destinations."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial
from copy import deepcopy
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

import pandas as pd
from PySide6.QtCore import QSettings, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QCloseEvent, QFont, QFontMetrics, QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.app_services import AppServices
from core.code_executor import CodeExecutor
from core.column_types import score_column_options
from core.configuration_service import ConfigurationSnapshot
from core.event_bus import Event, EventType
from core.python_table_session import PythonTableRules
from core.project_context_service import (
    PreparedProjectContext,
    ProjectContextError,
    ProjectContextSnapshot,
)
from core.qc_workflow_service import QcWorkflowService
from core.result_column import ResultColumn
from core.table_export_service import ExportReceipt
from core.table_view_service import TableViewService
from core.template_service import TemplateServiceError
from gui_qt.detachable_pages import NavigationDetachDelegate, PageDetacher
from gui_qt.independent_windows import show_window
from gui_qt.cross_project_settings_page import QtCrossProjectSettingsPage
from gui_qt.command_output_panel import CommandFailureWatcher
from gui_qt.code_templates import COLUMN_CODE_KIND, CodeTemplates
from gui_qt.journal_window import JOURNAL_AUTHOR_KEY, QtJournalWindow
from gui_qt.manual_window import QtManualWindow
from gui_qt.derived_column_dialog import ResultsTarget
from gui_qt.python_column_page import PythonTabConfig, python_change_summary as _python_summary
from gui_qt.brand import brand_pixmap
from gui_qt.icons import glyph_icon, glyph_pixmap
from gui_qt.i18n import (
    LanguageController,
    get_or_create_language_controller,
    protect_user_text,
    translate_ui_text,
)
from gui_qt.missing_rater_dialog import QtMissingRaterDialog
from gui_qt.qc_preferences import (
    auto_open_viewer_on_start,
    last_qc_entry,
    remember_qc_entry,
    row_commands_close_previous,
)
from gui_qt.project_config_workspace import QtProjectConfigWorkspace
from gui_qt.qc_results_page import QtQcResultsPage
from gui_qt.qc_workspace import QtQcControllerWindow, QtQcWorkspace
from gui_qt.rating_history_dialog import QtRatingHistoryDialog
from gui_qt.table_view_memory import QC_LIST, RESULTS, SavedTableView, TableViewMemory
from gui_qt.table_workspace import QtTableWorkspace
from gui_qt.task_runner import RevisionedTaskController
from gui_qt.theme import (
    CONTENT_MARGIN,
    CONTROL_SPACING,
    NAVIGATION_ROW_HEIGHT,
    PALETTE,
    TABLE_PAGE_MARGINS,
    tool_icon,
)
from models.derived_formula import DerivedColumnFormula
from models.qcmodule import module_software
from models.qc_row_context import (
    QcModuleMenuEntry,
    QcRecordMenuEntry,
    QcRowContext,
)
from models.table_view_state import TableViewState
from utils.logger import log_warning
from utils.record_text import english_text


@dataclass
class _QcFilterTransaction:
    """One QC launch (then optional viewer start) bound to an exact context.

    The name is historical: the QC window used to replace its controller
    after editing the module list filter here; that now lives only on the
    QC module page, and this transaction only launches QC.
    """

    revision: int
    phase: str
    source_controller: QtQcControllerWindow | None
    context_revision: int
    module_name: str
    # True/False force the choice; None opens the viewer when the module
    # defines a viewer command and the user's setting allows it (plain
    # "Start QC").
    launch_viewer: bool | None = False



PROJECT_NAVIGATION_LINE_GAP = 3
BRAND_MARK_SIZE = 32  # as high as the button beside it

class QtMainWindow(QMainWindow):
    """Own one accepted project context and at most one live QC workflow."""

    initializationFinished = Signal(bool)
    # A failed automatic journal entry, reported from the thread that made the
    # change; handled on this window's thread.
    _journal_auto_error = Signal(str)
    NAVIGATION_KEYS = (
        "nav.projects",
        "nav.constants",
        "nav.import",
        "nav.pre_qc",
        "nav.modules",
        "nav.results",
    )
    NAVIGATION_LABELS = (
        "项目管理",
        "常量设置",
        "质控名单导入",
        "质控总名单",
        "质控模块",
        "质控结果",
    )
    NAVIGATION_ICONS = (
        "folder",
        "braces",
        "import",
        "table",
        "layers",
        "clipboard-check",
    )
    NAVIGATION_ICON_SIZE = 18
    NAVIGATION_ICON_GAP = 8
    EXPANDED_NAVIGATION_MIN_WIDTH = 208
    EXPANDED_NAVIGATION_MAX_WIDTH = 272
    COLLAPSED_NAVIGATION_WIDTH = 48
    NAVIGATION_MARGINS = (12, 16, 12, 12)

    def __init__(
        self,
        services: AppServices,
        source: pd.DataFrame | None = None,
        language: LanguageController | None = None,
        settings: QSettings | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(services, AppServices):
            raise TypeError("QtMainWindow requires AppServices")
        if source is not None and not isinstance(source, pd.DataFrame):
            raise TypeError("QtMainWindow table source must be a pandas DataFrame or None")
        self.services = services
        self.language = language or get_or_create_language_controller()
        self.settings = settings if settings is not None else QSettings()
        self.table_view_memory = TableViewMemory(self.settings)
        self.journal_window: QtJournalWindow | None = None
        self.manual_window: QtManualWindow | None = None
        stored_author = self.settings.value(JOURNAL_AUTHOR_KEY, "")
        services.journal_service.author = (
            stored_author if isinstance(stored_author, str) else ""
        )
        self.context_service = services.project_context_service
        self._injected_preview = source is not None
        self.initialization_complete = False
        self.initialization_succeeded = False
        self._closing = False
        self._updating_controls = False
        self._active_module_name = ""
        self._context_revision = 0
        self._pending_context: tuple[int, str, bool] | None = None
        # A QC start waiting for the project context that a just-saved rater
        # triggered (module name, start_qc_module keyword arguments).
        self._queued_qc_start: tuple[str, dict[str, Any]] | None = None
        self._event_subscriptions: list[tuple[EventType, object]] = []
        self.association_dialog = None
        # "Execute command only" from a row menu: a watcher opens the command
        # debugger when such a command fails; debug windows per module.
        self.row_command_watcher: CommandFailureWatcher | None = None
        self.shared_debug_dialogs: dict[str, object] = {}
        self.rating_history_dialog: QtRatingHistoryDialog | None = None
        self._row_command_request: tuple[str, str, str] | None = None
        self.row_command_controller = RevisionedTaskController(self)
        self.row_command_controller.resultReady.connect(self._row_command_finished)
        self.row_command_controller.errorRaised.connect(self._row_command_failed)
        self.row_command_controller.busyChanged.connect(lambda _busy: self._update_context_controls())
        self._row_command_revision = 0
        self.context_task_controller = RevisionedTaskController(self)
        self.context_task_controller.resultReady.connect(self._handle_context_result)
        self.context_task_controller.errorRaised.connect(self._handle_context_error)
        self.context_task_controller.busyChanged.connect(self._set_context_busy)
        # A project event asked for a refresh that could not run yet (another
        # project task is running, or a QC window is opening its viewer): it is
        # run when it can, instead of leaving the pages on stale content.
        self._facts_refresh_owed = False
        self._rating_refresh_owed = False
        self._facts_refresh_retry = QTimer(self)
        self._facts_refresh_retry.setSingleShot(True)
        self._facts_refresh_retry.setInterval(200)
        self._facts_refresh_retry.timeout.connect(self._run_owed_facts_refresh)
        # Notices that stay in the error area whatever else is shown there (a
        # journal that cannot be written to, R-15), and the message of the
        # moment, shown above them.
        self._standing_notices: dict[str, str] = {}
        self._error_message = ""
        # The journal reports a failed automatic entry from the thread that made
        # the change; the error area is updated on this window's thread.
        self._journal_auto_error.connect(self._on_journal_auto_error)
        services.journal_service.on_auto_error = self._journal_auto_failed
        self._qc_filter_revision = 0
        self._pending_qc_filter: _QcFilterTransaction | None = None
        self.qc_filter_task_controller = RevisionedTaskController(self)
        self.qc_filter_task_controller.resultReady.connect(
            self._handle_qc_filter_result
        )
        self.qc_filter_task_controller.errorRaised.connect(
            self._handle_qc_filter_error
        )
        self.qc_filter_task_controller.busyChanged.connect(
            self._set_qc_filter_busy
        )

        initial_source = (
            source.copy(deep=True)
            if source is not None
            else pd.DataFrame(columns=["easyqcid"])
        )
        self.current_context = ProjectContextSnapshot(
            project_names=tuple(services.project_service.list_all()),
            project_name="",
            project_path=None,
            context_revision=0,
            subjects=pd.DataFrame(columns=["easyqcid"]),
            constants={},
            modules=(),
            ratings=(),
            rating_positions_by_easyqcid=MappingProxyType({}),
            table_view_service=TableViewService(initial_source),
            long_results_table_view_service=TableViewService(
                pd.DataFrame(
                    columns=(
                        "easyqcid",
                        "module_name",
                        "rater",
                        "notes",
                        "time",
                    )
                )
            ),
        )
        self.qc_workspace: QtQcWorkspace | None = None
        self.qc_controller: QtQcControllerWindow | None = None
        # Multiple live QC controller windows are allowed; the two attributes
        # above always reference the MOST RECENT one for compatibility.
        self.qc_controllers: list[QtQcControllerWindow] = []

        self.setObjectName("qtPreviewWindow")
        self.setAccessibleName("EasyQC 表格预览" if self._injected_preview else "EasyQC 工作区")
        self.setWindowTitle("EasyQC")
        self.resize(1460, 840)
        self._build_content(initial_source)
        self.language.languageChanged.connect(self.retranslate_ui)
        self.language.register_root(self)
        self.retranslate_ui()
        self._subscribe_events()

        if self._injected_preview:
            self.table_workspace.replace_service(
                self.current_context.table_view_service,
                preserve_state=False,
            )
            self.results_page.replace_services(
                self.current_context.table_view_service,
                self.current_context.long_results_table_view_service,
                preserve_state=False,
            )
            self._sync_preview_aliases()
            self._update_context_controls()
            self._finish_initialization(True)
        else:
            self._submit_context(
                "initial",
                self.context_service.prepare_initial,
                preserve_qc=False,
            )

    def _build_content(self, source: pd.DataFrame) -> None:
        central = QWidget(self)
        central.setObjectName("qtPreviewRoot")
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.navigation_collapsed = False
        self.navigation_panel = QWidget(central)
        self.navigation_panel.setObjectName("primaryNavigationPanel")
        self.navigation_layout = QVBoxLayout(self.navigation_panel)
        self.navigation_layout.setContentsMargins(*self.NAVIGATION_MARGINS)
        self.navigation_layout.setSpacing(14)
        self.navigation_header = QWidget(self.navigation_panel)
        self.navigation_header.setObjectName("navigationHeader")
        navigation_header_layout = QHBoxLayout(self.navigation_header)
        navigation_header_layout.setContentsMargins(4, 0, 0, 0)
        navigation_header_layout.setSpacing(9)
        self.brand_mark_label = QLabel(self.navigation_header)
        self.brand_mark_label.setObjectName("brandMark")
        self.brand_mark_label.setFixedSize(BRAND_MARK_SIZE, BRAND_MARK_SIZE)
        self.brand_mark_label.setPixmap(brand_pixmap(BRAND_MARK_SIZE, tile=False))
        navigation_header_layout.addWidget(self.brand_mark_label)
        self.product_name_label = QLabel("EasyQC", self.navigation_header)
        self.product_name_label.setObjectName("productName")
        self.product_name_label.setAccessibleName("EasyQC")
        navigation_header_layout.addWidget(self.product_name_label, 1)
        self.navigation_toggle_button = QPushButton("", self.navigation_header)
        self.navigation_toggle_button.setObjectName("navigationToggle")
        self.navigation_toggle_button.setIconSize(QSize(18, 18))
        self.navigation_toggle_button.setMinimumSize(
            CONTROL_SPACING * 4,
            CONTROL_SPACING * 4,
        )
        self.navigation_toggle_button.setMaximumWidth(CONTROL_SPACING * 4)
        self.navigation_toggle_button.clicked.connect(self._toggle_navigation)
        navigation_header_layout.addWidget(self.navigation_toggle_button)
        self.navigation_layout.addWidget(
            self.navigation_header,
            0,
            Qt.AlignTop,
        )
        self.navigation = QListWidget(self.navigation_panel)
        self.navigation.setObjectName("primaryNavigation")
        self.navigation.setAccessibleName("EasyQC 功能导航")
        self.navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.navigation.setWordWrap(True)
        navigation_font = QFont(self.navigation.font())
        if navigation_font.pointSizeF() > 0:
            navigation_font.setPointSizeF(navigation_font.pointSizeF() + 1)
        elif navigation_font.pixelSize() > 0:
            navigation_font.setPixelSize(navigation_font.pixelSize() + 1)
        self.navigation.setFont(navigation_font)
        self.navigation.setSpacing(4)
        self.navigation.setIconSize(
            QSize(
                self.NAVIGATION_ICON_SIZE + self.NAVIGATION_ICON_GAP,
                self.NAVIGATION_ICON_SIZE,
            )
        )
        self.navigation.addItems(self._navigation_labels())
        for row, icon_name in enumerate(self.NAVIGATION_ICONS):
            item = self.navigation.item(row)
            if item is not None and row != self.NAVIGATION_KEYS.index("nav.projects"):
                item.setIcon(
                    self._navigation_icon(
                        icon_name,
                        pad_right=self.NAVIGATION_ICON_GAP,
                    )
                )
        project_item = self.navigation.item(self.NAVIGATION_KEYS.index("nav.projects"))
        self.project_navigation_content = QWidget(self.navigation)
        self.project_navigation_content.setObjectName("projectNavigationContent")
        self.project_navigation_content.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            True,
        )
        project_navigation_row = QHBoxLayout(self.project_navigation_content)
        # The item padding (theme) already leaves room for the row's
        # "own window" button on the right.
        project_navigation_row.setContentsMargins(3, 0, 0, 0)
        project_navigation_row.setSpacing(self.NAVIGATION_ICON_GAP + 5)
        self.project_navigation_icon = QLabel(self.project_navigation_content)
        self.project_navigation_icon.setObjectName("navigationIcon")
        self.project_navigation_icon.setFixedSize(
            self.NAVIGATION_ICON_SIZE,
            self.NAVIGATION_ICON_SIZE,
        )
        project_navigation_row.addWidget(
            self.project_navigation_icon,
            0,
            Qt.AlignVCenter,
        )
        project_navigation_layout = QVBoxLayout()
        project_navigation_layout.setContentsMargins(0, 0, 0, 0)
        # Breathing room between "项目管理" and the open project's name.
        project_navigation_layout.setSpacing(PROJECT_NAVIGATION_LINE_GAP)
        project_navigation_row.addLayout(project_navigation_layout, 1)
        self.project_navigation_label = QLabel("", self.project_navigation_content)
        self.project_navigation_label.setObjectName("projectNavigationLabel")
        # Same size as the other navigation entries.
        self.project_navigation_label.setFont(self.navigation.font())
        self.project_navigation_context = QLabel("", self.project_navigation_content)
        self.project_navigation_context.setObjectName("projectNavigationContext")
        protect_user_text(self.project_navigation_context, "text")
        project_navigation_layout.addWidget(self.project_navigation_label)
        project_navigation_layout.addWidget(self.project_navigation_context)
        if project_item is not None:
            self.navigation.setItemWidget(
                project_item,
                self.project_navigation_content,
            )
        for row in range(self.navigation.count()):
            self._set_navigation_item_height(row, line_count=1)
        self.navigation_layout.addWidget(self.navigation, 1)
        self._build_navigation_rail()
        self.settings_bar = QWidget(self.navigation_panel)
        self.settings_bar.setObjectName("settingsBar")
        settings_layout = QVBoxLayout(self.settings_bar)
        settings_layout.setContentsMargins(0, 10, 0, 0)
        settings_layout.setSpacing(2)
        self.journal_button = QPushButton("", self.settings_bar)
        self.journal_button.setObjectName("journalButton")
        self.journal_button.setIcon(self._navigation_icon("journal"))
        self.journal_button.setIconSize(
            QSize(self.NAVIGATION_ICON_SIZE, self.NAVIGATION_ICON_SIZE)
        )
        self.journal_button.clicked.connect(lambda _checked=False: self.open_journal())
        settings_layout.addWidget(self.journal_button)
        self.manual_button = QPushButton("", self.settings_bar)
        self.manual_button.setObjectName("manualButton")
        self.manual_button.setIcon(self._navigation_icon("book"))
        self.manual_button.setIconSize(
            QSize(self.NAVIGATION_ICON_SIZE, self.NAVIGATION_ICON_SIZE)
        )
        self.manual_button.clicked.connect(lambda _checked=False: self.open_manual())
        settings_layout.addWidget(self.manual_button)
        self.manual_action = QAction(self)
        self.manual_action.setShortcut(QKeySequence(Qt.Key.Key_F1))
        self.manual_action.triggered.connect(
            lambda _checked=False: self.open_manual()
        )
        self.addAction(self.manual_action)
        self.settings_button = QPushButton("设置", self.settings_bar)
        self.settings_button.setObjectName("settingsButton")
        self.settings_button.setCheckable(True)
        self.settings_button.setIcon(self._navigation_icon("sliders"))
        self.settings_button.setIconSize(
            QSize(self.NAVIGATION_ICON_SIZE, self.NAVIGATION_ICON_SIZE)
        )
        self.settings_button.clicked.connect(self._open_cross_project_settings)
        settings_row = QHBoxLayout()
        settings_row.setContentsMargins(0, 0, 0, 0)
        settings_row.setSpacing(4)
        settings_row.addWidget(self.settings_button, 1)
        self.settings_detach_button = QToolButton(self.settings_bar)
        self.settings_detach_button.setObjectName("settingsDetachButton")
        self.settings_detach_button.setAutoRaise(True)
        self.settings_detach_button.setIconSize(QSize(16, 16))
        self.settings_detach_button.setFixedSize(26, 26)
        self.settings_detach_button.clicked.connect(
            lambda _checked=False: self.page_detacher.toggle(
                self.cross_project_settings_page_index
            )
        )
        settings_row.addWidget(self.settings_detach_button, 0, Qt.AlignVCenter)
        settings_layout.addLayout(settings_row)
        self.navigation_layout.addWidget(self.settings_bar)
        self.navigation_panel.setMinimumWidth(
            self.EXPANDED_NAVIGATION_MIN_WIDTH
        )
        self.navigation_panel.setMaximumWidth(self._expanded_navigation_width())
        layout.addWidget(self.navigation_panel)

        self.workspace_stack = QStackedWidget(central)
        self.workspace_stack.setObjectName("workspaceStack")
        self.workspace_stack.setAccessibleName("EasyQC 当前功能页")

        self.project_page = QWidget(self.workspace_stack)
        self.project_page.setObjectName("projectSelectionPage")
        project_layout = QVBoxLayout(self.project_page)
        project_layout.setContentsMargins(
            CONTENT_MARGIN,
            CONTENT_MARGIN,
            CONTENT_MARGIN,
            CONTENT_MARGIN,
        )
        project_layout.setSpacing(CONTROL_SPACING)
        self.shell_status_label = QLabel("", self.project_page)
        self.shell_status_label.setObjectName("shellStatus")
        self.shell_status_label.setProperty("role", "secondary")
        self.shell_status_label.setAccessibleName("项目状态")
        self.shell_status_label.setWordWrap(True)
        self.shell_status_label.setSizePolicy(
            QSizePolicy.Ignored,
            QSizePolicy.Preferred,
        )
        self.shell_error_label = QLabel("", self.project_page)
        self.shell_error_label.setObjectName("shellError")
        self.shell_error_label.setProperty("role", "error")
        self.shell_error_label.setAccessibleName("项目操作错误")
        self.shell_error_label.setWordWrap(True)
        self.shell_error_label.setSizePolicy(
            QSizePolicy.Ignored,
            QSizePolicy.Preferred,
        )
        project_layout.addWidget(self.shell_error_label)
        self.config_workspace = QtProjectConfigWorkspace(
            self.services.configuration_service,
            parent=self.project_page,
            auto_refresh=False,
            project_loader=self.load_project,
            module_launcher=self.start_qc_module,
            templates=self.services.template_service,
            project_templates=self.services.project_template_service,
            language=self.language,
        )
        self.config_workspace.module_filter_task_controller.busyChanged.connect(
            self._set_module_config_filter_busy
        )
        project_layout.addWidget(self.config_workspace, 1)
        self.config_workspace.project_overview.moduleActivated.connect(
            self._show_module_settings
        )
        project_layout.addWidget(self.shell_status_label)
        self.project_combo = self.config_workspace.project_combo

        # Reuse the already tested configuration sections as direct pages while
        # their behavior is split into focused page classes in later slices.
        self.config_workspace.tabs.removeTab(
            self.config_workspace.tabs.indexOf(self.config_workspace.modules_tab)
        )
        self.config_workspace.tabs.removeTab(
            self.config_workspace.tabs.indexOf(self.config_workspace.constants_tab)
        )
        self.config_workspace.tabs.removeTab(
            self.config_workspace.tabs.indexOf(self.config_workspace.subjects_tab)
        )
        self.config_workspace.tabs.hide()

        self.constants_page = QWidget(self.workspace_stack)
        self.constants_page.setObjectName("constantsSettingsPage")
        constants_layout = QVBoxLayout(self.constants_page)
        constants_layout.setContentsMargins(
            CONTENT_MARGIN,
            CONTENT_MARGIN,
            CONTENT_MARGIN,
            CONTENT_MARGIN,
        )
        constants_layout.addWidget(self.config_workspace.constants_tab, 1)
        self.config_workspace.constants_tab.show()

        self.qc_list_import_page = QWidget(self.workspace_stack)
        self.qc_list_import_page.setObjectName("qcListImportPage")
        variables_layout = QVBoxLayout(self.qc_list_import_page)
        variables_layout.setContentsMargins(
            CONTENT_MARGIN,
            CONTENT_MARGIN,
            CONTENT_MARGIN,
            CONTENT_MARGIN,
        )
        self.qc_list_import_scroll = QScrollArea(self.qc_list_import_page)
        self.qc_list_import_scroll.setObjectName("qcListImportScroll")
        self.qc_list_import_scroll.setAccessibleName("可滚动质控名单导入页")
        self.qc_list_import_scroll.setWidgetResizable(True)
        self.qc_list_import_scroll.setFrameShape(QFrame.NoFrame)
        self.qc_list_import_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.qc_list_import_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.qc_list_import_scroll.setWidget(self.config_workspace.subjects_tab)
        variables_layout.addWidget(self.qc_list_import_scroll, 1)
        self.config_workspace.subjects_tab.show()
        self.variables_page = self.qc_list_import_page

        self.pre_qc_list_page = QWidget(self.workspace_stack)
        self.pre_qc_list_page.setObjectName("preQcListPage")
        table_layout = QVBoxLayout(self.pre_qc_list_page)
        table_layout.setContentsMargins(*TABLE_PAGE_MARGINS)
        table_layout.setSpacing(CONTROL_SPACING)
        self.shell_empty_label = QLabel(
            "尚未打开项目，请在“项目管理”中创建或导入项目。",
            self.pre_qc_list_page,
        )
        self.shell_empty_label.setObjectName("shellEmptyState")
        self.shell_empty_label.setWordWrap(True)
        table_layout.addWidget(self.shell_empty_label)
        self.table_workspace = QtTableWorkspace(
            source,
            derive_column_callback=(
                None
                if self._injected_preview
                else self._persist_derived_subject_column
            ),
            derive_preview_source=(
                None
                if self._injected_preview
                else self._derived_subject_preview
            ),
            on_derived_column_committed=(
                None
                if self._injected_preview
                else self._derived_subject_column_committed
            ),
            delete_rows_callback=(
                None
                if self._injected_preview
                else self._delete_pre_qc_rows
            ),
            delete_columns_callback=(
                None
                if self._injected_preview
                else self._delete_pre_qc_columns
            ),
            rename_column_callback=(
                None if self._injected_preview else self._rename_pre_qc_column
            ),
            rater_assignment_callback=(
                None if self._injected_preview else self._assign_raters
            ),
            list_columns=lambda: tuple(self.current_context.subjects.columns),
            on_data_mutation_committed=(
                None
                if self._injected_preview
                else self._subject_data_mutation_committed
            ),
            protected_delete_columns=("easyqcid",),
            language=self.language,
            parent=self.pre_qc_list_page,
        )
        self.table_workspace.deriveBusyChanged.connect(
            lambda _busy: self._update_context_controls()
        )
        self.table_workspace.mutationBusyChanged.connect(
            lambda _busy: self._update_context_controls()
        )
        self.config_workspace.subjects_tab.deriveBusyChanged.connect(
            lambda _busy: self._update_context_controls()
        )
        self.config_workspace.subjects_tab.listWriteFinished.connect(
            self._clear_import_write_wait_message
        )
        table_layout.addWidget(self.table_workspace, 1)
        self.subjects_page = self.pre_qc_list_page

        self.modules_page = QWidget(self.workspace_stack)
        self.modules_page.setObjectName("qcModulesPage")
        modules_layout = QVBoxLayout(self.modules_page)
        modules_layout.setContentsMargins(
            CONTENT_MARGIN,
            CONTENT_MARGIN,
            CONTENT_MARGIN,
            CONTENT_MARGIN,
        )
        modules_layout.addWidget(self.config_workspace.modules_tab, 1)
        self.config_workspace.modules_tab.show()
        self.module_combo = QComboBox(self.modules_page)
        self.module_combo.setObjectName("internalModuleSelector")
        self.module_combo.setAccessibleName("当前质控模块")
        protect_user_text(self.module_combo, "items")
        self.module_combo.hide()

        self.results_page = QtQcResultsPage(
            source,
            refresh_callback=self.refresh_results,
            derive_column_callback=(
                None
                if self._injected_preview
                else partial(self._persist_derived_subject_column, from_results=True)
            ),
            derive_preview_source=(
                None
                if self._injected_preview
                else self.services.result_column_service.frame
            ),
            on_derived_column_committed=(
                None
                if self._injected_preview
                else self._derived_subject_column_committed
            ),
            list_columns=lambda: tuple(self.current_context.subjects.columns),
            column_service=(
                None if self._injected_preview else self.services.result_column_service
            ),
            language=self.language,
            parent=self.workspace_stack,
        )
        self.results_workspace = self.results_page.table_workspace
        self.table_workspace.viewChanged.connect(self._remember_table_views)
        self.results_workspace.viewChanged.connect(self._remember_table_views)
        self.results_page.mode_action.triggered.connect(self._remember_table_views)
        if not self._injected_preview:
            self.table_workspace.export_recorder = self._recorder_for_export(
                lambda: "QC list"
            )
            self.results_workspace.export_recorder = self._recorder_for_export(
                lambda: f"QC results ({self.results_page.current_mode} table)"
            )
        self.association_action = QAction("结果关联", self)
        self.results_association_action = QAction("结果关联", self)
        for action, workspace in ((self.association_action, self.table_workspace),
                                  (self.results_association_action, self.results_workspace)):
            action.setIcon(tool_icon("link"))
            action.triggered.connect(self._open_result_associations)
            workspace.action_toolbar.addAction(action)
        self.results_workspace.deriveBusyChanged.connect(
            lambda _busy: self._update_context_controls()
        )
        self.results_page.columnsBusyChanged.connect(
            lambda _busy: self._update_context_controls()
        )
        if not self._injected_preview:
            self.results_page.columnsChanged.connect(
                self.services.configuration_service.publish_subjects_changed
            )

        self.cross_project_settings_page = QtCrossProjectSettingsPage(
            self.services.template_service,
            self.language,
            self.workspace_stack,
            settings=self.settings,
        )

        self.direct_pages = (
            self.project_page,
            self.constants_page,
            self.qc_list_import_page,
            self.pre_qc_list_page,
            self.modules_page,
            self.results_page,
            self.cross_project_settings_page,
        )
        for page in self.direct_pages:
            self.workspace_stack.addWidget(page)
        (
            self.project_page_index,
            self.constants_page_index,
            self.qc_list_import_page_index,
            self.pre_qc_list_page_index,
            self.modules_page_index,
            self.results_page_index,
            self.cross_project_settings_page_index,
        ) = range(len(self.direct_pages))
        self.page_detacher = PageDetacher(
            self.workspace_stack,
            self.NAVIGATION_KEYS + ("nav.settings",),
            page_name=self._page_display_name,
            window_title=self._detached_window_title,
            settings=self.settings,
            window_parent=self,
        )
        self.page_detacher.changed.connect(self._page_detach_changed)
        self.navigation_detach_delegate = NavigationDetachDelegate(
            self.navigation,
            is_detached=self.page_detacher.is_detached,
            toggle=self.page_detacher.toggle,
        )
        self.navigation.setItemDelegate(self.navigation_detach_delegate)
        self.variables_page_index = self.qc_list_import_page_index
        self.subjects_page_index = self.pre_qc_list_page_index
        self.table_page = self.pre_qc_list_page
        self.table_tab_index = self.pre_qc_list_page_index
        self.config_page = self.project_page
        self.config_tab_index = self.project_page_index
        layout.addWidget(self.workspace_stack, 1)

        self.setCentralWidget(central)

        self.reload_action = QAction("刷新项目", self)
        self.reload_action.setShortcut(QKeySequence("Ctrl+R"))
        self.reload_action.setShortcutContext(Qt.WindowShortcut)
        self.reload_action.triggered.connect(self.refresh_context)
        self.addAction(self.reload_action)
        self.reload_button = None
        self.project_combo.activated.connect(self._project_selected)
        self.project_combo.currentTextChanged.connect(self.project_combo.setToolTip)
        self.module_combo.currentIndexChanged.connect(self._module_selected)
        self.module_combo.currentTextChanged.connect(self.module_combo.setToolTip)
        self.navigation.currentRowChanged.connect(self._navigation_changed)
        self.navigation.itemClicked.connect(
            lambda item: self._raise_detached_page(self.navigation.row(item))
        )
        self.navigation.setCurrentRow(
            self.pre_qc_list_page_index if self._injected_preview else self.project_page_index
        )
        self._sync_navigation_selection(self.navigation.currentRow())
        self._sync_preview_aliases()

    @staticmethod
    def _navigation_icon(name: str, *, pad_right: int = 0):
        return glyph_icon(
            name,
            PALETTE["nav_text_muted"],
            active_color="#FFFFFF",
            selected_color="#FFFFFF",
            size=18,
            pad_right=pad_right,
        )

    def _build_navigation_rail(self) -> None:
        """Icon-only destinations shown while the navigation is collapsed."""

        self.navigation_rail = QWidget(self.navigation_panel)
        self.navigation_rail.setObjectName("navigationRail")
        rail_layout = QVBoxLayout(self.navigation_rail)
        rail_layout.setContentsMargins(0, 8, 0, 0)
        rail_layout.setSpacing(6)
        self.navigation_rail_group = QButtonGroup(self)
        self.navigation_rail_group.setExclusive(True)
        self.navigation_rail_buttons: list[QToolButton] = []
        for row, icon_name in enumerate(self.NAVIGATION_ICONS):
            button = self._navigation_rail_button(icon_name)
            button.clicked.connect(
                lambda _checked=False, target=row: self._show_navigation_row(target)
            )
            self.navigation_rail_buttons.append(button)
            rail_layout.addWidget(button, 0, Qt.AlignHCenter)
        rail_layout.addStretch(1)
        self.navigation_rail_journal_button = self._navigation_rail_button("journal")
        self.navigation_rail_journal_button.setCheckable(False)
        self.navigation_rail_group.removeButton(self.navigation_rail_journal_button)
        self.navigation_rail_journal_button.clicked.connect(
            lambda _checked=False: self.open_journal()
        )
        rail_layout.addWidget(
            self.navigation_rail_journal_button,
            0,
            Qt.AlignHCenter,
        )
        self.navigation_rail_manual_button = self._navigation_rail_button("book")
        self.navigation_rail_manual_button.setCheckable(False)
        self.navigation_rail_group.removeButton(self.navigation_rail_manual_button)
        self.navigation_rail_manual_button.clicked.connect(
            lambda _checked=False: self.open_manual()
        )
        rail_layout.addWidget(self.navigation_rail_manual_button, 0, Qt.AlignHCenter)
        self.navigation_rail_settings_button = self._navigation_rail_button("sliders")
        self.navigation_rail_settings_button.clicked.connect(
            self._open_cross_project_settings
        )
        rail_layout.addWidget(
            self.navigation_rail_settings_button,
            0,
            Qt.AlignHCenter,
        )
        self.navigation_layout.addWidget(self.navigation_rail, 1)
        self.navigation_rail.hide()

    def _navigation_rail_button(self, icon_name: str) -> QToolButton:
        button = QToolButton(self.navigation_rail)
        button.setObjectName("navigationRailButton")
        button.setCheckable(True)
        button.setIcon(self._navigation_icon(icon_name))
        button.setIconSize(QSize(self.NAVIGATION_ICON_SIZE, self.NAVIGATION_ICON_SIZE))
        button.setFixedSize(CONTROL_SPACING * 4, CONTROL_SPACING * 4)
        button.setFocusPolicy(Qt.TabFocus)
        self.navigation_rail_group.addButton(button)
        return button

    @Slot(int)
    def _sync_navigation_selection(self, row: int) -> None:
        """Keep icons, rail and the settings entry in step with the page."""

        settings_active = row < 0 and (
            self.workspace_stack.currentIndex() == self.cross_project_settings_page_index
        )
        self.settings_button.setChecked(settings_active)
        if settings_active:
            self.navigation_rail_settings_button.setChecked(True)
        elif 0 <= row < len(self.navigation_rail_buttons):
            self.navigation_rail_buttons[row].setChecked(True)
        selected = row == self.project_page_index
        self.project_navigation_icon.setPixmap(
            glyph_pixmap(
                self.NAVIGATION_ICONS[self.project_page_index],
                "#FFFFFF" if selected else PALETTE["nav_text_muted"],
                self.NAVIGATION_ICON_SIZE,
                dpr=self.devicePixelRatioF(),
            )
        )

    def _navigation_labels(self) -> tuple[str, ...]:
        return tuple(self.language.tr(key) for key in self.NAVIGATION_KEYS)

    def _journal_project(self):
        if self._injected_preview:
            return None
        return self.services.configuration_service.current_project

    def ensure_journal_window(self) -> QtJournalWindow:
        if self.journal_window is None:
            self.journal_window = QtJournalWindow(
                self.services.journal_service,
                self._journal_project,
                language=self.language,
                settings=self.settings,
            )
        return self.journal_window

    def open_journal(self) -> QtJournalWindow:
        """Show the standalone work-journal window for the current project."""

        window = self.ensure_journal_window()
        window.present()
        return window

    def open_manual(self) -> QtManualWindow:
        """Show the documentation in its own window; one window is reused."""

        if self.manual_window is None:
            self.manual_window = QtManualWindow(language=self.language)
        self.manual_window.present()
        return self.manual_window

    def write_journal_about(self, identities=(), *, module: str = "") -> QtJournalWindow:
        """Open the journal with a new entry about the given items."""

        window = self.ensure_journal_window()
        window.write_about(tuple(identities), module=str(module or ""))
        return window

    @Slot()
    def _open_cross_project_settings(self) -> None:
        # Opening the settings refreshes the template library, which would
        # drop unsaved template edits.
        if not self.cross_project_settings_page.confirm_leaving_module_template_edits():
            return
        self.navigation.blockSignals(True)
        self.navigation.setCurrentRow(-1)
        self.navigation.blockSignals(False)
        self.cross_project_settings_page.refresh()
        self.workspace_stack.setCurrentIndex(self.cross_project_settings_page_index)
        self._sync_navigation_selection(-1)
        self._raise_detached_page(self.cross_project_settings_page_index)

    @Slot(int)
    def _navigation_changed(self, row: int) -> None:
        if not self._confirm_leaving_cross_project_settings():
            # The list selects the reached row right after this signal; the
            # settings page keeps its place on the next pass of the event loop.
            QTimer.singleShot(0, self._reselect_settings_page)
            return
        self.workspace_stack.setCurrentIndex(row)
        self._sync_navigation_selection(row)
        self._raise_detached_page(row)

    def _confirm_leaving_cross_project_settings(self) -> bool:
        """Before another page replaces the settings page: save or drop its
        unsaved template edits, or stay on the settings page.

        Returns True when the page may change (the settings page is not the
        one shown, nothing unsaved, or the edits are saved or dropped) and
        False when the person keeps editing or the save failed.
        """

        if self.workspace_stack.currentIndex() != self.cross_project_settings_page_index:
            return True
        page = self.cross_project_settings_page
        if not page.has_unsaved_module_template_edits():
            return True
        if not page.confirm_leaving_module_template_edits():
            return False
        page.discard_module_template_edits()
        return True

    def _reselect_settings_page(self) -> None:
        self.navigation.blockSignals(True)
        self.navigation.setCurrentRow(-1)
        self.navigation.blockSignals(False)

    # ---- pages in their own windows ----------------------------------------

    @Slot(str)
    def _show_module_settings(self, module_name: str) -> None:
        """Go from a module of the project overview to its settings."""

        self._show_navigation_row(self.modules_page_index)
        self.config_workspace.select_module(module_name)

    def _show_navigation_row(self, row: int) -> None:
        self.navigation.setCurrentRow(row)
        self._raise_detached_page(row)

    @Slot(int)
    def _raise_detached_page(self, index: int) -> None:
        if index >= 0 and self.page_detacher.is_detached(index):
            self.page_detacher.bring_to_front(index)

    def _page_display_name(self, index: int) -> str:
        if index == self.cross_project_settings_page_index:
            return self.language.tr("settings.button")
        return self.language.tr(self.NAVIGATION_KEYS[index])

    def _detached_window_title(self, index: int) -> str:
        name = self._page_display_name(index)
        project = self.current_context.project_name if self.current_context.has_project else ""
        if project and index != self.cross_project_settings_page_index:
            return self.language.tr("detach.window_title_project", name=name, project=project)
        return self.language.tr("detach.window_title", name=name)

    @Slot(int, bool)
    def _page_detach_changed(self, _index: int, _detached: bool) -> None:
        self._sync_settings_detach_button()
        self.navigation.viewport().update()

    def _sync_settings_detach_button(self) -> None:
        detached = self.page_detacher.is_detached(self.cross_project_settings_page_index)
        self.settings_detach_button.setIcon(
            self._navigation_icon("window-return" if detached else "open-external")
        )
        tip = self.language.tr("detach.dock_tooltip" if detached else "detach.tooltip")
        self.settings_detach_button.setToolTip(tip)
        self.settings_detach_button.setAccessibleName(tip)

    # ---- "新增列 › Python" for the master list and the results view ----

    def _column_code_templates(self) -> CodeTemplates:
        return CodeTemplates(
            self.services.configuration_service,
            self.services.template_service,
            COLUMN_CODE_KIND,
        )

    def _list_python_tab(self, *, from_results: bool) -> PythonTabConfig:
        """Python that writes to the list, opened on the list or the results page."""

        context = self.services.project_context_service
        config = self.services.configuration_service
        workspace = self.results_workspace if from_results else self.table_workspace

        def source():
            frame, readonly, revision = context.python_master_source(from_results=from_results)
            return frame, PythonTableRules.master(readonly), revision

        def apply(result, code: str, revision):
            changes = result.changes
            config.apply_python_changes(
                result.frame,
                code=code,
                added=changes.added,
                modified=changes.modified_names,
                expected_revision=revision,
                notify=False,
                rows=result.rows,
            )
            return changes

        def on_applied(changes) -> None:
            page_language = self.language
            summary = _python_summary(page_language, changes)
            workspace.derive_status_label.setText(
                page_language.tr("python.applied.master", summary=summary)
            )
            if changes.added:
                # Shown once the reloaded list has the column.
                workspace.reveal_column(str(changes.added[0]))
            config.publish_subjects_changed()

        return PythonTabConfig(
            target="master",
            source=source,
            apply=apply,
            on_applied=on_applied,
            constants=config.constant_values,
            templates=self._column_code_templates(),
        )

    def _results_target(self, editing: ResultColumn | None) -> ResultsTarget:
        """A new column that stays in the results table, or a change to one."""

        service = self.services.result_column_service
        config = self.services.configuration_service
        workspace = self.results_workspace

        def source():
            frame = service.frame(editing)
            return frame, PythonTableRules.results(), frame

        def on_applied(names) -> None:
            shown = self.language.list_separator().join(names)
            workspace.derive_status_label.setText(
                self.language.tr("python.applied.results", columns=shown)
            )
            workspace.reveal_column(str(names[0]))
            config.publish_subjects_changed()

        return ResultsTarget(
            save_formula=lambda request, rows: service.save_formula(
                request, rows=rows, replacing=editing
            ),
            python=PythonTabConfig(
                target="results",
                source=source,
                apply=lambda result, _code, frame: service.save_python(
                    result, frame, replacing=editing
                ),
                on_applied=on_applied,
                constants=config.constant_values,
                templates=self._column_code_templates(),
            ),
            editing=editing,
        )

    def _expanded_navigation_width(self) -> int:
        """As wide as the longest entry needs, within the two limits."""

        font = QFont(self.navigation.font())
        font.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        text = max(metrics.horizontalAdvance(label) for label in self._navigation_labels())
        # Beside the text: panel margins, icon and gap, the item's padding with
        # its "own window" button.
        width = text + 116
        return max(
            self.EXPANDED_NAVIGATION_MIN_WIDTH,
            min(self.EXPANDED_NAVIGATION_MAX_WIDTH, width),
        )

    @Slot()
    def _toggle_navigation(self) -> None:
        self.set_navigation_collapsed(not self.navigation_collapsed)

    def set_navigation_collapsed(self, collapsed: bool) -> None:
        """Collapse the primary navigation while retaining a recovery button."""

        self.navigation_collapsed = bool(collapsed)
        visible = not self.navigation_collapsed
        for widget in (
            self.brand_mark_label,
            self.product_name_label,
            self.navigation,
            self.settings_bar,
        ):
            widget.setVisible(visible)
        self.navigation_rail.setVisible(self.navigation_collapsed)
        if self.navigation_collapsed:
            self.navigation_layout.setContentsMargins(8, 16, 8, 16)
            self.navigation_panel.setMinimumWidth(0)
            self.navigation_panel.setMaximumWidth(
                self.COLLAPSED_NAVIGATION_WIDTH
            )
            self.navigation_panel.setMinimumWidth(
                self.COLLAPSED_NAVIGATION_WIDTH
            )
        else:
            self.navigation_layout.setContentsMargins(*self.NAVIGATION_MARGINS)
            self.navigation_panel.setMaximumWidth(self._expanded_navigation_width())
            self.navigation_panel.setMinimumWidth(
                self.EXPANDED_NAVIGATION_MIN_WIDTH
            )
        self._update_navigation_toggle_presentation()

    def _update_navigation_toggle_presentation(self) -> None:
        self.navigation_toggle_button.setText("")
        self.navigation_toggle_button.setIcon(
            glyph_icon(
                "panel-open" if self.navigation_collapsed else "panel-close",
                PALETTE["nav_text"],
                active_color="#FFFFFF",
                size=18,
            )
        )
        key = (
            "navigation.expand"
            if self.navigation_collapsed
            else "navigation.collapse"
        )
        description = self.language.tr(key)
        self.navigation_toggle_button.setAccessibleName(description)
        self.navigation_toggle_button.setToolTip(description)

    @Slot()
    def retranslate_ui(self, _language: str | None = None) -> None:
        """Refresh presentation strings without reconstructing active state."""

        self.setAccessibleName(
            "EasyQC 表格预览"
            if self._injected_preview and self.language.language == "zh_CN"
            else (
                "EasyQC table preview"
                if self._injected_preview
                else self.language.tr("app.workspace")
            )
        )
        labels = self._navigation_labels()
        for row, label in enumerate(labels):
            if row == self.project_page_index:
                continue
            item = self.navigation.item(row)
            if item is not None:
                item.setText(label)
        project_name = (
            self.current_context.project_name
            if self.current_context.has_project
            else ""
        )
        self._set_project_navigation_context(project_name)
        if not self.navigation_collapsed:
            self.navigation_panel.setMaximumWidth(self._expanded_navigation_width())
        self.settings_button.setText(self.language.tr("settings.button"))
        settings_description = self.language.tr("settings.open_action")
        self.settings_button.setAccessibleName(settings_description)
        self.settings_button.setToolTip(settings_description)
        self._sync_settings_detach_button()
        for button, label in zip(self.navigation_rail_buttons, labels, strict=True):
            button.setToolTip(label)
            button.setAccessibleName(label)
        self.navigation_rail_settings_button.setToolTip(settings_description)
        self.navigation_rail_settings_button.setAccessibleName(settings_description)
        journal_description = self.language.tr("journal.open.tooltip")
        self.journal_button.setText(self.language.tr("journal.open"))
        self.journal_button.setToolTip(journal_description)
        self.journal_button.setAccessibleName(journal_description)
        self.navigation_rail_journal_button.setToolTip(journal_description)
        self.navigation_rail_journal_button.setAccessibleName(journal_description)
        manual_description = self.language.tr("manual.open.tooltip")
        self.manual_button.setText(self.language.tr("manual.open"))
        self.manual_button.setToolTip(manual_description)
        self.manual_button.setAccessibleName(manual_description)
        self.navigation_rail_manual_button.setToolTip(manual_description)
        self.navigation_rail_manual_button.setAccessibleName(manual_description)
        self._update_navigation_toggle_presentation()
        self.table_workspace.retranslate_ui()
        self.results_workspace.retranslate_ui()
        self.config_workspace.retranslate_ui()
        self.language.localize_widget_tree(self)

    def _finish_initialization(self, succeeded: bool) -> None:
        if self.initialization_complete:
            return
        self.initialization_complete = True
        self.initialization_succeeded = bool(succeeded)
        self.initializationFinished.emit(self.initialization_succeeded)

    def _subscribe_events(self) -> None:
        for event_type, callback in (
            (EventType.PROJECT_CHANGED, self._on_project_facts_changed),
            (EventType.SUBJECTS_CHANGED, self._on_project_facts_changed),
            (EventType.MODULES_CHANGED, self._on_project_facts_changed),
            (EventType.RATING_SAVED, self._on_rating_saved),
        ):
            self.services.event_bus.subscribe(event_type, callback)
            self._event_subscriptions.append((event_type, callback))

    def _unsubscribe_events(self) -> None:
        for event_type, callback in self._event_subscriptions:
            self.services.event_bus.unsubscribe(event_type, callback)
        self._event_subscriptions.clear()

    def _sync_preview_aliases(self) -> None:
        # Stable aliases retained for preview/package/component callers.
        self.table_view_service = self.table_workspace.service
        self.table_result = self.table_workspace.result
        self.table_model = self.table_workspace.table_model
        self.table_view = self.table_workspace.table_view
        self.status_label = self.table_workspace.count_label
        self.empty_state_label = self.table_workspace.empty_state_label

    @property
    def active_workflow(self) -> QcWorkflowService | None:
        return self.qc_workspace.workflow if self.qc_workspace is not None else None

    def _any_qc_dirty(self) -> bool:
        """True when ANY live QC window has an unsaved draft."""

        return any(
            controller.workflow.dirty for controller in self.qc_controllers
        )

    def _new_qc_code_executor(self):
        """One dedicated CodeExecutor per QC window.

        Shared executors let one window's navigation/control mode kill another
        window's viewers and would interleave command journals; per-window
        executors keep processes and output isolated. Closed with the window.
        """
        return CodeExecutor(
            shell_enabled=self.services.template_service.shell_enabled(),
        )

    def _set_error(self, message: str) -> None:
        """Show ``message`` and, below it, the notices that stay (R-15)."""
        self._error_message = message
        text = "\n".join(
            part for part in (message, *self._standing_notices.values()) if part
        )
        self.shell_error_label.setText(text)
        self.shell_error_label.setVisible(bool(text))

    def _clear_import_write_wait_message(self) -> None:
        """Drop the wait message of a refused close once that list write is
        over: its outcome, success or failure, is on show on the import page."""

        if self._error_message == "名单写入正在完成，请稍候":
            self._set_error("")

    def _journal_auto_failed(self, message: str) -> None:
        """The journal service calls this on the thread that made the change."""

        self._journal_auto_error.emit(message)

    @Slot(str)
    def _on_journal_auto_error(self, message: str) -> None:
        """Keep one notice while the journal cannot be written to (R-15).

        ``message`` is the reason of a failure this run has not reported yet;
        empty once an automatic entry could be written again.
        """
        if self._closing:
            return
        notice = (
            f"工作日志文件无法写入，本次运行不会自动记录（{message}）。打开“工作日志”窗口可查看详情。"
            if message
            else ""
        )
        if notice:
            self._standing_notices["journal"] = notice
        else:
            self._standing_notices.pop("journal", None)
        self._set_error(self._error_message)

    def _submit_context(self, operation: str, function, *, preserve_qc: bool) -> bool:
        if self._launching_qc_viewer():
            self._set_error("命令或项目任务正在启动，请稍候")
            return False
        if self.context_task_controller.busy:
            self._set_error("另一项项目加载任务仍在运行")
            return False
        if operation in {"initial", "project_load", "refresh"}:
            # Everything is read anew: a refresh a project event asked for is
            # no longer owed.
            self._facts_refresh_owed = False
        # Every one of these tasks reads the ratings.
        self._rating_refresh_owed = False
        self._context_revision += 1
        self._pending_context = (self._context_revision, operation, preserve_qc)
        self._set_error("")
        self.shell_status_label.setText(
            "正在加载项目数据…" if operation != "rating_refresh" else "正在刷新质控结果…"
        )
        self.context_task_controller.submit(self._context_revision, function)
        return True

    def load_project(self, name: str) -> bool:
        if self.config_workspace.module_filter_write_busy:
            self._set_error("质控名单筛选事务正在完成，请稍候")
            return False
        if self._any_qc_dirty():
            self._set_error("请先保存或放弃当前质控修改，再切换项目")
            return False
        if self.config_workspace.has_unsaved_module_edits():
            self._set_error("请先保存或放弃当前模块修改，再切换项目")
            return False
        name = str(name).strip()
        if not name:
            self._set_error("请选择要打开的项目")
            return False
        return self._submit_context(
            "project_load",
            lambda: self.context_service.prepare_project(name),
            preserve_qc=False,
        )

    def refresh_context(self) -> bool:
        if self._any_qc_dirty():
            self._set_error("请先保存或放弃当前质控修改，再刷新项目")
            return False
        # The user's refresh re-reads the project from disk and would replace
        # the module form by what is stored; unsaved edits refuse it, as for
        # a project switch. The automatic refreshes keep prepare_initial.
        if self.config_workspace.has_unsaved_module_edits():
            self._set_error("请先保存或放弃当前模块修改，再刷新项目")
            return False
        return self._submit_context(
            "refresh",
            self.context_service.prepare_refresh,
            preserve_qc=False,
        )

    def refresh_results(self) -> bool:
        """Refresh derived rating results without replacing a clean QC session."""

        if self._any_qc_dirty():
            message = "请先保存或放弃当前质控修改，再刷新结果"
            self._set_error(message)
            self.results_page.show_error(message)
            return False
        return self._submit_context(
            "results_refresh",
            self.context_service.prepare_initial,
            preserve_qc=True,
        )

    def _project_selected(self, _index: int) -> None:
        name = self.project_combo.currentData() or self.project_combo.currentText()
        if name and name != self.current_context.project_name:
            self.load_project(str(name))

    def _remember_software(self, snapshot: ProjectContextSnapshot) -> None:
        """Offer the versions this project's modules state in every project.

        Only a list to choose from: a file that cannot be written costs
        nothing but the choice, so it is logged and the project opens.
        """

        stated = [item for module in snapshot.modules for item in module_software(module)]
        if not stated:
            return
        try:
            self.services.template_service.add_software_versions(stated, found=True)
        except (OSError, TemplateServiceError) as exc:
            log_warning(
                f"Software versions were not added to the list: {english_text(exc)}",
                "QtMainWindow",
            )

    @Slot(int, object)
    def _handle_context_result(self, revision: int, result: object) -> None:
        pending = self._pending_context
        if pending is None or pending[0] != revision:
            return
        operation, preserve_qc = pending[1], pending[2]
        if operation == "facts_refresh":
            # Decided again now, not when the refresh was submitted: a QC
            # window may have got an unsaved draft while the project was being
            # read. It then keeps its window like any other draft, and the
            # notice is the refresh's, not the one about switching projects.
            preserve_qc = self._any_qc_dirty()
        initial_operation = operation == "initial"
        try:
            if isinstance(result, PreparedProjectContext):
                snapshot = self.context_service.activate(result)
            elif isinstance(result, ProjectContextSnapshot):
                snapshot = result
            else:
                raise TypeError("Project materialization returned an invalid context")
            self._apply_context(snapshot, preserve_qc=preserve_qc)
            self._remember_software(snapshot)
        except Exception as exc:
            self._pending_context = None
            self._queued_qc_start = None
            self.shell_status_label.setText("项目加载失败")
            message = str(exc).strip() or type(exc).__name__
            self._set_error(message)
            self.results_page.show_error(message)
            self.config_workspace.subjects_tab.set_context_error(message)
            if operation == "association_save" and self.association_dialog is not None:
                self.association_dialog.set_error("关联规则已保存，但界面刷新失败：" + message)
            if initial_operation:
                self._clear_project_selection_after_failed_start()
                self._finish_initialization(False)
            self.language.localize_widget_tree(self)
            return
        self._pending_context = None
        self.config_workspace.subjects_tab.set_context_error("")
        self.shell_status_label.setText(
            "质控结果已刷新"
            if operation in {"rating_refresh", "results_refresh"}
            else (
                f"已加载项目：{snapshot.project_name}"
                if snapshot.has_project
                else "尚未加载项目"
            )
        )
        # Notices found while reading the project (R-8) stay until the next
        # successful load; an empty list clears the area as before.
        notices = list(snapshot.load_warnings)
        if operation == "facts_refresh" and preserve_qc and self.qc_controllers:
            # Refreshed around a QC window that has an unsaved draft: it kept
            # the draft, and with it the project as it was before the change.
            notices.append(
                "项目内容已经更新，各页已刷新。带未保存修改的质控窗口原样保留，"
                "它用的还是更新前的内容：保存或放弃修改后，请重新打开质控。"
            )
        self._set_error("\n".join(notices))
        if operation == "association_save" and self.association_dialog is not None:
            self.association_dialog.complete_apply()
        if initial_operation:
            self._finish_initialization(True)
        self.language.localize_widget_tree(self)
        if snapshot.missing_modules:
            # After this slot, when the window can take the refresh that follows.
            QTimer.singleShot(0, self._ask_about_missing_modules)

    def _ask_about_missing_modules(self) -> None:
        """Restore modules whose files are gone, or take them off the project.

        Asked before anything can be saved: the next save would replace the
        copy in the settings file, which is the last one.
        """

        names = self.current_context.missing_modules
        if self._closing or not names:
            return
        answer = QMessageBox.question(
            self,
            translate_ui_text("模块文件不见了"),
            translate_ui_text(f"这些模块的文件不见了：{'、'.join(names)}。")
            + "\n"
            + translate_ui_text(
                "设置里还留着一份，要恢复吗？选“否”就从项目里去掉它们。两种选择都不动评分。"
            ),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        try:
            self.services.configuration_service.settle_missing_modules(
                restore=answer == QMessageBox.Yes
            )
        except (OSError, ValueError) as exc:
            self._set_error(str(exc))

    @Slot(int, object)
    def _handle_context_error(self, revision: int, error: object) -> None:
        if self._pending_context is None or self._pending_context[0] != revision:
            return
        initial_operation = self._pending_context[1] == "initial"
        self._pending_context = None
        self._queued_qc_start = None
        self.shell_status_label.setText("项目加载失败")
        message = str(error).strip() or type(error).__name__
        self._set_error(message)
        self.results_page.show_error(message)
        self.config_workspace.subjects_tab.set_context_error(message)
        if self.association_dialog is not None:
            self.association_dialog.set_error(message)
        if initial_operation:
            self._clear_project_selection_after_failed_start()
            self._finish_initialization(False)
        self.language.localize_widget_tree(self)

    def _clear_project_selection_after_failed_start(self) -> None:
        """A failed start leaves no project open: the selector must not keep
        showing the first registered project as if it were the open one."""

        if self.current_context.has_project:
            return
        self.project_combo.setCurrentIndex(-1)

    @Slot(bool)
    def _set_context_busy(self, _busy: bool) -> None:
        self.results_page.set_refresh_busy(_busy)
        self._update_context_controls()
        if _busy or self._pending_context is not None:
            return
        if self._run_owed_facts_refresh():
            # It reads what changed; the QC start waits for that.
            return
        # The refreshed context is applied and the controller is idle again:
        # run the QC start that a just-saved rater was waiting for.
        queued, self._queued_qc_start = self._queued_qc_start, None
        if queued is not None:
            self.start_qc_module(queued[0], **queued[1])

    @Slot()
    def _remember_table_views(self) -> None:
        """Keep how this person set the tables of the open project."""

        if self._injected_preview or not self.current_context.has_project:
            return
        project, memory = self.current_context.project_path, self.table_view_memory
        memory.save(project, QC_LIST, SavedTableView(
            self.table_workspace.capture_state(), self.table_workspace.hide_empty_columns,
        ))
        hide_empty = self.results_workspace.hide_empty_columns
        for mode, state in self.results_page.view_states().items():
            if state is not None:
                memory.save(project, RESULTS[mode], SavedTableView(state, hide_empty))
        memory.save_results_mode(project, self.results_page.current_mode)

    def _show_tables(self, snapshot: ProjectContextSnapshot, *, keep_views: bool) -> None:
        """Fill both tables: with the views they have, or with the remembered ones."""

        results = (snapshot.results_table_view_service, snapshot.long_results_table_view_service)
        if keep_views:
            self.table_workspace.replace_service(snapshot.table_view_service, preserve_state=True)
            self.results_page.replace_services(
                *results, preserve_state=True, result_columns=snapshot.result_columns
            )
            return
        project, memory = snapshot.project_path, self.table_view_memory
        known = snapshot.has_project
        view = memory.load(project, QC_LIST) if known else None
        self.table_workspace.hide_empty_columns = view is None or view.hide_empty
        self.table_workspace.replace_service(
            snapshot.table_view_service,
            preserve_state=False,
            preferred_state=view and view.state,
        )
        views = {
            mode: memory.load(project, table) if known else None
            for mode, table in RESULTS.items()
        }
        self.results_workspace.hide_empty_columns = all(
            view is None or view.hide_empty for view in views.values()
        )
        self.results_page.replace_services(
            *results,
            preserve_state=False,
            result_columns=snapshot.result_columns,
            states={mode: view and view.state for mode, view in views.items()},
            start_mode=memory.results_mode(project) if known else "wide",
        )

    def _apply_context(
        self,
        snapshot: ProjectContextSnapshot,
        *,
        preserve_qc: bool,
    ) -> None:
        previous = self.current_context
        same_project = (
            previous.project_name == snapshot.project_name
            and previous.project_path == snapshot.project_path
            and snapshot.has_project
        )
        previous_module = self._active_module_name
        if snapshot.context_revision != self.current_context.context_revision:
            self._close_shared_debug_dialogs()
        if not same_project:
            self._close_project_windows()
        self._remember_table_views()
        self.current_context = snapshot
        self._show_tables(snapshot, keep_views=bool(preserve_qc and same_project))
        if snapshot.missing_list_notice or previous.missing_list_notice:
            # An empty list page would not say why it is empty.
            self.table_workspace.show_error(snapshot.missing_list_notice)
        self.table_workspace.on_open_qc = (
            lambda identity, context_revision=snapshot.context_revision: self._open_table_qc(
                identity,
                context_revision,
            )
            if snapshot.has_project
            else None
        )
        for workspace in (self.table_workspace, self.results_workspace):
            if snapshot.has_project:
                workspace.set_row_context_actions(
                    lambda identity, revision=snapshot.context_revision: (
                        self._resolve_qc_row_context(identity, revision)
                    ),
                    lambda identity, entry, revision=snapshot.context_revision: (
                        self._open_qc_row_module(identity, entry, revision)
                    ),
                    lambda entry, revision=snapshot.context_revision: (
                        self._open_qc_row_record(entry, revision)
                    ),
                    on_execute=lambda identity, entry, revision=snapshot.context_revision: self._execute_qc_row_module(identity, entry, revision),
                    on_open_execute=lambda identity, entry, revision=snapshot.context_revision: self._open_execute_qc_row_module(identity, entry, revision),
                    on_debug=lambda identity, entry, revision=snapshot.context_revision: self._debug_qc_row_module(identity, entry, revision),
                    on_record_history=lambda entry, revision=snapshot.context_revision: self._show_qc_row_history(entry, revision),
                )
            else:
                workspace.set_row_context_actions(None, None, None)
            workspace.on_write_journal = (
                (lambda identity: self.write_journal_about((identity,)))
                if snapshot.has_project
                else None
            )
        score_options = partial(
            score_column_options, modules=snapshot.modules, rules=snapshot.association_rules
        )
        self.table_workspace.score_options = score_options
        self.results_page.table_workspace.score_options = score_options
        python_enabled = snapshot.has_project and not self._injected_preview
        self.table_workspace.python_tab_factory = (
            partial(self._list_python_tab, from_results=False) if python_enabled else None
        )
        self.results_page.table_workspace.python_tab_factory = (
            partial(self._list_python_tab, from_results=True) if python_enabled else None
        )
        self.results_page.table_workspace.results_target = (
            self._results_target if python_enabled else None
        )
        if self.journal_window is not None:
            self.journal_window.context_changed()
        self._sync_preview_aliases()
        self._refresh_selectors(snapshot, previous_module if same_project else "")
        # Another project replaces the module form; the same project keeps its
        # unsaved module edits across the refresh.
        self.config_workspace.refresh(
            ConfigurationSnapshot(
                projects=snapshot.project_names,
                current_project_name=snapshot.project_name,
                subjects=snapshot.subjects.copy(deep=True),
                constants=deepcopy(snapshot.constants),
                modules=tuple(deepcopy(snapshot.modules)),
                association_values=snapshot.association_values,
                module_progress=snapshot.module_progress,
                rating_count=len(snapshot.ratings),
            ),
            keep_unsaved_module_edits=same_project,
        )

        # A QC window has its own entries: it stays when the list file vanished
        # while someone was rating.
        no_entries = snapshot.subjects.empty and not (
            snapshot.missing_list_notice and preserve_qc and same_project
        )
        if not snapshot.has_project or no_entries or not snapshot.modules:
            if not self._clear_qc_workspace():
                self._set_error(
                    "有质控窗口未关闭（未保存草稿或筛选正在进行），已保留；"
                    "请先保存或关闭它再切换项目。"
                )
        elif not (preserve_qc and same_project and self.qc_controller is not None):
            # Opening a project only prepares configuration. QC starts solely
            # from a module-row action and therefore never appears implicitly.
            if not self._clear_qc_workspace():
                self._set_error(
                    "有质控窗口未关闭（未保存草稿或筛选正在进行），已保留；"
                    "请先保存或关闭它再切换项目。"
                )
        # QC windows that stay open take the associated columns' new values
        # ("结果关联"): the values change, the queue does not. Only the same
        # project's windows qualify; another project closes them above.
        if same_project:
            for controller in list(self.qc_controllers):
                controller.workflow.refresh_association_values(
                    snapshot.association_values
                )
        self.shell_empty_label.setVisible(not snapshot.has_project)
        self._update_context_controls()
        self.page_detacher.update_titles()

    def _refresh_selectors(
        self,
        snapshot: ProjectContextSnapshot,
        preferred_module: str,
    ) -> None:
        self._updating_controls = True
        try:
            self.project_combo.clear()
            for name in snapshot.project_names:
                self.project_combo.addItem(name, name)
                self.project_combo.setItemData(
                    self.project_combo.count() - 1,
                    name,
                    Qt.ToolTipRole,
                )
            project_index = self.project_combo.findData(snapshot.project_name)
            self.project_combo.setCurrentIndex(project_index)

            self.module_combo.clear()
            for module in snapshot.modules:
                rater = str(module.rater or "").strip() or "只读"
                self.module_combo.addItem(
                    f"{module.label} · {module.name} · {rater}",
                    module.name,
                )
                self.module_combo.setItemData(
                    self.module_combo.count() - 1,
                    self.module_combo.itemText(self.module_combo.count() - 1),
                    Qt.ToolTipRole,
                )
            module_index = self.module_combo.findData(preferred_module)
            if module_index < 0 and self.module_combo.count():
                module_index = 0
            self.module_combo.setCurrentIndex(module_index)
            self._active_module_name = str(self.module_combo.currentData() or "")
            self._set_project_navigation_context(
                snapshot.project_name if snapshot.has_project else ""
            )
        finally:
            self._updating_controls = False

    def _set_project_navigation_context(self, project_name: str) -> None:
        """Show the active project only as secondary text on 项目管理."""

        item = self.navigation.item(self.project_page_index)
        if item is None:
            return
        name = str(project_name).strip()
        project_label = self.language.tr("nav.projects")
        self.project_navigation_label.setText(project_label)
        self.project_navigation_context.setText(name)
        self.project_navigation_context.setVisible(bool(name))
        # The first row is rendered by standard child labels so its secondary
        # project line is not elided by QListView's one-line item delegate.
        item.setText("")
        item.setToolTip(name)
        item.setData(
            Qt.AccessibleTextRole,
            project_label
            if not name
            else (
                f"项目管理，当前项目 {name}"
                if self.language.language == "zh_CN"
                else f"Project management, current project {name}"
            ),
        )
        self._set_navigation_item_height(
            self.project_page_index,
            line_count=2 if name else 1,
        )
        if name:
            # The row widget gets the item rect minus the item padding and
            # margin (18px); never let it squeeze the two lines together.
            self.project_navigation_content.layout().activate()
            needed = self.project_navigation_content.sizeHint().height() + 18
            if item.sizeHint().height() < needed:
                item.setSizeHint(QSize(0, needed))

    def _set_navigation_item_height(self, row: int, *, line_count: int) -> None:
        item = self.navigation.item(int(row))
        if item is None:
            return
        gaps = (int(line_count) - 1) * (PROJECT_NAVIGATION_LINE_GAP + 2)
        height = max(
            NAVIGATION_ROW_HEIGHT,
            self.navigation.fontMetrics().lineSpacing() * int(line_count) + 16 + gaps,
        )
        item.setSizeHint(QSize(0, height))

    def _recorder_for_export(
        self, table: Callable[[], str]
    ) -> Callable[[TableViewState], Callable[[ExportReceipt], object]]:
        """Write a work-journal entry about each finished table export."""

        journal = self.services.journal_service

        def prepare(state: TableViewState) -> Callable[[ExportReceipt], object]:
            # Taken when the export starts: the project may be switched meanwhile.
            project = self.services.configuration_service.current_project
            name = table()
            made = self.results_page.column_states if name != "QC list" else ()
            return lambda receipt: journal.record_table_export(
                project,
                table=name,
                path=receipt.destination,
                rows=receipt.rows,
                columns=receipt.columns,
                expression=state.effective_filter,
                sort_rules=state.sort_rules,
                made=made,
            )

        return prepare

    def _persist_derived_subject_column(
        self,
        request: DerivedColumnFormula,
        overwrite: bool = False,
        rows: tuple[str, ...] | None = None,
        *,
        from_results: bool = False,
    ) -> str:
        """Worker-side Core call; event publication stays on the GUI thread.

        ``rows`` (easyqcids the table filter showed) computes only those rows;
        ``from_results``: the columns of the results page may be used.
        """

        return (
            self.services.project_context_service
            .derive_rating_aware_subject_column(
                request,
                expected_context_revision=self.current_context.context_revision,
                overwrite=overwrite,
                notify=False,
                rows=rows,
                from_results=from_results,
            )
        )

    def _assign_raters(
        self,
        column: str,
        raters: list,
        per_item: int,
        seed: object,
        strata: object = None,
        overwrite: bool = False,
        rows: tuple[str, ...] | None = None,
    ) -> str:
        """Worker-side Core call: write the rater-assignment column."""

        return self.services.configuration_service.add_rater_assignment_column(
            column,
            list(raters),
            per_item=per_item,
            seed=int(seed) if seed is not None else None,
            strata=str(strata) if strata else None,
            overwrite=bool(overwrite),
            notify=False,
            rows=rows,
        )

    def _derived_subject_preview(self) -> pd.DataFrame:
        """Return master columns plus rating result columns for the derive dialog."""

        return self.services.project_context_service.rating_aware_preview_frame(None)

    def _delete_pre_qc_rows(self, identities: tuple[str, ...]) -> int:
        """Worker-side list-only deletion; UI publication follows on success."""

        return self.services.configuration_service.delete_subject_rows(
            identities,
            notify=False,
        )

    def _delete_pre_qc_columns(self, columns: tuple[str, ...]) -> int:
        """Worker-side column deletion without rating cleanup or Qt access."""

        return self.services.configuration_service.delete_subject_columns(
            columns,
            notify=False,
        )

    def _rename_pre_qc_column(self, old: str, new: str) -> int:
        """Worker-side header-only write; module references remain user-owned."""

        return self.services.configuration_service.rename_subject_column(old, new, notify=False)

    def _subject_data_mutation_committed(self) -> None:
        """Publish the existing subject event from the Qt thread."""

        self.services.configuration_service.publish_subjects_changed()

    @Slot(str)
    def _derived_subject_column_committed(self, _name: str) -> None:
        self.services.configuration_service.publish_subjects_changed()

    def _qc_filter_transaction_is_current(
        self,
        transaction: _QcFilterTransaction,
    ) -> bool:
        source = transaction.source_controller
        if source is not None and source not in self.qc_controllers:
            return False
        source_workflow = source.workflow if source is not None else None
        return (
            self.current_context.context_revision
            == transaction.context_revision
            and (
                transaction.phase == "launch_candidate"
                or (
                    source_workflow is not None
                    and str(source_workflow.current_module.name)
                    == transaction.module_name
                )
            )
            and (
                # A dirty draft in the SOURCE window only invalidates filter
                # replacements of that same window; launching a fresh,
                # independent QC window beside it stays valid.
                transaction.phase in {"launch_candidate", "launch_viewer"}
                or source_workflow is None
                or not source_workflow.dirty
            )
        )

    def _prepare_qc_workflow_candidate(
        self,
        snapshot: ProjectContextSnapshot,
        module_name: str,
        current_identity: str | Sequence[str],
        *,
        require_current_identity: bool = False,
        rater_override: str | None = None,
        initial_read_only: bool = False,
    ) -> tuple[str, int, tuple[str, ...], QcWorkflowService]:
        """Worker-side construction of one exact, nonempty QC workflow."""

        identities = self.context_service.resolve_module_queue(
            snapshot,
            module_name,
        )
        candidate_snapshot = snapshot
        if not identities:
            raise ProjectContextError(
                f"模块筛选没有匹配的条目: {module_name}"
            )
        identity_set = set(identities)
        # Candidates in order of preference; the first one still in the
        # queue wins, otherwise the queue's first item.
        preferred = (
            (current_identity,)
            if isinstance(current_identity, str)
            else tuple(current_identity)
        )
        if require_current_identity and (
            not preferred or preferred[0] not in identity_set
        ):
            raise ProjectContextError(
                f"这一条不在模块的质控名单里: {preferred[0] if preferred else ''}"
            )
        initial = next(
            (identity for identity in preferred if identity in identity_set),
            identities[0],
        )
        workflow = self.context_service.create_qc_workflow(
            candidate_snapshot,
            module_name=module_name,
            initial_easyqcid=initial,
            navigation_ids=identities,
            rater_override=rater_override,
            initial_read_only=initial_read_only,
            code_executor=self._new_qc_code_executor(),
        )
        return module_name, snapshot.context_revision, identities, workflow

    @Slot(int, object)
    def _handle_qc_filter_result(self, revision: int, result: object) -> None:
        transaction = self._pending_qc_filter
        if transaction is None or transaction.revision != revision:
            return
        if not self._qc_filter_transaction_is_current(transaction):
            self._fail_qc_filter_transaction(
                ProjectContextError(
                    "质控名单筛选所属的控制器或项目上下文已变化"
                )
            )
            return

        if transaction.phase == "launch_viewer":
            self._pending_qc_filter = None
            transaction.source_controller.set_command_output_paused(False)
            self._set_error("")
            return

        if transaction.phase == "launch_candidate":
            if not isinstance(result, tuple) or len(result) != 4:
                self._fail_qc_filter_transaction(
                    ValueError("质控候选工作流任务返回了无效结果")
                )
                return
            module_name, context_revision, identities, workflow = result
            identities = tuple(identities)
            if (
                module_name != transaction.module_name
                or context_revision != transaction.context_revision
                or not identities
                or not isinstance(workflow, QcWorkflowService)
            ):
                self._fail_qc_filter_transaction(
                    ValueError("质控候选工作流结果已失效")
                )
                return
            try:
                candidate = self._build_qc_controller(workflow)
            except Exception as exc:
                self._fail_qc_filter_transaction(exc)
                return
            self._pending_qc_filter = None
            self._install_prepared_qc_controller(candidate, module_name)
            self._updating_controls = True
            try:
                self.module_combo.setCurrentIndex(
                    self.module_combo.findData(module_name)
                )
            finally:
                self._updating_controls = False
            self.shell_status_label.setText(
                f"已启动质控：{module_name}"
            )
            self._set_error("")
            launch = transaction.launch_viewer
            if launch is None:
                # Plain "Start QC": the user's setting decides (on by default).
                launch = workflow.has_viewer_command and auto_open_viewer_on_start(
                    self.settings
                )
            if launch:
                transaction.phase = "launch_viewer"
                transaction.source_controller = candidate
                self._pending_qc_filter = transaction
                candidate.workspace.set_filter_busy(True)
                candidate.set_command_output_paused(True)
                self.qc_filter_task_controller.submit(revision, workflow.launch_viewer)
            return

        self._fail_qc_filter_transaction(
            ValueError(f"不支持的质控启动阶段: {transaction.phase}")
        )

    def _fail_qc_filter_transaction(self, error: object) -> None:
        transaction = self._pending_qc_filter
        if transaction is None:
            return
        self._pending_qc_filter = None
        if transaction.phase == "launch_viewer" and transaction.source_controller is not None:
            # The status line turns red; the full output is in the debugger.
            transaction.source_controller.set_command_output_paused(False)
        message = str(error).strip() or type(error).__name__
        if self.qc_controller is transaction.source_controller:
            if transaction.source_controller is not None:
                transaction.source_controller.workspace.show_filter_error(message)
        if transaction.phase == "launch_candidate":
            self.config_workspace.set_module_launch_feedback(
                f"启动失败：{message}"
            )
            self._restore_active_module_selector()
        self._set_error(message)

    @Slot(int, object)
    def _handle_qc_filter_error(self, revision: int, error: object) -> None:
        transaction = self._pending_qc_filter
        if transaction is None or transaction.revision != revision:
            return
        self._fail_qc_filter_transaction(error)

    @Slot(bool)
    def _set_qc_filter_busy(self, busy: bool) -> None:
        for workspace in [
            controller.workspace for controller in self.qc_controllers
        ]:
            workspace.set_filter_busy(
                busy or self.config_workspace.module_filter_write_busy
            )
        self._update_context_controls()

    @Slot(bool)
    def _set_module_config_filter_busy(self, _busy: bool) -> None:
        for workspace in [
            controller.workspace for controller in self.qc_controllers
        ]:
            workspace.set_filter_busy(
                self.config_workspace.module_filter_write_busy
                or self.qc_filter_task_controller.busy
            )
        self._update_context_controls()

    def _reject_qc_launch(self, message: str) -> bool:
        text = str(message).strip() or "未知错误"
        self._set_error(text)
        self.config_workspace.set_module_launch_feedback(
            f"启动失败：{text}"
        )
        return False

    def start_qc_module(
        self,
        module_name: str,
        *,
        initial_easyqcid: str | None = None,
        launch_viewer: bool | None = None,
        rater_override: str | None = None,
        initial_read_only: bool = False,
    ) -> bool:
        """Install the exact requested module through the existing QC factory.

        By default the current item's viewer is opened as soon as the QC
        window appears, when the module has a viewer command and the user's
        "open the viewer when QC starts" setting is on; pass
        ``launch_viewer=False`` to only open the window.
        """

        requested = str(module_name).strip()
        if self._pending_context is not None and self._pending_context[1] == "facts_refresh":
            # The module was saved just before: start once that is read in.
            self._queued_qc_start = (
                requested,
                {
                    "initial_easyqcid": initial_easyqcid,
                    "launch_viewer": launch_viewer,
                    "rater_override": rater_override,
                    "initial_read_only": initial_read_only,
                },
            )
            return True
        if (
            self._injected_preview
            or self.context_task_controller.busy
            or self.config_workspace.module_filter_write_busy
        ):
            return self._reject_qc_launch("当前状态无法启动质控")
        if not self.current_context.has_project:
            return self._reject_qc_launch("请先打开项目")
        if self.current_context.subjects.empty:
            return self._reject_qc_launch("质控总名单为空")
        module_names = {module.name for module in self.current_context.modules}
        if requested not in module_names:
            return self._reject_qc_launch(f"质控模块不存在: {requested}")
        if self.qc_filter_task_controller.busy:
            return self._reject_qc_launch("另一项质控名单任务仍在运行")
        module = next(
            module
            for module in self.current_context.modules
            if module.name == requested
        )
        if (
            not str(rater_override or "").strip()
            and not initial_read_only
            and not module.watch_mode
            and not str(module.rater or "").strip()
        ):
            # Without a rater the session cannot save; ask for one before the
            # QC window opens.
            choice, rater = self._ask_missing_rater(
                module.name,
                module.label or module.name,
            )
            if choice == "save":
                # Saving the module refreshes the project context (which also
                # closes clean QC windows); start once that context is in.
                if self._pending_context is not None:
                    self._queued_qc_start = (
                        requested,
                        {
                            "initial_easyqcid": initial_easyqcid,
                            "launch_viewer": launch_viewer,
                        },
                    )
                    return True
                # No refresh was started (another QC window holds an unsaved
                # draft): the saved rater still applies to this session.
                rater_override = rater
            elif choice != "read_only":
                self.config_workspace.set_module_launch_feedback("已取消启动质控")
                return False
        # Same (module, rater) windows may also multi-open; last write wins
        # per rating file (the user accepted this tradeoff).
        workflow = self.active_workflow
        snapshot = self.current_context
        if initial_easyqcid is not None:
            preferred_identities: tuple[str, ...] = (str(initial_easyqcid).strip(),)
        else:
            # Resume where this module's QC was last; else the item the open
            # QC window shows; the very first start begins at the first item.
            preferred_identities = tuple(
                identity
                for identity in (
                    last_qc_entry(self.settings, snapshot.project_path, requested),
                    workflow.current_easyqcid if workflow is not None else "",
                )
                if identity
            )
        self._qc_filter_revision += 1
        revision = self._qc_filter_revision
        self._pending_qc_filter = _QcFilterTransaction(
            revision=revision,
            phase="launch_candidate",
            source_controller=self.qc_controller,
            context_revision=snapshot.context_revision,
            module_name=requested,
            launch_viewer=launch_viewer,
        )

        def prepare_launch():
            return self._prepare_qc_workflow_candidate(
                snapshot,
                requested,
                preferred_identities,
                require_current_identity=initial_easyqcid is not None,
                rater_override=rater_override,
                initial_read_only=initial_read_only,
            )

        self.qc_filter_task_controller.submit(revision, prepare_launch)
        return True

    def _save_module_rater(self, module_name: str, rater: str) -> None:
        """Store ``rater`` on one module, leaving everything else unchanged."""

        configuration = self.services.configuration_service
        # Captured before the module is read: a write that lands in between
        # (the background filter save) is then refused, not written back.
        expected_state = configuration.capture_settings_state()
        module = next(
            (item for item in configuration.modules() if item.name == module_name),
            None,
        )
        if module is None:
            raise ValueError(f"质控模块不存在: {module_name}")
        payload = module.to_legacy_dict()
        payload["rater"] = rater
        # Only the rater changes; the module's commands were accepted when it
        # was saved, so their shell syntax is not asked about again.
        configuration.save_module(
            payload,
            original_name=module_name,
            allow_shell_separators=True,
            expected_state=expected_state,
        )

    def _ask_missing_rater(self, module_name: str, module_label: str) -> tuple[str, str]:
        """Return ``(choice, rater)``; choice is save, read_only or cancel."""

        dialog = QtMissingRaterDialog(
            module_label,
            save_rater=lambda rater: self._save_module_rater(module_name, rater),
            language=self.language,
            parent=self,
        )
        try:
            dialog.exec()
            return dialog.choice, dialog.rater()
        finally:
            dialog.deleteLater()

    def _module_selected(self, _index: int) -> None:
        if self._updating_controls or not self.current_context.has_project:
            return
        module_name = str(self.module_combo.currentData() or "")
        if not module_name or module_name == self._active_module_name:
            return
        if not self.start_qc_module(module_name):
            self._restore_active_module_selector()

    def _restore_active_module_selector(self) -> None:
        self._updating_controls = True
        try:
            self.module_combo.setCurrentIndex(
                self.module_combo.findData(self._active_module_name)
            )
        finally:
            self._updating_controls = False

    def _table_navigation_ids(self) -> tuple[str, ...]:
        result = self.table_workspace.result
        return tuple(
            self.table_workspace.service.validate_qc_identity(result, position)
            for position in range(result.matched_total)
        )

    def _open_table_qc(self, identity: str, context_revision: int) -> None:
        if self.qc_filter_task_controller.busy:
            self._set_error("命令或项目任务正在启动，请稍候")
            return
        if context_revision != self.current_context.context_revision:
            self._set_error("该表格操作属于已失效的项目上下文")
            return
        module_name = str(self.module_combo.currentData() or "")
        try:
            navigation = self._table_navigation_ids()
            replacement = self.context_service.create_qc_workflow(
                self.current_context,
                module_name=module_name,
                initial_easyqcid=identity,
                navigation_ids=navigation,
                code_executor=self._new_qc_code_executor(),
            )
        except Exception as exc:
            self._set_error(str(exc))
            return
        self._install_qc_workspace(replacement, module_name)
        self._set_error("")

    def _resolve_qc_row_context(
        self,
        identity: str,
        context_revision: int,
    ) -> QcRowContext:
        if context_revision != self.current_context.context_revision:
            raise ProjectContextError("该表格操作属于已失效的项目上下文")
        return self.context_service.qc_row_context(
            self.current_context,
            identity,
        )

    def _open_qc_row_module(
        self,
        identity: str,
        entry: QcModuleMenuEntry,
        context_revision: int,
    ) -> None:
        if context_revision != self.current_context.context_revision:
            self._set_error("该表格操作属于已失效的项目上下文")
            return
        if not entry.enabled:
            self._set_error(entry.disabled_reason or "该条目不在所选模块质控名单中")
            return
        self.start_qc_module(
            entry.module_name,
            initial_easyqcid=entry.easyqcid or identity,
            launch_viewer=False,
            rater_override=entry.rater or None,
            initial_read_only=entry.read_only,
        )

    def _open_execute_qc_row_module(self, identity, entry, context_revision):
        if context_revision != self.current_context.context_revision:
            self._set_error("该表格操作属于已失效的项目上下文")
            return
        if not entry.enabled:
            self._set_error(entry.disabled_reason)
            return
        self.start_qc_module(entry.module_name, initial_easyqcid=entry.easyqcid or identity,
                             rater_override=entry.rater or None, launch_viewer=True,
                             initial_read_only=entry.read_only)

    def _execute_qc_row_module(self, identity, entry, context_revision):
        if context_revision != self.current_context.context_revision:
            self._set_error("该表格操作属于已失效的项目上下文")
            return
        if not entry.enabled:
            self._set_error(entry.disabled_reason)
            return
        if self.row_command_controller.busy or self.context_task_controller.busy:
            self._set_error("命令或项目任务正在启动，请稍候")
            return
        snapshot = self.current_context
        source_identity = entry.easyqcid or identity
        # Quiet on success: nothing opens. A failure at start or a later
        # error exit opens the command debugger on that module and entry.
        self._ensure_row_command_watcher()
        # Pollers resume after startup, avoiding concurrent mutation of the
        # executor's process registry by the worker and Qt timers.
        self._pause_row_command_output(True)
        self._row_command_request = (entry.module_name, source_identity, entry.rater or "")
        self._row_command_revision += 1
        # Earlier right-click viewers stay open unless the user chose otherwise.
        close_previous = row_commands_close_previous(self.settings)
        self.row_command_controller.submit(
            self._row_command_revision,
            lambda: self.context_service.launch_row_command(
                snapshot, source_identity, entry.module_name,
                rater_override=entry.rater or None, close_previous=close_previous,
            ),
        )

    def _ensure_row_command_watcher(self) -> CommandFailureWatcher:
        if self.row_command_watcher is None:
            self.row_command_watcher = CommandFailureWatcher(
                self.context_service.command_executor, parent=self
            )
            self.row_command_watcher.failed.connect(self._row_command_exited_with_error)
        return self.row_command_watcher

    def _pause_row_command_output(self, paused: bool) -> None:
        watcher = self.row_command_watcher
        if watcher is not None:
            if paused:
                watcher.timer.stop()
            else:
                watcher.timer.start()
                watcher.poll()
        for dialog in list(self.shared_debug_dialogs.values()):
            dialog.pause_output(paused)

    def _row_command_finished(self, _revision, _result):
        self._pause_row_command_output(False)
        self._set_error("")

    def _row_command_failed(self, _revision, error):
        self._pause_row_command_output(False)
        message = str(error).strip() or type(error).__name__
        self._set_error(message)
        if self._row_command_request is not None:
            module_name, identity, rater = self._row_command_request
            dialog = self._open_shared_command_debug(module_name, identity, rater=rater)
            if dialog is not None:
                dialog.show_output()

    @Slot(object)
    def _row_command_exited_with_error(self, event) -> None:
        context = event.context
        dialog = self._open_shared_command_debug(
            context.module_name, context.easyqcid, rater=context.rater
        )
        if dialog is not None:
            dialog.show_output()

    def _debug_qc_row_module(self, identity, entry, context_revision, *, controller=None):
        """Right-click "Debug commands": the QC window's own session if it
        is this module's, otherwise the list's shared executor."""

        if context_revision != self.current_context.context_revision:
            self._set_error("该表格操作属于已失效的项目上下文")
            return
        source_identity = entry.easyqcid or identity
        if controller is not None and controller.workflow.current_module.name == entry.module_name:
            controller.open_command_debug(source_identity)
            return
        self._open_shared_command_debug(entry.module_name, source_identity, rater=entry.rater or "")

    def _open_shared_command_debug(self, module_name: str, identity: str, *, rater: str = ""):
        """Open (or raise) the debugger of one module on the shared executor."""

        from gui_qt.command_debug_dialog import (
            CommandDebugSource,
            QtCommandDebugDialog,
            SharedRunner,
        )
        from gui_qt.module_command_editor import (
            module_command_groups,
            module_command_software,
        )

        dialog = self.shared_debug_dialogs.get(module_name)
        if dialog is not None:
            dialog._select_programmatically(identity)
            dialog.raise_()
            dialog.activateWindow()
            return dialog
        snapshot = self.current_context
        module = next((item for item in snapshot.modules if item.name == module_name), None)
        if module is None or not snapshot.has_project:
            self._set_error(self.language.tr("debug.save.unknown_module", name=module_name))
            return None
        try:
            failed = ""
            identities = tuple(self.context_service.resolve_module_queue(snapshot, module_name))
        except Exception as exc:
            identities = None
            failed = self.language.translate_source(str(exc).strip() or type(exc).__name__)
        master = tuple(str(value) for value in snapshot.subjects.get("easyqcid", ()))
        reason = ""
        if identities is None or identities == master:
            identities = None
            reason = (
                self.language.tr("debug.source.module_failed", reason=failed)
                if failed else self.language.tr("debug.source.module_same")
            )
        dialog = QtCommandDebugDialog(
            self.language,
            groups=[
                (index, code, mode)
                for index, (code, mode) in enumerate(module_command_groups(module), start=1)
            ],
            software=dict(enumerate(module_command_software(module), start=1)),
            software_library=self.services.template_service,
            source=CommandDebugSource(
                subjects=snapshot.subjects,
                constants=dict(snapshot.constant_values),
                module_identities=identities,
                module_list_reason=reason,
                module_name=module.name,
                module_label=module.label or module.name,
            ),
            runner=SharedRunner(
                self.context_service.command_executor,
                # Shares the right-click viewers: same preference as 仅执行命令.
                control=lambda: row_commands_close_previous(self.settings),
                rater=rater,
            ),
            save=lambda groups, software: self._save_module_commands_from_debug(
                module_name, groups, dialog, software
            ),
            entry=identity,
            parent=self,
        )
        dialog.finished.connect(
            lambda _result, name=module_name: self.shared_debug_dialogs.pop(name, None)
        )
        self.shared_debug_dialogs[module_name] = dialog
        if self.row_command_controller.busy:
            dialog.pause_output(True)
        dialog.show()
        return dialog

    def _close_project_windows(self) -> None:
        """Windows that act on one project close when another project opens."""

        self.config_workspace.close_project_windows()
        self.results_page.leave_project()
        if self.association_dialog is not None:
            self.association_dialog.reject()
            self.association_dialog = None
        self._close_rating_history()

    def _close_rating_history(self) -> None:
        if self.rating_history_dialog is not None:
            self.rating_history_dialog.close()

    def _close_shared_debug_dialogs(self) -> None:
        dialogs, self.shared_debug_dialogs = list(self.shared_debug_dialogs.values()), {}
        for dialog in dialogs:
            dialog.discard()

    def _save_module_commands_from_debug(self, module_name, groups, parent, software=()):
        """Save a debugger's command groups to the module; effective at once.

        Refused while the module page has unsaved edits of this module. Open
        QC windows of the module use the commands from their next launch;
        other debuggers of the module take them where they were not edited.
        """

        saved = self.config_workspace.save_module_commands(
            module_name, tuple(groups), parent=parent, software=tuple(software)
        )
        if saved is None:
            return False
        from gui_qt.module_command_editor import (
            module_command_groups,
            module_command_software,
        )

        saved_groups = module_command_groups(saved)
        saved_software = module_command_software(saved)
        for controller in list(self.qc_controllers):
            if controller.workflow.current_module.name != module_name:
                continue
            controller.workflow.replace_viewer_commands(saved)
            dialog = controller.command_debug_dialog
            if dialog is not None and dialog is not parent:
                dialog.set_saved_groups(saved_groups, saved_software)
        shared = self.shared_debug_dialogs.get(module_name)
        if shared is not None and shared is not parent:
            shared.set_saved_groups(saved_groups, saved_software)
        self._set_error("")
        # Refresh the project views without closing QC windows (the save
        # sent no change event, which would have closed them).
        self._submit_context(
            "modules_refresh",
            self.context_service.prepare_initial,
            preserve_qc=True,
        )
        return True

    def _open_result_associations(self):
        from gui_qt.result_association_dialog import ResultAssociationDialog

        if not self.association_action.isEnabled():
            return
        if self.association_dialog is not None:
            self.association_dialog.raise_()
            return
        snapshot = self.current_context
        save_state = {"expected": self.services.configuration_service.capture_settings_state()}
        # The results table the rules read: list + result columns, without
        # the columns the links made (a name plus a suffix with a discriminator).
        table = snapshot.table_view_service.source_frame().drop(
            columns=list(snapshot.association_columns)
        )
        dialog = ResultAssociationDialog(
            table, snapshot.association_rules, parent=self, language=self.language,
        )
        self.association_dialog = dialog
        dialog.finished.connect(lambda _result: setattr(self, "association_dialog", None))
        dialog.applyRequested.connect(
            lambda rules: self._save_result_associations(snapshot, save_state, rules, dialog)
        )
        show_window(dialog)

    def _save_result_associations(self, snapshot, save_state, rules, dialog):
        if self._any_qc_dirty():
            dialog.set_error("请先保存或放弃当前质控修改，再刷新结果")
            return
        def save_and_prepare():
            # The optimistic settings token pins both project and configuration.
            # Advance it only after our own successful commit, so a refresh
            # failure is retryable without discarding the user's draft.
            self.services.configuration_service.save_result_associations(
                rules, expected_state=save_state["expected"], notify=False,
            )
            save_state["expected"] = self.services.configuration_service.capture_settings_state()
            try:
                return self.context_service.prepare_initial()
            except Exception as exc:
                raise ProjectContextError("关联规则已保存，但界面刷新失败：" + str(exc)) from exc
        if not self._submit_context("association_save", save_and_prepare, preserve_qc=True):
            dialog.set_error("另一项项目加载任务仍在运行")

    def _open_qc_row_record(
        self,
        entry: QcRecordMenuEntry,
        context_revision: int,
    ) -> None:
        if self.qc_filter_task_controller.busy:
            self._set_error("命令或项目任务正在启动，请稍候")
            return
        if context_revision != self.current_context.context_revision:
            self._set_error("该表格操作属于已失效的项目上下文")
            return
        try:
            replacement = self.context_service.create_qc_record_workflow(
                self.current_context,
                easyqcid=entry.easyqcid,
                module_name=entry.module_name,
                rater=entry.rater,
                code_executor=self._new_qc_code_executor(),
            )
        except Exception as exc:
            self._set_error(str(exc).strip() or type(exc).__name__)
            return
        self._install_qc_workspace(replacement, entry.module_name)
        self._set_error("")

    def _show_qc_row_history(
        self,
        entry: QcRecordMenuEntry,
        context_revision: int,
    ) -> None:
        """Open the history in one rating file, from a row of the tables."""

        if context_revision != self.current_context.context_revision:
            self._set_error("该表格操作属于已失效的项目上下文")
            return
        try:
            history = self.context_service.rating_history(
                self.current_context,
                easyqcid=entry.easyqcid,
                module_name=entry.module_name,
                rater=entry.rater,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            self._set_error(str(exc).strip() or type(exc).__name__)
            return
        if self.rating_history_dialog is None:
            self.rating_history_dialog = QtRatingHistoryDialog(
                language=self.language, parent=self
            )
        self.rating_history_dialog.show_history(
            entry.easyqcid, entry.module_name, entry.rater, history
        )
        show_window(self.rating_history_dialog)
        self._set_error("")

    def _install_qc_workspace(
        self,
        workflow: QcWorkflowService,
        module_name: str,
    ) -> None:
        replacement = self._build_qc_controller(workflow)
        self._install_prepared_qc_controller(replacement, module_name)

    def _build_qc_controller(
        self,
        workflow: QcWorkflowService,
    ) -> QtQcControllerWindow:
        """Create and wire one hidden controller without replacing the live one."""

        replacement = QtQcControllerWindow(workflow, language=self.language)
        replacement.workspace.draftStateChanged.connect(self._on_qc_draft_changed)
        replacement.workspace.journalRequested.connect(
            lambda identity, module: self.write_journal_about(
                (identity,) if identity else (),
                module=module,
            )
        )
        context_revision = self.current_context.context_revision
        if self.current_context.has_project:
            replacement.workspace.set_row_context_actions(
                lambda identity, revision=context_revision: (
                    self._resolve_qc_row_context(identity, revision)
                ),
                lambda identity, entry, revision=context_revision: (
                    self._open_qc_row_module(identity, entry, revision)
                ),
                lambda entry, revision=context_revision: (
                    self._open_qc_row_record(entry, revision)
                ),
                on_execute=lambda identity, entry, revision=context_revision: self._execute_qc_row_module(identity, entry, revision),
                on_open_execute=lambda identity, entry, revision=context_revision: self._open_execute_qc_row_module(identity, entry, revision),
                on_debug=lambda identity, entry, revision=context_revision, controller=replacement: self._debug_qc_row_module(
                    identity, entry, revision, controller=controller
                ),
            )
        replacement.command_debug_save = self._save_module_commands_from_debug
        replacement.software_library = self.services.template_service
        replacement.closed.connect(
            lambda controller=replacement: self._qc_controller_closed(controller)
        )
        project_path = self.current_context.project_path
        module_name = str(workflow.current_module.name)
        replacement.workspace.currentEntryChanged.connect(
            lambda identity, path=project_path, name=module_name: (
                remember_qc_entry(self.settings, path, name, identity)
            )
        )
        return replacement

    def _install_prepared_qc_controller(
        self,
        replacement: QtQcControllerWindow,
        module_name: str,
    ) -> None:
        """Swap one already-built controller, then expose it to the user."""

        # Multiple live windows: keep previous controllers open and running.
        remember_qc_entry(
            self.settings,
            self.current_context.project_path,
            module_name,
            replacement.workflow.current_easyqcid,
        )
        self.qc_controllers.append(replacement)
        self.qc_controller = replacement
        self.qc_workspace = replacement.workspace
        self._active_module_name = module_name
        self._on_qc_draft_changed(replacement.workflow.dirty)
        replacement.show()
        replacement.raise_()
        replacement.activateWindow()

    def _qc_controller_closed(self, controller: QtQcControllerWindow) -> None:
        if controller in self.qc_controllers:
            self.qc_controllers.remove(controller)
        self.language.unregister_root(controller)
        if self.qc_controller is controller:
            fallback = (
                self.qc_controllers[-1] if self.qc_controllers else None
            )
            self.qc_controller = fallback
            self.qc_workspace = fallback.workspace if fallback else None
            if fallback is not None:
                module = fallback.workflow.current_module
                self._active_module_name = str(module.name)
            else:
                self._active_module_name = ""
        self._update_context_controls()

    def _clear_qc_workspace(self, *, discard_draft: bool = False) -> bool:
        all_closed = True
        for controller in list(self.qc_controllers):
            closed = (
                controller.close_discarding_draft()
                if discard_draft
                else controller.close()
            )
            if not closed:
                all_closed = False
        # 成功关闭的窗口经 closed 信号自行移出注册表；拒绝关闭的（脏草稿被
        # 留下、筛选进行中）必须保持注册，否则脏数据门再也看不到它们，
        # 它们的保存会落到旧项目目录而界面毫无提示。
        survivors = list(self.qc_controllers)
        if self.qc_controller is not None and self.qc_controller not in survivors:
            fallback = survivors[-1] if survivors else None
            self.qc_controller = fallback
            self.qc_workspace = fallback.workspace if fallback else None
            self._active_module_name = (
                str(fallback.workflow.current_module.name)
                if fallback is not None
                else ""
            )
        return all_closed

    @Slot(bool)
    def _on_qc_draft_changed(self, _dirty: bool) -> None:
        self._update_context_controls()

    def _update_context_controls(self) -> None:
        busy = self.context_task_controller.busy
        derive_busy = (
            self.table_workspace.derive_busy
            or self.results_workspace.derive_busy
            or self.results_page.column_tasks.busy
            or self.config_workspace.subjects_tab.derive_busy
        )
        mutation_busy = self.table_workspace.mutation_busy
        # Multi-instance: a dirty QC draft in one window no longer freezes the
        # whole shell (there is always a live window otherwise). Data safety is
        # enforced by the project-switch/refresh any-dirty gates instead.
        enabled = (
            not busy
            and not self.row_command_controller.busy
            and not self.qc_filter_task_controller.busy
            and not self.config_workspace.module_filter_write_busy
            and not derive_busy
            and not mutation_busy
            and not self._injected_preview
        )
        self.project_combo.setEnabled(enabled and bool(self.current_context.project_names))
        self.reload_action.setEnabled(enabled and self.current_context.has_project)
        self.module_combo.setEnabled(enabled and bool(self.current_context.modules))
        self.table_workspace.set_derive_column_enabled(
            enabled and self.current_context.has_project
        )
        self.table_workspace.set_data_mutation_enabled(
            enabled and self.current_context.has_project
        )
        self.results_workspace.set_derive_column_enabled(
            enabled and self.current_context.has_project
        )
        self.config_workspace.subjects_tab.set_derive_column_enabled(
            enabled and self.current_context.has_project
        )
        self.config_workspace.setEnabled(enabled)
        self.association_action.setEnabled(enabled and self.current_context.has_project)
        self.results_association_action.setEnabled(enabled and self.current_context.has_project)
        for section in (
            self.config_workspace.constants_tab,
            self.config_workspace.subjects_tab,
            self.config_workspace.modules_tab,
        ):
            section.setEnabled(enabled)

    def _launching_qc_viewer(self) -> bool:
        """True while a QC window start is opening its viewer."""

        return (
            self._pending_qc_filter is not None
            and self._pending_qc_filter.phase == "launch_viewer"
        )

    def _on_project_facts_changed(self, event: Event) -> None:
        if self._closing or self._injected_preview:
            return
        # The project's facts changed, usually by this window itself (a list
        # write, a saved module). The pages show what is on disk from now on,
        # whatever the QC windows are like.
        self._facts_refresh_owed = True
        self._run_owed_facts_refresh()

    def _run_owed_facts_refresh(self) -> bool:
        """Run the refresh an event asked for, when nothing is in its way.

        A saved rating asks for one too; a refresh of the project covers it.

        A QC window with an unsaved draft keeps the draft and what it was
        opened on; the other pages are refreshed around it (the completion
        then says so). While another project task runs, or a QC window is
        opening its viewer, the refresh waits for that and is tried again.
        Returns True when it was submitted.
        """

        owed = self._facts_refresh_owed or self._rating_refresh_owed
        if not owed or self._closing or self._injected_preview:
            return False
        if self.context_task_controller.busy or self._launching_qc_viewer():
            if not self._facts_refresh_retry.isActive():
                self._facts_refresh_retry.start()
            return False
        if not self._facts_refresh_owed:
            return self._submit_context(
                "rating_refresh",
                self.context_service.prepare_initial,
                preserve_qc=True,
            )
        submitted = self._submit_context(
            "facts_refresh",
            self.context_service.prepare_initial,
            preserve_qc=self._any_qc_dirty(),
        )
        if submitted:
            self._facts_refresh_owed = False
        return submitted

    def _on_rating_saved(self, event: Event) -> None:
        if self._closing or self._injected_preview:
            return
        data = event.data or {}
        # Other windows that rate the same module as the same rater show it.
        for controller in tuple(self.qc_controllers):
            if controller.workflow.holds_rating(data.get("path", "")):
                controller.workspace.rating_saved_elsewhere(str(data["easyqcid"]))
        if data.get("context_revision") != self.current_context.context_revision:
            return
        self._rating_refresh_owed = True
        self._run_owed_facts_refresh()

    def _running_task(self) -> str:
        """A task whose outcome would be lost with the window, or ""."""

        if self.config_workspace.io_task_controller.busy:
            return "项目或模块文件正在读写，请稍候"
        for workspace in (self.table_workspace, self.results_page.table_workspace):
            if workspace.export_task_controller.busy:
                return "表格正在导出，请稍候，或先取消导出"
            dialog = workspace.derived_column_dialog
            if dialog is not None and dialog.task_controller.busy:
                return "新增列正在保存，请稍候"
        if self.results_page.column_tasks.busy:
            return "新增列正在保存，请稍候"
        return ""

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.row_command_controller.busy or (
            self.context_task_controller.busy and self._pending_context
            and self._pending_context[1] == "association_save"
        ):
            self._set_error("命令或项目任务正在启动，请稍候")
            event.ignore()
            return
        if self.table_workspace.mutation_busy:
            self._set_error("名单删除正在完成，请稍候")
            event.ignore()
            return
        if (
            self.qc_filter_task_controller.busy
            or self.config_workspace.module_filter_write_busy
        ):
            message = "质控名单筛选事务正在完成，请稍候"
            self._set_error(message)
            if self.config_workspace.module_filter_write_busy:
                self.config_workspace.show_module_filter_error(message)
            if self.qc_workspace is not None:
                self.qc_workspace.show_filter_error(message)
            event.ignore()
            return
        subjects_tab = self.config_workspace.subjects_tab
        if subjects_tab.write_in_progress:
            # The import page is never closed by this window: without this
            # check the write's outcome would vanish with the process.
            message = "名单写入正在完成，请稍候"
            self._set_error(message)
            subjects_tab.set_error(message)
            event.ignore()
            return
        message = self._running_task()
        if message:
            self._set_error(message)
            # Also said here: the error line is on a page that may not be shown.
            QMessageBox.information(self, "EasyQC", translate_ui_text(message))
            event.ignore()
            return
        for controller in tuple(self.qc_controllers):
            if not controller.confirm_leaving_draft():
                event.ignore()
                return
        # First, while its page may be the one on screen: showing another page
        # would ask about it as well.
        page = self.cross_project_settings_page
        if page.has_unsaved_module_template_edits():
            if not page.confirm_leaving_module_template_edits():
                event.ignore()
                return
            page.discard_module_template_edits()
        if self.config_workspace.has_unsaved_module_edits():
            # The edits asked about, and the reason if they cannot be saved.
            self.navigation.setCurrentRow(self.modules_page_index)
            if not self.config_workspace.confirm_leaving_module_edits():
                event.ignore()
                return
        functions = getattr(self.cross_project_settings_page, "custom_functions", None)
        if functions is not None and functions.has_unsaved_changes():
            self._open_cross_project_settings()
            self.cross_project_settings_page.show_custom_functions()
            if not functions.confirm_leave():
                event.ignore()
                return
        self._closing = True
        if self.journal_window is not None:
            if self.journal_window.edit_dirty:
                self.journal_window.present()
                if not self.journal_window.cancel_edit():
                    self._closing = False
                    event.ignore()
                    return
            self.journal_window.shutdown()
            self.journal_window = None
        if self.manual_window is not None:
            self.manual_window.shutdown()
            self.manual_window = None
        self.page_detacher.dock_all()
        self._remember_table_views()
        self._unsubscribe_events()
        if self.services.journal_service.on_auto_error == self._journal_auto_failed:
            self.services.journal_service.on_auto_error = None
        self.context_task_controller.cancel()
        self._pending_qc_filter = None
        self.qc_filter_task_controller.cancel()
        self.table_workspace.close()
        self.results_page.close()
        self.config_workspace.close()
        self._clear_qc_workspace(discard_draft=True)
        self._close_shared_debug_dialogs()
        self._close_rating_history()
        if self.row_command_watcher is not None:
            self.row_command_watcher.timer.stop()
        self.context_service.close_row_commands()
        self.language.unregister_root(self)
        super().closeEvent(event)


__all__ = ["QtMainWindow"]
