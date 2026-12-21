import importlib.util
import sys

import pandas as pd

from utils import data_manager as data_manager_module
from utils.data_manager import DataManager


def test_read_list_supports_text_and_csv(tmp_path) -> None:
    text_file = tmp_path / "subjects.txt"
    text_file.write_text("SUB001\nSUB002\n", encoding="utf-8")
    csv_file = tmp_path / "subjects.csv"
    csv_file.write_text("easyqcid\nSUB001\nSUB002\n", encoding="utf-8")

    dm = DataManager()

    assert dm.read_list(str(text_file))["path"].tolist() == ["SUB001", "SUB002"]
    assert dm.read_list(str(csv_file))["easyqcid"].tolist() == ["SUB001", "SUB002"]


def test_read_list_decodes_list_files_as_utf_8(monkeypatch, tmp_path) -> None:
    list_file = tmp_path / "subjects.list"
    list_file.write_text("受试者001\n受试者002\n", encoding="utf-8")
    manager = DataManager()
    real_open = open
    encodings = []

    def open_as_on_a_gbk_system(file, mode="r", *args, **kwargs):
        # On a machine whose default encoding is GBK, anything left unsaid is
        # decoded as GBK; the UTF-8 file must still come back as written.
        kwargs.setdefault("encoding", "gbk")
        encodings.append(kwargs["encoding"])
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(data_manager_module, "open", open_as_on_a_gbk_system, raising=False)

    assert manager.read_list(str(list_file))["path"].tolist() == ["受试者001", "受试者002"]
    assert encodings == ["utf-8"]


def test_importing_data_manager_leaves_sys_path_alone() -> None:
    before = list(sys.path)
    spec = importlib.util.spec_from_file_location(
        "data_manager_import_probe", data_manager_module.__file__
    )
    module = importlib.util.module_from_spec(spec)

    spec.loader.exec_module(module)

    assert hasattr(module, "DataManager")
    assert sys.path == before


def test_get_list_returns_one_column_for_directory_children(tmp_path) -> None:
    (tmp_path / "sub-002").mkdir()
    (tmp_path / "sub-001").mkdir()
    (tmp_path / "not_a_subject.txt").write_text("ignored", encoding="utf-8")

    result = DataManager().get_list(str(tmp_path))

    assert list(result.columns) == [0]
    assert set(result[0].tolist()) == {"sub-001", "sub-002"}


def test_get_list_returns_empty_one_column_table_for_empty_directory(tmp_path) -> None:
    result = DataManager().get_list(str(tmp_path))

    assert list(result.columns) == [0]
    assert result.empty


def test_extract_words_as_df_splits_space_comma_and_newline() -> None:
    result = DataManager().extract_words_as_df("SUB001, SUB002\nSUB003")

    assert result["0"].tolist() == ["SUB001", "SUB002", "SUB003"]


def test_set_varname_batch_handles_missing_varname_without_raising() -> None:
    df = pd.DataFrame({"subject": ["SUB001", "SUB002"]})

    result = DataManager().set_varname_batch(df, varname="missing", batch="batch1")

    assert "easyqcid" not in result.columns
    assert result["easyqcbatch"].tolist() == ["batch1", "batch1"]


def test_set_varname_batch_adds_easyqcid_and_batch() -> None:
    df = pd.DataFrame({"subject": ["SUB001", "SUB002"]})

    result = DataManager().set_varname_batch(df, varname="subject", batch="batch1")

    assert result["easyqcid"].tolist() == ["SUB001", "SUB002"]
    assert result["easyqcbatch"].tolist() == ["batch1", "batch1"]


def test_transform_table_uses_structured_operations() -> None:
    df = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002"],
            "age": [29, 31],
            "score": [3, 2],
        }
    )

    result = DataManager().transform_table(
        df,
        [
            {"operation": "derive_column", "name": "qc_pass", "expression": "score >= 3"},
            {"operation": "filter_rows", "conditions": [{"column": "qc_pass", "operator": "==", "value": True}]},
            {"operation": "select_columns", "columns": ["easyqcid", "qc_pass"]},
        ],
    )

    assert result.to_dict("records") == [{"easyqcid": "SUB001", "qc_pass": True}]
