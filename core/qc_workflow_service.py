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
from core.rating_history import VisitLog, read_history
from core.rating_identity import (
    RatingIdentity,
    RatingIdentityError,
    build_rating_filename,
    rating_path_fits,
    validate_easyqcid,
    validate_module_name,
    validate_rater,
)
from core.rating_service import (
    RatingRaterDirectoryIndex,
    RatingService,
    SeenRating,
)
from models.qcmodule import (
    QCModule,
    module_software,
    ordered_command_groups,
    software_from_list,
    software_to_list,
    unique_software,
)
from models.rating import Rating
from utils import __version__
from utils.logger import log_warning


# Joins the checked tag labels of a queue item (as stored labels, not
# translated) in ``queue_summary``.
QUEUE_TAG_SEPARATOR = "、"
PATH_TOO_LONG_REASON = "Rating file path is too long"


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


def is_empty_cell(value: Any) -> bool:
    """A list cell that would be written into a command as nan/None/<NA> or nothing."""

    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


_is_empty_cell = is_empty_cell


@dataclass(frozen=True)
class ViewerPlan:
    rendered_template: str
    commands: dict[int, str]
    control: bool
    shell: bool = False
    # 多命令组模块逐命令的 Shell 标志；None = 全部使用 shell（旧单模板格式）。
    shells: dict[int, bool] | None = None


@dataclass(frozen=True)
class RenderedViewerCommands:
    """The commands one entry's viewer would run, before anything starts."""

    rendered_template: str
    commands: dict[int, str]
    # Per-command Shell flags for command-group modules; None for the legacy
    # single-template format, whose mode is the module's ``interper``.
    shells: dict[int, bool] | None


def require_viewer_template(module: QCModule) -> None:
    """Raise when the module has no command to run."""

    if module.commands:
        if not any(
            (group.code or "").strip()
            for group in ordered_command_groups(module.commands)
        ):
            raise QcSessionError("质控模块没有查看器命令")
    elif not (module.code or "").strip():
        raise QcSessionError("质控模块没有查看器命令")


def _judgement(module: QCModule) -> tuple:
    """What the rater decided: scores and tags, not the note."""

    return (
        tuple((key, score.value) for key, score in module.scores.items()),
        tuple((key, bool(tag.value)) for key, tag in module.tags.items()),
    )


def _without_software(module: Mapping[str, Any]) -> dict[str, Any]:
    """The module as stored with a rating.

    The software used is in the rating's ``viewer_record``. The module's
    present choice may be a later one, so it is not stored beside it.
    """

    payload = {key: value for key, value in module.items() if key != "software"}
    if isinstance(payload.get("commands"), Mapping):
        payload["commands"] = {
            key: {name: value for name, value in group.items() if name != "software"}
            for key, group in payload["commands"].items()
        }
    return payload


def render_viewer_commands(
    module: QCModule,
    row_values: Mapping[str, Any],
    constants: Mapping[str, Any],
    *,
    code_executor: CodeExecutor | Any,
) -> RenderedViewerCommands:
    """Expand one module's commands for one list entry.

    The single rendering path for both a QC session and the command
    debugger, so what the debugger shows is what QC runs: list columns and
    project constants are the variables, a name present in both is an
    error, and a used column that is empty for this entry stops the launch.
    List values are escaped where they land in the command
    (:mod:`core.command_values`).
    Nothing is started and nothing is written.
    """

    require_viewer_template(module)
    uses_groups = bool(module.commands)
    groups = ordered_command_groups(module.commands) if uses_groups else []
    template = "" if uses_groups else (module.code or "").strip()
    collisions = sorted(set(map(str, row_values)) & set(map(str, constants)))
    if collisions:
        raise QcSessionError(
            f"常量与名单中的列重名，命令不知道用哪一个: {collisions}"
        )
    used_templates = (
        [group.code or "" for group in groups] if uses_groups else [template]
    )
    used_names = set().union(
        *(template_variable_names(text) for text in used_templates)
    )
    empty = tuple(
        str(name)
        for name, value in row_values.items()
        if str(name) in used_names and _is_empty_cell(value)
    )
    if empty:
        raise QcEmptyValueError(empty)
    variables = {**row_values, **constants}
    # Cells of the list are data: they are escaped, constants are not.
    columns = frozenset(map(str, row_values))
    shells: dict[int, bool] | None = None
    if uses_groups:
        rendered_parts: list[str] = []
        commands: dict[int, str] = {}
        shells = {}
        for group in groups:
            code = (group.code or "").strip()
            if not code:
                continue
            part_text, part_commands = code_executor.render_command_plan(
                code, variables, data=columns, shell=group.interper == "shell",
            )
            for command in part_commands.values():
                index = len(commands)
                commands[index] = command
                shells[index] = group.interper == "shell"
            rendered_parts.append(part_text)
        rendered = ";|".join(rendered_parts)
    else:
        rendered, commands = code_executor.render_command_plan(
            template, variables, data=columns, shell=module.interper == "shell",
        )
    if not commands:
        raise QcSessionError("查看器命令是空的")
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
    return RenderedViewerCommands(rendered, dict(commands), shells)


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
        queue_summaries: Mapping[str, tuple[Any, ...]] | None = None,
        initial_read_only: bool = False,
        historical_rating_payload: Mapping[str, Any] | None = None,
        association_columns: tuple[str, ...] = (),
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
        # Columns "结果关联" brought along (``ProjectContextSnapshot.module_table``)
        # are read like list columns; they are the only ones
        # ``refresh_association_values`` updates.
        self._association_columns = self._validated_association_columns(
            self._source,
            association_columns,
        )
        self._subject_index = {
            identity: index for index, identity in enumerate(self._subject_ids)
        }
        self._constants = dict(constants or {})
        self._rating_dir = Path(rating_dir) if rating_dir is not None else None
        self._rating_store = rating_service or RatingService
        self._code_executor = code_executor or CodeExecutor()
        self._event_bus = event_bus
        self._event_context = dict(event_context or {})
        self._queue_summaries, self._queue_tag_flags = (
            self._validated_queue_summaries(queue_summaries)
        )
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
        # How the current item was looked at in this session, and the same for
        # its saved rating (see ``save``).
        self._viewer_record: dict[str, Any] | None = None
        self._viewer_processes: dict[str, Any] = {}
        self._seen_rating: SeenRating | None = None
        self._saved_judgement: tuple | None = None
        self._saved_evidence: tuple | None = None
        # What the item showed when it was read or saved last; edits that end
        # up there again are no unsaved changes.
        self._clean_state: tuple = ()
        self._records_visits = False
        self._visits = VisitLog(self._store_visits)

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
            raise QcIdentityError("质控名单里没有条目")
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
            raise QcIdentityError("质控名单没有 easyqcid 列")
        identities = tuple(cls._validated_easyqcid(value) for value in source["easyqcid"])
        duplicates = sorted(
            identity for identity, count in Counter(identities).items() if count > 1
        )
        if duplicates:
            raise QcIdentityError(f"质控名单有重复的 easyqcid: {duplicates}")
        casefolded: dict[str, str] = {}
        case_collisions: set[tuple[str, str]] = set()
        for identity in identities:
            prior = casefolded.setdefault(identity.casefold(), identity)
            if prior != identity:
                case_collisions.add(tuple(sorted((prior, identity))))
        if case_collisions:
            raise QcIdentityError(
                f"质控名单有只差大小写的 easyqcid: {sorted(case_collisions)}"
            )
        return identities

    @staticmethod
    def _validated_association_columns(
        source: pd.DataFrame,
        columns: tuple[str, ...],
    ) -> tuple[str, ...]:
        if any(not isinstance(name, str) for name in columns):
            raise TypeError("association columns must be strings")
        missing = sorted(set(columns) - set(map(str, source.columns)))
        if missing:
            raise QcSessionError(
                f"QC subject table is missing association columns: {missing}"
            )
        return tuple(columns)

    def _validated_queue_summaries(
        self,
        summaries: Mapping[str, tuple[Any, ...]] | None,
    ) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[bool, ...]]]:
        """Return (score/tag text, per-tag states) per queue identity.

        Each summary is ``(score text, tag text)`` or ``(score text, tag
        text, tag states)``; the states are one bool per module tag, in the
        module's tag order. Without states they are read back from the tag
        text.
        """

        if summaries is None:
            return {}, {}
        if not isinstance(summaries, Mapping):
            raise TypeError("QC queue summaries must be a mapping")
        tag_count = len(self._module_template.get("tags") or {})
        normalized: dict[str, tuple[str, str]] = {}
        flags: dict[str, tuple[bool, ...]] = {}
        for raw_identity, raw_summary in summaries.items():
            identity = self._validated_easyqcid(raw_identity)
            if identity not in self._subject_index:
                raise QcIdentityError(
                    f"QC queue summary contains an unknown easyqcid: {identity}"
                )
            if not isinstance(raw_summary, (tuple, list)) or len(raw_summary) not in (2, 3):
                raise TypeError("Each QC queue summary must contain score and tag text")
            normalized[identity] = (
                self._summary_text(raw_summary[0]),
                self._summary_text(raw_summary[1]),
            )
            if len(raw_summary) == 3:
                states = raw_summary[2]
                if (
                    not isinstance(states, (tuple, list))
                    or len(states) != tag_count
                    or any(type(state) is not bool for state in states)
                ):
                    raise TypeError(
                        "QC queue tag states must be one bool per module tag"
                    )
                flags[identity] = tuple(states)
            else:
                flags[identity] = self._tag_flags_from_text(normalized[identity][1])
        return normalized, flags

    def _tag_flags_from_text(self, text: str) -> tuple[bool, ...]:
        """Read per-tag states back from checked labels joined in tag order."""

        labels = [
            str((tag or {}).get("label") or "").strip()
            for tag in (self._module_template.get("tags") or {}).values()
        ]
        remaining = str(text)
        states = []
        for label in labels:
            matched = bool(label) and (
                remaining == label
                or remaining.startswith(label + QUEUE_TAG_SEPARATOR)
            )
            states.append(matched)
            if matched:
                remaining = remaining[len(label) + len(QUEUE_TAG_SEPARATOR):]
        return tuple(states)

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
    def has_viewer_command(self) -> bool:
        """Whether the module defines a viewer command to run for each item.

        Modules without one (rating-only, e.g. a new project's ``example``)
        are valid; QC start and navigation then open no viewer.
        """

        if self._working_module.commands:
            return any(
                (group.code or "").strip()
                for group in ordered_command_groups(self._working_module.commands)
            )
        return bool((self._working_module.code or "").strip())

    @property
    def read_only_reasons(self) -> tuple[str, ...]:
        """Distinct reasons this session/item is read-only, session first."""

        return tuple(
            dict.fromkeys(
                (*self._session_read_only_reasons, *self._case_read_only_reasons)
            )
        )

    @property
    def read_only_reason(self) -> str:
        return "; ".join(self.read_only_reasons)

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
        tags = QUEUE_TAG_SEPARATOR.join(
            str(tag.label).strip()
            for tag in module.tags.values()
            if tag.value and str(tag.label).strip()
        )
        return scores, tags

    def queue_tag_flags(self, easyqcid: str) -> tuple[bool, ...]:
        """Whether each module tag is checked for one queue identity.

        One bool per tag, in the module's tag order; the current item uses
        the live draft, like :meth:`queue_summary`.
        """

        identity = self._validated_easyqcid(easyqcid)
        if identity not in self._subject_index:
            raise QcIdentityError(f"Unknown QC easyqcid: {identity}")
        if identity == self.current_easyqcid:
            return tuple(bool(tag.value) for tag in self._working_module.tags.values())
        flags = self._queue_tag_flags.get(identity)
        if flags is None:
            return (False,) * len(self._module_template.get("tags") or {})
        return flags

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
            raise QcReadOnlyError(f"质控窗口是只读的: {self.read_only_reason}")

    def _require_active(self) -> None:
        if self._closed:
            raise QcSessionError("质控窗口已关闭")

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
        seen = None
        if historical_payload is not None:
            files = []
            rating_payload = deepcopy(historical_payload)
        elif not rater or self._rating_dir is None:
            files = []
            rating_payload = None
        else:
            # Before the file is read: a change in between counts as unseen.
            seen = SeenRating.of(self._rating_path())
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
        self._viewer_record = None
        self._viewer_processes = {}
        self._saved_judgement = self._saved_evidence = None
        if rating_payload is not None:
            saved = Rating.from_legacy_dict(rating_payload)
            saved.apply_to_module(module)
            self._saved_judgement = _judgement(module)
            self._saved_evidence = (
                saved.code_exe, saved.viewer_record, saved.easyqc_version,
            )
            self._viewer_record = saved.viewer_record

        self._working_module = module
        self._seen_rating = seen
        self._case_read_only_reasons = case_reasons
        self._dirty = False
        self._clean_state = self._edited_state()
        if (
            rating_payload is None and seen is not None
            and not rating_path_fits(self._rating_path())
        ):
            # Said now, not after the item has been rated.
            case_reasons.append(PATH_TOO_LONG_REASON)
        if rating_payload is not None:
            self._note_queue_status(self.current_easyqcid, module)

    def _edited_state(self) -> tuple:
        return _judgement(self._working_module), self._working_module.notes or ""

    def _note_edit(self) -> None:
        self._dirty = self._edited_state() != self._clean_state

    def _rating_path(self, easyqcid: str | None = None) -> Path:
        """Where the rating of one item (the current one) is kept."""

        assert self._rating_dir is not None
        return self._rating_dir / build_rating_filename(
            RatingIdentity(
                self._module_template["name"],
                self._module_template["rater"],
                easyqcid or self.current_easyqcid,
            )
        )

    def _note_queue_status(self, identity: str, module: QCModule) -> None:
        self._queue_summaries[identity] = self._module_summary(module)
        self._queue_tag_flags[identity] = tuple(
            bool(tag.value) for tag in module.tags.values()
        )

    # ---------------------------------------------------- history of the ratings
    def record_visits(self, enabled: bool) -> None:
        """Whether opening and leaving an item is noted in its rating file.

        Off until the QC window turns it on: a session that only runs a
        command is no visit. The window turns it off while it is read-only;
        nothing is written then.
        """

        self._require_active()
        self._visits.leave()
        self._records_visits = bool(enabled)
        self._enter_item()

    def _enter_item(self) -> None:
        if self._records_visits and not self.watch_mode:
            self._visits.enter(self.current_easyqcid)

    def _store_visits(self, easyqcid: str, visits: list[dict[str, Any]]) -> bool:
        if self._rating_dir is None:
            return False
        return self._rating_store.add_visits(
            self._rating_path(easyqcid),
            RatingIdentity(
                self._module_template["name"], self._module_template["rater"], easyqcid
            ),
            visits,
        )

    @property
    def visit_problem(self) -> str:
        """Why times of entering and leaving are not in the files yet, or ""."""

        return self._visits.problem

    def rating_history(self, easyqcid: str) -> list[Any]:
        """The history in one item's rating file as it is now; empty without one."""

        identity = self._validated_easyqcid(easyqcid)
        if self._rating_dir is None or not self._module_template.get("rater"):
            return []
        return read_history(self._rating_path(identity))

    # ---------------------------------------- other windows on the same ratings
    def holds_rating(self, path: str | Path) -> bool:
        """Whether this session rates the folder that ``path`` is in."""

        return (
            self._rating_file_index is not None
            and self._rating_dir == Path(path).parent
        )

    def rating_saved_elsewhere(self, easyqcid: str) -> bool:
        """Take over a rating that another window saved, if nothing is lost.

        Its queue status is updated. The current item is read again unless it
        has unsaved changes: those stay, and saving them then asks. True when
        the current item was read again.
        """

        if self._closed or easyqcid not in self._subject_index:
            return False
        if easyqcid == self.current_easyqcid:
            if self._dirty or self._seen_rating == SeenRating.of(self._rating_path()):
                return False
            self.reload_current()
            return True
        stored = self._stored_module(easyqcid)
        if stored is not None:
            self._note_queue_status(easyqcid, stored)
        return False

    def reload_current(self) -> None:
        """Show what is stored for the current item; unsaved changes are dropped.

        Viewers that this window has opened for the item stay on its record.
        """

        self._require_active()
        opened = (self._working_module.code_exe, self._viewer_record, self._viewer_processes)
        self._load_current_rating()
        if opened[2]:
            self._working_module.code_exe, self._viewer_record, self._viewer_processes = opened

    def stored_summary(self) -> tuple[str, str, str, datetime | None] | None:
        """(scores, tags, notes, time) stored for the current item, if any."""

        stored = self._stored_module(self.current_easyqcid)
        if stored is None:
            return None
        return (*self._module_summary(stored), stored.notes or "", stored.time)

    def _stored_module(self, easyqcid: str) -> QCModule | None:
        if self._rating_file_index is None:
            return None
        files = self._rating_file_index.find(easyqcid)
        if len(files) != 1:
            return None
        module = self._fresh_working_module()
        saved = Rating.from_legacy_dict(self._rating_store.load_rating_payload(files[0]))
        saved.apply_to_module(module)
        return module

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
                f"{score.label} 不能取 {value!r}，可以取: {score.allowed_values}"
            )
        normalized = None if value is None else str(value)
        if score.value != normalized:
            score.value = normalized
            self._note_edit()

    def set_tag(self, key: str, value: bool) -> None:
        self._require_writable()
        if key not in self._working_module.tags:
            raise QcSessionError(f"Unknown tag key: {key}")
        normalized = bool(value)
        if self._working_module.tags[key].value != normalized:
            self._working_module.tags[key].value = normalized
            self._note_edit()

    def set_notes(self, notes: str) -> None:
        self._require_writable()
        normalized = str(notes)
        if (self._working_module.notes or "") != normalized:
            self._working_module.notes = normalized
            self._note_edit()

    def viewer_plan(self) -> ViewerPlan:
        require_viewer_template(self._working_module)
        row = self._source.iloc[self._current_index]
        if row["easyqcid"] != self.current_easyqcid:
            raise QcIdentityError("Current easyqcid no longer resolves to its stable source row")
        rendered = render_viewer_commands(
            self._working_module,
            row.to_dict(),
            self._constants,
            code_executor=self._code_executor,
        )
        self._working_module.code_exe = {
            str(key): command for key, command in rendered.commands.items()
        }
        return ViewerPlan(
            rendered_template=rendered.rendered_template,
            commands=dict(rendered.commands),
            control=bool(self._module_template.get("control")),
            shell=self._working_module.interper == "shell",
            shells=rendered.shells,
        )

    def launch_viewer(self, *, wait_for_startup: bool = True) -> list[Any]:
        """Start the current item's viewer commands.

        ``wait_for_startup=False`` returns once the commands are started; a
        command that then fails at once is reported by
        :meth:`check_viewer_startup` (the QC window calls it after the
        startup window), so moving to the next item is not held up.
        """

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
        deferred = {}
        if not wait_for_startup and isinstance(self._code_executor, CodeExecutor):
            deferred["defer_startup_check"] = True
        try:
            processes = list(
                self._code_executor.start_commands(
                    plan.commands,
                    control=plan.control,
                    output_contexts=output_contexts,
                    shell=plan.shell,
                    shells=plan.shells,
                    **deferred,
                )
            )
        except Exception:
            self._working_module.code_exe = previous_code_exe
            self._code_executor.close_current_processes()
            raise
        self._record_viewer(plan.commands, processes, self._working_module)
        return processes

    def _record_viewer(
        self,
        commands: Mapping[Any, str],
        processes: list[Any],
        module: QCModule,
        *,
        debugger: bool = False,
        beside: bool = False,
    ) -> None:
        """Note what the current item is being looked at with.

        ``beside``: the viewers opened before stay open (the module does not
        close them), so the new commands are added to theirs.
        """

        executed: dict[str, str] = {}
        software = module_software(module)
        failed: dict[str, int] = {}
        if beside and self._viewer_processes:
            self._note_failed_starts()
            record = self._viewer_record or {}
            executed = dict(self._working_module.code_exe or {})
            software = unique_software(
                (*software_from_list(record.get("software")), *software)
            )
            failed = dict(record.get("failed", {}))
        else:
            self._viewer_processes = {}
        for position, command in enumerate(commands.values()):
            key = str(len(executed))
            executed[key] = command
            if position < len(processes):
                self._viewer_processes[key] = processes[position]
        record = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        if software:
            record["software"] = software_to_list(software)
        if debugger:
            record["from_debugger"] = True
        if failed:
            record["failed"] = failed
        self._working_module.code_exe = executed
        self._viewer_record = record

    def _note_failed_starts(self) -> None:
        """Mark commands of the record that ended with an error at the start."""

        for key, process in self._viewer_processes.items():
            poll = getattr(process, "poll", None)
            returncode = poll() if callable(poll) else None
            if returncode and self._viewer_record is not None:
                self._viewer_record.setdefault("failed", {})[key] = int(returncode)

    def check_viewer_startup(self) -> tuple[str, ...]:
        """Report commands started without waiting that failed at once.

        Returns one error message per failed command (none when all
        started); their output is in this session's command output.
        """

        confirm = getattr(self._code_executor, "confirm_pending_startup", None)
        if confirm is None or self._closed:
            return ()
        messages = tuple(confirm())
        if messages:
            self._note_failed_starts()
        return messages

    @property
    def viewer_startup_pending(self) -> bool:
        return bool(getattr(self._code_executor, "startup_check_pending", False))

    def relaunch_viewer(self, *, wait_for_startup: bool = True) -> list[Any]:
        """Run the current item's viewer again (double-click on the current item).

        Follows the same policy as moving to another item: with the module's
        ``control`` switch on, viewers this session started are closed first;
        with it off they stay open.
        """

        self._require_active()
        if bool(self._module_template.get("control")):
            self._code_executor.close_current_processes()
        return self.launch_viewer(wait_for_startup=wait_for_startup)

    def debug_variables(self) -> tuple[pd.DataFrame, dict[str, Any]]:
        """This session's queue rows (in queue order) and project constants.

        What the command debugger lists and fills in when it is opened from
        this QC window. Copies: the session's own data cannot be changed.
        """

        self._require_active()
        return self._source.copy(deep=True), dict(self._constants)

    def debug_launch(
        self, easyqcid: str, module: QCModule, *, wait_for_startup: bool = True
    ) -> list[Any]:
        """Run ``module``'s viewer commands for one queue entry (debugger).

        The entry need not be the current one and the session does not move.
        Like moving to an entry, the module's ``control`` switch decides
        whether the viewers this session started are closed first; the
        commands come from ``module`` (the debugger's possibly unsaved
        edit), the variables from this session's row and constants.
        ``wait_for_startup=False`` is as in :meth:`launch_viewer`: the call
        returns once the commands are started and a command that fails at
        once is reported by :meth:`check_viewer_startup`.
        """

        self._require_active()
        if not isinstance(module, QCModule):
            raise TypeError("debug_launch requires QCModule")
        position = self._subject_index.get(str(easyqcid))
        if position is None:
            raise QcIdentityError(f"这一条不在质控队列里: {easyqcid}")
        row = self._source.iloc[position]
        rendered = render_viewer_commands(
            module,
            row.to_dict(),
            self._constants,
            code_executor=self._code_executor,
        )
        # With control on, start_commands closes this session's viewers first.
        control = bool(self._module_template.get("control"))
        rater = "" if self._working_module.rater is None else self._working_module.rater
        deferred = (
            {"defer_startup_check": True}
            if not wait_for_startup and isinstance(self._code_executor, CodeExecutor)
            else {}
        )
        processes = list(
            self._code_executor.start_commands(
                rendered.commands,
                control=control,
                output_contexts={
                    key: ViewerExecutionContext(
                        module_name=self._working_module.name,
                        rater=rater,
                        easyqcid=str(easyqcid),
                        command_index=key,
                    )
                    for key in rendered.commands
                },
                shell=module.interper == "shell",
                shells=rendered.shells,
                **deferred,
            )
        )
        if str(easyqcid) == self.current_easyqcid:
            self._record_viewer(
                rendered.commands, processes, module, debugger=True, beside=not control,
            )
        return processes

    def close_viewers(self) -> None:
        """Close the viewers this session started (debugger "Stop")."""

        self._require_active()
        self._viewer_processes = {}  # what they return now is no failed start
        self._code_executor.close_current_processes()

    def replace_viewer_commands(self, module: QCModule) -> None:
        """Use ``module``'s saved commands from the next viewer launch on.

        Called after the commands were saved to the module configuration
        while this window was open. Only the commands and their execution
        mode change; scores, tags, the draft and open viewers stay.
        """

        self._require_active()
        if not isinstance(module, QCModule):
            raise TypeError("replace_viewer_commands requires QCModule")
        payload = module.to_legacy_dict()
        for key in ("commands", "code", "interper", "software"):
            if key in payload:
                self._module_template[key] = deepcopy(payload[key])
            else:
                self._module_template.pop(key, None)
        self._working_module.commands = deepcopy(module.commands)
        self._working_module.code = module.code
        self._working_module.interper = module.interper
        self._working_module.software = module.software

    def refresh_association_values(self, values: pd.DataFrame) -> None:
        """Update this session's associated columns from a newer snapshot.

        ``values`` is the new snapshot's ``association_values``: its associated
        columns keyed by ``easyqcid``. Each queue row takes its entry's new
        value. The queue, the current entry, the draft and open viewers do not
        change. A column the project no longer has stays, emptied, so a command
        that still uses it stops with the usual empty-column message; a column
        the project gained is filled in.
        """

        self._require_active()
        if (
            not isinstance(values, pd.DataFrame)
            or values.index.name != "easyqcid"
            or values.columns.has_duplicates
        ):
            raise TypeError("associated values must be a DataFrame keyed by easyqcid")
        for column in dict.fromkeys(
            (*self._association_columns, *map(str, values.columns))
        ):
            if column in values.columns:
                self._source[column] = self._source["easyqcid"].map(values[column])
            else:
                self._source[column] = pd.NA
        self._association_columns = tuple(map(str, values.columns))

    def command_output_since(self, after_sequence: int) -> CommandOutputBatch:
        """Return one immutable executor-owned output snapshot."""

        self._require_active()
        return self._code_executor.command_output_since(after_sequence)

    def has_running_commands(self) -> bool:
        self._require_active()
        return bool(self._code_executor.has_running_commands())

    def running_commands(self) -> tuple[Any, ...]:
        """Viewer commands of this session that EasyQC still tracks."""

        self._require_active()
        return tuple(self._code_executor.running_commands())

    def stop_commands(self, execution_ids) -> int:
        """Stop selected viewer commands of this session (manual cleanup)."""

        self._require_active()
        return int(self._code_executor.stop_commands(execution_ids))

    def save(self, *, overwrite: bool = False, leaving: bool = False) -> Path:
        """Write the current item's rating.

        Raises ``RatingChangedElsewhereError`` when another window or program
        saved this item since it was read here; ``overwrite`` replaces what
        is stored now.

        With it goes what the scores and tags were given on: the commands
        run, the software stated for them and the EasyQC version. Saving a
        rating again with the same scores and tags (a corrected note) keeps
        what is stored: opening the item again, perhaps with a newer viewer,
        is not a new judgement.

        What changed goes into the file's history (:mod:`core.rating_history`).
        ``leaving``: the caller moves to another item next, so the visit ends
        with this save and needs no write of its own.

        An item with nothing scored, ticked or noted is refused unless it has
        a rating to clear: the file would count as a rating that nobody made.
        """

        self._require_writable()
        if self._rating_dir is None:
            raise QcSessionError("Rating directory is not configured")
        rater = (
            ""
            if self._working_module.rater is None
            else self._working_module.rater
        )
        if not rater:
            raise QcReadOnlyError("没有填写质控员，质控窗口是只读的")
        if (
            Rating.from_module(self._working_module).is_unrated
            and not self._rating_path().exists()
        ):
            raise QcSessionError("这一条还没有评分，没有保存。要跳过这一条，请点“下一个”")
        previous_time = self._working_module.time
        self._working_module.time = datetime.now()
        rating = Rating.from_module(self._working_module)
        judgement = _judgement(self._working_module)
        if self.viewer_startup_pending:
            self._note_failed_starts()
        evidence = (
            self._saved_evidence
            if judgement == self._saved_judgement
            else (
                deepcopy(self._working_module.code_exe),
                deepcopy(self._viewer_record),
                __version__,
            )
        )
        rating.code_exe, rating.viewer_record, rating.easyqc_version = evidence
        if overwrite or self._seen_rating is None:
            self._seen_rating = SeenRating.of(self._rating_path())
        visits = self._visits.for_save(self.current_easyqcid, leaving=leaving)
        try:
            path = self._rating_store.save_rating_to_rater_dir(
                self._rating_dir,
                rating,
                _without_software(self._module_template),
                directory_index=self._rating_file_index,
                seen=self._seen_rating,
                visits=visits,
            )
        except Exception:
            self._working_module.time = previous_time
            raise
        self._visits.saved(self.current_easyqcid, visits)
        self._saved_judgement, self._saved_evidence = judgement, evidence
        self._note_queue_status(self.current_easyqcid, self._working_module)
        self._dirty = False
        self._clean_state = self._edited_state()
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
        target = self._current_index + int(delta)
        path = self.save(leaving=delta != 0 and 0 <= target < len(self._subject_ids))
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
            raise QcSessionError("评分还没有保存，不能切换条目")

        previous_index = self._current_index
        previous_module = self._working_module
        previous_dirty, previous_clean = self._dirty, self._clean_state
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
            self._dirty, self._clean_state = previous_dirty, previous_clean
            self._case_read_only_reasons = previous_case_reasons
            self._visits.stay()
            raise
        self._visits.leave()
        self._enter_item()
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
        self._visits.leave()
        if self._visits.problem:
            log_warning(
                "QC times of entering and leaving were not written: "
                f"{self._visits.problem}",
                "QcWorkflowService",
            )
        self._code_executor.close_current_processes()
        self._closed = True


__all__ = [
    "PATH_TOO_LONG_REASON",
    "QUEUE_TAG_SEPARATOR",
    "QcEmptyValueError",
    "QcIdentityError",
    "QcReadOnlyError",
    "QcSessionError",
    "QcWorkflowService",
    "ViewerPlan",
]
