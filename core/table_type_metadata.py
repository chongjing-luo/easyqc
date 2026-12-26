"""Pure CSV type metadata codec; never stores formulas or cell values.

CSV still owns the values. Text and nullable object-integer columns need
protection from pandas inference; compact masks distinguish cell types.
"""

from __future__ import annotations

import base64
import binascii
import codecs
from io import BytesIO
import re

import numpy as np
import pandas as pd


# An integer written with a redundant leading zero, sign included: ``0055``,
# ``007``, ``-007``, ``+007``, ``00``. Not ``0``, ``0.55``, ``-0.5``, ``0e5``.
_LEADING_ZERO_INTEGER = re.compile(r"[+-]?0[0-9]+")
# A whole cell that is an integer written as digits, sign included.
_INTEGER_TEXT = re.compile(r"[+-]?[0-9]+")


def _encode_mask(mask: pd.Series) -> str:
    values = mask.to_numpy(dtype=bool)
    return base64.b64encode(np.packbits(values)).decode("ascii") if values.any() else ""


def _decode_mask(encoded: object, rows: int) -> np.ndarray:
    if not isinstance(encoded, str):
        raise ValueError("invalid type bitmap")
    if encoded == "":
        return np.zeros(rows, dtype=bool)
    try:
        payload = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError("invalid type bitmap") from error
    if len(payload) != (rows + 7) // 8:
        raise ValueError("type bitmap length does not match rows")
    if rows % 8 and payload[-1] & ((1 << (8 - rows % 8)) - 1):
        raise ValueError("type bitmap has nonzero padding")
    return np.unpackbits(np.frombuffer(payload, dtype=np.uint8), count=rows).astype(bool)


def describe_table_types(frame: pd.DataFrame) -> dict:
    """Describe inference-sensitive cells; reject unsupported mixed cells.

    No I/O or mutation. Other columns retain the existing CSV inference.
    """

    columns = list(frame.columns)
    if any(not isinstance(name, str) or not name for name in columns) or len(set(columns)) != len(columns):
        raise ValueError("table type metadata requires unique nonempty text column names")
    preserved = {}
    for name in columns:
        values = frame[name]
        if isinstance(values.dtype, pd.CategoricalDtype) or (
            pd.api.types.is_integer_dtype(values.dtype) and values.isna().any()
        ):
            values = values.astype(object)
        string_dtype = isinstance(values.dtype, pd.StringDtype)
        inferred = pd.api.types.infer_dtype(values, skipna=True)
        if not string_dtype and not pd.api.types.is_object_dtype(values.dtype):
            continue
        if string_dtype or inferred in {"string", "unicode", "empty"}:
            preserved[name] = {
                "kind": "text", "dtype": "string" if string_dtype else "object",
                "nulls": _encode_mask(values.isna()),
            }
        elif inferred in {"mixed", "mixed-integer"} or (
            inferred == "integer" and values.isna().any()
        ):
            texts = values.map(lambda value: isinstance(value, str))
            if not texts.any() and inferred != "integer":
                continue
            nulls = values.isna()
            booleans = values.map(lambda value: isinstance(value, (bool, np.bool_)))
            numbers = ~(texts | nulls | booleans)
            if not values.loc[numbers].map(
                lambda value: isinstance(value, (int, float, np.integer, np.floating)),
            ).all():
                raise ValueError(f"unsupported cell type in mixed text column: {name}")
            preserved[name] = {
                "kind": "mixed", "dtype": "object", "nulls": _encode_mask(nulls),
                "texts": _encode_mask(texts), "booleans": _encode_mask(booleans),
            }
    return {"row_count": len(frame), "columns": columns, "preserved": preserved}


def _schema_parts(schema: object) -> tuple[int, list, dict]:
    """``(row_count, columns, preserved)`` of a well-formed schema; ValueError else."""

    if not isinstance(schema, dict) or set(schema) != {"row_count", "columns", "preserved"}:
        raise ValueError("invalid table type schema")
    rows, columns, preserved = schema["row_count"], schema["columns"], schema["preserved"]
    if type(rows) is not int or rows < 0:
        raise ValueError("invalid table type row count")
    if (not isinstance(columns, list)
            or any(not isinstance(name, str) or not name for name in columns)
            or len(set(columns)) != len(columns)
            or not isinstance(preserved, dict)
            or not set(preserved).issubset(columns)):
        raise ValueError("invalid table type columns")
    return rows, columns, preserved


def _column_spec(spec: object, name: str) -> str:
    """The kind (``text`` or ``mixed``) of a well-formed record for column ``name``."""

    if not isinstance(spec, dict) or spec.get("kind") not in {"text", "mixed"}:
        raise ValueError(f"invalid column type: {name}")
    fields = {"kind", "dtype", "nulls"}
    if spec["kind"] == "mixed":
        fields |= {"texts", "booleans"}
    if set(spec) != fields or spec["dtype"] not in {"object", "string"}:
        raise ValueError(f"invalid column type fields: {name}")
    return spec["kind"]


def read_typed_csv(payload: bytes, schema: dict | None) -> pd.DataFrame:
    """Decode CSV bytes using a matching schema, or legacy inference if absent.

    Without a schema the inference keeps every written digit: see
    :func:`keep_written_digits`. Raises ValueError for malformed metadata/shape
    or bytes that do not decode; never silently drops types.
    """

    converters = {"easyqcid": lambda value: value}
    # The mark alone names the encoding and pandas decodes the bytes, so a
    # table that reads fine is never decoded a second time.
    encoding = table_text_encoding(payload)
    if schema is not None:
        rows, columns, preserved = _schema_parts(schema)
        converters.update({name: lambda value: value for name in preserved})
    try:
        frame = pd.read_csv(BytesIO(payload), encoding=encoding, converters=converters)
        require_header_for_every_column(frame)
    except UnicodeDecodeError:
        # Name the first byte that does not decode: pandas reports a position
        # relative to its chunk, or 0.
        decode_table_text(payload)
        raise
    if schema is None:
        return keep_written_digits(frame, payload, encoding)
    if len(frame) != rows or list(frame.columns) != columns:
        raise ValueError("table type schema does not match CSV shape")
    for name, spec in preserved.items():
        _column_spec(spec, name)
        nulls = _decode_mask(spec["nulls"], rows)
        values = frame[name].astype(object)
        if not values.loc[nulls].eq("").all():
            raise ValueError("type bitmap marks nonempty CSV cells as missing")
        if spec["kind"] == "mixed":
            if spec["dtype"] != "object":
                raise ValueError("mixed column requires object dtype")
            texts = _decode_mask(spec["texts"], rows)
            booleans = _decode_mask(spec["booleans"], rows)
            if (texts & nulls | texts & booleans | nulls & booleans).any():
                raise ValueError("overlapping column type bitmaps")
            boolean_values = values.loc[booleans]
            if not boolean_values.isin(["True", "False"]).all():
                raise ValueError("invalid boolean cells in mixed column")
            values.loc[booleans] = boolean_values.eq("True").to_numpy(dtype=object)
            numbers = ~(texts | booleans | nulls)
            numeric_cells = values.loc[numbers]
            # Do not round large integer cells through float when the same
            # object column also contains fractional values.
            integers = numeric_cells.str.fullmatch(r"[+-]?[0-9]+", na=False)
            integer_cells = numeric_cells.loc[integers]
            fractional_cells = numeric_cells.loc[~integers]
            values.loc[integer_cells.index] = integer_cells.map(int).to_numpy(dtype=object)
            values.loc[fractional_cells.index] = pd.to_numeric(
                fractional_cells, errors="raise",
            ).to_numpy(dtype=object)
        values.loc[nulls] = pd.NA
        if (spec["kind"] == "mixed" and not texts.any()
                and not booleans.any() and integers.all()):
            # Numeric-only masks reuse the existing mixed schema. Restore a
            # nullable integer dtype, retaining numeric filters without float
            # rounding; larger Python integers remain exact object values.
            numeric_values = values.loc[~nulls]
            if not numeric_values.empty:
                smallest, largest = min(numeric_values), max(numeric_values)
                if -(2**63) <= smallest and largest < 2**63:
                    frame[name] = values.astype("Int64")
                    continue
                if 0 <= smallest and largest < 2**64:
                    frame[name] = values.astype("UInt64")
                    continue
        frame[name] = values.astype(spec["dtype"])
    return frame


def require_header_for_every_column(frame: pd.DataFrame) -> None:
    """Refuse a table whose rows have more cells than its header has names.

    pandas then takes the first cells of each row for row labels, and every
    name silently stands over the values of the next column.
    """

    if len(frame) and not isinstance(frame.index, pd.RangeIndex):
        names = len(frame.columns)
        raise ValueError(
            f"表头有 {names} 列，数据却有 {names + frame.index.nlevels} 列；请补全表头或删去多余的分隔符"
        )


def read_edited_csv(payload: bytes, schema: dict) -> pd.DataFrame:
    """``payload``, edited outside EasyQC, as ``read_typed_csv`` reads it with ``schema``.

    The columns the rebased ``schema`` keeps as text are read from it. The
    others were numbers when the record was written and are inferred as
    without a record, where they keep every written digit: typed in another
    program, ``0011001`` must not become 11001 on the next save. Raises what
    :func:`read_typed_csv` raises. No I/O.
    """

    frame = read_typed_csv(payload, schema)
    inferred = [name for name in frame.columns if name not in schema["preserved"]]
    if inferred:
        # A copy of its own: keep_written_digits assigns into the frame.
        frame[inferred] = keep_written_digits(
            frame[inferred].copy(), payload, table_text_encoding(payload),
        )
    return frame


def keep_written_digits(frame: pd.DataFrame, payload: bytes, encoding: str) -> pd.DataFrame:
    """``frame`` (``payload`` read by inference) with every written digit kept.

    A number column is replaced by its text when one of its cells written as
    an integer (digits, an optional sign) does not come back as written:
    leading zeros (``0011001``, ``-007``), a plus sign, or more digits than
    the number keeps. This holds whatever else the column holds and in
    whatever row the cell stands: ``01`` beside ``1.5`` keeps the column as
    text, so ``01`` is never read as ``1.0``. Columns whose integer cells all
    come back stay as pandas inferred them, decimals included. The file is
    read a second time as text to see the written cells, as the import of a
    draft does. No I/O.
    """

    numbers = [
        name for name in frame.columns
        if pd.api.types.is_numeric_dtype(frame[name].dtype)
    ]
    if not numbers:
        return frame
    written = pd.read_csv(BytesIO(payload), encoding=encoding, dtype=str)
    for name in numbers:
        if not _digits_come_back(written[name], frame[name]):
            frame[name] = written[name].to_numpy()
    return keep_integers_with_gaps(frame, written)


def keep_integers_with_gaps(
    frame: pd.DataFrame, written: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """``frame`` with integer columns that have missing cells kept integer.

    pandas reads ``1``, blank, ``3`` as 1.0, missing, 3.0, and a viewer command
    then asks for ``run-1.0``. Such a column becomes a nullable integer one.
    With ``written`` (the cells as they stand in the file) that needs every
    cell to be written as an integer, so ``1.0`` stays a decimal; without it
    (a table made by code) every number must be whole. No I/O.
    """

    for name in frame.columns:
        values = frame[name]
        if values.dtype != np.float64 or not values.isna().any():
            continue
        numbers = values.dropna()
        if numbers.empty or _printed_integers(numbers) is None:
            continue
        if written is None:
            if (numbers.abs() >= 2**53).any():
                continue  # no longer exact as decimals
        elif not all(
            isinstance(cell, int) or _INTEGER_TEXT.fullmatch(str(cell).strip())
            for cell in written.loc[numbers.index, name]
        ):
            continue
        frame[name] = values.astype("Int64")
    return frame


def _digits_come_back(written: pd.Series, parsed: pd.Series) -> bool:
    """Whether every cell written as an integer prints back as written.

    Cells that are not integer texts (decimals, exponents) are pandas' own
    reading and are not compared. Every integer cell is checked, so the answer
    does not depend on the row order, as :func:`keep_written_digits` describes.
    """

    numbers = parsed.dropna()
    texts = written.loc[numbers.index]
    printed = _printed_integers(numbers)
    if printed is not None and texts.eq(printed).all():
        return True
    for text, number in zip(texts, numbers):
        if not isinstance(text, str) or not _INTEGER_TEXT.fullmatch(text.strip()):
            continue  # decimals and the like are pandas' own reading
        try:
            same = str(int(number)) == text.strip()
        except (OverflowError, ValueError):  # a number with no integer form
            same = False
        if not same:
            return False
    return True


def _printed_integers(numbers: pd.Series) -> pd.Series | None:
    """``numbers`` as ``str(int(value))`` prints them; None where one is no int64.

    A float column has missing cells; its integral values print as integers.
    """

    values = numbers.to_numpy()
    if pd.api.types.is_float_dtype(values.dtype):
        if not ((values == np.trunc(values)) & (np.abs(values) < 2 ** 63)).all():
            return None
        values = values.astype("int64")
    return pd.Series(values.astype(str), index=numbers.index)


def csv_columns(payload: bytes) -> list[str]:
    """The column names of CSV bytes, in file order, as pandas reads them."""

    header = pd.read_csv(
        BytesIO(payload), encoding=table_text_encoding(payload), nrows=0,
    )
    return list(header.columns)


def _number_prints_as_written(cell: object) -> bool:
    """Whether the number ``read_typed_csv`` reads in ``cell`` prints as ``cell``."""

    try:
        if _INTEGER_TEXT.fullmatch(cell):
            number = int(cell)
        else:
            number = pd.to_numeric(cell, errors="raise")
    except (TypeError, ValueError):
        return False
    return str(number) == cell


def rebase_table_types(schema: dict, payload: bytes) -> dict:
    """``schema`` for CSV bytes that keep its columns but were edited elsewhere.

    The column order and the kind of every preserved column come from
    ``schema``; the row count and the cell masks come from the bytes. A blank
    cell is missing, as it is when the file is imported again: the CSV cannot
    tell ``""`` from missing. In a text column every cell is text. In a mixed
    column ``True`` and ``False`` are booleans and a cell is a number only
    where that number prints as the cell was written (``02`` stays text, ``2``
    is 2): the file cannot say which numeric-looking cells were text, and text
    is what a later save writes back unchanged. Raises ValueError for a
    malformed ``schema`` or for other columns. No I/O.
    """

    _rows, columns, preserved = _schema_parts(schema)
    kinds = {name: _column_spec(spec, name) for name, spec in preserved.items()}
    cells = pd.read_csv(
        BytesIO(payload), encoding=table_text_encoding(payload),
        converters={name: (lambda value: value) for name in preserved},
    )
    if list(cells.columns) != columns:
        raise ValueError("table type schema does not match CSV shape")
    rebased = {}
    for name, kind in kinds.items():
        column = cells[name]
        blank = column.eq("")
        if kind == "text":
            rebased[name] = {
                "kind": "text", "dtype": preserved[name]["dtype"],
                "nulls": _encode_mask(blank),
            }
            continue
        booleans = column.isin(["True", "False"])
        numbers = column.map(_number_prints_as_written)
        rebased[name] = {
            "kind": "mixed", "dtype": preserved[name]["dtype"],
            "nulls": _encode_mask(blank),
            "texts": _encode_mask(~blank & ~booleans & ~numbers),
            "booleans": _encode_mask(booleans),
        }
    return {"row_count": len(cells), "columns": columns, "preserved": rebased}


def leading_zero_text_columns(frame: pd.DataFrame) -> tuple:
    """Columns of a text-read table with at least one leading-zero integer cell.

    ``frame`` must hold the written text of the file (no type inference):
    pandas turns ``0055`` into 55 wherever it infers a number column. A
    leading-zero integer is an optional sign, ``0`` and more digits:
    ``0055``, ``007``, ``-007``, ``+007``, ``00``. ``0``, ``0.55``, ``-0.5``
    and ``0e5`` are not. Missing cells count neither way. No I/O or mutation.
    """

    return tuple(
        name for name in frame.columns
        if any(
            isinstance(value, str) and _LEADING_ZERO_INTEGER.fullmatch(value.strip())
            for value in frame[name].tolist()
        )
    )


# Byte order marks, longest first: the UTF-32 LE mark starts with the UTF-16
# LE mark. Each codec named here consumes the mark and takes the byte order
# from it.
_TEXT_MARKS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def table_text_encoding(payload: bytes) -> str:
    """The encoding that the byte order mark at the start of ``payload`` names.

    A UTF-8, UTF-16 or UTF-32 mark selects ``utf-8-sig``, ``utf-16`` or
    ``utf-32``; without a mark the bytes are UTF-8. Only the first four bytes
    are looked at and nothing else is guessed. No I/O or mutation.
    """

    for mark, encoding in _TEXT_MARKS:
        if payload.startswith(mark):
            return encoding
    if b"\x00" in payload[:4096]:
        # Read as UTF-8 this gives a table of empty columns without a word.
        raise ValueError("文件里有空字节，像是没有编码标记的 UTF-16；请另存为 UTF-8 编码")
    return "utf-8"


def decode_table_text(payload: bytes) -> tuple[str, str]:
    """``(encoding, text)`` for the bytes of a text table or list file.

    The encoding is the one ``table_text_encoding`` names. The whole of
    ``payload`` is decoded here, so bytes in any other encoding fail loudly
    (``ValueError``) with the encoding, the first byte that does not decode
    (counted from 1) and the way out, not as a codec error or as silent
    garbage. No I/O or mutation.
    """

    encoding = table_text_encoding(payload)
    try:
        return encoding, payload.decode(encoding)
    except UnicodeDecodeError as error:
        raise ValueError(
            f"文件不是 {encoding.removesuffix('-sig').upper()} 编码"
            f"（第 {error.start + 1} 字节起无法解码）；"
            "请用 Excel“另存为 CSV UTF-8”或编辑器转换编码后再导入"
        ) from error
