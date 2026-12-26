"""Toolkit-neutral composition root shared by every EasyQC interface."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from core.code_executor import CodeExecutor
from core.configuration_service import ConfigurationService
from core.event_bus import EventBus
from core.journal_service import JournalService
from core.project_context_service import ProjectContextService
from core.project_service import ProjectService
from core.project_template_service import ProjectTemplateService
from core.rating_service import RatingService
from core.result_column_service import ResultColumnService
from core.session_state import SessionState
from core.table_service import TableService
from core.table_transform import TableTransformEngine
from core.template_service import TemplateService
from utils.logger import log_warning
from utils.record_text import english_text


@dataclass(frozen=True)
class AppServices:
    """One shared application-service graph with no GUI-toolkit dependency."""

    project_service: ProjectService
    rating_service: RatingService
    table_service: TableService
    code_executor: CodeExecutor
    table_transform: TableTransformEngine
    event_bus: EventBus
    session_state: SessionState
    configuration_service: ConfigurationService
    project_context_service: ProjectContextService
    template_service: TemplateService
    project_template_service: ProjectTemplateService
    journal_service: JournalService
    result_column_service: ResultColumnService


def build_app_services(registry_path: Path) -> AppServices:
    """Build the one service graph consumed by the CLI and Qt presentation.

    Input: the path of the project registry; templates and settings lie beside it.
    Output: one immutable :class:`AppServices` context.
    Side effects: the existing ``ProjectService`` may read the registry when it
    exists; this function does not create a GUI or write project data.
    Errors: dependency construction errors propagate to the launcher.
    """

    resolved_registry_path = Path(registry_path)
    event_bus = EventBus()
    template_service = TemplateService(resolved_registry_path.parent)
    failures = template_service.activate_custom_functions()
    for name, message in failures.items():
        log_warning(f"Custom function not loaded: {name or 'the whole library'}: {english_text(message)}")
    project_service = ProjectService(
        resolved_registry_path,
        event_bus=event_bus,
    )
    rating_service = RatingService(project_service)
    table_service = TableService()
    code_executor = CodeExecutor(
        shell_enabled=template_service.shell_enabled(),
    )
    journal_service = JournalService()
    configuration_service = ConfigurationService(
        project_service,
        table_service,
        journal=journal_service,
    )
    project_template_service = ProjectTemplateService(template_service)
    project_context_service = ProjectContextService(
        configuration_service,
        rating_service,
        code_executor,
        event_bus,
    )
    return AppServices(
        project_service=project_service,
        rating_service=rating_service,
        table_service=table_service,
        code_executor=code_executor,
        table_transform=TableTransformEngine(max_rows=5000, max_columns=200),
        event_bus=event_bus,
        session_state=SessionState(),
        configuration_service=configuration_service,
        project_context_service=project_context_service,
        template_service=template_service,
        project_template_service=project_template_service,
        journal_service=journal_service,
        result_column_service=ResultColumnService(project_context_service),
    )


__all__ = ["AppServices", "build_app_services"]
