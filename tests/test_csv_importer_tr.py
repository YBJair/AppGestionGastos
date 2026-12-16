from datetime import date

from app_gestion_gastos.csv_importer_tr import EXPECTED_HEADERS, parse_expense_csv_tr


def test_parser_uses_transaction_start_date_from_end_date_column(tmp_path) -> None:
    values = [""] * len(EXPECTED_HEADERS)
    values[EXPECTED_HEADERS.index("date")] = "2026-01-01"
    values[EXPECTED_HEADERS.index("amount")] = "-12.34"
    values[EXPECTED_HEADERS.index("name")] = "Coffee shop"
    csv_content = ",".join(EXPECTED_HEADERS) + "\n" + ",".join(values) + "\n"
    path = tmp_path / "transactions.csv"
    path.write_text(csv_content, encoding="utf-8")

    rows = parse_expense_csv_tr(path)

    assert len(rows) == 1
    assert rows[0].expense_date == date(2025, 12, 31)
