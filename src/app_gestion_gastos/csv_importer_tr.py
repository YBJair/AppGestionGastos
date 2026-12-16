import csv
import io
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app_gestion_gastos.models import ParsedCsvExpense
from app_gestion_gastos.text_utils import normalize_text

EXPECTED_HEADERS = (
    "datetime",
    "date",
    "account_type",
    "category",
    "type",
    "asset_class",
    "name",
    "symbol",
    "shares",
    "price",
    "amount",
    "fee",
    "tax",
    "currency",
    "original_amount",
    "original_currency",
    "fx_rate",
    "description",
    "transaction_id",
    "counterparty_name",
    "counterparty_iban",
    "payment_reference",
    "mcc_code",
)


class CsvImportError(ValueError):
    pass


def parse_expense_csv_tr(path: str | Path) -> list[ParsedCsvExpense]:
    """
    Parse a CSV file in TR format with columns:
    datetime,date,account_type,category,type,asset_class,name,symbol,shares,price,
    amount,fee,tax,currency,original_amount,original_currency,fx_rate,description,
    transaction_id,counterparty_name,counterparty_iban,payment_reference,mcc_code

    Only expense rows (amount < 0) are imported. Income rows (amount > 0) are ignored.
    """
    csv_path = Path(path)
    content = csv_path.read_bytes()
    decoded = _decode_content(content, csv_path)
    reader = csv.reader(io.StringIO(decoded, newline=""), delimiter=",")
    raw_headers = next(reader, None)
    if raw_headers is None:
        raise CsvImportError("El fichero CSV está vacío o no tiene cabecera.")

    headers = [header.strip().lstrip("\ufeff") for header in raw_headers]
    while headers and not headers[-1]:
        headers.pop()

    if tuple(headers) != EXPECTED_HEADERS:
        expected = ";".join(EXPECTED_HEADERS)
        raise CsvImportError(f"Cabecera no válida. Se esperaba: {expected}.")

    parsed_rows = []
    for row in reader:
        if not row or all(not value.strip() for value in row):
            continue
        line_number = reader.line_num
        if len(row) != len(EXPECTED_HEADERS):
            raise CsvImportError(
                f"Fila {line_number}: número de columnas no válido ({len(row)}, se esperaban {len(EXPECTED_HEADERS)})."
            )
        fields = dict(zip(EXPECTED_HEADERS, row, strict=True))

        raw_date = fields["date"].strip()
        try:
            expense_date = date.fromisoformat(raw_date) - timedelta(days=1)
        except ValueError as error:
            raise CsvImportError(
                f"Fila {line_number}: fecha no válida '{raw_date}', se esperaba YYYY-MM-DD."
            ) from error
        except OverflowError as error:
            raise CsvImportError(
                f"Fila {line_number}: no se puede restar un día a la fecha '{raw_date}'."
            ) from error

        amount_raw = fields["amount"].strip()
        try:
            amount = Decimal(amount_raw)
        except InvalidOperation:
            raise CsvImportError(
                f"Fila {line_number}: importe no válido '{amount_raw}'."
            ) from error

        # Only import expenses (negative amounts), ignore income
        if amount >= 0:
            continue

        amount_cents = int(abs(amount) * 100)

        description = fields["name"].strip() or fields["description"].strip()
        if not description:
            raise CsvImportError(f"Fila {line_number}: descripción vacía.")

        mcc_code = fields["mcc_code"].strip() or None

        normalized_description = normalize_text(description)
        if not normalized_description:
            raise CsvImportError(f"Fila {line_number}: la descripción no produce valor válido.")

        parsed_rows.append(
            ParsedCsvExpense(
                expense_date=expense_date,
                amount_cents=amount_cents,
                note=description,
                normalized_description=normalized_description,
                mcc_code=mcc_code,
            )
        )
    return parsed_rows


def _decode_content(content: bytes, path: Path) -> str:
    encodings = ("utf-8-sig", "cp1252", "latin-1")
    for encoding in encodings:
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CsvImportError(f"No se pudo decodificar el fichero {path.name}.")