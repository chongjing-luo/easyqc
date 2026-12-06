"""Toolkit-neutral interactive QC session and transaction boundary."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from core.code_executor import CodeExecutor, template_variable_names
from core.command_output import CommandOutputBatch, ViewerExecutionContext
from core.event_bus import Event, EventBus, EventType
from core.rating_identity import (
    RatingIdentityError,
    validate_easyqcid,
    validate_module_name,
    validate_rater,
)
from core.rating_service import (
    RatingRaterDirectoryIndex,
    RatingService,
)
from models.qcmodule import QCModule, ordered_command_groups
from models.rating import Rating


class QcSessionError(RuntimeError):
    """Raised when an interactive QC session cannot complete an action."""


class QcIdentityError(QcSessionError):
    """Raised when the subject sequence has unsafe identities."""


class QcReadOnlyError(QcSessionError):
    """Raised when a mutation is attempted in enforced watch mode."""


class QcEmptyValueError(QcSessionError):
    """The command uses list columns that are empty for the current entry."""

    def __init__(self, columns: tuple[str, ...]) -> None:
        self.columns = tuple(columns)
        super().__init__(
            f"这一条的列 {'、'.join(self.columns)} 为空，命令要用到它，没有启动查看器"
        )


def _is_empty_cell(value: Any) -> bool:
    """A list cell that would be written into a command as nan/None/<NA> or nothing."""

    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


@dataclass(frozen=True)
class ViewerPlan:
    rendered_template: str
    commands: dict[int, str]
    control: bool
    shell: bool = False
    # 多命令组模块逐命令的 Shell 标志；None = 全部使用 shell（旧单模板格式）。
    shells: dict[int, bool] | None = None


class QcWorkflowService:
    """Own one copied QC draft and coordinate existing Core services safely."""

    def __init__(
        self,
        module: QCModule | dict[str, Any],
        subjects: pd.DataFrame,
        *,
        rating_dir: str | Path | None,
        constants: Mapping[str, Any] | None = None,
        rating_service: RatingService | None = None,
        code_executor: CodeExecutor | Any | None = None,
        initial_easyqcid: str | None = None,
        event_bus: EventBus | None = None,
        event_context: Mapping[str, Any] | None = None,
        queue_summaries: Mapping[str, tuple[str, str]] | None = None,
        initial_read_only: bool = False,
        historical_rating_payload: Mapping[str, Any] | None = None,
    ) -> None:
        if not isinstance(subjects, pd.DataFrame):
            raise TypeError("QC subjects must be a pandas DataFrame")
        if not isinstance(initial_read_only, bool):
            raise TypeError("Initial read-only state must be a boolean")
        if historical_rating_payload is not None and not isinstance(
            historical_rating_payload,
            Mapping,
        ):
            raise TypeError("Historical rating payload must be a mapping")
        self._module_template = (
            module.to_legacy_dict() if isinstance(module, QCModule) else deepcopy(module)
        )
        self._source = subjects.copy(deep=True)
        self._subject_ids = self._validated_subject_ids(self._source)
        self._subject_index = {
            identity: index for index, identity in enumerate(self._subject_ids)
        }
        self._constants = dict(constants or {})
        self._rating_dir = Path(rating_dir) if rating_dir is not None else None
        self._rating_store = rating_service or RatingService
        self._code_executor = code_executor or CodeExecutor()
        self._event_bus = event_bus
        self._event_context = dict(event_context or {})
        self._queue_summaries = self._validated_queue_summaries(queue_summaries)
        self._initial_read_only = initial_read_only
        self._historical_rating_payload = (
            deepcopy(dict(historical_rating_payload))
            if historical_rating_payload is not None
            else None
        )
        self._session_read_only_reasons: list[str] = []
        self._case_read_only_reasons: list[str] = []
        self._dirty = False
        self._closed = False

        configured_module = QCModule.from_legacy_dict(deepcopy(self._module_template))
        try:
            validate_module_name(configured_module.name)
            if configured_module.rater not in (None, ""):
                validate_rater(configured_module.rater)
        except RatingIdentityError as exc:
            raise QcIdentityError(str(exc)) from exc
        rater = "" if configured_module.rater is None else configured_module.rater
        if configured_module.watch_mode:
            self._force_session_read_only("Module is configured for watch mode")
        if not rater:
            self._force_session_read_only("Rater is not configured")
        if self._historical_rating_payload is not None:
            historical = Rating.from_legacy_dict(
                deepcopy(self._historical_rating_payload)
            )
            if (
                historical.module_name != configured_module.name
                or historical.rater != rater
            ):
                raise QcIdentityError(
                    "Historical rating does not match the workflow module/rater"
                )
            if (
                len(self._subject_ids) != 1
                or historical.easyqcid != self._subject_ids[0]
            ):
                raise QcIdentityError(
                    "Historical rating workflow requires its one exact easyqcid"
                )
            self._force_session_read_only("Historical rating record")
        self._rating_file_index = (
            RatingRaterDirectoryIndex.build(
                self._rating_dir,
                module_name=configured_module.name,
                rater=rater,
            )
            if (
                self._historical_rating_payload is None
                and self._rating_dir is not None
                and rater
            )
            else None
        )
        if not self._subject_ids:
            raise QcIdentityError("QC requires at least one subject")
        if initial_easyqcid is None:
            self._current_index = 0
        else:
            initial = self._validated_easyqcid(initial_easyqcid)
            if initial not in self._subject_index:
                raise QcIdentityError(
                    f"Initial easyqcid is not in the QC table: {initial}"
                )
            self._current_index = self._subject_index[initial]
        self._working_module = configured_module
        self._load_current_rating()

    @staticmethod
    def _validated_easyqcid(value: Any) -> str:
        try:
            return validate_easyqcid(value)
        except RatingIdentityError as exc:
            raise QcIdentityError(str(exc)) from exc

    @classmethod
    def _validated_subject_ids(cls, source: pd.DataFrame) -> tuple[str, ...]:
        if "easyqcid" not in source.columns:
            raise QcIdentityError("QC subject table is missing easyqcid")
        identities = tuple(cls._validated_easyqcid(value) for value in source["easyqcid"])
        duplicates = sorted(
            identity for identity, count in Counter(identities).items() if count > 1
        )
        if duplicates:
            raise QcIdentityError(f"QC subject table contains duplicate easyqcid: {duplicates}")
        casefolded: dict[str, str] = {}
        case_collisions: set[tuple[str, str]] = set()
        for identity in identities:
            prior = casefolded.setdefault(identity.casefold(), identity)
            if prior != identity:
                case_collisions.add(tuple(sorted((prior, identity))))
        if case_collisions:
            raise QcIdentityError(
                "QC subject table contains case-only easyqcid collisions: "
                f"{sorted(case_collisions)}"
            )
        return identities

    def _validated_queue_summaries(
        self,
        summaries: Mapping[str, tuple[str, str]] | None,
    ) -> dict[str, tuple[str, str]]:
        if summaries is None:
            return {}
        if not isinstance(summaries, Mapping):
            raise TypeError("QC queue summaries must be a mapping")
        normalized: dict[str, tuple[str, str]] = {}
        for raw_identity, raw_summary in summaries.items():
            identity = self._validated_easyqcid(raw_identity)
            if identity not in self._subject_index:
                raise QcIdentityError(
                    f"QC queue summary contains an unknown easyqcid: {identity}"
                )
            if not isinstance(raw_summary, (tuple, list)) or len(raw_summary) != 2:
                raise TypeError("Each QC queue summary must contain score and tag text")
            normalized[identity] = (
                self._summary_text(raw_summary[0]),
                self._summary_text(raw_summary[1]),
            )
        return normalized

    @staticmethod
    def _summary_text(value: Any) -> str:
        return "" if value is None or pd.isna(value) else str(value).strip()

    @property
    def subject_ids(self) -> tuple[str, ...]:
        return self._subject_ids

    @property
    def current_index(self) -> int:
        return self._current_index

    @property
    def current_easyqcid(self) -> str:
        return self._subject_ids[self._current_index]

    @property
    def current_module(self) -> QCModule:
        return deepcopy(self._working_module)

    @property
    def initial_read_only(self) -> bool:
        """Return the presentation hint without weakening Core write guards."""

        return self._initial_read_only

    @property
    def watch_mode(self) -> bool:
        return bool(self._session_read_only_reasons or self._case_read_only_reasons)

    @property
    def read_only_reason(self) -> str:
        reasons = dict.fromkeys(
            (*self._session_read_only_reasons, *self._case_read_only_reasons)
        )
        return "; ".join(reasons)

    @property
    def dirty(self) -> bool:
        return self._dirty

    @staticmethod
    def _module_summary(module: QCModule) -> tuple[str, str]:
        scores = " / ".join(
            str(score.value).strip()
            for score in module.scores.values()
            if score.value is not None and str(score.value).strip()
        )
        tags = "、".join(
            str(tag.label).strip()
            for tag in module.tags.values()
            if tag.value and str(tag.label).strip()
        )
        return scores, tags

    def queue_summary(self, easyqcid: str) -> tuple[str, str]:
        """Return detached score/tag display text for one exact queue identity."""

        identity = self._validated_easyqcid(easyqcid)
        if identity not in self._subject_index:
            raise QcIdentityError(f"Unknown QC easyqcid: {identity}")
        if identity == self.current_easyqcid:
            return self._module_summary(self._working_module)
        return self._queue_summaries.get(identity, ("", ""))

    def _force_session_read_only(self, reason: str) -> None:
        if reason not in self._session_read_only_reasons:
            self._session_read_only_reasons.append(reason)

    def _require_writable(self) -> None:
        self._require_active()
        if self.watch_mode:
            raise QcReadOnlyError(f"QC session is read-only: {self.read_only_reason}")

    def _require_active(self) -> None:
        if self._closed:
            raise QcSessionError("QC session is closed")

    def _fresh_working_module(self) -> QCModule:
        module = QCModule.from_legacy_dict(deepcopy(self._module_template))
        module.easyqcid = self.current_easyqcid
        module.time = None
        module.notes = None
        module.code_exe = None
        for score in module.scores.values():
            score.value = None
        for tag in module.tags.values():
            tag.value = False
        return module

    def _load_current_rating(self) -> None:
        module = self._fresh_working_module()
        case_reasons: list[str] = []
        rater = "" if module.rater is None else module.rater
        historical_payload = self._historical_rating_payload
        if historical_payload is not None:
            files = []
            rating_payload = deepcopy(historical_payload)
        elif not rater or self._rating_dir is None:
            files = []
            rating_payload = None
        else:
            if self._rating_file_index is not None:
                files = self._rating_file_index.find(self.current_easyqcid)
            else:
                files = self._rating_store.find_rating_files_in_rater_dir(
                self._rating_dir,
                module.name,
                self.current_easyqcid,
                rater,
            )
            rating_payload = None

        if files:
            if len(files) > 1:
                case_reasons.append(
                    f"Multiple rating files exist for {self.current_easyqcid}"
                )
            rating_payload = self._rating_store.load_rating_payload(files[0])
            issues = self._compatibility_issues(rating_payload, module)
            if issues:
                case_reasons.append(
                    "Rating schema differs from the current module: "
                    + ", ".join(issues)
                )
        if rating_payload is not None:
            Rating.from_legacy_dict(rating_payload).apply_to_module(module)

        self._working_module = module
        self._case_read_only_reasons = case_reasons
        self._dirty = False

    def _compatibility_issues(
        self,
        rating_payload: dict[str, Any],
        module: QCModule,
    ) -> list[str]:
        issues: list[str] = []
        saved_scores = rating_payload.get("scores", {}) or {}
        if saved_scores.keys() != module.scores.keys():
            issues.append("score keys")
        for key, score in module.scores.items():
            saved = saved_scores.get(key)
            if not isinstance(saved, dict):
                issues.append(f"score {key} missing")
                continue
            current_values = tuple(score.allowed_values)
            saved_raw = saved.get("num_", "")
            saved_values = tuple(
                str(value).strip()
                for value in (saved_raw if isinstance(saved_raw, list) else str(saved_raw).split(","))
                if str(value).strip()
            )
            if current_values != saved_values or saved.get("label") != score.label:
                issues.append(f"score {key} schema")
        saved_tags = rating_payload.get("tags", {}) or {}
        if saved_tags.keys() != module.tags.keys():
            issues.append("tag keys")
        for key, tag in module.tags.items():
            saved = saved_tags.get(key)
            if not isinstance(saved, dict) or saved.get("label") != tag.label:
                issues.append(f"tag {key} schema")
        return issues

    def set_score(self, key: str, value: str | None) -> None:
        self._require_writable()
        if key not in self._working_module.scores:
            raise QcSessionError(f"Unknown score key: {key}")
        score = self._working_module.scores[key]
        if value is not None and str(value) not in score.allowed_values:
            raise QcSessionError(
                f"Invalid value for {score.label}: {value!r}; allowed={score.allowed_values}"
            )
        normalized = None if value is None else str(value)
        if score.value != normalized:
            score.value = normalized
            self._dirty = True

    def set_tag(self, key: str, value: bool) -> None:
        self._require_writable()
        if key not in self._working_module.tags:
            raise QcSessionError(f"Unknown tag key: {key}")
        normalized = bool(value)
        if self._working_module.tags[key].value != normalized:
            self._working_module.tags[key].value = normalized
            self._dirty = True

    def set_notes(self, notes: str) -> None:
        self._require_writable()
        normalized = str(notes)
        if (self._working_module.notes or "") != normalized:
            self._working_module.notes = normalized
            self._dirty = True

    def viewer_plan(self) -> ViewerPlan:
        uses_groups = bool(self._working_module.commands)
        groups = (
            ordered_command_groups(self._working_module.commands)
            if uses_groups
            else []
        )
        if uses_groups:
            if not any((group.code or "").strip() for group in groups):
                raise QcSessionError("The QC module has no viewer command template")
        else:
            template = (self._working_module.code or "").strip()
            if not template:
                raise QcSessionError("The QC module has no viewer command template")
        row = self._source.iloc[self._current_index]
        if row["easyqcid"] != self.current_easyqcid:
            raise QcIdentityError("Current easyqcid no longer resolves to its stable source row")
        collisions = sorted(
            set(map(str, row.index)) & set(map(str, self._constants))
        )
        if collisions:
            raise QcSessionError(
                "Viewer variables conflict between project constants and "
                f"list columns: {collisions}"
            )
        row_values = row.to_dict()
        used_templates = (
            [group.code or "" for group in groups] if uses_groups else [template]
        )
        used_names = set().union(
            *(template_variable_names(text) for text in used_templates)
        )
        empty = tuple(
            str(name)
            for name in row.index
            if str(name) in used_names and _is_empty_cell(row_values[name])
        )
        if empty:
            raise QcEmptyValueError(empty)
        variables = {**row_values, **self._constants}
        shells: dict[int, bool] | None = None
        if uses_groups:
            rendered_parts: list[str] = []
            commands: dict[int, str] = {}
            shells = {}
            for group in groups:
                code = (group.code or "").strip()
                if not code:
                    continue
                part_text, part_commands = self._code_executor.render_command_plan(
                    code, variables
                )
                for key, command in part_commands.items():
                    index = len(commands)
                    commands[index] = command
                    shells[index] = group.interper == "shell"
                rendered_parts.append(part_text)
            rendered = ";|".join(rendered_parts)
        else:
            rendered, commands = self._code_executor.render_command_plan(template, variables)
        if not commands:
            raise QcSessionError("Viewer template produced no commands")
        invalid_command_indices = [
            key
            for key in commands
            if (
                not isinstance(key, int)
                or isinstance(key, bool)
                or key < 0
            )
        ]
        if invalid_command_indices:
            raise QcSessionError(
                "Viewer template produced invalid command indices: "
                f"{invalid_command_indices!r}"
            )
        self._working_module.code_exe = {str(key): command for key, command in commands.items()}
        return ViewerPlan(
            rendered_template=rendered,
            commands=dict(commands),
            control=bool(self._module_template.get("control")),
            shell=self._working_module.interper == "shell",
            shells=shells,
        )

    def launch_viewer(self) -> list[Any]:
        self._require_active()
        previous_code_exe = deepcopy(self._working_module.code_exe)
        plan = self.viewer_plan()
        rater = (
            "" if self._working_module.rater is None else self._working_module.rater
        )
        output_contexts = {
            command_key: ViewerExecutionContext(
                module_name=self._working_module.name,
                rater=rater,
                easyqcid=self.current_easyqcid,
                command_index=command_key,
            )
            for command_key in plan.commands
        }
        try:
            return list(
                self._code_executor.start_commands(
                    plan.commands,
                    control=plan.control,
                    output_contexts=output_contexts,
                    shell=plan.shell,
                    shells=plan.shells,
                )
            )
        except Exception:
            self._working_module.code_exe = previous_code_exe
            self._code_executor.close_current_processes()
            raise

    def command_output_since(self, after_sequence: int) -> CommandOutputBatch:
        """Return one immutable executor-owned output snapshot."""

        self._require_active()
        return self._code_executor.command_output_since(after_sequence)

    def save(self) -> Path:
        self._require_writable()
        if self._rating_dir is None:
            raise QcSessionError("Rating directory is not configured")
        rater = (
            ""
            if self._working_module.rater is None
            else self._working_module.rater
        )
        if not rater:
            raise QcReadOnlyError("QC session is read-only: rater is not configured")
        previous_time = self._working_module.time
        self._working_module.time = datetime.now()
        rating = Rating.from_module(self._working_module)
        try:
            path = self._rating_store.save_rating_to_rater_dir(
                self._rating_dir,
                rating,
                self._module_template,
                directory_index=self._rating_file_index,
            )
        except Exception:
            self._working_module.time = previous_time
            raise
        self._queue_summaries[self.current_easyqcid] = self._module_summary(
            self._working_module
        )
        self._dirty = False
        if self._event_bus is not None:
            data = {
                **self._event_context,
                "module_name": self._working_module.name,
                "rater": rater,
                "easyqcid": self.current_easyqcid,
                "path": str(path),
            }
            self._event_bus.emit(
                Event(type=EventType.RATING_SAVED, source="QcWorkflowService", data=data)
            )
        return path

    def save_and_move(self, delta: int) -> Path:
        path = self.save()
        self.move(delta)
        return path

    def move(self, delta: int, *, discard_changes: bool = False) -> bool:
        target = self._current_index + int(delta)
        if target < 0 or target >= len(self._subject_ids):
            return False
        return self.navigate_to(target, discard_changes=discard_changes)

    def navigate_to(
        self,
        target: int | str,
        *,
        discard_changes: bool = False,
    ) -> bool:
        self._require_active()
        if isinstance(target, str):
            identity = self._validated_easyqcid(target)
            if identity not in self._subject_index:
                raise QcIdentityError(f"Unknown QC easyqcid: {identity}")
            target_index = self._subject_index[identity]
        else:
            target_index = int(target)
            if target_index < 0 or target_index >= len(self._subject_ids):
                raise QcIdentityError(f"QC subject index is outside the session: {target_index}")
        if target_index == self._current_index:
            return False
        if self._dirty and not discard_changes:
            raise QcSessionError("Cannot navigate with unsaved QC draft")

        previous_index = self._current_index
        previous_module = self._working_module
        previous_dirty = self._dirty
        previous_case_reasons = self._case_read_only_reasons
        # Closing managed viewers on case switch is the module-level launch
        # policy behind the "close viewers before relaunching" checkbox.
        # With control disabled the previous viewers stay open so consecutive
        # cases can be compared side by side; they remain tracked and are
        # closed when the workflow closes.
        if bool(self._module_template.get("control")):
            self._code_executor.close_current_processes()
        self._current_index = target_index
        try:
            self._load_current_rating()
        except Exception:
            self._current_index = previous_index
            self._working_module = previous_module
            self._dirty = previous_dirty
            self._case_read_only_reasons = previous_case_reasons
            raise
        return True

    def discard_changes(self) -> bool:
        """Reload the current persisted state without changing case identity."""

        self._require_active()
        if not self._dirty:
            return False
        self._load_current_rating()
        return True

    def close(self) -> None:
        if self._closed:
            return
        self._code_executor.close_current_processes()
        self._closed = True


__all__ = [
    "QcEmptyValueError",
    "QcIdentityError",
    "QcReadOnlyError",
    "QcSessionError",
    "QcWorkflowService",
    "ViewerPlan",
]
