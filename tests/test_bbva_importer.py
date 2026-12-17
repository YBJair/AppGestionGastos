from datetime import date

from openpyxl import Workbook

from app_gestion_gastos.bbva_importer import parse_bbva_xlsx
from app_gestion_gastos.database import SQLiteDatabase
from app_gestion_gastos.models import ParsedCsvExpense
from app_gestion_gastos.services import ExpenseService


def test_parser_imports_only_negative_bbva_expenses(tmp_path) -> None:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["", "Fecha valor", "Fecha", "Concepto", "Movimiento", "Importe"])
    worksheet.append(["", "30/10/2026", "30/10/2026", "Adeudo digi", "Referencia", "-10"])
    worksheet.append(["", "29/10/2026", "29/10/2026", "Abono nomina", "Referencia", "2295.51"])
    worksheet.append(["", "28/10/2026", "28/10/2026", "Pago tarjeta", "Referencia", "-2.42"])
    path = tmp_path / "bbva.xlsx"
    workbook.save(path)
    workbook.close()

    rows = parse_bbva_xlsx(path)

    assert len(rows) == 2
    assert rows[0].expense_date == date(2026, 10, 30)
    assert rows[0].amount_cents == 1000
    assert rows[0].note == "Adeudo digi"
    assert rows[1].expense_date == date(2026, 10, 28)
    assert rows[1].amount_cents == 242


def test_parser_uses_movement_when_concept_is_bizum(tmp_path) -> None:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["Fecha", "Concepto", "Movimiento", "Importe"])
    worksheet.append(["28/10/2026", "Bizum", "ENVIADO: verduras", "-7"])
    path = tmp_path / "bbva-bizum.xlsx"
    workbook.save(path)
    workbook.close()

    rows = parse_bbva_xlsx(path)

    assert len(rows) == 1
    assert rows[0].note == "ENVIADO: verduras"


def test_bbva_import_creates_job_with_bbva_source_type(tmp_path) -> None:
    database = SQLiteDatabase(tmp_path / "bbva.sqlite3")
    database.initialize()
    rows = [
        ParsedCsvExpense(
            expense_date=date(2026, 10, 28),
            amount_cents=242,
            note="Pago tarjeta",
            normalized_description="pago tarjeta",
        )
    ]

    ExpenseService(database).import_bbva_expenses("movimientos.xlsx", rows)

    jobs = database.list_import_jobs()
    assert len(jobs) == 1
    assert jobs[0].source_type == "BBVA"
