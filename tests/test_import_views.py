import os
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app_gestion_gastos.csv_importer import parse_expense_csv
from app_gestion_gastos.database import SQLiteDatabase
from app_gestion_gastos.import_views import ImportJobsView, PendingImportItemsView
from app_gestion_gastos.models import ParsedCsvExpense
from app_gestion_gastos.services import ExpenseService
from app_gestion_gastos.ui import MainWindow


def _insert_job(database: SQLiteDatabase, filename: str, source_type: str, imported_at: str) -> int:
    with database.connect() as connection:
        return connection.execute(
            """
            INSERT INTO import_jobs (filename, source_type, imported_at, status)
            VALUES (?, ?, ?, 'processed')
            """,
            (filename, source_type, imported_at),
        ).lastrowid


def _insert_item(
    database: SQLiteDatabase,
    job_id: int,
    raw_description: str,
    classification: str,
    status: str,
    category_id: int | None = None,
    subcategory_id: int | None = None,
    amount_cents: int = 2599,
) -> None:
    with database.connect() as connection:
        connection.execute(
            """
            INSERT INTO import_items (
                import_job_id, raw_description, user_description, normalized_description,
                amount, expense_date, category_id, subcategory_id, classification, status
            ) VALUES (?, ?, 'Compra familiar', 'compra familiar', ?, '2026-10-20', ?, ?, ?, ?)
            """,
            (
                job_id,
                raw_description,
                amount_cents,
                category_id,
                subcategory_id,
                classification,
                status,
            ),
        )


def test_import_queries_sort_jobs_and_filter_pending_items(tmp_path) -> None:
    database = SQLiteDatabase(tmp_path / "import-views.sqlite3")
    database.initialize()
    older_job = _insert_job(database, "enero.csv", "csv", "2026-01-15T10:00:00Z")
    newer_job = _insert_job(database, "extracto.pdf", "pdf", "2026-02-20T12:00:00Z")

    _insert_item(database, newer_job, "Cargo parecido", "similar", "pending")
    _insert_item(database, newer_job, "Similar aceptado", "similar", "accepted")
    _insert_item(database, older_job, "Cargo nuevo", "unknown", "pending")

    jobs = database.list_import_jobs()
    similar_items = database.list_pending_import_items("similar")
    unknown_items = database.list_pending_import_items("unknown")

    assert [job.filename for job in jobs] == ["extracto.pdf", "enero.csv"]
    assert [item.raw_description for item in similar_items] == ["Cargo parecido"]
    assert [item.raw_description for item in unknown_items] == ["Cargo nuevo"]


def test_import_item_queries_filter_by_category_and_subcategory(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "import-item-filtering.sqlite3")
    database.initialize()
    job_id = _insert_job(database, "extracto.csv", "csv", "2026-10-20T12:30:00Z")
    with database.connect() as connection:
        category_id = connection.execute(
            "INSERT INTO categories (name) VALUES (?)", ("Hogar",)
        ).lastrowid
        subcategory_id = connection.execute(
            "INSERT INTO subcategories (category_id, name) VALUES (?, ?)",
            (category_id, "General"),
        ).lastrowid

    _insert_item(
        database, job_id, "Nueva pendiente", "unknown", "pending", category_id, subcategory_id
    )
    _insert_item(
        database,
        job_id,
        "Otra pendiente",
        "unknown",
        "pending",
        category_id,
        subcategory_id,
        5000,
    )
    _insert_item(
        database, job_id, "Duplicada", "unknown", "duplicated", category_id, subcategory_id
    )
    _insert_item(
        database,
        job_id,
        "Otra duplicada",
        "unknown",
        "duplicated",
        category_id,
        subcategory_id,
        5000,
    )

    pending = database.list_pending_import_items(
        "unknown", ["Hogar"], ["General"], Decimal("25.99"), Decimal("25.99")
    )
    duplicated = database.list_duplicated_import_items(
        ["Hogar"], ["General"], Decimal("25.99"), Decimal("25.99")
    )

    assert [item.raw_description for item in pending] == ["Nueva pendiente"]
    assert [item.raw_description for item in duplicated] == ["Duplicada"]

    view = PendingImportItemsView(ExpenseService(database), "unknown")
    view.filter_widget.filter_category_input.setEditText("Hogar")
    view.filter_widget.apply_button.click()
    view.filter_widget.amount_from_input.setText("25.99")
    view.filter_widget.amount_to_input.setText("25.99")
    view.filter_widget.apply_amount_button.click()
    assert view.table.rowCount() == 1
    application.processEvents()


def test_pending_import_items_filter_by_concept_case_insensitively(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "import-concept-filter.sqlite3")
    database.initialize()
    job_id = _insert_job(database, "extracto.csv", "csv", "2026-10-20T12:30:00Z")
    _insert_item(database, job_id, "PaTreon pago", "unknown", "pending")
    _insert_item(database, job_id, "Otro concepto", "unknown", "pending")

    view = PendingImportItemsView(ExpenseService(database), "unknown")
    view.filter_widget.concept_input.setText("treo")
    view.filter_widget.apply_concept_button.click()

    assert view.table.rowCount() == 1
    assert view.table.item(0, 0).text() == "PaTreon pago"
    application.processEvents()


def test_import_views_show_requested_columns_and_enabled_import_buttons(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "import-view-columns.sqlite3")
    database.initialize()
    _insert_job(database, "extracto.csv", "csv", "2026-10-31T12:30:00Z")

    jobs_view = ImportJobsView(ExpenseService(database))
    assert [jobs_view.table.horizontalHeaderItem(i).text() for i in range(4)] == [
        "Fichero",
        "Tipo",
        "Fecha",
        "Estado",
    ]
    assert jobs_view.import_csv_button.isEnabled()
    assert jobs_view.import_bbva_button.isEnabled()
    assert jobs_view.import_pdf_button.isEnabled()

    similar_view = PendingImportItemsView(ExpenseService(database), "similar")
    new_view = PendingImportItemsView(ExpenseService(database), "unknown")
    expected_headers = ["Descripción", "Alias", "Cantidad", "Categoría", "Subcategoría", "Fecha", "Genérico", "OK"]
    assert [similar_view.table.horizontalHeaderItem(i).text() for i in range(8)] == expected_headers
    assert [new_view.table.horizontalHeaderItem(i).text() for i in range(8)] == expected_headers
    assert new_view.table.columnWidth(0) == 250
    assert new_view.table.columnWidth(1) == 250
    assert similar_view.table.horizontalHeaderItem(similar_view.table.columnCount() - 1).text() == "OK"
    assert new_view.table.horizontalHeaderItem(new_view.table.columnCount() - 1).text() == "OK"

    window = MainWindow(ExpenseService(database))
    assert window.table.columnWidth(1) == 300
    assert window.table.horizontalHeaderItem(window.table.columnCount() - 1).text() == "Seleccionar"
    tab_names = [window.tabs.tabText(index) for index in range(window.tabs.count())]
    assert tab_names[-3:] == ["Similares", "Nuevas", "Duplicados"]
    application.processEvents()


def test_bbva_button_imports_parsed_rows(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "bbva-button.sqlite3")
    database.initialize()
    service = ExpenseService(database)
    view = ImportJobsView(service)
    xlsx_path = tmp_path / "movimientos.xlsx"
    parsed_rows = [
        ParsedCsvExpense(
            expense_date=date(2026, 10, 28),
            amount_cents=242,
            note="Pago tarjeta",
            normalized_description="pago tarjeta",
        )
    ]

    with (
        patch(
            "app_gestion_gastos.import_views.QFileDialog.getOpenFileName",
            return_value=(str(xlsx_path), "Archivos Excel BBVA (*.xlsx)"),
        ),
        patch(
            "app_gestion_gastos.import_views.parse_bbva_xlsx",
            return_value=parsed_rows,
        ),
        patch.object(
            service,
            "import_bbva_expenses",
            return_value=(1, 1),
        ) as import_bbva_expenses,
        patch("app_gestion_gastos.import_views.QMessageBox.information"),
    ):
        view.import_bbva_button.click()

    import_bbva_expenses.assert_called_once_with(str(xlsx_path), parsed_rows)
    application.processEvents()


# def test_csv_button_imports_all_rows_and_creates_categories_and_expenses(tmp_path) -> None:
#     application = QApplication.instance() or QApplication([])
#     database = SQLiteDatabase(tmp_path / "csv-button.sqlite3")
#     database.initialize()
#     csv_path = tmp_path / "inicial.csv"
#     csv_path.write_bytes(
#         (
#             "fecha;categoría;subcategoría;importe;nota\r\n"
#             "03/02/2026;Hogar;Cocina;1.234,56 €;Compra de café\r\n"
#             "04/02/2026;Hogar;Cocina;160,17 €;Compra de despensa\r\n"
#             "\r\n"
#         ).encode("cp1252")
#     )
#     service = ExpenseService(database)
#     view = ImportJobsView(service)

#     from app_gestion_gastos.csv_importer_tr import parse_expense_csv_tr
#     from app_gestion_gastos.models import ParsedCsvExpense
#     from datetime import date

#     # Create parsed expense rows that the TR parser would return
#     parsed_rows = [
#         ParsedCsvExpense(
#             expense_date=date(2026, 2, 3),
#             amount_cents=123456,
#             note="Compra de café",
#             normalized_description="compra de cafe",
#             mcc_code=None,
#         ),
#         ParsedCsvExpense(
#             expense_date=date(2026, 2, 4),
#             amount_cents=16017,
#             note="Compra de despensa",
#             normalized_description="compra de despensa",
#             mcc_code=None,
#         ),
#     ]

#     with (
#         patch(
#             "app_gestion_gastos.import_views.QFileDialog.getOpenFileName",
#             return_value=(str(csv_path), "Archivos CSV (*.csv)"),
#         ),
#         patch("app_gestion_gastos.import_views.QMessageBox.information") as information,
#         patch(
#             "app_gestion_gastos.import_views.parse_expense_csv_tr",
#             return_value=parsed_rows,
#         ),
#     ):
#         view.import_csv_button.click()

#     jobs = database.list_import_jobs()
#     import_items = database.list_import_items()
#     with database.connect() as connection:
#         items = connection.execute(
#             "SELECT * FROM import_items ORDER BY id"
#         ).fetchall()
#         expense_links = connection.execute(
#             "SELECT import_job_id, import_item_id, source, import_description "
#             "FROM expenses ORDER BY id"
#         ).fetchall()

#     assert len(jobs) == 1
#     assert jobs[0].filename == "inicial.csv"
#     assert jobs[0].source_type == "CSV"
#     assert jobs[0].status == "pending"
#     assert len(items) == 2
#     assert len(import_items) == 2
#     assert [import_item.raw_description for import_item in import_items] == [
#         "Compra de despensa",
#         "Compra de café",
#     ]
#     assert [item["classification"] for item in items] == ["unknown", "unknown"]
#     assert [item["status"] for item in items] == ["pending", "pending"]
#     assert items[0]["raw_description"] == "Compra de café"
#     assert items[0]["user_description"] == "Compra de café"
#     assert items[0]["normalized_description"] == "compra de cafe"
#     assert all(link["source"] == "import" for link in expense_links)
#     assert all(
#         link["import_job_id"] == items[0]["import_job_id"] and link["import_item_id"]
#         for link in expense_links
#     )
#     assert database.list_categories() == ["Hogar"]
#     assert database.list_subcategories("Hogar") == ["Cocina"]
#     information.assert_called_once()
#     application.processEvents()


def test_edited_amount_is_saved_when_accepting_import_item(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "edited-amount.sqlite3")
    database.initialize()
    with database.connect() as connection:
        job_id = connection.execute(
            "INSERT INTO import_jobs (filename, source_type, imported_at, status) VALUES (?, ?, ?, 'processed')",
            ("extracto.csv", "csv", "2026-10-20T12:30:00Z"),
        ).lastrowid
        connection.execute(
            """
            INSERT INTO import_items (
                import_job_id, raw_description, user_description, normalized_description,
                amount, expense_date, category_id, subcategory_id, classification, status
            ) VALUES (?, 'Cargo banco', NULL, 'cargo banco', 2599, '2026-10-20', NULL, NULL, 'unknown', 'pending')
            """,
            (job_id,),
        )

    service = ExpenseService(database)
    view = PendingImportItemsView(service, "unknown")
    application.processEvents()

    assert view.table.rowCount() == 1

    # Editar el importe de 25,99 € a 35,00 €
    amount_cell = view.table.item(0, 2)
    amount_cell.setText("35,00 €")
    # También hay que establecer categoría y subcategoría para poder aceptar
    view.table.item(0, 3).setText("Hogar")
    view.table.item(0, 4).setText("General")

    # Marcar OK
    ok_item = view.table.item(0, 7)
    ok_item.setCheckState(Qt.CheckState.Checked)
    application.processEvents()

    # La línea ya no debería estar pendiente
    pending = database.list_pending_import_items("unknown")
    assert len(pending) == 0

    # El item debería estar aceptado con el nuevo importe
    with database.connect() as connection:
        row = connection.execute(
            "SELECT amount, status FROM import_items WHERE raw_description = 'Cargo banco'"
        ).fetchone()
        assert row["amount"] == 3500
        assert row["status"] == "accepted"

    # El gasto creado debería tener el nuevo importe
    expenses = database.list_all()
    assert len(expenses) == 1
    assert expenses[0].amount == Decimal("35.00")
    application.processEvents()


def test_alias_edit_is_saved_when_item_changes(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "alias-persistence.sqlite3")
    database.initialize()
    with database.connect() as connection:
        job_id = connection.execute(
            "INSERT INTO import_jobs (filename, source_type, status) "
            "VALUES ('extracto.csv', 'csv', 'processed')"
        ).lastrowid
        item_id = connection.execute(
            """
            INSERT INTO import_items (
                import_job_id, raw_description, normalized_description,
                amount, expense_date, classification, status
            ) VALUES (?, 'Cargo banco', 'cargo banco', 2599, '2026-10-20', 'unknown', 'pending')
            """,
            (job_id,),
        ).lastrowid

    view = PendingImportItemsView(ExpenseService(database), "unknown")
    application.processEvents()
    view.table.item(0, 1).setText("Alias existente")
    application.processEvents()

    with database.connect() as connection:
        saved_alias = connection.execute(
            "SELECT user_description FROM import_items WHERE id = ?", (item_id,)
        ).fetchone()["user_description"]

    reopened = PendingImportItemsView(ExpenseService(database), "unknown")
    application.processEvents()

    assert saved_alias == "Alias existente"
    assert reopened.table.item(0, 1).text() == "Alias existente"


def test_alias_edit_fills_and_persists_category_and_subcategory(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "alias-category-edit.sqlite3")
    database.initialize()
    from app_gestion_gastos.models import Expense

    database.add(
        Expense(
            "Hogar",
            "Alias existente",
            Decimal("10.00"),
            date(2026, 1, 1),
            subcategory="General",
        )
    )
    with database.connect() as connection:
        job_id = connection.execute(
            "INSERT INTO import_jobs (filename, source_type, status) "
            "VALUES ('extracto.csv', 'csv', 'processed')"
        ).lastrowid
        item_id = connection.execute(
            """
            INSERT INTO import_items (
                import_job_id, raw_description, normalized_description,
                amount, expense_date, classification, status
            ) VALUES (?, 'Cargo banco', 'cargo banco', 2599, '2026-10-20', 'unknown', 'pending')
            """,
            (job_id,),
        ).lastrowid

    view = PendingImportItemsView(ExpenseService(database), "unknown")
    application.processEvents()
    view.table.item(0, 1).setText("Alias existente")
    application.processEvents()

    with database.connect() as connection:
        item = connection.execute(
            """
            SELECT categories.name AS category, subcategories.name AS subcategory
            FROM import_items
            LEFT JOIN categories ON categories.id = import_items.category_id
            LEFT JOIN subcategories ON subcategories.id = import_items.subcategory_id
            WHERE import_items.id = ?
            """,
            (item_id,),
        ).fetchone()

    assert view.table.item(0, 3).text() == "Hogar"
    assert view.table.item(0, 4).text() == "General"
    assert item["category"] == "Hogar"
    assert item["subcategory"] == "General"


def test_all_editable_fields_persist_when_committed(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "import-fields-persistence.sqlite3")
    database.initialize()
    with database.connect() as connection:
        job_id = connection.execute(
            "INSERT INTO import_jobs (filename, source_type, status) "
            "VALUES ('extracto.csv', 'csv', 'processed')"
        ).lastrowid
        item_id = connection.execute(
            """
            INSERT INTO import_items (
                import_job_id, raw_description, normalized_description,
                amount, expense_date, classification, status
            ) VALUES (?, 'Cargo banco', 'cargo banco', 2599, '2026-10-20', 'unknown', 'pending')
            """,
            (job_id,),
        ).lastrowid

    view = PendingImportItemsView(ExpenseService(database), "unknown")
    application.processEvents()
    view.table.item(0, 0).setText("Descripción editada")
    view.table.item(0, 1).setText("Alias")
    view.table.item(0, 2).setText("35.00")
    view.table.item(0, 3).setText("Hogar")
    view.table.item(0, 4).setText("General")
    view.table.item(0, 5).setText("2026-10-21")
    view.table.item(0, 6).setCheckState(Qt.CheckState.Checked)
    application.processEvents()

    with database.connect() as connection:
        item = connection.execute(
            """
            SELECT import_items.raw_description,
                   import_items.normalized_description,
                   import_items.user_description, import_items.amount,
                   categories.name AS category, subcategories.name AS subcategory,
                   import_items.generic, import_items.expense_date
            FROM import_items
            LEFT JOIN categories ON categories.id = import_items.category_id
            LEFT JOIN subcategories ON subcategories.id = import_items.subcategory_id
            WHERE import_items.id = ?
            """,
            (item_id,),
        ).fetchone()

    reopened = PendingImportItemsView(ExpenseService(database), "unknown")
    application.processEvents()

    assert item["raw_description"] == "Descripción editada"
    assert item["normalized_description"] == "descripcion editada"
    assert item["user_description"] == "Alias"
    assert item["amount"] == 3500
    assert item["category"] == "Hogar"
    assert item["subcategory"] == "General"
    assert item["generic"] == 1
    assert item["expense_date"] == "2026-10-21"
    assert reopened.table.item(0, 0).text() == "Descripción editada"
    assert reopened.table.item(0, 1).text() == "Alias"
    assert reopened.table.item(0, 2).text() == "35.00"
    assert reopened.table.item(0, 3).text() == "Hogar"
    assert reopened.table.item(0, 4).text() == "General"
    assert reopened.table.item(0, 5).text() == "2026-10-21"
    assert reopened.table.item(0, 6).checkState() == Qt.CheckState.Checked


def test_accepting_existing_alias_assigns_category_and_subcategory(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "alias-category-ui.sqlite3")
    database.initialize()
    from app_gestion_gastos.models import Expense

    database.add(
        Expense(
            "Hogar",
            "Alias existente",
            Decimal("10.00"),
            date(2026, 1, 1),
            subcategory="General",
        )
    )
    with database.connect() as connection:
        job_id = connection.execute(
            "INSERT INTO import_jobs (filename, source_type, status) "
            "VALUES ('extracto.csv', 'csv', 'processed')"
        ).lastrowid
        item_id = connection.execute(
            """
            INSERT INTO import_items (
                import_job_id, raw_description, normalized_description,
                amount, expense_date, classification, status
            ) VALUES (?, 'Cargo banco', 'cargo banco', 2599, '2026-10-20', 'unknown', 'pending')
            """,
            (job_id,),
        ).lastrowid

    view = PendingImportItemsView(ExpenseService(database), "unknown")
    application.processEvents()
    view.table.item(0, 1).setText("Alias existente")
    view.table.item(0, 7).setCheckState(Qt.CheckState.Checked)
    application.processEvents()

    with database.connect() as connection:
        item = connection.execute(
            """
            SELECT categories.name AS category, subcategories.name AS subcategory,
                   import_items.status
            FROM import_items
            LEFT JOIN categories ON categories.id = import_items.category_id
            LEFT JOIN subcategories ON subcategories.id = import_items.subcategory_id
            WHERE import_items.id = ?
            """,
            (item_id,),
        ).fetchone()
        expense = connection.execute(
            """
            SELECT categories.name AS category, subcategories.name AS subcategory
            FROM expenses
            JOIN categories ON categories.id = expenses.category_id
            JOIN subcategories ON subcategories.id = expenses.subcategory_id
            WHERE expenses.import_item_id = ?
            """,
            (item_id,),
        ).fetchone()

    assert item["category"] == "Hogar"
    assert item["subcategory"] == "General"
    assert item["status"] == "accepted"
    assert expense["category"] == "Hogar"
    assert expense["subcategory"] == "General"


def test_csv_parser_error_does_not_create_import_job(tmp_path) -> None:
    database = SQLiteDatabase(tmp_path / "csv-atomic.sqlite3")
    database.initialize()
    csv_path = tmp_path / "invalid.csv"
    csv_path.write_bytes(
        (
            "fecha;categoría;subcategoría;importe;nota\r\n"
            "03/02/2026;Hogar;Cocina;15,00 €;Fila válida\r\n"
            "fecha mala;Hogar;Cocina;16,00 €;Fila inválida\r\n"
        ).encode("cp1252")
    )

    with pytest.raises(ValueError, match="Fila 3"):
        parse_expense_csv(csv_path)
    assert database.list_import_jobs() == []
    with database.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM expenses").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM import_items").fetchone()[0] == 0


def _add_expense(database: SQLiteDatabase, description: str, day: int, category: str = "Hogar") -> None:
    from app_gestion_gastos.models import Expense

    database.add(
        Expense(
            category=category,
            description=description,
            amount=Decimal("10.00"),
            spent_on=date(2026, 10, day),
            subcategory="General",
        )
    )


def test_expenses_default_sort_is_date_descending(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "sort-expenses.sqlite3")
    database.initialize()
    _add_expense(database, "Primero", 1)
    _add_expense(database, "Segundo", 5)
    _add_expense(database, "Tercero", 10)

    window = MainWindow(ExpenseService(database))
    application.processEvents()

    dates = [
        window.table.item(row, 0).text() for row in range(window.table.rowCount())
    ]
    assert dates == ["2026-10-10", "2026-10-05", "2026-10-01"]


def test_expenses_click_header_sorts_ascending_and_descending(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "sort-toggle.sqlite3")
    database.initialize()
    _add_expense(database, "A", 1)
    _add_expense(database, "B", 2)
    _add_expense(database, "C", 3)

    window = MainWindow(ExpenseService(database))
    application.processEvents()

    # Clic en columna "Descripcion" (col 1): orden ascendente
    window.table.horizontalHeader().sectionClicked.emit(1)
    application.processEvents()

    descriptions = [
        window.table.item(row, 1).text() for row in range(window.table.rowCount())
    ]
    assert descriptions == ["A", "B", "C"]

    # Clic otra vez en la misma columna: orden descendente
    window.table.horizontalHeader().sectionClicked.emit(1)
    application.processEvents()

    descriptions = [
        window.table.item(row, 1).text() for row in range(window.table.rowCount())
    ]
    assert descriptions == ["C", "B", "A"]


def test_import_jobs_default_sort_is_date_descending(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "sort-jobs.sqlite3")
    database.initialize()
    _insert_job(database, "enero.csv", "csv", "2026-01-15T10:00:00Z")
    _insert_job(database, "febrero.csv", "csv", "2026-02-20T12:00:00Z")
    _insert_job(database, "marzo.csv", "csv", "2026-03-10T09:00:00Z")

    view = ImportJobsView(ExpenseService(database))
    application.processEvents()

    filenames = [
        view.table.item(row, 0).text() for row in range(view.table.rowCount())
    ]
    assert filenames == ["marzo.csv", "febrero.csv", "enero.csv"]


def test_pending_items_default_sort_is_date_descending(tmp_path) -> None:
    application = QApplication.instance() or QApplication([])
    database = SQLiteDatabase(tmp_path / "sort-items.sqlite3")
    database.initialize()
    job_id = _insert_job(database, "extracto.csv", "csv", "2026-10-31T12:30:00Z")

    with database.connect() as connection:
        for day, desc in [(1, "Uno"), (10, "Diez"), (5, "Cinco")]:
            connection.execute(
                """
                INSERT INTO import_items (
                    import_job_id, raw_description, user_description, normalized_description,
                    amount, expense_date, category_id, subcategory_id, classification, status
                ) VALUES (?, ?, NULL, NULL, 1000, ?, NULL, NULL, 'unknown', 'pending')
                """,
                (job_id, desc, f"2026-10-{day:02d}"),
            )

    view = PendingImportItemsView(ExpenseService(database), "unknown")
    application.processEvents()

    descriptions = [
        view.table.item(row, 0).text() for row in range(view.table.rowCount())
    ]
    assert descriptions == ["Diez", "Cinco", "Uno"]