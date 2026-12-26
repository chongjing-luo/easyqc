"""Text values must survive the real CSV persistence boundary (D012)."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import codecs
import json
import threading
from fractions import Fraction

import pandas as pd
import pytest

from core.configuration_service import ConfigurationError, ConfigurationService
from core.formula_engine import FormulaEngine
from core.project_service import ProjectService
from core.table_service import (
    TABLE_ALL, TableService, TableServiceError, TableStateConflictError,
)
from core.table_type_metadata import (
    decode_table_text, leading_zero_text_columns, read_typed_csv,
    table_text_encoding,
)
from core.table_transform import TableTransformEngine
from models.derived_formula import DerivedColumnFormula
from models.project import Project


def _configuration(tmp_path):
    projects = ProjectService(tmp_path / "projects.json")
    service = ConfigurationService(projects, TableService())
    service.create_project("TEXT", tmp_path)
    return service, projects


def _project(tmp_path):
    # The folder exists for every loaded project; save_table refuses a missing one.
    project = Project("TEXT", tmp_path / "easyqc_TEXT")
    project.path.mkdir(parents=True)
    return project


def _types_path(service, project):
    return Path(str(service.table_path(project, TABLE_ALL)) + ".types.json")


@pytest.mark.parametrize("expression", [
    "LEFT([source], 2)", "RIGHT([source], 2)", "MID([source], 1, 2)",
    'TEXTBEFORE([source], "_")', 'TEXTAFTER([source], "scan")',
    'IF(TRUE, LEFT([source], 2), "unused")',
])
def test_formula_text_survives_commit_reopen_and_another_save(tmp_path, expression):
    config, projects = _configuration(tmp_path)
    frame = pd.DataFrame({
        "easyqcid": ["A", "B"], "source": ["02_scan02", "01_scan01"],
        "score": [2, 1],
    })
    config.replace_subjects(frame, notify=False)
    assert FormulaEngine().evaluate(frame, expression).values.tolist() == ["02", "01"]

    config.derive_subject_column(DerivedColumnFormula("code", expression), notify=False)
    reopened = ConfigurationService(projects, TableService())
    assert reopened.subjects()["code"].tolist() == ["02", "01"]
    reopened.derive_subject_column(
        DerivedColumnFormula("number", "VALUE([code])"), notify=False,
    )
    result = reopened.subjects()
    assert result["code"].tolist() == ["02", "01"]
    assert result["number"].tolist() == [2, 1]
    assert pd.api.types.is_numeric_dtype(result["number"])
    assert result["score"].tolist() == [2, 1]
    with pytest.raises(ConfigurationError, match="需要数值"):
        reopened.derive_subject_column(DerivedColumnFormula("implicit", "[code] + 1"))


@pytest.mark.parametrize("dtype", [object, "string"])
def test_text_cells_preserve_numeric_na_boolean_literals_and_blank(tmp_path, dtype):
    service, project = TableService(), _project(tmp_path)
    values = ["02", "01", "12", "True", "NA", "", "nan", "null", "1e3", pd.NA]
    frame = pd.DataFrame({
        "easyqcid": [f"R{i}" for i in range(len(values))],
        "text": pd.Series(values, dtype=dtype),
        "number": range(len(values)),
    })
    frame.index = range(10, 10 + len(values))

    service.save_table(project, TABLE_ALL, frame)
    result = TableService().load_table(project, TABLE_ALL)

    assert result["text"].iloc[:-1].tolist() == values[:-1]
    assert pd.isna(result["text"].iloc[-1])
    assert result["number"].tolist() == list(range(len(values)))
    assert str(result["text"].dtype) == str(frame["text"].dtype)


def test_mixed_text_numeric_boolean_column_preserves_cell_semantics(tmp_path):
    service, project = TableService(), _project(tmp_path)
    values = ["02", 2, "True", True, "", None, 2.5, "2.5", False]
    frame = pd.DataFrame({"easyqcid": [f"R{i}" for i in range(9)], "mixed": values})

    service.save_table(project, TABLE_ALL, frame)
    actual = service.load_table(project, TABLE_ALL)["mixed"].tolist()

    for expected, value in zip(values, actual):
        if expected is None:
            assert pd.isna(value)
        else:
            assert value == expected
            if isinstance(expected, str):
                assert isinstance(value, str)
            elif isinstance(expected, bool):
                assert isinstance(value, bool)
            else:
                assert not isinstance(value, (str, bool))


def test_mixed_column_does_not_round_large_integers_through_float(tmp_path):
    service, project = TableService(), _project(tmp_path)
    values = ["02", 9007199254740993, 2.5, -9007199254740993]
    service.save_table(project, TABLE_ALL, pd.DataFrame({
        "easyqcid": ["A", "B", "C", "D"], "mixed": values,
    }))
    actual = service.load_table(project, TABLE_ALL)["mixed"].tolist()
    assert actual == values


def test_import_draft_derived_code_retains_text_after_merge(tmp_path):
    config, projects = _configuration(tmp_path)
    config.replace_subjects(pd.DataFrame({"easyqcid": ["OLD"], "source": ["row00"], "code": ["00"]}))
    draft = pd.DataFrame({"source": ["row02", "row01"]})
    transform = TableTransformEngine()
    draft = transform.derive_column_from_formula(draft, DerivedColumnFormula("easyqcid", "[source]"))
    draft = transform.derive_column_from_formula(draft, DerivedColumnFormula("code", "RIGHT([source], 2)"))

    config.import_subjects(draft, mode="append", conflict_policy="deduplicate", notify=False)

    assert config.subjects()["code"].tolist() == ["00", "02", "01"]


def test_csv_import_uses_matching_type_sidecar(tmp_path):
    source_service, source_project = TableService(), _project(tmp_path / "source")
    source_service.save_table(source_project, TABLE_ALL, pd.DataFrame({
        "easyqcid": ["A", "B"], "code": ["02", "01"], "score": [2, 1],
    }))
    path = source_service.table_path(source_project, TABLE_ALL)
    config, _ = _configuration(tmp_path / "destination")

    assert config.draft_from_file(path)["code"].tolist() == ["02", "01"]
    config.import_subject_csv(path, notify=False)
    assert config.subjects()["code"].tolist() == ["02", "01"]
    assert config.subjects()["score"].tolist() == [2, 1]


@pytest.mark.parametrize("values, kept", [
    (["0055"], True),
    (["0055", "0066", "3"], True),  # one such cell is enough
    (["12", "007", "30"], True),
    (["00", "0", "7"], True),  # "00" has a redundant zero, "0" does not
    (["-007", "12"], True),  # signed zero-padded integers count
    (["+007", "12"], True),
    ([" 0055", "0066 ", "\t0055"], True),  # pandas reads these as numbers too
    (["0055", None, "007"], True),  # missing cells do not count either way
    (["0055", float("nan")], True),
    (["0055", pd.NA], True),
    (["0", "7", "10"], False),
    (["0.55", "00.5", "0"], False),
    (["-0.5", "-1.5", "0"], False),
    (["0e5", "0E5", "0.5e1"], False),
    (["1", "7", "x"], False),
    ([None, float("nan"), pd.NA], False),
    ([55, 7, 3], False),  # number cells are not text
])
def test_leading_zero_text_columns_reports_each_column_with_one_such_cell(values, kept):
    frame = pd.DataFrame({
        "easyqcid": ["a"] * len(values), "code": pd.Series(values, dtype=object),
    })

    assert leading_zero_text_columns(frame) == (("code",) if kept else ())


def test_leading_zero_text_columns_lists_names_in_order_and_leaves_the_frame_alone():
    frame = pd.DataFrame({"a": ["0055"], "b": ["x"], "c": ["007"], "d": [7], "e": [None]})
    before = frame.copy(deep=True)

    assert leading_zero_text_columns(frame) == ("a", "c")
    pd.testing.assert_frame_equal(frame, before)


def _untyped_read(cells):
    """``code`` of a CSV without a type record, read by ``read_typed_csv``."""

    payload = pd.DataFrame({"easyqcid": [f"R{n}" for n in range(len(cells))], "code": cells})
    payload = payload.to_csv(index=False).encode("utf-8")
    return read_typed_csv(payload, None), payload


# ``leading_zero_text_columns`` decides for an imported draft; a list without a
# type record must decide the same for its written cells.
@pytest.mark.parametrize("cells, kept", [
    (["0055", "0066", "3"], True),  # one such cell is enough
    (["12", "007", "30"], True),
    (["00", "0", "7"], True),  # "00" has a redundant zero, "0" does not
    (["-007", "12"], True),  # signed zero-padded integers count
    (["+007", "12"], True),
    ([" 0055", "0066 ", "\t0055"], True),  # pandas reads these as numbers too
    (["0055", "", "007"], True),  # missing cells do not count either way
    (["0", "7", "10"], False),
    (["0.55", "00.5", "0"], False),
    (["-0.5", "-1.5", "0"], False),
    (["0e5", "0E5", "0.5e1"], False),
    (["1", "7", "x"], False),
    (["", "", ""], False),
])
def test_csv_without_type_record_keeps_leading_zero_columns_as_the_import_does(cells, kept):
    result, payload = _untyped_read(cells)

    if kept:
        written = pd.read_csv(BytesIO(payload), dtype=str)["code"]
        pd.testing.assert_series_equal(result["code"], written)
    else:
        expected = pd.read_csv(BytesIO(payload), converters={"easyqcid": lambda value: value})
        pd.testing.assert_frame_equal(result, expected)


@pytest.mark.parametrize("cells, expected", [
    # More digits than a float keeps: a blank cell makes pandas read floats.
    (["9007199254740993", "5", ""], ["9007199254740993", "5", "nan"]),
    (["-9007199254740993", "", ""], ["-9007199254740993", "nan", "nan"]),
    # A plus sign is part of the written text.
    (["+8613800138000", "+8613800138001", ""], ["+8613800138000", "+8613800138001", "nan"]),
])
def test_csv_without_type_record_keeps_digits_a_number_cannot_give_back(cells, expected):
    result, _payload = _untyped_read(cells)

    assert [str(value) for value in result["code"].tolist()] == expected


@pytest.mark.parametrize("cells", [
    ["0", "7", "10"],
    ["100", "-5", "15"],
    ["12345678901234567890", "12345678901234567891", "5"],  # beyond int64, exact
    ["1e5", "2E3", ""],
    ["1.50", "2.5", "3"],  # decimals are pandas' business, not digits
])
def test_csv_without_type_record_reads_numbers_that_come_back_as_pandas_does(cells):
    result, payload = _untyped_read(cells)

    expected = pd.read_csv(BytesIO(payload), converters={"easyqcid": lambda value: value})
    pd.testing.assert_frame_equal(result, expected)


@pytest.mark.parametrize("cells", [["5", "", "7"], ["9007199254740993", "5", ""], ["-1", "", "0"]])
def test_integers_with_a_blank_among_them_stay_integers(cells):
    result, _payload = _untyped_read(cells)
    assert ["" if pd.isna(value) else str(value) for value in result["code"]] == cells


@pytest.mark.parametrize("failure_target", ["csv", "types"])
def test_failed_commit_keeps_old_values_and_types(tmp_path, monkeypatch, failure_target):
    service, project = TableService(), _project(tmp_path)
    before_frame = pd.DataFrame({"easyqcid": ["A"], "code": ["02"]})
    service.save_table(project, TABLE_ALL, before_frame)
    snapshot = service.load_table_snapshot(project, TABLE_ALL)
    csv_path = service.table_path(project, TABLE_ALL)
    before_bytes = csv_path.read_bytes()
    replace = __import__("os").replace

    def fail_selected(source, destination):
        target = csv_path if failure_target == "csv" else _types_path(service, project)
        if Path(destination) == target:
            raise OSError("injected commit failure")
        return replace(source, destination)

    with monkeypatch.context() as scoped:
        scoped.setattr("core.table_service.os.replace", fail_selected)
        with pytest.raises(OSError, match="injected"):
            service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["B"], "code": [3]}))

    assert csv_path.read_bytes() == before_bytes
    current = TableService().load_table_snapshot(project, TABLE_ALL)
    pd.testing.assert_frame_equal(current.dataframe, before_frame)
    assert current.revision == snapshot.revision
    assert list(project.table_dir.glob("*.tmp.*")) == []
    service.save_table(project, TABLE_ALL, before_frame, expected_revision=snapshot.revision)


def test_identical_csv_bytes_type_change_has_a_new_revision(tmp_path):
    service, project = TableService(), _project(tmp_path)
    frame = pd.DataFrame({"easyqcid": ["A"], "code": ["2"]})
    service.save_table(project, TABLE_ALL, frame)
    before = service.load_table_snapshot(project, TABLE_ALL)
    payload = service.table_path(project, TABLE_ALL).read_bytes()

    changed = frame.assign(code=[2])
    service.save_table(project, TABLE_ALL, changed, expected_revision=before.revision)
    after = service.load_table_snapshot(project, TABLE_ALL)

    assert service.table_path(project, TABLE_ALL).read_bytes() == payload
    assert after.revision != before.revision
    assert before.dataframe["code"].tolist() == ["2"]
    assert after.dataframe["code"].tolist() == [2]
    with pytest.raises(TableStateConflictError):
        service.save_table(project, TABLE_ALL, frame, expected_revision=before.revision)


def test_corrupt_types_fail_loudly(tmp_path):
    service, project = TableService(), _project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "code": ["02"]}))
    _types_path(service, project).write_text("not json", encoding="utf-8")
    with pytest.raises(TableServiceError, match="类型|type"):
        service.load_table(project, TABLE_ALL)


def test_cell_edited_outside_keeps_the_recorded_column_types(tmp_path):
    """R-1: a changed cell is not a changed table; the recorded types still apply."""
    service, project = TableService(), _project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "code": ["02"]}))
    csv_path = service.table_path(project, TABLE_ALL)
    csv_path.write_text("easyqcid,code\nA,03\n", encoding="utf-8")

    result = service.load_table(project, TABLE_ALL)

    assert result["code"].tolist() == ["03"]


def test_cell_edited_outside_keeps_the_cells_of_a_mixed_column_as_written(tmp_path):
    """The file cannot say which numeric-looking cells were text: the written ones stay."""
    service, project = TableService(), _project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({
        "easyqcid": ["A", "B", "C", "D", "E"], "mixed": ["02", 2, True, "", 2.5],
    }))
    service.table_path(project, TABLE_ALL).write_text(
        "easyqcid,mixed\nA,02\nB,3\nC,True\nD,\nE,x\n", encoding="utf-8",
    )

    result = service.load_table(project, TABLE_ALL)

    cells = result["mixed"].tolist()
    assert cells[:3] == ["02", 3, True]
    assert (type(cells[0]), type(cells[1]), type(cells[2])) == (str, int, bool)
    assert pd.isna(cells[3]) and cells[4] == "x"
    changed = result.assign(more=range(5))
    service.save_table(project, TABLE_ALL, changed)
    pd.testing.assert_frame_equal(TableService().load_table(project, TABLE_ALL), changed)


@pytest.mark.parametrize("damage", ["not_object", "format", "three_versions", "not_schema"])
def test_corrupt_type_catalog_is_still_rejected(tmp_path, damage):
    """R-1 changes what an edited CSV does, not what a damaged record does."""
    service, project = TableService(), _project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "code": ["02"]}))
    path = _types_path(service, project)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    if damage == "not_object":
        catalog = [1, 2, 3]
    elif damage == "format":
        catalog["format"] = "something-else"
    elif damage == "three_versions":
        # Two saves leave at most two versions; a third cannot be told apart either.
        catalog["versions"].update({character * 64: None for character in "01"})
        assert len(catalog["versions"]) == 3
    else:
        catalog["versions"] = {digest: "not a schema" for digest in catalog["versions"]}
    path.write_text(json.dumps(catalog), encoding="utf-8")
    with pytest.raises(TableServiceError, match="类型"):
        service.load_table(project, TABLE_ALL)


def test_edited_list_in_another_encoding_is_named_like_any_undecodable_table(tmp_path):
    """Excel on a Chinese system saves a plain CSV as GBK: say how to fix it, not a codec detail."""
    service, project = TableService(), _project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({
        "easyqcid": ["S1"], "姓名": ["张三"], "code": ["02"],
    }))
    service.table_path(project, TABLE_ALL).write_bytes("easyqcid,姓名,code\nS1,李四,03\n".encode("gbk"))

    with pytest.raises(TableServiceError, match="文件不是 UTF-8 编码.*另存为 CSV UTF-8"):
        service.load_table(project, TABLE_ALL)


def test_edited_csv_with_a_corrupt_matching_type_record_fails_loudly(tmp_path):
    service, project = TableService(), _project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "code": ["02"]}))
    path = _types_path(service, project)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    schema = next(iter(catalog["versions"].values()))
    schema["preserved"]["code"]["kind"] = "unknown"
    path.write_text(json.dumps(catalog), encoding="utf-8")
    service.table_path(project, TABLE_ALL).write_text("easyqcid,code\nB,03\n", encoding="utf-8")
    with pytest.raises(TableServiceError, match="类型"):
        service.load_table(project, TABLE_ALL)


def test_type_records_are_bounded_and_removed_with_table(tmp_path):
    service, project = TableService(), _project(tmp_path)
    for number in range(5):
        service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "text": [str(number)]}))
    types_path = _types_path(service, project)
    metadata = json.loads(types_path.read_text(encoding="utf-8"))
    assert len(metadata["versions"]) <= 2

    service.save_table(project, TABLE_ALL, None, delete=True)
    assert not types_path.exists()
    assert service.load_table(project, TABLE_ALL) is None


def test_empty_text_column_keeps_type_and_old_csv_remains_readable(tmp_path):
    service, project = TableService(), _project(tmp_path)
    frame = pd.DataFrame({"easyqcid": pd.Series(dtype=object), "code": pd.Series(dtype="string")})
    service.save_table(project, TABLE_ALL, frame)
    result = service.load_table(project, TABLE_ALL)
    assert str(result["code"].dtype) == "string"
    legacy = Project("OLD", tmp_path / "old")
    legacy.table_dir.mkdir(parents=True)
    service.table_path(legacy, TABLE_ALL).write_text("easyqcid,age\n001,2\n", encoding="utf-8")
    old = service.load_table(legacy, TABLE_ALL)
    assert old["easyqcid"].tolist() == ["001"]
    assert old["age"].tolist() == [2]


def test_blank_and_null_can_change_without_changing_csv_bytes(tmp_path):
    service, project = TableService(), _project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "text": [""]}))
    before = service.load_table_snapshot(project, TABLE_ALL)
    payload = service.table_path(project, TABLE_ALL).read_bytes()
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "text": [None]}))
    after = service.load_table_snapshot(project, TABLE_ALL)
    assert before.dataframe["text"].tolist() == [""]
    assert pd.isna(after.dataframe["text"].iloc[0])
    assert payload == service.table_path(project, TABLE_ALL).read_bytes()
    assert after.revision != before.revision


def test_first_type_publication_then_csv_failure_keeps_legacy_readable(tmp_path, monkeypatch):
    service, project = TableService(), _project(tmp_path)
    path = service.table_path(project, TABLE_ALL)
    path.parent.mkdir(parents=True)
    path.write_text("easyqcid,age\n001,2\n", encoding="utf-8")
    before = service.load_table_snapshot(project, TABLE_ALL)
    replace = __import__("os").replace

    def fail_csv(source, destination):
        if Path(destination) == path:
            raise OSError("CSV commit failed")
        return replace(source, destination)

    with monkeypatch.context() as scoped:
        scoped.setattr("core.table_service.os.replace", fail_csv)
        with pytest.raises(OSError, match="CSV commit failed"):
            service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["B"], "code": ["02"]}))
    after = TableService().load_table_snapshot(project, TABLE_ALL)
    pd.testing.assert_frame_equal(after.dataframe, before.dataframe)
    assert after.revision == before.revision


@pytest.mark.parametrize("damage", ["version", "shape", "bitmap", "nonempty_null", "fields"])
def test_invalid_type_schema_cannot_fall_back_to_inference(tmp_path, damage):
    service, project = TableService(), _project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "text": ["02"]}))
    path = _types_path(service, project)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    schema = next(iter(catalog["versions"].values()))
    if damage == "version":
        catalog["schema_version"] = 999
    elif damage == "shape":
        schema["row_count"] = 99
    elif damage == "bitmap":
        schema["preserved"]["text"]["nulls"] = "not-base64!"
    elif damage == "nonempty_null":
        schema["preserved"]["text"]["nulls"] = "gA=="  # Marks the nonempty "02" cell as missing.
    else:
        schema["preserved"]["text"]["surprise"] = "02"
    path.write_text(json.dumps(catalog), encoding="utf-8")
    with pytest.raises(TableServiceError, match="类型"):
        service.load_table(project, TABLE_ALL)


@pytest.mark.parametrize("boundary", ["types", "csv"])
def test_interruption_at_each_publication_boundary_has_consistent_types(
    tmp_path, monkeypatch, boundary,
):
    service, project = TableService(), _project(tmp_path)
    old = pd.DataFrame({"easyqcid": ["A"], "code": ["02"]})
    new = pd.DataFrame({"easyqcid": ["B"], "code": [3]})
    service.save_table(project, TABLE_ALL, old)
    path = service.table_path(project, TABLE_ALL)
    target = _types_path(service, project) if boundary == "types" else path
    replace = __import__("os").replace

    def interrupt_after_replace(source, destination):
        replace(source, destination)
        if Path(destination) == target:
            raise SystemExit("simulated interruption after atomic replacement")

    with monkeypatch.context() as scoped:
        scoped.setattr("core.table_service.os.replace", interrupt_after_replace)
        with pytest.raises(SystemExit):
            service.save_table(project, TABLE_ALL, new)

    actual = TableService().load_table(project, TABLE_ALL)
    pd.testing.assert_frame_equal(actual, old if boundary == "types" else new)


def test_dense_missing_masks_stay_small_at_100000_rows(tmp_path):
    service, project = TableService(), _project(tmp_path)
    frame = pd.DataFrame({
        "easyqcid": [f"R{i}" for i in range(100_000)],
        "code": pd.Series(["02", pd.NA] * 50_000, dtype="string"),
    })
    service.save_table(project, TABLE_ALL, frame)
    # Bit packing avoids a large JSON list of 50,000 missing row positions.
    assert _types_path(service, project).stat().st_size < 20_000
    actual = service.load_table(project, TABLE_ALL)
    pd.testing.assert_frame_equal(actual, frame)


def test_reader_holds_lock_until_csv_and_types_are_both_read(tmp_path, monkeypatch):
    service, project = TableService(), _project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "code": ["02"]}))
    reader_waiting, release_reader, writer_started = (threading.Event() for _ in range(3))
    local = threading.local()
    read_types = TableService._read_types

    def paused_read_types(cls, path, digest, payload):
        if getattr(local, "reader", False):
            reader_waiting.set()
            assert release_reader.wait(5), "test reader was not released"
        return read_types(path, digest, payload)

    def read():
        local.reader = True
        return service.load_table(project, TABLE_ALL)

    def write():
        writer_started.set()
        for code in ("03", "04"):
            service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "code": [code]}))

    monkeypatch.setattr(TableService, "_read_types", classmethod(paused_read_types))
    with ThreadPoolExecutor(max_workers=2) as pool:
        reader = pool.submit(read)
        assert reader_waiting.wait(5)
        writer = pool.submit(write)
        try:
            assert writer_started.wait(5)
            # A writer cannot prune the reader's selected type generation.
            assert not writer.done()
        finally:
            release_reader.set()
        assert reader.result(timeout=5)["code"].tolist() == ["02"]
        writer.result(timeout=5)
    assert service.load_table(project, TABLE_ALL)["code"].tolist() == ["04"]


def test_categorical_text_preserves_characters_as_ordinary_text(tmp_path):
    service, project = TableService(), _project(tmp_path)
    frame = pd.DataFrame({
        "easyqcid": ["A", "B", "C"],
        "code": pd.Series(["02", "01", None], dtype="category"),
    })
    service.save_table(project, TABLE_ALL, frame)
    actual = service.load_table(project, TABLE_ALL)
    assert actual["code"].iloc[:2].tolist() == ["02", "01"]
    assert pd.isna(actual["code"].iloc[2])


def test_unsupported_mixed_number_fails_before_publishing(tmp_path):
    service, project = TableService(), _project(tmp_path)
    old = pd.DataFrame({"easyqcid": ["A"], "code": ["02"]})
    service.save_table(project, TABLE_ALL, old)
    path, types_path = service.table_path(project, TABLE_ALL), _types_path(service, project)
    before = (path.read_bytes(), types_path.read_bytes())
    incoming = pd.DataFrame({"easyqcid": ["A", "B"], "code": ["02", Fraction(1, 3)]})
    with pytest.raises(ValueError, match="unsupported"):
        service.save_table(project, TABLE_ALL, incoming)
    assert (path.read_bytes(), types_path.read_bytes()) == before
    pd.testing.assert_frame_equal(service.load_table(project, TABLE_ALL), old)


# M-27: (mark, encoding named by it) for each byte order mark an import file may carry.
_MARKED_ENCODINGS = {
    "utf-8": (codecs.BOM_UTF8, "utf-8-sig"),
    "utf-16-le": (codecs.BOM_UTF16_LE, "utf-16"),
    "utf-16-be": (codecs.BOM_UTF16_BE, "utf-16"),
    "utf-32-le": (codecs.BOM_UTF32_LE, "utf-32"),
    "utf-32-be": (codecs.BOM_UTF32_BE, "utf-32"),
}


@pytest.mark.parametrize("marked", sorted(_MARKED_ENCODINGS))
def test_table_text_encoding_is_named_by_the_byte_order_mark_alone(marked):
    mark, encoding = _MARKED_ENCODINGS[marked]
    payload = mark + "姓名".encode(marked)

    # The UTF-32 LE mark starts with the UTF-16 LE mark: four bytes decide.
    assert table_text_encoding(payload[:4]) == encoding
    assert decode_table_text(payload) == (encoding, "姓名")


def test_table_text_encoding_is_utf8_without_a_byte_order_mark():
    for payload in (b"", b"easyqcid,name\n", "姓名\n".encode("utf-8"), codecs.BOM_UTF8[:2]):
        assert table_text_encoding(payload) == "utf-8"
    assert decode_table_text("姓名\n".encode("utf-8")) == ("utf-8", "姓名\n")


@pytest.mark.parametrize("source_encoding, text", [
    ("gbk", "easyqcid,姓名\nS1,李四\n"), ("latin-1", "easyqcid,name\nS1,Zoé\n"),
])
def test_decode_table_text_fails_loudly_for_bytes_in_another_encoding(source_encoding, text):
    """D16-A: nothing else is tried; the message names the first byte and the way out."""
    payload = text.encode(source_encoding)
    with pytest.raises(UnicodeDecodeError) as undecodable:
        payload.decode("utf-8")

    with pytest.raises(ValueError) as raised:
        decode_table_text(payload)

    message = str(raised.value)
    assert "文件不是 UTF-8 编码" in message
    assert f"第 {undecodable.value.start + 1} 字节起无法解码" in message
    assert "另存为 CSV UTF-8" in message
    assert "codec" not in message


def test_decode_table_text_names_the_marked_encoding_when_marked_bytes_do_not_decode():
    # UTF-16 units are two bytes: a file cut off inside one does not decode.
    payload = codecs.BOM_UTF16_LE + "S1".encode("utf-16-le") + b"\x00"

    with pytest.raises(ValueError, match="文件不是 UTF-16 编码"):
        decode_table_text(payload)


def test_decode_table_text_calls_a_marked_utf8_file_utf8_when_it_does_not_decode():
    # A mark in front of GBK bytes: the user is told UTF-8, not the name of
    # the codec that consumes the mark.
    payload = codecs.BOM_UTF8 + "easyqcid,name\nS1,李四\n".encode("gbk")

    with pytest.raises(ValueError) as raised:
        decode_table_text(payload)

    assert "文件不是 UTF-8 编码" in str(raised.value)
    assert "SIG" not in str(raised.value)
