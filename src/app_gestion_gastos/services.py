from datetime import date
from decimal import Decimal
from typing import Literal, Protocol

from app_gestion_gastos.csv_importer import parse_expense_csv
from app_gestion_gastos.csv_importer_tr import parse_expense_csv_tr
from app_gestion_gastos.models import (
    ChartData,
    Expense,
    ExpenseBreakdown,
    ExpenseSuggestion,
    ImportClassification,
    ImportItemSummary,
    ImportJobSummary,
    ImportProcessingResult,
    ParsedCsvExpense,
    ParsedPdfTransaction,
    PendingImportItemSummary,
    TravelExpenseSummary,
    TravelSummary,
)


class ExpenseRepository(Protocol):
    def add(self, expense: Expense) -> Expense: ...

    def list_travels(self) -> list[TravelSummary]: ...

    def list_unassigned_expenses(
        self, date_from: date | None = None, date_to: date | None = None
    ) -> list[TravelExpenseSummary]: ...

    def list_travel_expenses(
        self, travel_id: int, date_from: date, date_to: date
    ) -> list[TravelExpenseSummary]: ...

    def create_travel(
        self, name: str, date_from: date, date_to: date, expense_ids: list[int]
    ) -> int: ...

    def update_travel(
        self,
        travel_id: int,
        name: str,
        date_from: date,
        date_to: date,
        expense_ids: list[int],
    ) -> None: ...

    def update_expenses(self, expenses: list[Expense]) -> None: ...

    def delete_expenses(self, expense_ids: list[int]) -> None: ...

    def list_all(
        self,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        amount_from: Decimal | None = None,
        amount_to: Decimal | None = None,
        concept: str | None = None,
    ) -> list[Expense]: ...

    def list_categories(self) -> list[str]: ...

    def list_subcategories(self, category: str) -> list[str]: ...

    def list_expense_descriptions(self) -> list[str]: ...

    def list_expense_suggestions(self) -> list[ExpenseSuggestion]: ...

    def classify_import_description(
        self, normalized_description: str
    ) -> ImportClassification: ...

    def add_import_item(
        self,
        import_job_id: int,
        raw_description: str,
        amount: Decimal,
        expense_date: date,
    ) -> ImportProcessingResult: ...

    def import_csv_expenses(
        self, filename: str, rows: list[ParsedCsvExpense]
    ) -> tuple[int, int]: ...

    def import_csv_tr_expenses(
        self, filename: str, rows: list[ParsedCsvExpense]
    ) -> tuple[int, int]: ...

    def import_bbva_expenses(
        self, filename: str, rows: list[ParsedCsvExpense]
    ) -> tuple[int, int]: ...

    def import_pdf_expenses(
        self, filename: str, rows: list[ParsedPdfTransaction]
    ) -> tuple[int, int]: ...

    def accept_import_item(self, import_item_id: int) -> None: ...

    def update_import_item_alias(
        self, import_item_id: int, user_description: str
    ) -> tuple[str | None, str | None]: ...

    def update_import_item_description(
        self, import_item_id: int, raw_description: str
    ) -> None: ...

    def update_import_item_expense_date(
        self, import_item_id: int, expense_date: date
    ) -> None: ...

    def update_import_item_amount(
        self, import_item_id: int, amount_cents: int
    ) -> None: ...

    def update_import_item_category(
        self, import_item_id: int, category: str
    ) -> None: ...

    def update_import_item_subcategory(
        self, import_item_id: int, subcategory: str
    ) -> None: ...

    def update_import_item_generic(
        self, import_item_id: int, generic: bool
    ) -> None: ...

    def delete_import_items(self, import_item_ids: list[int]) -> None: ...

    def accept_import_item_with_data(
        self,
        import_item_id: int,
        user_description: str,
        category: str,
        subcategory: str,
        generic: bool = False,
        amount_cents: int | None = None,
    ) -> None: ...

    def list_import_jobs(self) -> list[ImportJobSummary]: ...

    def list_import_items_for_job(self, import_job_id: int) -> list[ImportItemSummary]: ...

    def list_pending_import_items(
        self,
        classification: Literal["similar", "unknown"],
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
        amount_from: Decimal | None = None,
        amount_to: Decimal | None = None,
        concept: str | None = None,
    ) -> list[PendingImportItemSummary]: ...

    def list_duplicated_import_items(
        self,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
        amount_from: Decimal | None = None,
        amount_to: Decimal | None = None,
        concept: str | None = None,
    ) -> list[PendingImportItemSummary]: ...

    def get_expenses_for_month(self, year: int, month: int) -> list[Expense]: ...

    def get_expenses_for_month_and_category(
        self, year: int, month: int, category_id: int
    ) -> list[Expense]: ...

    def get_expenses_for_month_and_subcategory(
        self, year: int, month: int, subcategory_id: int
    ) -> list[Expense]: ...

    def get_expenses_for_week(self, year: int, week: int) -> list[Expense]: ...

    def get_expenses_for_week_and_category(
        self, year: int, week: int, category_id: int
    ) -> list[Expense]: ...

    def get_total_between_dates(
        self,
        start_date: date,
        end_date: date,
        exclude_investments: bool = False,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
    ) -> Decimal: ...

    def get_breakdown_between_dates(
        self,
        start_date: date,
        end_date: date,
        exclude_investments: bool = False,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
    ) -> list[ExpenseBreakdown]: ...

    def get_chart_data(
        self,
        start_date: date,
        end_date: date,
        period_unit: Literal["month", "week"],
        by_category: bool,
        exclude_investments: bool = False,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
    ) -> list[ChartData]: ...


class ExpenseService:
    def __init__(self, repository: ExpenseRepository) -> None:
        self._repository = repository

    def register_expense(
        self,
        *,
        category: str,
        description: str,
        amount: Decimal,
        spent_on: date,
        subcategory: str,
        travel_id: int | None = None,
    ) -> Expense:
        subcategory = subcategory.strip()
        if not subcategory:
            raise ValueError("La subcategoria es obligatoria.")
        expense = Expense(
            category=category.strip(),
            description=description.strip(),
            amount=amount,
            spent_on=spent_on,
            subcategory=subcategory,
            travel_id=travel_id,
        )
        return self._repository.add(expense)

    def list_travels(self) -> list[TravelSummary]:
        return self._repository.list_travels()

    def list_unassigned_expenses(
        self, date_from: date | None = None, date_to: date | None = None
    ) -> list[TravelExpenseSummary]:
        return self._repository.list_unassigned_expenses(date_from, date_to)

    def list_travel_expenses(
        self, travel_id: int, date_from: date, date_to: date
    ) -> list[TravelExpenseSummary]:
        return self._repository.list_travel_expenses(travel_id, date_from, date_to)

    def create_travel(
        self, name: str, date_from: date, date_to: date, expense_ids: list[int]
    ) -> int:
        return self._repository.create_travel(name, date_from, date_to, expense_ids)

    def update_travel(
        self,
        travel_id: int,
        name: str,
        date_from: date,
        date_to: date,
        expense_ids: list[int],
    ) -> None:
        self._repository.update_travel(
            travel_id, name, date_from, date_to, expense_ids
        )

    def list_expenses(
        self,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        amount_from: Decimal | None = None,
        amount_to: Decimal | None = None,
        concept: str | None = None,
    ) -> list[Expense]:
        return self._repository.list_all(
            categories,
            subcategories,
            date_from,
            date_to,
            amount_from,
            amount_to,
            concept,
        )

    def update_expenses(self, expenses: list[Expense]) -> None:
        self._repository.update_expenses(expenses)

    def delete_expenses(self, expense_ids: list[int]) -> None:
        self._repository.delete_expenses(expense_ids)

    def list_categories(self) -> list[str]:
        return self._repository.list_categories()

    def list_subcategories(self, category: str) -> list[str]:
        if not category.strip():
            return []
        return self._repository.list_subcategories(category.strip())

    def list_expense_descriptions(self) -> list[str]:
        return self._repository.list_expense_descriptions()

    def list_expense_suggestions(self) -> list[ExpenseSuggestion]:
        return self._repository.list_expense_suggestions()

    def classify_import_description(self, normalized_description: str) -> ImportClassification:
        return self._repository.classify_import_description(normalized_description)

    def add_import_item(
        self,
        import_job_id: int,
        raw_description: str,
        amount: Decimal,
        expense_date: date,
    ) -> ImportProcessingResult:
        return self._repository.add_import_item(
            import_job_id, raw_description, amount, expense_date
        )

    def import_csv_file(self, filename: str) -> tuple[int, int]:
        rows = parse_expense_csv(filename)
        if not rows:
            raise ValueError("El CSV no contiene filas de gastos.")
        return self._repository.import_csv_expenses(filename, rows)

    def import_csv_tr_expenses(self, filename: str, rows: list[ParsedCsvExpense]) -> tuple[int, int]:
        return self._repository.import_csv_expenses(filename, rows)

    def import_bbva_expenses(
        self, filename: str, rows: list[ParsedCsvExpense]
    ) -> tuple[int, int]:
        return self._repository.import_bbva_expenses(filename, rows)

    def import_pdf_file(self, filename: str) -> tuple[int, int]:
        from app_gestion_gastos.pdf_importer import parse_bank_statement_pdf

        rows = parse_bank_statement_pdf(filename)
        return self._repository.import_pdf_expenses(filename, rows)

    def accept_import_item(self, import_item_id: int) -> None:
        self._repository.accept_import_item(import_item_id)

    def update_import_item_alias(
        self, import_item_id: int, user_description: str
    ) -> tuple[str | None, str | None]:
        return self._repository.update_import_item_alias(
            import_item_id, user_description
        )

    def update_import_item_description(
        self, import_item_id: int, raw_description: str
    ) -> None:
        self._repository.update_import_item_description(
            import_item_id, raw_description
        )

    def update_import_item_expense_date(
        self, import_item_id: int, expense_date: date
    ) -> None:
        self._repository.update_import_item_expense_date(
            import_item_id, expense_date
        )

    def update_import_item_amount(
        self, import_item_id: int, amount_cents: int
    ) -> None:
        self._repository.update_import_item_amount(import_item_id, amount_cents)

    def update_import_item_category(
        self, import_item_id: int, category: str
    ) -> None:
        self._repository.update_import_item_category(import_item_id, category)

    def update_import_item_subcategory(
        self, import_item_id: int, subcategory: str
    ) -> None:
        self._repository.update_import_item_subcategory(
            import_item_id, subcategory
        )

    def update_import_item_generic(
        self, import_item_id: int, generic: bool
    ) -> None:
        self._repository.update_import_item_generic(import_item_id, generic)

    def accept_import_item_with_data(
        self,
        import_item_id: int,
        user_description: str,
        category: str,
        subcategory: str,
        generic: bool = False,
        amount_cents: int | None = None,
    ) -> None:
        self._repository.accept_import_item_with_data(
            import_item_id, user_description, category, subcategory, generic, amount_cents
        )

    def delete_import_items(self, import_item_ids: list[int]) -> None:
        self._repository.delete_import_items(import_item_ids)

    def list_import_jobs(self) -> list[ImportJobSummary]:
        return self._repository.list_import_jobs()

    def list_import_items_for_job(self, import_job_id: int) -> list[ImportItemSummary]:
        return self._repository.list_import_items_for_job(import_job_id)

    def list_pending_import_items(
        self,
        classification: Literal["similar", "unknown"],
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
        amount_from: Decimal | None = None,
        amount_to: Decimal | None = None,
        concept: str | None = None,
    ) -> list[PendingImportItemSummary]:
        return self._repository.list_pending_import_items(
            classification,
            categories,
            subcategories,
            amount_from,
            amount_to,
            concept,
        )

    def list_duplicated_import_items(
        self,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
        amount_from: Decimal | None = None,
        amount_to: Decimal | None = None,
        concept: str | None = None,
    ) -> list[PendingImportItemSummary]:
        return self._repository.list_duplicated_import_items(
            categories, subcategories, amount_from, amount_to, concept
        )

    def get_expenses_for_month(self, year: int, month: int) -> list[Expense]:
        return self._repository.get_expenses_for_month(year, month)

    def get_expenses_for_month_and_category(
        self, year: int, month: int, category_id: int
    ) -> list[Expense]:
        return self._repository.get_expenses_for_month_and_category(year, month, category_id)

    def get_expenses_for_month_and_subcategory(
        self, year: int, month: int, subcategory_id: int
    ) -> list[Expense]:
        return self._repository.get_expenses_for_month_and_subcategory(
            year, month, subcategory_id
        )

    def get_expenses_for_week(self, year: int, week: int) -> list[Expense]:
        return self._repository.get_expenses_for_week(year, week)

    def get_expenses_for_week_and_category(
        self, year: int, week: int, category_id: int
    ) -> list[Expense]:
        return self._repository.get_expenses_for_week_and_category(year, week, category_id)

    def get_total_between_dates(
        self,
        start_date: date,
        end_date: date,
        exclude_investments: bool = False,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
    ) -> Decimal:
        return self._repository.get_total_between_dates(
            start_date,
            end_date,
            exclude_investments,
            categories,
            subcategories,
        )

    def get_breakdown_between_dates(
        self,
        start_date: date,
        end_date: date,
        exclude_investments: bool = False,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
    ) -> list[ExpenseBreakdown]:
        return self._repository.get_breakdown_between_dates(
            start_date,
            end_date,
            exclude_investments,
            categories,
            subcategories,
        )

    def get_chart_data(
        self,
        start_date: date,
        end_date: date,
        period_unit: Literal["month", "week"],
        by_category: bool,
        exclude_investments: bool = False,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
    ) -> list[ChartData]:
        return self._repository.get_chart_data(
            start_date,
            end_date,
            period_unit,
            by_category,
            exclude_investments,
            categories,
            subcategories,
        )