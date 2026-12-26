from concurrent.futures import ThreadPoolExecutor
import codecs
import hashlib
import json
import os
import stat
from pathlib import Path
import threading
import time

import pandas as pd
import pytest

import core.table_service
from core.table_service import (
    TABLE_ALL,
    TABLE_QCTABLE,
    TableService,
    TableServiceError,
    TableStateConflictError,
)
from models.project import Project


def _existing_project(tmp_path) -> Project:
    """A project whose folder exists on disk, as it does for every loaded project."""

    project = Project("SAMPLE", tmp_path / "easyqc_SAMPLE")
    project.path.mkdir()
    return project


def test_table_service_loads_missing_table_as_none(tmp_path) -> None:
    service = TableService()
    project = _existing_project(tmp_path)

    assert service.load_table(project, TABLE_ALL) is None


def test_table_service_saves_and_loads_csv(tmp_path) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    df = pd.DataFrame({"easyqcid": ["SUB001"], "age": [29]})

    service.save_table(project, TABLE_ALL, df)
    result = service.load_table(project, TABLE_ALL)

    pd.testing.assert_frame_equal(result, df)


def test_table_service_preserves_text_easyqcid_while_inferring_other_columns(
    tmp_path,
) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    path = service.table_path(project, TABLE_ALL)
    path.parent.mkdir(parents=True)
    path.write_text(
        "easyqcid,visit\n001,1\n01-A,2\n",
        encoding="utf-8",
    )

    result = service.load_table(project, TABLE_ALL)

    assert result["easyqcid"].tolist() == ["001", "01-A"]
    assert result["visit"].tolist() == [1, 2]


def test_table_service_delete_removes_csv(tmp_path) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    df = pd.DataFrame({"easyqcid": ["SUB001"]})

    service.save_table(project, TABLE_QCTABLE, df)
    service.save_table(project, TABLE_QCTABLE, df, delete=True)

    assert service.load_table(project, TABLE_QCTABLE) is None


def test_table_service_atomic_write_keeps_original_when_replace_fails(monkeypatch, tmp_path) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    original = pd.DataFrame({"easyqcid": ["SUB001"], "age": [29]})
    replacement = pd.DataFrame({"easyqcid": ["SUB002"], "age": [31]})
    service.save_table(project, TABLE_ALL, original)

    def fail_replace(*args, **kwargs):
        raise OSError("replace failed")

    monkeypatch.setattr("core.table_service.os.replace", fail_replace)

    try:
        service.save_table(project, TABLE_ALL, replacement)
    except OSError:
        pass

    result = service.load_table(project, TABLE_ALL)
    pd.testing.assert_frame_equal(result, original)


def test_table_service_uses_a_unique_temporary_path_for_every_write(
    monkeypatch,
    tmp_path,
) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    observed: list[Path] = []
    real_to_csv = pd.DataFrame.to_csv

    def capture_path(frame, path, *args, **kwargs):
        observed.append(Path(path))
        return real_to_csv(frame, path, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "to_csv", capture_path)

    service.save_table(
        project,
        TABLE_ALL,
        pd.DataFrame({"easyqcid": ["SUB001"]}),
    )
    service.save_table(
        project,
        TABLE_ALL,
        pd.DataFrame({"easyqcid": ["SUB002"]}),
    )

    assert len(observed) == 2
    assert observed[0].name != observed[1].name
    assert all(path.parent == project.table_dir for path in observed)
    assert list(project.table_dir.glob("*.tmp.*")) == []


def test_table_service_serializes_same_process_concurrent_writers(
    monkeypatch,
    tmp_path,
) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    start = threading.Barrier(3)
    counter_lock = threading.Lock()
    active_replaces = 0
    max_active_replaces = 0
    real_replace = __import__("os").replace

    def tracked_replace(source, destination):
        nonlocal active_replaces, max_active_replaces
        with counter_lock:
            active_replaces += 1
            max_active_replaces = max(max_active_replaces, active_replaces)
        try:
            time.sleep(0.03)
            return real_replace(source, destination)
        finally:
            with counter_lock:
                active_replaces -= 1

    monkeypatch.setattr("core.table_service.os.replace", tracked_replace)

    def write(identity: str) -> None:
        start.wait()
        service.save_table(
            project,
            TABLE_ALL,
            pd.DataFrame(
                {
                    "easyqcid": [identity] * 20,
                    "value": [identity] * 20,
                }
            ),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write, identity) for identity in ("A", "B")]
        start.wait()
        for future in futures:
            future.result()

    assert max_active_replaces == 1
    result = service.load_table(project, TABLE_ALL)
    assert result is not None
    assert result["easyqcid"].tolist() in [["A"] * 20, ["B"] * 20]
    assert result["value"].tolist() == result["easyqcid"].tolist()


def test_table_service_rejects_stale_revision_without_overwriting_newer_table(
    tmp_path,
) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    service.save_table(
        project,
        TABLE_ALL,
        pd.DataFrame({"easyqcid": ["SUB001"], "value": ["old"]}),
    )
    stale = service.load_table_snapshot(project, TABLE_ALL)
    service.save_table(
        project,
        TABLE_ALL,
        pd.DataFrame({"easyqcid": ["SUB001"], "value": ["new"]}),
    )

    with pytest.raises(TableStateConflictError, match="stale"):
        service.save_table(
            project,
            TABLE_ALL,
            pd.DataFrame({"easyqcid": ["SUB001"], "value": ["stale"]}),
            expected_revision=stale.revision,
        )

    current = service.load_table(project, TABLE_ALL)
    assert current is not None
    assert current["value"].tolist() == ["new"]


def test_unconditional_table_replacement_does_not_parse_damaged_old_csv(
    tmp_path,
) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    path = service.table_path(project, TABLE_ALL)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    replacement = pd.DataFrame({"easyqcid": ["SUB001"], "value": ["recovered"]})

    service.save_table(project, TABLE_ALL, replacement)

    current = service.load_table(project, TABLE_ALL)
    pd.testing.assert_frame_equal(current, replacement)


def test_table_service_load_all_tables(tmp_path) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["SUB001"]}))
    service.save_table(project, TABLE_QCTABLE, pd.DataFrame({"easyqcid": ["SUB001"], "score": ["Good"]}))

    tables = service.load_all_tables(project)

    assert set(tables) == {TABLE_ALL, TABLE_QCTABLE}


def test_table_service_loads_tables_for_legacy_state_shape(tmp_path) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["SUB001"]}))
    service.save_table(project, TABLE_QCTABLE, pd.DataFrame({"easyqcid": ["SUB001"], "score": ["Good"]}))
    service.save_table(project, "easyqc_AnatRestAll", pd.DataFrame({"easyqcid": ["SUB001"], "x": [1]}))

    tables = service.load_state_tables(project, module_names=["AnatRestAll", "MissingModule"])

    assert tables.variables[TABLE_ALL]["easyqcid"].tolist() == ["SUB001"]
    assert tables.results[TABLE_QCTABLE]["score"].tolist() == ["Good"]
    assert tables.results["AnatRestAll"]["x"].tolist() == [1]
    assert tables.results["MissingModule"] is None


def test_table_service_normalizes_legacy_module_table_names() -> None:
    assert TableService.module_name_from_table_type("easyqc_AnatRestAll") == "AnatRestAll"
    assert TableService.module_name_from_table_type("AnatRestAll") == "AnatRestAll"


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_table_saves_keep_shared_permissions(tmp_path) -> None:
    service = TableService()
    project = _existing_project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["SUB001"]}))
    csv_path = project.table_dir / f"{TABLE_ALL}.csv"
    assert csv_path.exists()
    type_files = [path for path in project.table_dir.iterdir() if path != csv_path and path.is_file()]
    for path in (csv_path, *type_files):
        os.chmod(path, 0o664)

    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["SUB001", "SUB002"]}))

    for path in (csv_path, *type_files):
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o664, path
    assert service.load_table(project, TABLE_ALL)["easyqcid"].tolist() == ["SUB001", "SUB002"]


@pytest.mark.parametrize("marked", ["utf-8", "utf-16-le"])
def test_table_service_read_csv_keeps_a_byte_order_mark_out_of_a_typed_table(
    tmp_path, marked
) -> None:
    """M-27: a table re-saved by Excel as “CSV UTF-8” or “Unicode text” starts with a mark."""
    service = TableService()
    project = _existing_project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({
        "easyqcid": ["SUB001", "SUB002"], "姓名": ["张三", "李四"],
        "code": ["02", "01"], "age": [29, None],
    }))
    path = service.table_path(project, TABLE_ALL)
    types_path = Path(str(path) + ".types.json")
    before = service.read_csv(path)
    assert before["code"].tolist() == ["02", "01"]

    plain = path.read_bytes()
    catalog = json.loads(types_path.read_text(encoding="utf-8"))
    marked_bytes = {
        "utf-8": codecs.BOM_UTF8 + plain,
        "utf-16-le": codecs.BOM_UTF16_LE + plain.decode("utf-8").encode("utf-16-le"),
    }[marked]
    path.write_bytes(marked_bytes)
    # Type records are keyed by the digest of the CSV bytes: move it to the new ones.
    catalog["versions"] = {
        hashlib.sha256(marked_bytes).hexdigest(): catalog["versions"][hashlib.sha256(plain).hexdigest()],
    }
    types_path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")

    pd.testing.assert_frame_equal(service.read_csv(path), before)


def test_table_service_read_csv_reads_an_ordinary_utf8_table_as_pandas_does(tmp_path) -> None:
    """M-27: no mark and no type record: pandas' inference, integers kept."""
    path = tmp_path / "plain.csv"
    path.write_bytes("easyqcid,姓名,备注,年龄\nS001,张三,,29\nS002,李四,x,\n".encode("utf-8"))

    result = TableService.read_csv(path)

    expected = pd.read_csv(path, encoding="utf-8", converters={"easyqcid": lambda value: value})
    pd.testing.assert_frame_equal(result, expected.astype({"年龄": "Int64"}))


def test_table_service_read_csv_decodes_the_whole_file_only_when_pandas_refuses_it(
    tmp_path, monkeypatch
) -> None:
    """M-27 hot-path guard (implementation-level on purpose).

    The byte position in the encoding error needs one decode of the whole
    file. It is paid when pandas has refused the bytes, never when a project
    table reads fine.
    """
    decodes = []

    class Counted(bytes):
        def decode(self, encoding="utf-8", errors="strict"):
            decodes.append(encoding)
            return super().decode(encoding, errors)

    read_typed_csv = core.table_service.read_typed_csv
    monkeypatch.setattr(
        core.table_service,
        "read_typed_csv",
        lambda payload, schema: read_typed_csv(Counted(payload), schema),
    )
    service = TableService()
    project = _existing_project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["001", "002"], "age": [29, None]}))
    plain, marked, refused = (tmp_path / name for name in ("plain.csv", "marked.csv", "gbk.csv"))
    plain.write_bytes("easyqcid,姓名\n001,张三\n002,\n".encode("utf-8"))
    marked.write_bytes(codecs.BOM_UTF16_LE + "easyqcid,姓名\n001,张三\n".encode("utf-16-le"))
    refused.write_bytes("easyqcid,name\n001,李四\n".encode("gbk"))

    service.load_table(project, TABLE_ALL)  # with its type record
    service.read_csv(plain)  # inference
    service.read_csv(marked)  # UTF-16 by its mark

    assert decodes == []
    with pytest.raises(ValueError, match="文件不是 UTF-8 编码"):
        service.read_csv(refused)
    assert decodes == ["utf-8"]


def _types_path(service: TableService, project: Project) -> Path:
    return Path(str(service.table_path(project, TABLE_ALL)) + ".types.json")


def _save_list(service: TableService, project: Project) -> None:
    """A list with a text column that looks numeric and a number column."""

    service.save_table(project, TABLE_ALL, pd.DataFrame({
        "easyqcid": ["SUB001", "SUB002"], "phone": ["0011001", "0011002"], "age": [29, 31],
    }))


# (CSV text, easyqcids, phones, ages): the list edited outside EasyQC, header kept.
_EDITED_LISTS = {
    "cell": (
        "easyqcid,phone,age\nSUB001,0011009,29\nSUB002,0011002,31\n",
        ["SUB001", "SUB002"], ["0011009", "0011002"], [29, 31],
    ),
    "added_row": (
        "easyqcid,phone,age\nSUB001,0011001,29\nSUB002,0011002,31\nSUB003,0011003,33\n",
        ["SUB001", "SUB002", "SUB003"], ["0011001", "0011002", "0011003"], [29, 31, 33],
    ),
    "deleted_row": (
        "easyqcid,phone,age\nSUB002,0011002,31\n",
        ["SUB002"], ["0011002"], [31],
    ),
    # A blank in a text column: the CSV cannot tell "" from missing; it is missing.
    "blank_text_cell": (
        "easyqcid,phone,age\nSUB001,,29\nSUB002,0011002,31\n",
        ["SUB001", "SUB002"], [None, "0011002"], [29, 31],
    ),
}


def _cells(column: pd.Series) -> list:
    """The values of ``column``, each missing one as None."""

    return [None if pd.isna(value) else value for value in column.tolist()]


@pytest.mark.parametrize("edited", sorted(_EDITED_LISTS))
def test_table_service_reads_a_list_edited_outside_with_its_recorded_column_types(
    tmp_path, edited,
) -> None:
    """R-1: a changed cell or row is not a changed table; R-2: text stays text."""

    service = TableService()
    project = _existing_project(tmp_path)
    _save_list(service, project)
    path = service.table_path(project, TABLE_ALL)
    types_path = _types_path(service, project)
    record = types_path.read_bytes()
    text, easyqcids, phones, ages = _EDITED_LISTS[edited]
    path.write_text(text, encoding="utf-8")
    assert types_path.read_bytes() == record

    snapshot = service.load_table_snapshot(project, TABLE_ALL)

    assert _cells(snapshot.dataframe["easyqcid"]) == easyqcids
    assert _cells(snapshot.dataframe["phone"]) == phones
    assert pd.api.types.is_integer_dtype(snapshot.dataframe["age"])
    assert snapshot.dataframe["age"].tolist() == ages
    # The next save goes through as usual and keeps the column types.
    changed = snapshot.dataframe.assign(age=snapshot.dataframe["age"] + 1)
    service.save_table(project, TABLE_ALL, changed, expected_revision=snapshot.revision)
    pd.testing.assert_frame_equal(TableService().load_table(project, TABLE_ALL), changed)


@pytest.mark.parametrize("edited", [
    "easyqcid,age\nSUB001,29\nSUB002,31\n",  # a column removed
    "easyqcid,mobile,age\nSUB001,0011001,29\nSUB002,0011002,31\n",  # a column renamed
    "easyqcid,age,phone\nSUB001,29,0011001\nSUB002,31,0011002\n",  # columns reordered
])
def test_table_service_rejects_a_list_edited_outside_whose_columns_changed(
    tmp_path, edited,
) -> None:
    """The record cannot say which column is which any more: refuse, in so many words."""

    service = TableService()
    project = _existing_project(tmp_path)
    _save_list(service, project)
    path = service.table_path(project, TABLE_ALL)
    path.write_text(edited, encoding="utf-8")

    with pytest.raises(TableServiceError) as raised:
        service.load_table(project, TABLE_ALL)

    message = str(raised.value)
    assert str(_types_path(service, project)) in message
    # The list itself is named too, not only inside the record's own path.
    assert str(path) in message.replace(str(_types_path(service, project)), "")
    assert "重新导入" in message
    assert path.read_text(encoding="utf-8") == edited


def test_table_service_prefers_the_recorded_version_that_keeps_more_columns_as_written(
    tmp_path,
) -> None:
    """After two saves both recorded versions have these columns; text loses nothing."""

    service = TableService()
    project = _existing_project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "code": ["02"]}))
    service.save_table(project, TABLE_ALL, pd.DataFrame({"easyqcid": ["A"], "code": [3]}))
    service.table_path(project, TABLE_ALL).write_text("easyqcid,code\nA,04\n", encoding="utf-8")

    assert service.load_table(project, TABLE_ALL)["code"].tolist() == ["04"]


def test_table_service_keeps_digits_a_number_cannot_hold_when_the_type_record_is_gone(
    tmp_path,
) -> None:
    """R-2: without its type record the list must not lose digits on the next save."""

    service = TableService()
    project = _existing_project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({
        "easyqcid": ["SUB001", "SUB002", "SUB003"],
        "phone": ["0011001", "0011002", "0011003"],
        # Longer than a float keeps exact.
        "big": ["9007199254740993", "9007199254740995", None],
        "age": [29, None, 31],
    }))
    _types_path(service, project).unlink()

    loaded = service.load_table(project, TABLE_ALL)

    assert loaded["phone"].tolist() == ["0011001", "0011002", "0011003"]
    assert loaded["big"].tolist()[:2] == ["9007199254740993", "9007199254740995"]
    assert pd.isna(loaded["big"].iloc[2])
    assert pd.api.types.is_float_dtype(loaded["age"])
    assert loaded["age"].iloc[0] == 29 and pd.isna(loaded["age"].iloc[1])
    # Adding a column writes the list back: the digits must come through it.
    loaded["score"] = [1, 2, 3]
    service.save_table(project, TABLE_ALL, loaded)
    reread = TableService().load_table(project, TABLE_ALL)
    assert reread["phone"].tolist() == ["0011001", "0011002", "0011003"]
    assert reread["big"].tolist()[:2] == ["9007199254740993", "9007199254740995"]
    assert pd.isna(reread["big"].iloc[2])
    assert reread["age"].tolist()[::2] == [29.0, 31.0] and pd.isna(reread["age"].iloc[1])
    assert reread["score"].tolist() == [1, 2, 3]


@pytest.mark.parametrize(
    ("cells", "expected"),
    [
        # A leading zero beside a decimal: the column is text in either order.
        (("01", "1.5"), ["01", "1.5"]),
        (("1.5", "01"), ["1.5", "01"]),
        # Integers that come back as written beside a decimal stay numbers.
        (("1", "1.5"), [1.0, 1.5]),
        (("1.5", "1"), [1.5, 1.0]),
    ],
)
def test_table_service_reads_a_list_without_record_the_same_in_any_row_order(
    tmp_path,
    cells,
    expected,
) -> None:
    """R-2 without the record: whether ``01`` is kept must not depend on the
    row order. It once did: ``1.5`` above ``01`` turned ``01`` into ``1.0``."""

    service = TableService()
    project = _existing_project(tmp_path)
    _save_list(service, project)
    _types_path(service, project).unlink()
    service.table_path(project, TABLE_ALL).write_text(
        f"easyqcid,code\nSUB001,{cells[0]}\nSUB002,{cells[1]}\n", encoding="utf-8",
    )

    loaded = service.load_table(project, TABLE_ALL)

    assert loaded["code"].tolist() == expected


def test_table_service_keeps_digits_typed_into_a_number_column_edited_outside(
    tmp_path,
) -> None:
    """R-2 with the record still there: 0029 typed into a number column is not 29."""

    service = TableService()
    project = _existing_project(tmp_path)
    service.save_table(project, TABLE_ALL, pd.DataFrame({
        "easyqcid": ["SUB001", "SUB002", "SUB003"], "age": [29, 31, 33],
    }))
    service.table_path(project, TABLE_ALL).write_text(
        "easyqcid,age\nSUB001,0029\nSUB002,31\nSUB003,\n", encoding="utf-8",
    )

    loaded = service.load_table(project, TABLE_ALL)

    # The column is text as written; the blank cell stays missing.
    assert loaded["age"].tolist()[:2] == ["0029", "31"] and pd.isna(loaded["age"].iloc[2])
    # Adding a column writes the list back: the digits must come through it.
    loaded["score"] = [1, 2, 3]
    service.save_table(project, TABLE_ALL, loaded)
    reread = TableService().load_table(project, TABLE_ALL)
    assert reread["age"].tolist()[:2] == ["0029", "31"] and pd.isna(reread["age"].iloc[2])
    assert reread["score"].tolist() == [1, 2, 3]


@pytest.mark.parametrize("record", [True, False])
def test_table_service_names_a_list_file_emptied_by_hand(tmp_path, record) -> None:
    """R-1: an empty list is named as such, not reported as a damaged type record."""

    service = TableService()
    project = _existing_project(tmp_path)
    _save_list(service, project)
    path = service.table_path(project, TABLE_ALL)
    path.write_bytes(b"")
    if not record:
        _types_path(service, project).unlink()

    with pytest.raises(TableServiceError) as raised:
        service.load_table(project, TABLE_ALL)

    assert str(raised.value) == f"表格文件 {path} 是空的，没有表头，读不出有哪些列。请重新导入这份文件。"
    assert path.read_bytes() == b""


def test_table_service_refuses_to_save_after_the_project_folder_moved_away(tmp_path) -> None:
    """R-3: a save must not rebuild the project folder at its old path."""

    service = TableService()
    project = _existing_project(tmp_path)
    _save_list(service, project)
    project.path.rename(project.path.with_name("easyqc_SAMPLE_moved"))

    def tree() -> list[str]:
        return sorted(item.relative_to(tmp_path).as_posix() for item in tmp_path.rglob("*"))

    moved = tree()
    with pytest.raises(TableServiceError) as raised:
        service.save_table(project, TABLE_ALL, pd.DataFrame({
            "easyqcid": ["SUB001"], "phone": ["0011001"], "age": [30],
        }))

    # Word for word the sentence ProjectService uses for a moved folder: one
    # English translation serves both.
    assert str(raised.value) == (
        f"项目文件夹不在原来的位置：{project.path}。请在“项目管理”里重新导入，或把文件夹改回去"
    )
    assert not project.path.exists()
    assert tree() == moved
