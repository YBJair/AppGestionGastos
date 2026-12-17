from datetime import date, datetime
from decimal import Decimal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

BASE_COLUMN_WIDTH = 100
DESCRIPTION_ONLY_WIDTH = BASE_COLUMN_WIDTH * 3
DESCRIPTION_ALIAS_WIDTH = int(BASE_COLUMN_WIDTH * 2.5)


def set_description_column_widths(
    table: QTableWidget,
    description_column: int,
    alias_column: int | None = None,
) -> None:
    if alias_column is None:
        table.setColumnWidth(description_column, DESCRIPTION_ONLY_WIDTH)
        return
    table.setColumnWidth(description_column, DESCRIPTION_ALIAS_WIDTH)
    table.setColumnWidth(alias_column, DESCRIPTION_ALIAS_WIDTH)


class SortableTableWidget(QTableWidget):
    """QTableWidget que permite ordenar por cualquier columna haciendo clic en el encabezado.

    El orden por defecto es por la columna 0 (fecha) de más nuevo a más viejo.
    Las columnas pueden marcarse como no ordenables (por ejemplo, las de checkboxes).
    """

    def __init__(self, rows: int, columns: int, parent=None) -> None:
        super().__init__(rows, columns, parent)
        self._sort_column = 0
        self._sort_order = Qt.SortOrder.DescendingOrder
        self._non_sortable_columns: set[int] = set()
        self.horizontalHeader().sectionClicked.connect(self._on_section_clicked)

    def set_non_sortable_columns(self, columns: set[int]) -> None:
        self._non_sortable_columns = set(columns)

    def _on_section_clicked(self, column: int) -> None:
        if column in self._non_sortable_columns:
            return
        if column == self._sort_column:
            self._sort_order = (
                Qt.SortOrder.AscendingOrder
                if self._sort_order == Qt.SortOrder.DescendingOrder
                else Qt.SortOrder.DescendingOrder
            )
        else:
            self._sort_column = column
            self._sort_order = Qt.SortOrder.AscendingOrder
        self.sortItems(column, self._sort_order)

    def apply_saved_sort(self) -> None:
        if self.rowCount() == 0:
            return
        self.sortItems(self._sort_column, self._sort_order)


class SortableTableWidgetItem(QTableWidgetItem):
    def __lt__(self, other: QTableWidgetItem) -> bool:
        value = self.data(Qt.ItemDataRole.UserRole)
        other_value = other.data(Qt.ItemDataRole.UserRole)

        sortable_types = (Decimal, int, float, date, datetime)
        if isinstance(value, sortable_types) and isinstance(other_value, sortable_types):
            return value < other_value

        text = self.data(Qt.ItemDataRole.DisplayRole) or ""
        other_text = other.data(Qt.ItemDataRole.DisplayRole) or ""
        return str(text) < str(other_text)
