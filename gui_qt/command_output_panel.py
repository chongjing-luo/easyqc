"""Reusable read-only Qt presentation for viewer command output."""

from __future__ import annotations

import os
import shlex
from typing import Any

from PySide6.QtCore import (
    QEvent,
    QObject,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QImage,
    QPainter,
    QPixmap,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.command_output import CommandOutputBatch, CommandOutputEvent
from gui_qt.i18n import (
    LanguageController,
    get_or_create_language_controller,
    protect_user_text,
)
from gui_qt.icons import glyph_icon
from gui_qt.theme import PALETTE, code_font, set_label_tone
from utils.logger import log_error
from utils.record_text import english_text


_KIND_PREFIXES = {
    "start": "START",
    "command": "CMD",
    "stdout": "OUT",
    "stderr": "ERR",
    "exit": "EXIT",
    "warning": "WARN",
}
_KIND_FOREGROUNDS = {
    "start": "#35684A",
    "command": "#596779",
    "stdout": "#2B607A",
    "stderr": "#9A5B16",
    "exit": "#884A4A",
    "warning": "#806A20",
}
_DEFAULT_FOREGROUND = "#354052"
_STATUS_DOT_SIZE = 9
_HEADER_ICON_SIZE = 16
_HEADER_BUTTON_SIZE = 26
_MAX_COMMAND_NAME_CHARACTERS = 40
_DOT_COLORS = {
    "idle": PALETTE["border_hover"],
    "running": PALETTE["primary"],
    "success": PALETTE["success"],
    "stopped": PALETTE["text_tertiary"],
    "failed": PALETTE["danger"],
    "attention": PALETTE["warning"],
}
# Polling failures of the failure watcher that come one after another are
# logged at the first one and then at every multiple of this many: a
# provider that is down must be heard of without flooding the log.
_WATCHER_LOG_EVERY_FAILURES = 50


def command_display_name(command: str) -> str:
    """Return a short program name for one rendered command line."""

    text = str(command).strip()
    if not text:
        return ""
    # Only the program name is needed, so Windows separators are normalized
    # before POSIX tokenizing (which would otherwise treat them as escapes).
    normalized = text.replace("\\", "/")
    try:
        tokens = shlex.split(normalized, posix=True)
    except ValueError:
        tokens = normalized.split()
    first = tokens[0] if tokens else normalized
    name = os.path.basename(first.rstrip("/")) or first
    if len(name) > _MAX_COMMAND_NAME_CHARACTERS:
        name = name[: _MAX_COMMAND_NAME_CHARACTERS - 1] + "…"
    return name


def status_dot_pixmap(color: str, size: int, dpr: float) -> QPixmap:
    """Return one filled status circle that fills most of ``size``."""

    ratio = max(1.0, float(dpr))
    pixels = max(1, round(size * ratio))
    image = QImage(pixels, pixels, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        inset = pixels * 0.1
        painter.drawEllipse(image.rect().toRectF().adjusted(inset, inset, -inset, -inset))
    finally:
        painter.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


class _ClickableCount(QLabel):
    """Pill label that reacts to a click or Enter/Space without toggling.

    Accepting the press keeps the header strip underneath from treating it
    as an expand/collapse click.
    """

    clicked = Signal()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.clicked.emit()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            event.accept()
            self.clicked.emit()
            return
        super().keyPressEvent(event)


class _HeaderClickFilter(QObject):
    """Toggle the panel when the status strip itself is clicked."""

    def __init__(self, panel: "QtCommandOutputPanel") -> None:
        super().__init__(panel)
        self._panel = panel

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
        ):
            if self._panel.status_only:
                self._panel.statusActivated.emit()
            else:
                self._panel.set_expanded(not self._panel.expanded)
            return True
        return False


class QtCommandOutputPanel(QWidget):
    """Render incremental Core output without owning processes or files.

    Input is one provider with ``command_output_since(int)``. Output is a
    bounded read-only timeline and explicit Qt actions. Side effects are
    limited to a GUI timer, clipboard writes, and system open-log requests.
    Process control, persistence, QSettings, and historical search are split
    responsibilities outside this widget.
    """

    expandedChanged = Signal(bool)
    # A command exited with an error that EasyQC did not request; owners use
    # it to reveal the output instead of leaving it in a collapsed strip.
    commandFailed = Signal()
    # The "Running N" count was clicked: the owner lists the running
    # commands so stray ones can be stopped by hand.
    runningCommandsRequested = Signal()
    # Status-only mode: the strip was clicked (the QC window opens the
    # command debugger, which shows the full output).
    statusActivated = Signal()

    def __init__(
        self,
        query_provider: Any,
        *,
        poll_interval_ms: int = 200,
        maximum_blocks: int = 5000,
        language: LanguageController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        query = getattr(query_provider, "command_output_since", None)
        if not callable(query):
            raise TypeError(
                "command output provider must expose command_output_since(int)"
            )
        if (
            not isinstance(poll_interval_ms, int)
            or isinstance(poll_interval_ms, bool)
            or poll_interval_ms < 1
        ):
            raise ValueError("poll_interval_ms must be a positive integer")
        if (
            not isinstance(maximum_blocks, int)
            or isinstance(maximum_blocks, bool)
            or maximum_blocks < 1
        ):
            raise ValueError("maximum_blocks must be a positive integer")

        self._query_provider = query_provider
        self.language = language or get_or_create_language_controller()
        self._status_only = False
        self._last_sequence = 0
        self._clear_baseline = 0
        self._expanded = True
        self._log_path = None
        self._running_execution_ids: set[str] = set()
        self._command_names: dict[str, str] = {}
        self._running_order: list[str] = []
        self._last_exit: tuple[int, bool, Any, str] | None = None
        self._status_kind = "waiting"
        self._status_detail = ""
        self._status_log_available = False
        self._status_truncated = False
        # A failed "Open log" leaves a note that the polls do not wipe: it
        # stays until the next try or a clear. ``_health`` is the log's state
        # as of the last poll, shown again once the note goes.
        self._log_open_failed = False
        self._health: tuple[str, bool, bool] = ("", False, False)

        self.setObjectName("commandOutputPanel")
        self._build_ui(maximum_blocks)
        self.language.languageChanged.connect(self.retranslate_ui)
        self.retranslate_ui()

        self.timer = QTimer(self)
        self.timer.setObjectName("commandOutputPollTimer")
        self.timer.setInterval(poll_interval_ms)
        self.timer.timeout.connect(self.refresh_output)
        self.timer.start()

    def _build_ui(self, maximum_blocks: int) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Status strip: always visible, quiet, and clickable as a whole.
        self.header_widget = QWidget(self)
        self.header_widget.setObjectName("commandOutputHeader")
        self.header_widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.header_widget.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.header_widget.setCursor(Qt.CursorShape.PointingHandCursor)
        header = QHBoxLayout(self.header_widget)
        header.setContentsMargins(12, 3, 6, 3)
        header.setSpacing(8)

        self.status_dot = QLabel(self.header_widget)
        self.status_dot.setObjectName("commandOutputStatusDot")
        self.status_dot.setFixedSize(_STATUS_DOT_SIZE, _STATUS_DOT_SIZE)

        self.title_label = QLabel("命令输出", self.header_widget)
        self.title_label.setObjectName("commandOutputTitle")
        self.title_label.setProperty("role", "sectionTitle")

        self.running_label = _ClickableCount("运行中 0", self.header_widget)
        self.running_label.setObjectName("commandOutputRunningCount")
        self.running_label.setProperty("role", "pill")
        self.running_label.setProperty("tone", "accent")
        self.running_label.setVisible(False)
        self.running_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.running_label.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.running_label.clicked.connect(self.runningCommandsRequested)

        self.summary_label = QLabel("", self.header_widget)
        self.summary_label.setObjectName("commandOutputSummary")
        self.summary_label.setProperty("role", "secondary")
        self.summary_label.setTextFormat(Qt.TextFormat.PlainText)
        self.summary_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        protect_user_text(self.summary_label, "text", "toolTip")

        self.copy_button = self._header_button("commandOutputCopyAll", "copy")
        self.clear_button = self._header_button("commandOutputClear", "eraser")
        self.open_log_button = self._header_button(
            "commandOutputOpenLog",
            "open-external",
        )
        self.open_log_button.setEnabled(False)
        self.toggle_button = self._header_button(
            "commandOutputToggle",
            "chevron-down",
        )
        self.toggle_button.setCheckable(True)
        self.toggle_button.setChecked(True)
        self.toggle_button.setText("收起")

        header.addWidget(self.status_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.title_label)
        header.addWidget(self.running_label, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.summary_label, 1)
        header.addWidget(self.copy_button)
        header.addWidget(self.clear_button)
        header.addWidget(self.open_log_button)
        header.addWidget(self.toggle_button)
        layout.addWidget(self.header_widget)
        self._header_click_filter = _HeaderClickFilter(self)
        self.header_widget.installEventFilter(self._header_click_filter)

        self.body_widget = QWidget(self)
        self.body_widget.setObjectName("commandOutputBody")
        body = QVBoxLayout(self.body_widget)
        body.setContentsMargins(0, 6, 0, 0)
        body.setSpacing(4)

        self.status_label = QLabel("等待命令输出", self.body_widget)
        self.status_label.setObjectName("commandOutputStatus")
        self.status_label.setProperty("role", "secondary")
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)

        self.output_edit = QPlainTextEdit(self.body_widget)
        self.output_edit.setObjectName("commandOutputTimeline")
        self.output_edit.setReadOnly(True)
        self.output_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.output_edit.setFont(
            code_font()
        )
        self.output_edit.document().setMaximumBlockCount(maximum_blocks)
        self.output_edit.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.output_edit.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByKeyboard
            | Qt.TextInteractionFlag.TextSelectableByMouse
        )

        body.addWidget(self.status_label)
        body.addWidget(self.output_edit, 1)
        layout.addWidget(self.body_widget, 1)

        self.setFocusProxy(self.output_edit)
        self.toggle_button.toggled.connect(self.set_expanded)
        self.copy_button.clicked.connect(self.copy_all)
        self.clear_button.clicked.connect(self.clear_display)
        self.open_log_button.clicked.connect(self.open_log)
        self._render_summary()

    def _header_button(self, object_name: str, glyph: str) -> QToolButton:
        """Icon-only quiet button; its text stays the accessible label."""

        button = QToolButton(self.header_widget)
        button.setObjectName(object_name)
        button.setProperty("role", "quiet")
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setIcon(self._glyph_icon(glyph))
        button.setIconSize(QSize(_HEADER_ICON_SIZE, _HEADER_ICON_SIZE))
        button.setFixedSize(_HEADER_BUTTON_SIZE, _HEADER_BUTTON_SIZE)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setCursor(Qt.CursorShape.ArrowCursor)
        return button

    @staticmethod
    def _glyph_icon(glyph: str):
        return glyph_icon(
            glyph,
            PALETTE["text_secondary"],
            active_color=PALETTE["text"],
            disabled_color=PALETTE["text_disabled"],
            size=_HEADER_ICON_SIZE,
        )

    @property
    def last_sequence(self) -> int:
        return self._last_sequence

    @property
    def clear_baseline(self) -> int:
        return self._clear_baseline

    @property
    def expanded(self) -> bool:
        return self._expanded

    @property
    def status_only(self) -> bool:
        return self._status_only

    def set_status_only(self, enabled: bool) -> None:
        """Show only the status strip; clicking it emits ``statusActivated``.

        The QC window uses this: the full output lives in the command
        debugger, so the strip never expands.
        """

        self._status_only = bool(enabled)
        if self._status_only:
            self.set_expanded(False)
        self.toggle_button.setVisible(not self._status_only)
        self._render_summary()

    def add_header_widget(self, widget: QWidget) -> None:
        """Append one control (such as a Debug button) to the status strip."""

        widget.setParent(self.header_widget)
        widget.setCursor(Qt.CursorShape.ArrowCursor)
        self.header_widget.layout().addWidget(widget)

    def minimumSizeHint(self):  # noqa: N802
        hint = super().minimumSizeHint()
        if hasattr(self, "header_widget"):
            hint.setHeight(self.header_widget.sizeHint().height())
        return hint

    @Slot(bool)
    def set_expanded(self, expanded: bool) -> None:
        normalized = bool(expanded) and not self._status_only
        changed = normalized != self._expanded
        self._expanded = normalized
        if self.toggle_button.isChecked() != normalized:
            previous = self.toggle_button.blockSignals(True)
            try:
                self.toggle_button.setChecked(normalized)
            finally:
                self.toggle_button.blockSignals(previous)
        self.body_widget.setVisible(normalized)
        for button in (self.copy_button, self.clear_button, self.open_log_button):
            button.setVisible(normalized)
        self.header_widget.setProperty("expanded", normalized)
        self.header_widget.style().unpolish(self.header_widget)
        self.header_widget.style().polish(self.header_widget)
        if normalized:
            self.toggle_button.setText(
                self.language.tr("command_output.action.collapse")
            )
            self.toggle_button.setAccessibleName(
                self.language.tr("command_output.accessible.collapse")
            )
            self.toggle_button.setIcon(self._glyph_icon("chevron-down"))
        else:
            self.toggle_button.setText(
                self.language.tr("command_output.action.expand")
            )
            self.toggle_button.setAccessibleName(
                self.language.tr("command_output.accessible.expand")
            )
            self.toggle_button.setIcon(self._glyph_icon("chevron-up"))
        self.toggle_button.setToolTip(self.toggle_button.text())
        if changed:
            self.expandedChanged.emit(normalized)

    @Slot()
    def refresh_output(self) -> None:
        self._query_and_render()

    def _query_and_render(self) -> bool:
        try:
            batch = self._query_provider.command_output_since(
                self._last_sequence
            )
            if not isinstance(batch, CommandOutputBatch):
                raise TypeError(
                    "command_output_since must return CommandOutputBatch"
                )
            if batch.next_sequence < self._last_sequence:
                raise ValueError("command output cursor moved backwards")
            self._append_events(batch.events)
            self._last_sequence = batch.next_sequence
            self._apply_status(batch)
        except Exception as exc:
            self._set_status("refresh_error", detail=str(exc))
            return False
        return True

    def _append_events(self, events: tuple[CommandOutputEvent, ...]) -> None:
        if not events:
            return
        scrollbar = self.output_edit.verticalScrollBar()
        was_at_bottom = scrollbar.value() >= scrollbar.maximum()
        previous_position = scrollbar.value()
        rendered_events = []
        failed = False
        for event in events:
            if not isinstance(event, CommandOutputEvent):
                raise TypeError("command output events must be CommandOutputEvent")
            rendered_events.append((event.kind, self._format_event(event)))
            if event.kind == "start":
                self._running_execution_ids.add(event.execution_id)
                self._running_order.append(event.execution_id)
            elif event.kind == "command":
                self._command_names[event.execution_id] = command_display_name(
                    event.text
                )
            elif event.kind == "exit":
                self._running_execution_ids.discard(event.execution_id)
                if event.execution_id in self._running_order:
                    self._running_order.remove(event.execution_id)
                self._last_exit = (
                    int(event.returncode) if event.returncode is not None else 0,
                    bool(getattr(event, "stop_requested", False)),
                    event.timestamp,
                    self._command_names.get(event.execution_id, ""),
                )
                if self._last_exit[0] != 0 and not self._last_exit[1]:
                    failed = True

        self._insert_formatted_lines(rendered_events)
        if was_at_bottom or failed:
            scrollbar.setValue(scrollbar.maximum())
        else:
            scrollbar.setValue(min(previous_position, scrollbar.maximum()))
        self._render_running_count()
        if failed:
            self.commandFailed.emit()

    def _insert_formatted_lines(
        self,
        rendered_events: list[tuple[str, str]],
    ) -> None:
        document = self.output_edit.document()
        cursor = QTextCursor(document)
        cursor.movePosition(QTextCursor.MoveOperation.End)
        needs_block = not document.isEmpty()
        formats: dict[str, QTextCharFormat] = {}
        cursor.beginEditBlock()
        try:
            for kind, line in rendered_events:
                if needs_block:
                    cursor.insertBlock()
                text_format = formats.get(kind)
                if text_format is None:
                    text_format = QTextCharFormat()
                    text_format.setForeground(
                        QColor(
                            _KIND_FOREGROUNDS.get(
                                kind,
                                _DEFAULT_FOREGROUND,
                            )
                        )
                    )
                    formats[kind] = text_format
                cursor.insertText(line, text_format)
                needs_block = True
        finally:
            cursor.endEditBlock()

    def _format_event(self, event: CommandOutputEvent) -> str:
        timestamp = event.timestamp.strftime("%H:%M:%S.%f")[:-3]
        prefix = _KIND_PREFIXES.get(event.kind, event.kind.upper())
        text = event.text
        if event.kind == "warning":
            # EasyQC's own notes (not program output) follow the interface
            # language; the log file has them in English.
            text = self.language.translate_source(text)
        return (
            f"[{timestamp}] [{event.execution_id}] "
            f"{prefix:<5} {text}"
        )

    def _apply_status(self, batch: CommandOutputBatch) -> None:
        status = batch.status
        self._log_path = (
            status.session_log_path
            if status.file_logging_enabled
            else None
        )
        log_available = self._log_path is not None
        self.open_log_button.setEnabled(log_available)

        self._health = (status.warning_message or "", log_available, batch.truncated)
        if self._log_open_failed and self._status_kind == "open_error":
            # The note about a failed open is still up (a failed refresh
            # replaces it): the log path and the button follow the provider,
            # the note does not change.
            return

        self._set_status(
            "health",
            detail=status.warning_message or "",
            log_available=log_available,
            truncated=batch.truncated,
        )

    def _set_status(
        self,
        kind: str,
        *,
        detail: str = "",
        log_available: bool = False,
        truncated: bool = False,
    ) -> None:
        self._status_kind = kind
        self._status_detail = str(detail)
        self._status_log_available = bool(log_available)
        self._status_truncated = bool(truncated)
        self._render_status()

    def _render_status(self) -> None:
        role = "secondary"
        if self._status_kind == "waiting":
            text = self.language.tr("command_output.status.waiting")
        elif self._status_kind == "refresh_error":
            text = self.language.tr(
                "command_output.status.refresh_failed",
                error=self._status_detail,
            )
            role = "error"
        elif self._status_kind == "open_unavailable":
            text = self.language.tr("command_output.status.log_unavailable")
            role = "error"
        elif self._status_kind == "open_error":
            text = (
                self.language.tr(
                    "command_output.status.open_failed",
                    error=self._status_detail,
                )
                if self._status_detail
                else self.language.tr(
                    "command_output.status.open_failed_without_detail"
                )
            )
            role = "error"
        else:
            messages: list[str] = []
            if not self._status_log_available:
                messages.append(
                    self.language.tr(
                        "command_output.status.log_unavailable_memory_continues"
                    )
                )
                if self._status_detail:
                    messages.append(self.language.translate_source(self._status_detail))
            elif self._status_detail:
                messages.append(self.language.translate_source(self._status_detail))
            else:
                messages.append(
                    self.language.tr("command_output.status.log_available")
                )
            if self._status_truncated:
                messages.append(
                    self.language.tr("command_output.status.truncated")
                )
            text = " · ".join(messages)
            if not self._status_log_available or self._status_detail:
                role = "error"
        self.status_label.setText(text)
        self.status_label.setProperty("role", role)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self._render_summary()

    def _health_summary(self) -> str:
        """Short collapsed-strip wording for a log/refresh problem, if any."""

        if self._status_kind == "refresh_error":
            return self.language.tr("command_output.summary.refresh_failed")
        if self._status_kind in {"open_unavailable", "open_error"}:
            return self.language.tr("command_output.summary.log_unavailable")
        if self._status_kind == "health":
            if not self._status_log_available:
                return self.language.tr("command_output.summary.log_unavailable")
            if self._status_detail:
                return self.language.tr("command_output.summary.warning")
        return ""

    def summary_state(self) -> str:
        """Return idle, running, success, stopped, failed or attention."""

        if self._running_execution_ids:
            return "running"
        if self._last_exit is not None:
            returncode, stop_requested, _timestamp, _name = self._last_exit
            if stop_requested:
                state = "stopped"
            elif returncode == 0:
                state = "success"
            else:
                return "failed"
        else:
            state = "idle"
        if self._health_summary():
            return "attention"
        return state

    def _render_summary(self) -> None:
        if not hasattr(self, "summary_label"):
            return
        parts: list[str] = []
        if self._running_execution_ids:
            latest = next(
                (
                    execution_id
                    for execution_id in reversed(self._running_order)
                    if execution_id in self._running_execution_ids
                ),
                "",
            )
            name = self._command_names.get(latest, "")
            if name:
                parts.append(
                    self.language.tr("command_output.summary.running", name=name)
                )
        elif self._last_exit is not None:
            returncode, stop_requested, timestamp, _name = self._last_exit
            time_text = timestamp.strftime("%H:%M") if timestamp else ""
            if stop_requested:
                parts.append(
                    self.language.tr("command_output.summary.stopped", time=time_text)
                )
            elif returncode == 0:
                parts.append(
                    self.language.tr("command_output.summary.finished", time=time_text)
                )
            else:
                parts.append(
                    self.language.tr(
                        "command_output.summary.failed",
                        code=returncode,
                        time=time_text,
                    )
                )
        health = self._health_summary()
        if health:
            parts.append(health)
        state = self.summary_state()
        text = " · ".join(parts)
        self.summary_label.setText(text)
        tooltip = "\n".join(
            line for line in (text, self.status_label.text()) if line
        )
        self.summary_label.setToolTip(tooltip)
        set_label_tone(
            self.summary_label,
            "error" if state == "failed" else "secondary",
        )
        self.status_dot.setPixmap(
            status_dot_pixmap(
                _DOT_COLORS[state],
                _STATUS_DOT_SIZE,
                self.devicePixelRatioF(),
            )
        )
        self.status_dot.setToolTip(tooltip)
        self.status_dot.setAccessibleName(
            self.language.tr(f"command_output.state.{state}")
        )
        if self._status_only:
            self.header_widget.setToolTip(self.language.tr("command_output.open_debug"))
        else:
            self.header_widget.setToolTip(
                self.language.tr("command_output.accessible.expand")
                if not self._expanded
                else ""
            )

    def _render_running_count(self) -> None:
        count = len(self._running_execution_ids)
        self.running_label.setText(
            self.language.tr(
                "command_output.running",
                count=count,
            )
        )
        self.running_label.setVisible(count > 0)
        self.running_label.setToolTip(
            self.language.tr("command_output.running.tooltip")
        )
        self._render_summary()

    @Slot()
    def retranslate_ui(self, _language: str | None = None) -> None:
        self.setAccessibleName(
            self.language.tr("command_output.accessible.panel")
        )
        self.title_label.setText(self.language.tr("command_output.title"))
        self.title_label.setAccessibleName(
            self.language.tr("command_output.accessible.title")
        )
        self.running_label.setAccessibleName(
            self.language.tr("command_output.accessible.running")
        )
        self.copy_button.setText(
            self.language.tr("command_output.action.copy")
        )
        self.copy_button.setAccessibleName(
            self.language.tr("command_output.accessible.copy")
        )
        self.clear_button.setText(
            self.language.tr("command_output.action.clear")
        )
        self.clear_button.setAccessibleName(
            self.language.tr("command_output.accessible.clear")
        )
        self.open_log_button.setText(
            self.language.tr("command_output.action.open_log")
        )
        self.open_log_button.setAccessibleName(
            self.language.tr("command_output.accessible.open_log")
        )
        for button in (self.copy_button, self.clear_button, self.open_log_button):
            button.setToolTip(button.text())
        self.summary_label.setAccessibleName(
            self.language.tr("command_output.accessible.summary")
        )
        self.status_label.setAccessibleName(
            self.language.tr("command_output.accessible.status")
        )
        self.output_edit.setAccessibleName(
            self.language.tr("command_output.accessible.timeline")
        )
        self.set_expanded(self._expanded)
        self._render_running_count()
        self._render_status()

    @Slot()
    def copy_all(self) -> None:
        QApplication.clipboard().setText(self.output_edit.toPlainText())

    @Slot()
    def clear_display(self) -> None:
        self._log_open_failed = False  # a clear drops the note of a failed open
        if not self._query_and_render():
            return
        self._clear_baseline = self._last_sequence
        self.output_edit.clear()

    @Slot()
    def open_log(self) -> None:
        self._log_open_failed = False  # a new try drops the note of the last one
        if self._log_path is None:
            self._set_status("open_unavailable")
            self.open_log_button.setEnabled(False)
            return
        try:
            opened = QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self._log_path))
            )
        except Exception as exc:
            self._log_open_failed = True
            self._set_status("open_error", detail=str(exc))
            return
        if not opened:
            self._log_open_failed = True
            self._set_status("open_error")
            return
        if self._status_kind == "open_error":
            # It opened: the note goes now, with the log's state as of the
            # last poll (the next one may be a while away while polling is
            # paused). Any other status is left to the polls.
            warning, log_available, truncated = self._health
            self._set_status(
                "health",
                detail=warning,
                log_available=log_available,
                truncated=truncated,
            )


class CommandFailureWatcher(QObject):
    """Report commands of one provider that exit with an error.

    Used where no output panel is shown (commands started from the list's
    context menu): ``failed`` carries the EXIT event, whose context names the
    module and entry. Exits EasyQC requested itself are not failures. Events
    from before the watcher was created are skipped.
    """

    failed = Signal(object)

    def __init__(
        self,
        provider: Any,
        *,
        poll_interval_ms: int = 300,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        if not callable(getattr(provider, "command_output_since", None)):
            raise TypeError("command output provider must expose command_output_since(int)")
        self._provider = provider
        self._last_sequence = 0
        self._poll_failures = 0
        try:
            self._last_sequence = provider.command_output_since(0).next_sequence
        except Exception as exc:
            # Nothing is skipped then: once the provider answers, the polls
            # report every failure in the output, earlier ones included.
            log_error(
                "Earlier command output was not read; failures are reported once it can be: "
                f"{type(exc).__name__}: {english_text(exc)}",
                "CommandFailureWatcher",
                show_popup=False,
            )
            self._last_sequence = 0
        self.timer = QTimer(self)
        self.timer.setInterval(poll_interval_ms)
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    @Slot()
    def poll(self) -> None:
        try:
            batch = self._provider.command_output_since(self._last_sequence)
        except Exception as exc:
            # Polling goes on: the provider may come back, and its failures
            # are written to the log at the first one and then every
            # ``_WATCHER_LOG_EVERY_FAILURES``-th.
            self._poll_failures += 1
            if self._poll_failures % _WATCHER_LOG_EVERY_FAILURES == 1:
                log_error(
                    f"Command output was not read ({self._poll_failures} in a row), "
                    f"still polling: {type(exc).__name__}: {english_text(exc)}",
                    "CommandFailureWatcher",
                    show_popup=False,
                )
            return
        self._poll_failures = 0
        self._last_sequence = batch.next_sequence
        for event in batch.events:
            if (
                event.kind == "exit"
                and (event.returncode or 0) != 0
                and not getattr(event, "stop_requested", False)
            ):
                self.failed.emit(event)


__all__ = ["CommandFailureWatcher", "QtCommandOutputPanel"]
