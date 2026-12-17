from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app_gestion_gastos.models import ParsedCsvExpense
from app_gestion_gastos.text_utils import normalize_text

REQUIRED_HEADERS = ("Fecha", "Concepto", "Movimiento", "Importe")


class BbvaImportError(ValueError):
    pass


def parse_bbva_xlsx(path: str | Path) -> list[ParsedCsvExpense]:
    xlsx_path = Path(path)
    try:
        workbook = load_workbook(xlsx_path, read_only=True, data_only=True)
    except (OSError, BadZipFile, InvalidFileException, ParseError) as error:
        message = f"No se pudo leer el fichero Excel BBVA '{xlsx_path.name}'."
        raise BbvaImportError(message) from error

    try:
        worksheet = workbook.active
        if worksheet is None:
            raise BbvaImportError("El fichero Excel BBVA no contiene hojas.")

        header_row_index = None
        header_indexes = None
        for row_index, row in enumerate(worksheet.iter_rows(values_only=True), start=1):
            indexes = _find_required_headers(row)
            if indexes is not None:
                header_row_index = row_index
                header_indexes = indexes
                break

        if header_row_index is None or header_indexes is None:
            raise BbvaImportError(
                "No se encontraron las columnas BBVA esperadas: "
                "Fecha, Concepto, Movimiento e Importe."
            )

        parsed_rows = []
        for row_index, row in enumerate(
            worksheet.iter_rows(min_row=header_row_index + 1, values_only=True),
            start=header_row_index + 1,
        ):
            if not row or all(value is None or str(value).strip() == "" for value in row):
                continue

            date_value = row[header_indexes["Fecha"]]
            amount_value = row[header_indexes["Importe"]]
            if date_value is None and amount_value is None:
                continue

            expense_date = _parse_date(date_value, row_index)
            amount = _parse_amount(amount_value, row_index)
            if amount >= 0:
                continue

            concepto = _cell_text(row[header_indexes["Concepto"]])
            description = (
                _cell_text(row[header_indexes["Movimiento"]])
                if concepto.casefold() == "bizum"
                else concepto
            )
            if not description:
                description = _cell_text(row[header_indexes["Movimiento"]])
            if not description:
                raise BbvaImportError(
                    f"Fila {row_index}: concepto y movimiento están vacíos."
                )

            normalized_description = normalize_text(description)
            if not normalized_description:
                raise BbvaImportError(
                    f"Fila {row_index}: la descripción no produce valor válido."
                )

            parsed_rows.append(
                ParsedCsvExpense(
                    expense_date=expense_date,
                    amount_cents=int(abs(amount) * 100),
                    note=description,
                    normalized_description=normalized_description,
                )
            )
        return parsed_rows
    finally:
        workbook.close()


def _find_required_headers(row: tuple[object, ...]) -> dict[str, int] | None:
    normalized = {
        str(value).strip().casefold(): index
        for index, value in enumerate(row)
        if value is not None
    }
    if all(header.casefold() in normalized for header in REQUIRED_HEADERS):
        return {
            header: normalized[header.casefold()]
            for header in REQUIRED_HEADERS
        }
    return None


def _parse_date(value: object, row_index: int) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw_date = value.strip()
        try:
            return datetime.strptime(raw_date, "%d/%m/%Y").date()
        except ValueError:
            pass
    raise BbvaImportError(
        f"Fila {row_index}: fecha no válida '{value}', se esperaba DD/MM/YYYY."
    )


def _parse_amount(value: object, row_index: int) -> Decimal:
    raw_amount = str(value).strip().replace(",", ".") if value is not None else ""
    try:
        amount = Decimal(raw_amount)
    except InvalidOperation as error:
        raise BbvaImportError(
            f"Fila {row_index}: importe no válido '{value}'."
        ) from error
    if not amount.is_finite():
        raise BbvaImportError(f"Fila {row_index}: importe no válido '{value}'.")
    return amount


def _cell_text(value: object) -> str:
    return str(value).strip() if value is not None else ""
