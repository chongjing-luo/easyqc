"""Add, change, run again and delete the columns of the QC results table.

The recipes are a project setting; the values Python made lie beside the list
(``Table/result_columns.csv``), each under a name that includes its run. New
values are written first and the setting that points to them after: until then
the table goes on showing the old ones, never new values as the work of old code.

Layer: core. Every method may run off the GUI thread and publishes nothing; the
caller tells the pages that the project changed.
"""

from __future__ import annotations

import threading

import pandas as pd

from core.configuration_service import ConfigurationError
from core.project_context_service import ProjectContextService
from core.python_table_session import PythonScriptResult, PythonTableRules, run_python_script
from core.result_column import FORMULA, PYTHON, ResultColumn
from core.result_columns import (
    RESULT_VALUES,
    add_result_columns,
    chosen_rows,
    formula_reads,
    python_run,
    value_key,
)
from core.row_scope import SelectedRows
from core.table_service import TableStateConflictError
from models.derived_formula import DerivedColumnFormula
from models.result_association import is_reserved_output
from models.table_view_state import FilterExpression


class ResultColumnService:
    """The one writer of result columns."""

    def __init__(self, context: ProjectContextService) -> None:
        self._context = context
        self._configuration = context.configuration_service

    def frame(self, before: ResultColumn | None = None) -> pd.DataFrame:
        """The results table a new column may use; for a changed one, up to it."""

        return self._context.results_frame(before)

    # ---- add and change --------------------------------------------------

    def save_formula(
        self,
        request: DerivedColumnFormula,
        *,
        rows: tuple[str, ...] | None = None,
        replacing: ResultColumn | None = None,
    ) -> str:
        """Keep a formula; it must work on every row now. Returns the name."""

        table = self.frame(replacing)
        column = ResultColumn((request.name,), FORMULA, request.expression, self._filter(rows))
        self._check(column, table, replacing)
        state = add_result_columns(table, (column,)).states[0]
        if state.problem:
            raise ConfigurationError(state.problem)
        self._configuration.save_result_column(column, replacing=replacing)
        self._forget_unused_values()
        return request.name

    def save_python(
        self,
        result: PythonScriptResult,
        table: pd.DataFrame,
        *,
        replacing: ResultColumn | None = None,
    ) -> tuple[str, ...]:
        """Keep a script with the values of ``result``, its run on ``table``."""

        if not result.applicable or result.frame is None or result.changes is None:
            raise ConfigurationError("没有可以保存的列")
        column = ResultColumn(
            result.changes.added, PYTHON, result.outcome.code, self._filter(result.rows)
        )
        self._check(column, table, replacing)
        if column.filter is not None and set(chosen_rows(table, column.filter)) != set(result.rows or ()):
            raise ConfigurationError("筛选出的行已经变了，请重新打开窗口")
        self._keep(column, result, table, replacing)
        return column.names

    def run_again(
        self, column: ResultColumn, cancel_event: threading.Event | None = None
    ) -> bool:
        """Run a kept script on the present table; False when it was stopped."""

        table = self.frame(column)
        rows = None if column.filter is None else chosen_rows(table, column.filter)
        name = ", ".join(column.names)
        if rows is not None and not rows:
            raise ConfigurationError(f"{name}：没有符合筛选条件的行")
        result = run_python_script(
            table,
            column.source,
            rules=PythonTableRules.results(),
            constants=self._configuration.constant_values(),
            cancel_event=cancel_event,
            rows=rows,
        )
        if result.outcome.cancelled:
            return False
        reason = result.outcome.error.splitlines()[-1:] or [result.rule_error]
        if result.frame is None:
            raise ConfigurationError(f"{name} 重新运行出错：{reason[0]}")
        missing = [made for made in column.names if made not in result.frame.columns]
        if missing:
            raise ConfigurationError(f"代码没有生成这些列：{', '.join(missing)}")
        self._keep(column, result, table, column)
        return True

    # ---- take away -------------------------------------------------------

    def delete(self, column: ResultColumn) -> None:
        self._refuse_if_used(column, ())
        self._configuration.save_result_column(None, replacing=column)
        self._forget_unused_values()

    def write_to_list(self, column: ResultColumn) -> None:
        """Turn the columns into list columns with the values they have now."""

        configuration = self._configuration
        table = self.frame(column)
        rows = (
            None if column.filter is None
            else SelectedRows(chosen_rows(table, column.filter), column.filter)
        )
        if column.kind == FORMULA:
            configuration.derive_subject_column_from_results(
                DerivedColumnFormula(column.names[0], column.source), table,
                notify=False, rows=rows,
            )
        else:
            if column.run != python_run(table, column, configuration.constant_values()):
                raise ConfigurationError("这一列还是以前的值，请先重新运行")
            subjects, revision = configuration.python_session_source()
            made = self.frame().set_index("easyqcid")[list(column.names)]
            for name in column.names:
                if name in subjects.columns:
                    raise ConfigurationError(f"列已存在: {name}")
                subjects[name] = subjects["easyqcid"].astype(str).map(made[name])
            configuration.apply_python_changes(
                subjects, code=column.source, added=column.names, modified=(),
                expected_revision=revision, notify=False, rows=rows,
            )
        configuration.save_result_column(None, replacing=column)
        self._forget_unused_values()

    # ---- checks ----------------------------------------------------------

    @staticmethod
    def _filter(rows: tuple[str, ...] | None) -> FilterExpression | None:
        if rows is None:
            return None
        chosen = rows.filter if isinstance(rows, SelectedRows) else None
        if chosen is None:
            raise ConfigurationError("不知道这些行是按什么条件筛选的，请重新筛选后再试")
        return chosen

    def _check(
        self, column: ResultColumn, table: pd.DataFrame, replacing: ResultColumn | None
    ) -> None:
        """Names must be free, and a filter must work on the wide table."""

        others = {
            name for other in self._configuration.result_columns() if other != replacing
            for name in other.names
        }
        for name in column.names:
            if name in others:
                raise ConfigurationError(f"结果表里已经有新增的列 {name}；要改它，请到“管理新增列”")
            if name in table.columns:
                raise ConfigurationError(f"列已存在: {name}")
            if is_reserved_output(name):
                raise ConfigurationError(f"{name} 是结果长表自带的列名，请换一个")
        if column.filter is not None:
            try:
                chosen_rows(table, column.filter)
            except ValueError as exc:
                raise ConfigurationError(
                    f"现在的筛选不能用在结果宽表上：{exc}。请切换为宽表再筛选，或取消“只计算筛选出的行”"
                ) from exc
        if replacing is not None:
            self._refuse_if_used(replacing, column.names)

    def _refuse_if_used(self, column: ResultColumn, kept: tuple[str, ...]) -> None:
        """A formula must not lose a column it reads."""

        going = set(column.names) - set(kept)
        for other in self._configuration.result_columns():
            used = sorted(going & set(formula_reads(other))) if other != column else []
            if used:
                raise ConfigurationError(
                    f"{', '.join(other.names)} 用到了 {', '.join(used)}，请先改掉或删除它"
                )

    # ---- the values Python made ------------------------------------------

    def _keep(
        self,
        column: ResultColumn,
        result: PythonScriptResult,
        table: pd.DataFrame,
        replacing: ResultColumn | None,
    ) -> None:
        column = column.with_run(
            python_run(table, column, self._configuration.constant_values())
        )
        made = result.frame.set_index(result.frame["easyqcid"].astype(str))
        self._write_values({value_key(name, column.run): made[name] for name in column.names})
        self._configuration.save_result_column(column, replacing=replacing)
        self._forget_unused_values()

    def _write_values(self, new: dict[str, pd.Series]) -> None:
        """Add columns to the values table; rows that left the list go."""

        project = self._configuration.current_project
        service = self._configuration.table_service
        old = service.load_table_snapshot(project, RESULT_VALUES)
        identities = self._configuration.subjects()["easyqcid"].astype(str)
        frame = pd.DataFrame({"easyqcid": identities.to_numpy()})
        if old.dataframe is not None:
            before = old.dataframe.set_index(old.dataframe["easyqcid"].astype(str))
            for key in before.columns.drop("easyqcid"):
                frame[key] = frame["easyqcid"].map(before[key])
        for key, values in new.items():
            frame[key] = frame["easyqcid"].map(values)
        self._save_values(frame, old.revision)

    def _forget_unused_values(self) -> None:
        """Drop values no recipe points to; the file goes with the last of them."""

        project = self._configuration.current_project
        old = self._configuration.table_service.load_table_snapshot(project, RESULT_VALUES)
        if old.dataframe is None:
            return
        used = [
            value_key(name, column.run)
            for column in self._configuration.result_columns() if column.kind == PYTHON
            for name in column.names
        ]
        kept = [key for key in old.dataframe.columns if key in used]
        if len(kept) + 1 < len(old.dataframe.columns) or not kept:
            self._save_values(old.dataframe[["easyqcid", *kept]] if kept else None, old.revision)

    def _save_values(self, frame: pd.DataFrame | None, revision: str | None) -> None:
        try:
            self._configuration.table_service.save_table(
                self._configuration.current_project, RESULT_VALUES, frame,
                delete=frame is None, expected_revision=revision,
            )
        except TableStateConflictError as exc:
            raise ConfigurationError("别人刚刚改过结果表里的列，请再试一次") from exc


__all__ = ["ResultColumnService"]
