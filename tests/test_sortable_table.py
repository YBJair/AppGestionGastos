import os
from decimal import Decimal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app_gestion_gastos.sortable_table import SortableTableWidget, SortableTableWidgetItem


def test_sortable_table_orders_numeric_user_role_values_numerically() -> None:
    application = QApplication.instance() or QApplication([])
    table = SortableTableWidget(4, 1)

    for row, amount in enumerate((Decimal("100"), Decimal("9"), Decimal("-10"), Decimal("20"))):
        item = SortableTableWidgetItem(f"{amount:.2f}")
        item.setData(Qt.ItemDataRole.UserRole, amount)
        table.setItem(row, 0, item)

    table.sortItems(0, Qt.SortOrder.AscendingOrder)
    assert [
        table.item(row, 0).data(Qt.ItemDataRole.UserRole) for row in range(table.rowCount())
    ] == [Decimal("-10"), Decimal("9"), Decimal("20"), Decimal("100")]

    table.sortItems(0, Qt.SortOrder.DescendingOrder)
    assert [
        table.item(row, 0).data(Qt.ItemDataRole.UserRole) for row in range(table.rowCount())
    ] == [Decimal("100"), Decimal("20"), Decimal("9"), Decimal("-10")]
    application.processEvents()
