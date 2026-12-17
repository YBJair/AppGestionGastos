from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from PySide6.QtCore import QDate, QRegularExpression, Qt, Signal
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QDateEdit,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app_gestion_gastos.services import ExpenseService


@dataclass(frozen=True, slots=True)
class FilterState:
    categories: tuple[str, ...] = ()
    subcategories: tuple[str, ...] = ()
    date_from: date | None = None
    date_to: date | None = None
    amount_from: Decimal | None = None
    amount_to: Decimal | None = None
    concept: str | None = None


def build_where_conditions(
    categories: list[str] | None = None,
    subcategories: list[str] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    amount_from: Decimal | None = None,
    amount_to: Decimal | None = None,
    concept: str | None = None,
    amount_column: Literal["expenses.amount", "import_items.amount"] = "expenses.amount",
    description_column: Literal[
        "expenses.description", "import_items.raw_description"
    ] = "expenses.description",
) -> tuple[str, tuple[object, ...]]:
    """Build SQL WHERE conditions and params for category/subcategory filters.

    Returns a tuple of (sql_fragment, params) where sql_fragment is either empty
    or contains AND-separated conditions without a leading conjunction.
    """
    conditions: list[str] = []
    params: list[object] = []

    if categories:
        placeholders = ", ".join("?" for _ in categories)
        conditions.append(f"categories.name IN ({placeholders})")
        params.extend(categories)

    if subcategories:
        placeholders = ", ".join("?" for _ in subcategories)
        conditions.append(f"subcategories.name IN ({placeholders})")
        params.extend(subcategories)

    if date_from is not None:
        conditions.append("expenses.expense_date >= ?")
        params.append(date_from.isoformat())

    if date_to is not None:
        conditions.append("expenses.expense_date <= ?")
        params.append(date_to.isoformat())

    if amount_from is not None:
        conditions.append(f"{amount_column} >= ?")
        params.append(_amount_to_cents(amount_from))

    if amount_to is not None:
        conditions.append(f"{amount_column} <= ?")
        params.append(_amount_to_cents(amount_to))

    if concept:
        conditions.append(
            f"instr(normalize_text({description_column}), normalize_text(?)) > 0"
        )
        params.append(concept)

    if not conditions:
        return "", ()
    return " AND ".join(conditions), tuple(params)


def _amount_to_cents(amount: Decimal) -> int:
    cents = amount * 100
    if not amount.is_finite() or cents != cents.to_integral_value():
        raise ValueError("El importe del filtro no puede tener más de dos decimales.")
    return int(cents)


class _SelectAllLineEdit(QLineEdit):
    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        self.selectAll()


class FilterWidget(QWidget):
    """Reusable filter widget for category and subcategory filtering.

    Emits filters_changed(FilterState) when applied filters change.
    Each instance maintains its own independent filter state.
    """

    filters_changed = Signal(FilterState)

    def __init__(
        self,
        service: ExpenseService,
        parent: QWidget | None = None,
        include_date_filters: bool = False,
        include_amount_filters: bool = False,
        include_concept_filters: bool = False,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._include_date_filters = include_date_filters
        self._include_amount_filters = include_amount_filters
        self._include_concept_filters = include_concept_filters
        self._applied_categories: list[str] = []
        self._applied_subcategories: list[str] = []
        self._applied_date_from: date | None = None
        self._applied_date_to: date | None = None
        self._applied_amount_from: Decimal | None = None
        self._applied_amount_to: Decimal | None = None
        self._applied_concept: str | None = None

        self.filter_category_input = QComboBox()
        self.filter_category_input.setEditable(True)
        self.filter_category_input.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.filter_category_input.setPlaceholderText("Categoría")
        self.filter_category_input.currentTextChanged.connect(
            self._on_category_changed
        )
        self._category_completer = QCompleter([], self.filter_category_input)
        self._category_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._category_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.filter_category_input.setCompleter(self._category_completer)

        self.filter_subcategory_input = QComboBox()
        self.filter_subcategory_input.setEditable(True)
        self.filter_subcategory_input.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.filter_subcategory_input.setPlaceholderText("Subcategoría")
        self.filter_subcategory_input.setEnabled(False)
        self._subcategory_completer = QCompleter(
            [], self.filter_subcategory_input
        )
        self._subcategory_completer.setCaseSensitivity(
            Qt.CaseSensitivity.CaseInsensitive
        )
        self._subcategory_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.filter_subcategory_input.setCompleter(self._subcategory_completer)

        self.apply_button = QPushButton("Aplicar categorías")
        self.apply_button.clicked.connect(self._emit_category_filters)

        if self._include_date_filters:
            self.date_from_input = QDateEdit()
            self.date_from_input.setCalendarPopup(True)
            self.date_from_input.setDisplayFormat("yyyy-MM-dd")
            today = QDate.currentDate()
            self.date_from_input.setDate(QDate(today.year(), 1, 1))

            self.date_to_input = QDateEdit()
            self.date_to_input.setCalendarPopup(True)
            self.date_to_input.setDisplayFormat("yyyy-MM-dd")
            self.date_to_input.setDate(today)

        if self._include_amount_filters:
            self.amount_from_input = self._create_amount_input()
            self.amount_to_input = self._create_amount_input()
            self._amount_to_auto_filled = False
            self.amount_from_input.textChanged.connect(self._sync_amount_to)
            self.amount_to_input.textEdited.connect(self._amount_to_edited)

        if self._include_concept_filters:
            self.concept_input = _SelectAllLineEdit()
            self.concept_input.setPlaceholderText("Concepto")
            self.concept_input.setMaximumWidth(240)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        category_layout = QHBoxLayout()
        category_layout.addWidget(QLabel("Filtrar por:"))
        category_layout.addWidget(self.filter_category_input)
        category_layout.addWidget(self.filter_subcategory_input)
        category_layout.addWidget(self.apply_button)
        category_layout.addStretch()
        layout.addLayout(category_layout)

        if self._include_date_filters:
            self.apply_date_button = QPushButton("Aplicar fechas")
            self.apply_date_button.clicked.connect(self._emit_date_filters)
            date_layout = QHBoxLayout()
            date_layout.addWidget(QLabel("Fecha:"))
            date_layout.addWidget(QLabel("Desde:"))
            date_layout.addWidget(self.date_from_input)
            date_layout.addWidget(QLabel("Hasta:"))
            date_layout.addWidget(self.date_to_input)
            date_layout.addWidget(self.apply_date_button)
            date_layout.addStretch()
            layout.addLayout(date_layout)

        if self._include_amount_filters:
            self.apply_amount_button = QPushButton("Aplicar importe")
            self.apply_amount_button.clicked.connect(self._emit_amount_filters)
            amount_layout = QHBoxLayout()
            amount_layout.addWidget(QLabel("Importe:"))
            amount_layout.addWidget(QLabel("Desde:"))
            amount_layout.addWidget(self.amount_from_input)
            amount_layout.addWidget(QLabel("Hasta:"))
            amount_layout.addWidget(self.amount_to_input)
            amount_layout.addWidget(self.apply_amount_button)
            amount_layout.addStretch()
            layout.addLayout(amount_layout)

        if self._include_concept_filters:
            self.apply_concept_button = QPushButton("Aplicar concepto")
            self.apply_concept_button.clicked.connect(self._emit_concept_filter)
            concept_layout = QHBoxLayout()
            concept_layout.addWidget(QLabel("Concepto:"))
            concept_layout.addWidget(self.concept_input)
            concept_layout.addWidget(self.apply_concept_button)
            concept_layout.addStretch()
            layout.addLayout(concept_layout)

        self.applied_filters_layout = QHBoxLayout()
        self.applied_filters_layout.setContentsMargins(0, 0, 0, 0)
        self.applied_filters_container = QWidget()
        self.applied_filters_container.setLayout(self.applied_filters_layout)
        self.applied_filters_container.hide()
        layout.addWidget(self.applied_filters_container)

    @staticmethod
    def _create_amount_input() -> QLineEdit:
        amount_input = _SelectAllLineEdit()
        validator = QRegularExpressionValidator(
            QRegularExpression(r"\d*(?:[.,]\d{0,2})?"), amount_input
        )
        amount_input.setValidator(validator)
        amount_input.setMaximumWidth(120)
        return amount_input

    def set_categories(self, categories: list[str]) -> None:
        """Populate the category combo and its completer."""
        self.filter_category_input.clear()
        self.filter_category_input.addItems(categories)
        self._category_completer.model().setStringList(categories)

    def _on_category_changed(self, category: str) -> None:
        self.filter_subcategory_input.clear()
        self._subcategory_completer.model().setStringList([])
        if category.strip():
            subcategories = self._service.list_subcategories(category.strip())
            self.filter_subcategory_input.addItems(subcategories)
            self._subcategory_completer.model().setStringList(subcategories)
            self.filter_subcategory_input.setEnabled(True)
        else:
            self.filter_subcategory_input.setEnabled(False)
        self.filter_subcategory_input.lineEdit().clear()

    def set_subcategories(self, subcategories: list[str]) -> None:
        """Populate the subcategory combo and its completer."""
        self.filter_subcategory_input.addItems(subcategories)
        self._subcategory_completer.model().setStringList(subcategories)

    def get_state(self) -> FilterState:
        categories, subcategories = self._get_category_values()
        date_from, date_to = self._get_date_values()
        amount_from, amount_to = self._get_amount_values()
        concept = self._get_concept_value()
        return FilterState(
            categories=tuple(categories),
            subcategories=tuple(subcategories),
            date_from=date_from,
            date_to=date_to,
            amount_from=amount_from,
            amount_to=amount_to,
            concept=concept,
        )

    def _get_category_values(self) -> tuple[list[str], list[str]]:
        categories = [
            c.strip()
            for c in self.filter_category_input.currentText().split(",")
            if c.strip()
        ]
        subcategories = [
            s.strip()
            for s in self.filter_subcategory_input.currentText().split(",")
            if s.strip()
        ]
        return categories, subcategories

    def _get_date_values(self) -> tuple[date | None, date | None]:
        date_from = None
        date_to = None
        if self._include_date_filters:
            if self.date_from_input.date().isValid():
                date_from = self.date_from_input.date().toPython()
            if self.date_to_input.date().isValid():
                date_to = self.date_to_input.date().toPython()
        return date_from, date_to

    def _get_amount_values(self) -> tuple[Decimal | None, Decimal | None]:
        if not self._include_amount_filters:
            return None, None
        return (
            self._parse_amount(self.amount_from_input, "mínimo"),
            self._parse_amount(self.amount_to_input, "máximo"),
        )

    def _get_concept_value(self) -> str | None:
        if not self._include_concept_filters:
            return None
        concept = self.concept_input.text().strip()
        return concept or None

    @staticmethod
    def _parse_amount(amount_input: QLineEdit, label: str) -> Decimal | None:
        text = amount_input.text().strip()
        if not text:
            return None
        try:
            amount = Decimal(text.replace(",", "."))
        except InvalidOperation as error:
            raise ValueError(f"El importe {label} no es válido.") from error
        if not amount.is_finite() or amount < 0:
            raise ValueError(f"El importe {label} no es válido.")
        cents = amount * 100
        if cents != cents.to_integral_value():
            raise ValueError("El importe no puede tener más de dos decimales.")
        return amount

    def _emit_category_filters(self) -> None:
        categories, subcategories = self._get_category_values()
        if not categories and not subcategories:
            return
        for category in categories:
            if category not in self._applied_categories:
                self._applied_categories.append(category)
        for subcategory in subcategories:
            if subcategory not in self._applied_subcategories:
                self._applied_subcategories.append(subcategory)
        self._emit_filters_changed()

    def _emit_date_filters(self) -> None:
        date_from, date_to = self._get_date_values()
        if date_from is not None and date_to is not None and date_from > date_to:
            QMessageBox.warning(
                self,
                "Rango de fechas no válido",
                "La fecha inicial debe ser anterior o igual a la fecha final.",
            )
            return
        self._applied_date_from = date_from
        self._applied_date_to = date_to
        self._emit_filters_changed()

    def _emit_amount_filters(self) -> None:
        try:
            amount_from, amount_to = self._get_amount_values()
        except ValueError as error:
            QMessageBox.warning(self, "Rango de importe no válido", str(error))
            return
        if amount_from is not None and amount_to is not None and amount_from > amount_to:
            QMessageBox.warning(
                self,
                "Rango de importe no válido",
                "El importe mínimo debe ser menor o igual que el máximo.",
            )
            return
        self._applied_amount_from = amount_from
        self._applied_amount_to = amount_to
        self._emit_filters_changed()

    def _emit_concept_filter(self) -> None:
        self._applied_concept = self._get_concept_value()
        self._emit_filters_changed()

    def _emit_filters_changed(self) -> None:
        self._update_applied_filters()
        self.filters_changed.emit(self._applied_state())

    def _sync_amount_to(self, value: str) -> None:
        if not self._amount_to_auto_filled and self.amount_to_input.text():
            return
        self.amount_to_input.setText(value)
        self._amount_to_auto_filled = bool(value)

    def _amount_to_edited(self, _value: str) -> None:
        self._amount_to_auto_filled = False

    def _applied_state(self) -> FilterState:
        return FilterState(
            categories=tuple(self._applied_categories),
            subcategories=tuple(self._applied_subcategories),
            date_from=self._applied_date_from,
            date_to=self._applied_date_to,
            amount_from=self._applied_amount_from,
            amount_to=self._applied_amount_to,
            concept=self._applied_concept,
        )

    def _update_applied_filters(self) -> None:
        while self.applied_filters_layout.count():
            item = self.applied_filters_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()

        filters: list[tuple[str, str, str | None]] = []
        filters.extend(
            ("categories", f"Categoría: {category}", category)
            for category in self._applied_categories
        )
        filters.extend(
            ("subcategories", f"Subcategoría: {subcategory}", subcategory)
            for subcategory in self._applied_subcategories
        )
        if self._applied_date_from is not None or self._applied_date_to is not None:
            date_from = self._applied_date_from.isoformat() if self._applied_date_from else ""
            date_to = self._applied_date_to.isoformat() if self._applied_date_to else ""
            filters.append(("date", f"Fecha: {date_from}..{date_to}", None))
        if self._applied_amount_from is not None or self._applied_amount_to is not None:
            amount_from = (
                self._format_filter_amount(self._applied_amount_from)
                if self._applied_amount_from is not None
                else ""
            )
            amount_to = (
                self._format_filter_amount(self._applied_amount_to)
                if self._applied_amount_to is not None
                else ""
            )
            filters.append(("amount", f"Importe: {amount_from}..{amount_to}", None))
        if self._applied_concept is not None:
            filters.append(("concept", f"Concepto: {self._applied_concept}", None))

        for filter_name, text, value in filters:
            button = QPushButton(f"{text}  ×")
            button.setToolTip("Haz clic para quitar este filtro")
            button.setAccessibleName(f"Quitar filtro: {text}")
            button.clicked.connect(
                lambda _checked=False, name=filter_name, item_value=value: self._remove_filter(
                    name, item_value
                )
            )
            self.applied_filters_layout.addWidget(button)
        self.applied_filters_layout.addStretch()
        self.applied_filters_container.setVisible(bool(filters))

    def _remove_filter(self, filter_name: str, value: str | None) -> None:
        if filter_name == "categories":
            if value is not None:
                self._applied_categories.remove(value)
        elif filter_name == "subcategories":
            if value is not None:
                self._applied_subcategories.remove(value)
        elif filter_name == "date":
            self._applied_date_from = None
            self._applied_date_to = None
        elif filter_name == "amount":
            self._applied_amount_from = None
            self._applied_amount_to = None
            self.amount_from_input.clear()
            self.amount_to_input.clear()
            self._amount_to_auto_filled = False
        elif filter_name == "concept":
            self._applied_concept = None
            self.concept_input.clear()
        else:
            raise ValueError(f"Filtro desconocido: {filter_name}")

        self._update_applied_filters()
        self.filters_changed.emit(self._applied_state())

    @staticmethod
    def _format_filter_amount(amount: Decimal) -> str:
        formatted = f"{amount:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
        return f"{formatted} €"

    def clear(self) -> None:
        self.filter_category_input.setCurrentIndex(-1)
        self.filter_category_input.lineEdit().clear()
        self.filter_subcategory_input.setCurrentIndex(-1)
        self.filter_subcategory_input.lineEdit().clear()
        self.filter_subcategory_input.setEnabled(False)
        if self._include_date_filters:
            today = QDate.currentDate()
            self.date_from_input.setDate(QDate(today.year(), 1, 1))
            self.date_to_input.setDate(today)
        if self._include_amount_filters:
            self.amount_from_input.clear()
            self.amount_to_input.clear()
            self._amount_to_auto_filled = False
        if self._include_concept_filters:
            self.concept_input.clear()
