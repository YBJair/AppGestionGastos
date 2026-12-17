import os
from datetime import date
from decimal import Decimal
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog

from app_gestion_gastos.database import SQLiteDatabase
from app_gestion_gastos.divide_expense import DivideExpenseDialog
from app_gestion_gastos.models import Expense
from app_gestion_gastos.services import ExpenseService
from app_gestion_gastos.travel_views import TravelDialog, TravelsView


def test_create_travel_filters_unassigned_expenses_and_calculates_total(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "travel-view.sqlite3")
    database.initialize()
    expenses = [
        database.add(
            Expense(
                "Viaje",
                alias,
                amount,
                date(2026, 6, day),
                subcategory="General",
            )
        )
        for alias, amount, day in (
            ("Hotel", Decimal("50.00"), 1),
            ("Comida", Decimal("20.00"), 2),
            ("Tren", Decimal("30.00"), 3),
        )
    ]
    database.create_travel(
        "Viaje existente", date(2026, 6, 2), date(2026, 6, 2), [expenses[1].id]
    )

    service = ExpenseService(database)
    dialog = TravelDialog(service)
    assert dialog.table.rowCount() == 2
    assert [dialog.table.item(row, 0).text() for row in range(2)] == ["Hotel", "Tren"]

    dialog.table.item(0, 3).setCheckState(Qt.CheckState.Checked)
    assert dialog.total_input.text() == "50.00 €"

    dialog.date_from_input.setDate(dialog.date_from_input.date().addDays(2))
    assert dialog.table.rowCount() == 1
    assert dialog.table.item(0, 0).text() == "Tren"
    assert dialog.total_input.text() == "0.00 €"
    dialog.table.item(0, 3).setCheckState(Qt.CheckState.Checked)
    assert dialog.total_input.text() == "30.00 €"

    dialog.name_input.setText("Escapada")
    dialog._apply()

    assert service.list_travels()[-1].name == "Escapada"
    assert service.list_travels()[-1].total == Decimal("30.00")
    assert database.list_all()[0].travel_id == service.list_travels()[-1].id

    view = TravelsView(service)
    assert view.table.rowCount() == 2
    assert view.table.item(1, 0).text() == "Escapada"
    application.processEvents()


def test_dividing_a_travel_expense_keeps_its_travel_and_total(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "divide-travel-expense.sqlite3")
    database.initialize()
    expense = database.add(
        Expense(
            "Viaje",
            "Hotel",
            Decimal("80.00"),
            date(2026, 6, 1),
            subcategory="Estancia",
        )
    )
    travel_id = database.create_travel(
        "Escapada", date(2026, 6, 1), date(2026, 6, 3), [expense.id]
    )

    dialog = DivideExpenseDialog(ExpenseService(database), database.list_all()[0])
    assert dialog.table.columnWidth(0) == 300
    dialog._apply()

    divided = database.list_all()
    assert len(divided) == 1
    assert divided[0].travel_id == travel_id
    assert database.list_travels()[0].total == Decimal("80.00")
    application.processEvents()


def test_edit_travel_filters_expenses_and_updates_selection(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "edit-travel.sqlite3")
    database.initialize()
    expenses = [
        database.add(
            Expense("Viaje", alias, amount, date(2026, 6, day), subcategory="General")
        )
        for alias, amount, day in (
            ("Hotel", Decimal("50.00"), 1),
            ("Comida", Decimal("20.00"), 2),
            ("Tren", Decimal("30.00"), 3),
            ("Taxi", Decimal("15.00"), 3),
        )
    ]
    travel_id = database.create_travel(
        "Viaje inicial", date(2026, 6, 1), date(2026, 6, 2), [expenses[0].id]
    )
    other_travel_id = database.create_travel(
        "Otro viaje", date(2026, 6, 3), date(2026, 6, 3), [expenses[3].id]
    )
    service = ExpenseService(database)
    travel = next(item for item in service.list_travels() if item.id == travel_id)
    dialog = TravelDialog(service, travel)

    assert dialog.name_input.text() == "Viaje inicial"
    assert dialog.table.rowCount() == 2
    assert dialog.table.item(0, 0).text() == "Hotel"
    assert dialog.table.item(0, 3).checkState() == Qt.CheckState.Checked
    assert dialog.table.item(1, 0).text() == "Comida"

    dialog.date_from_input.setDate(dialog.date_from_input.date().addDays(2))
    assert dialog.table.rowCount() == 2
    assert {dialog.table.item(row, 0).text() for row in range(2)} == {"Hotel", "Tren"}
    assert dialog.table.item(0, 3).checkState() == Qt.CheckState.Checked
    assert dialog.total_input.text() == "50.00 €"

    hotel_row = next(
        row for row in range(dialog.table.rowCount()) if dialog.table.item(row, 0).text() == "Hotel"
    )
    train_row = next(
        row for row in range(dialog.table.rowCount()) if dialog.table.item(row, 0).text() == "Tren"
    )
    dialog.table.item(hotel_row, 3).setCheckState(Qt.CheckState.Unchecked)
    dialog.table.item(train_row, 3).setCheckState(Qt.CheckState.Checked)
    dialog.name_input.setText("Viaje editado")
    dialog._apply()

    updated_travel = next(
        item for item in service.list_travels() if item.id == travel_id
    )
    assert updated_travel.name == "Viaje editado"
    assert updated_travel.date_from == date(2026, 6, 3)
    assert updated_travel.date_to == date(2026, 6, 3)
    assert updated_travel.total == Decimal("30.00")
    expenses_by_id = {expense.id: expense for expense in database.list_all()}
    assert expenses_by_id[expenses[0].id].travel_id is None
    assert expenses_by_id[expenses[2].id].travel_id == travel_id
    assert expenses_by_id[expenses[3].id].travel_id == other_travel_id
    application.processEvents()


def test_double_clicking_travel_opens_dialog_for_selected_trip(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "travel-double-click.sqlite3")
    database.initialize()
    expense = database.add(
        Expense(
            "Viaje",
            "Hotel",
            Decimal("80.00"),
            date(2026, 6, 1),
            subcategory="Estancia",
        )
    )
    database.create_travel(
        "Escapada", date(2026, 6, 1), date(2026, 6, 2), [expense.id]
    )
    service = ExpenseService(database)
    view = TravelsView(service)
    travel = service.list_travels()[0]

    with patch("app_gestion_gastos.travel_views.TravelDialog") as dialog_type:
        dialog_type.return_value.exec.return_value = QDialog.DialogCode.Rejected
        view.table.itemDoubleClicked.emit(view.table.item(0, 0))

    dialog_type.assert_called_once_with(service, travel, view)
    dialog_type.return_value.exec.assert_called_once_with()
    application.processEvents()
