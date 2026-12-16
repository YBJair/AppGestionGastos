from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal


class Expense:
    def __init__(
        self,
        category: str | None = None,
        description: str = "",
        amount: Decimal = Decimal("0"),
        spent_on: date | None = None,
        id: int | None = None,
        subcategory: str | None = None,
        import_job_id: int | None = None,
        import_item_id: int | None = None,
        generic: bool = False,
        travel_id: int | None = None,
    ) -> None:
        self.category = category
        self.description = description
        self.amount = amount
        self.spent_on = spent_on
        self.id = id
        self.subcategory = subcategory
        self.import_job_id = import_job_id
        self.import_item_id = import_item_id
        self.generic = generic
        self.travel_id = travel_id
        self.__post_init__()

    def __post_init__(self) -> None:
        if self.category is not None and not self.category.strip():
            raise ValueError("La categoria es obligatoria.")
        if self.subcategory is not None and not self.subcategory.strip():
            raise ValueError("La subcategoria no puede estar vacia.")
        if not self.description.strip():
            raise ValueError("La descripcion es obligatoria.")
        if not self.amount.is_finite() or self.amount <= 0:
            raise ValueError("El importe debe ser mayor que cero.")
        amount_cents = self.amount * 100
        if amount_cents != amount_cents.to_integral_value():
            raise ValueError("El importe no puede tener mas de dos decimales.")

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Expense):
            return NotImplemented
        return (
            self.id == other.id
            and self.category == other.category
            and self.description == other.description
            and self.amount == other.amount
            and self.spent_on == other.spent_on
            and self.subcategory == other.subcategory
            and self.import_job_id == other.import_job_id
            and self.import_item_id == other.import_item_id
            and self.generic == other.generic
            and self.travel_id == other.travel_id
        )

    def __hash__(self) -> int:
        return hash(
            (
                self.id,
                self.category,
                self.description,
                self.amount,
                self.spent_on,
                self.subcategory,
                self.import_job_id,
                self.import_item_id,
                self.generic,
                self.travel_id,
            )
        )

    def __repr__(self) -> str:
        return (
            f"Expense(category={self.category!r}, description={self.description!r}, "
            f"amount={self.amount!r}, spent_on={self.spent_on!r}, "
            f"id={self.id!r}, subcategory={self.subcategory!r}, "
            f"import_job_id={self.import_job_id!r}, import_item_id={self.import_item_id!r}, "
            f"generic={self.generic!r}, travel_id={self.travel_id!r})"
        )


@dataclass(frozen=True, slots=True)
class ExpenseBreakdown:
    month: str
    category: str
    subcategory: str
    amount: Decimal


@dataclass(frozen=True, slots=True)
class ChartData:
    period: str
    category: str | None
    amount: Decimal


@dataclass(frozen=True, slots=True)
class ExpenseSuggestion:
    description: str
    category: str | None
    subcategory: str | None


@dataclass(frozen=True, slots=True)
class ImportClassification:
    classification: Literal["identical", "similar", "unknown"]
    status: Literal["pending", "accepted"]
    user_description: str | None
    category_id: int | None
    subcategory_id: int | None
    create_expense: bool
    similarity: float | None = None
    generic: bool = False


@dataclass(frozen=True, slots=True)
class ImportProcessingResult:
    import_item_id: int
    classification: ImportClassification
    expense_id: int | None


@dataclass(frozen=True, slots=True)
class ImportJobSummary:
    id: int
    filename: str | None
    source_type: str
    imported_at: str
    status: str


@dataclass(frozen=True, slots=True)
class ImportItemSummary:
    id: int
    raw_description: str
    user_description: str | None
    amount: Decimal
    category: str | None
    subcategory: str | None
    expense_date: date
    status: str


@dataclass(frozen=True, slots=True)
class PendingImportItemSummary:
    raw_description: str
    user_description: str | None
    amount: Decimal
    category: str | None
    subcategory: str | None
    expense_date: date
    id: int
    generic: bool


@dataclass(frozen=True, slots=True)
class TravelSummary:
    id: int
    name: str
    date_from: date
    date_to: date
    total: Decimal


@dataclass(frozen=True, slots=True)
class TravelExpenseSummary:
    id: int
    alias: str
    expense_date: date
    amount: Decimal
    travel_id: int | None = None


@dataclass(frozen=True, slots=True)
class ParsedCsvExpense:
    expense_date: date
    amount_cents: int
    note: str
    normalized_description: str
    category: str | None = None
    subcategory: str | None = None
    mcc_code: str | None = None


@dataclass(frozen=True, slots=True)
class ParsedPdfTransaction:
    expense_date: date
    description: str
    amount_cents: int