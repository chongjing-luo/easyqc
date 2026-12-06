"""Read what an item view shows, for tests (display text, as the person sees it)."""

from __future__ import annotations

from PySide6.QtCore import Qt


def cell(view, row: int, column: int) -> str:
    model = view.model()
    return model.data(model.index(row, column), Qt.DisplayRole) or ""


def header(view, column: int) -> str:
    return view.model().headerData(column, Qt.Horizontal, Qt.DisplayRole) or ""


def headers(view) -> list[str]:
    return [header(view, column) for column in range(cols(view))]


def rows(view) -> int:
    return view.model().rowCount()


def cols(view) -> int:
    return view.model().columnCount()
