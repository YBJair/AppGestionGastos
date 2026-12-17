import os
from datetime import date
from decimal import Decimal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app_gestion_gastos.database import SQLiteDatabase
from app_gestion_gastos.filters import FilterState, FilterWidget
from app_gestion_gastos.models import Expense
from app_gestion_gastos.services import ExpenseService
from app_gestion_gastos.ui import MainWindow


def _filter_buttons(widget: FilterWidget) -> list:
    return [
        item.widget()
        for index in range(widget.applied_filters_layout.count())
        if (item := widget.applied_filters_layout.itemAt(index)).widget() is not None
    ]


def test_filter_widget_displays_applied_values_and_date_range(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "filters.sqlite3")
    database.initialize()
    widget = FilterWidget(ExpenseService(database), include_date_filters=True)

    widget.filter_category_input.setEditText("Hogar, Ocio")
    widget.filter_subcategory_input.setEditText("Luz, Viajes")
    widget.date_from_input.setDate(QDate(2026, 1, 1))
    widget.date_to_input.setDate(QDate(2026, 12, 31))
    changed_states: list[FilterState] = []
    widget.filters_changed.connect(changed_states.append)
    widget.apply_button.click()

    assert [button.text() for button in _filter_buttons(widget)] == [
        "Categoría: Hogar  ×",
        "Categoría: Ocio  ×",
        "Subcategoría: Luz  ×",
        "Subcategoría: Viajes  ×",
    ]
    widget.apply_date_button.click()
    assert [button.text() for button in _filter_buttons(widget)] == [
        "Categoría: Hogar  ×",
        "Categoría: Ocio  ×",
        "Subcategoría: Luz  ×",
        "Subcategoría: Viajes  ×",
        "Fecha: 2026-01-01..2026-12-31  ×",
    ]
    _filter_buttons(widget)[4].click()
    assert [button.text() for button in _filter_buttons(widget)] == [
        "Categoría: Hogar  ×",
        "Categoría: Ocio  ×",
        "Subcategoría: Luz  ×",
        "Subcategoría: Viajes  ×",
    ]
    _filter_buttons(widget)[0].click()
    assert changed_states[-1] == FilterState(
        categories=("Ocio",),
        subcategories=("Luz", "Viajes"),
    )
    assert [button.text() for button in _filter_buttons(widget)] == [
        "Categoría: Ocio  ×",
        "Subcategoría: Luz  ×",
        "Subcategoría: Viajes  ×",
    ]
    _filter_buttons(widget)[1].click()
    assert [button.text() for button in _filter_buttons(widget)] == [
        "Categoría: Ocio  ×",
        "Subcategoría: Viajes  ×",
    ]
    assert changed_states[-1] == FilterState(
        categories=("Ocio",),
        subcategories=("Viajes",),
    )
    application.processEvents()


def test_filter_widget_accumulates_or_values_across_applications(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "filters-accumulated.sqlite3")
    database.initialize()
    widget = FilterWidget(ExpenseService(database))

    widget.filter_category_input.setEditText("Hogar")
    widget.apply_button.click()
    widget.filter_category_input.setEditText("Ocio")
    widget.apply_button.click()

    assert [button.text() for button in _filter_buttons(widget)] == [
        "Categoría: Hogar  ×",
        "Categoría: Ocio  ×",
    ]
    emitted_states: list[FilterState] = []
    widget.filters_changed.connect(lambda state: emitted_states.append(state))
    _filter_buttons(widget)[0].click()
    assert [button.text() for button in _filter_buttons(widget)] == ["Categoría: Ocio  ×"]
    assert emitted_states == [FilterState(categories=("Ocio",))]
    _filter_buttons(widget)[0].click()
    assert not _filter_buttons(widget)
    assert emitted_states == [FilterState(categories=("Ocio",)), FilterState()]
    application.processEvents()


def test_filter_widget_applies_and_displays_amount_range(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "filters-amount.sqlite3")
    database.initialize()
    widget = FilterWidget(ExpenseService(database), include_amount_filters=True)
    changed_states: list[FilterState] = []
    widget.filters_changed.connect(changed_states.append)

    widget.amount_from_input.setText("12.5")
    assert widget.amount_to_input.text() == "12.5"
    widget.apply_amount_button.click()

    assert changed_states[-1].amount_from == Decimal("12.5")
    assert changed_states[-1].amount_to == Decimal("12.5")
    assert [button.text() for button in _filter_buttons(widget)] == [
        "Importe: 12,50 €..12,50 €  ×"
    ]

    _filter_buttons(widget)[0].click()
    assert changed_states[-1].amount_from is None
    assert changed_states[-1].amount_to is None
    assert widget.amount_from_input.text() == ""
    assert widget.amount_to_input.text() == ""
    application.processEvents()


def test_filter_widget_applies_concept_case_insensitively(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "filters-concept.sqlite3")
    database.initialize()
    widget = FilterWidget(
        ExpenseService(database),
        include_concept_filters=True,
    )
    changed_states: list[FilterState] = []
    widget.filters_changed.connect(changed_states.append)

    widget.concept_input.setText("treo")
    widget.apply_concept_button.click()

    assert changed_states[-1].concept == "treo"
    assert [button.text() for button in _filter_buttons(widget)] == [
        "Concepto: treo  ×"
    ]
    _filter_buttons(widget)[0].click()
    assert changed_states[-1].concept is None
    assert not _filter_buttons(widget)
    application.processEvents()


def test_amount_input_selects_existing_text_on_click(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "filters-select-text.sqlite3")
    database.initialize()
    widget = FilterWidget(ExpenseService(database), include_amount_filters=True)
    widget.amount_from_input.setText("123.45")
    widget.show()
    application.processEvents()

    QTest.mouseClick(widget.amount_from_input, Qt.MouseButton.LeftButton)

    assert widget.amount_from_input.selectedText() == "123.45"
    application.processEvents()


def test_filter_apply_buttons_only_apply_their_own_fields(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "filters-separate-apply.sqlite3")
    database.initialize()
    widget = FilterWidget(
        ExpenseService(database),
        include_date_filters=True,
        include_amount_filters=True,
    )
    changed_states: list[FilterState] = []
    widget.filters_changed.connect(changed_states.append)

    widget.filter_category_input.setEditText("Hogar")
    widget.date_from_input.setDate(QDate(2026, 1, 1))
    widget.date_to_input.setDate(QDate(2026, 12, 31))
    widget.amount_from_input.setText("10")
    widget.apply_button.click()
    assert changed_states[-1] == FilterState(categories=("Hogar",))

    widget.apply_date_button.click()
    assert changed_states[-1] == FilterState(
        categories=("Hogar",),
        date_from=date(2026, 1, 1),
        date_to=date(2026, 12, 31),
    )

    widget.apply_amount_button.click()
    assert changed_states[-1] == FilterState(
        categories=("Hogar",),
        date_from=date(2026, 1, 1),
        date_to=date(2026, 12, 31),
        amount_from=Decimal("10"),
        amount_to=Decimal("10"),
    )
    application.processEvents()


def test_removing_filter_refreshes_expense_results(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "filters-remove-view.sqlite3")
    database.initialize()
    database.add(
        Expense("Hogar", "Compra", Decimal("10.00"), date.today(), subcategory="General")
    )
    database.add(
        Expense("Ocio", "Entrada", Decimal("20.00"), date.today(), subcategory="General")
    )
    window = MainWindow(ExpenseService(database))

    window.filter_widget.filter_category_input.setEditText("Hogar")
    window.filter_widget.apply_button.click()
    assert window.table.rowCount() == 1

    _filter_buttons(window.filter_widget)[0].click()
    assert window.table.rowCount() == 2
    application.processEvents()


def test_amount_range_filters_expenses_inclusively(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "filters-expense-range.sqlite3")
    database.initialize()
    expenses = (
        ("Menor", "8.99"),
        ("Límite inferior", "9.00"),
        ("Dentro", "20.00"),
        ("Mayor", "20.01"),
    )
    for name, amount in expenses:
        database.add(
            Expense(
                "Hogar",
                name,
                Decimal(amount),
                date.today(),
                subcategory="General",
            )
        )
    window = MainWindow(ExpenseService(database))

    window.filter_widget.amount_from_input.setText("9")
    window.filter_widget.amount_to_input.setText("20")
    window.filter_widget.apply_amount_button.click()
    assert window.table.rowCount() == 2
    assert {
        window.table.item(row, 1).text() for row in range(window.table.rowCount())
    } == {"Límite inferior", "Dentro"}
    application.processEvents()


def test_concept_filter_matches_description_anywhere_case_insensitively(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "filters-concept-expense.sqlite3")
    database.initialize()
    database.add(
        Expense(
            "Hogar",
            "PaTreon",
            Decimal("10.00"),
            date.today(),
            subcategory="General",
        )
    )
    database.add(
        Expense(
            "Hogar",
            "Otro concepto",
            Decimal("20.00"),
            date.today(),
            subcategory="General",
        )
    )
    window = MainWindow(ExpenseService(database))

    window.filter_widget.concept_input.setText("treo")
    window.filter_widget.apply_concept_button.click()

    assert window.table.rowCount() == 1
    assert window.table.item(0, 1).text() == "PaTreon"
    application.processEvents()


def test_concept_filter_ignores_accents(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "filters-accent.sqlite3")
    database.initialize()
    database.add(
        Expense(
            "Hogar",
            "Café",
            Decimal("10.00"),
            date.today(),
            subcategory="General",
        )
    )
    window = MainWindow(ExpenseService(database))

    window.filter_widget.concept_input.setText("afe")
    window.filter_widget.apply_concept_button.click()

    assert window.table.rowCount() == 1
    assert window.table.item(0, 1).text() == "Café"
    application.processEvents()
