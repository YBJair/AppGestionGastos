from dataclasses import dataclass
from datetime import date
from typing import Literal

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QDateEdit,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from app_gestion_gastos.services import ExpenseService


@dataclass(frozen=True, slots=True)
class FilterState:
    categories: tuple[str, ...] = ()
    subcategories: tuple[str, ...] = ()
    date_from: date | None = None
    date_to: date | None = None


def build_where_conditions(
    categories: list[str] | None = None,
    subcategories: list[str] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> tuple[str, tuple[object, ...]]:
    """Build SQL WHERE conditions and params for category/subcategory filters.

    Returns a tuple of (sql_fragment, params) where sql_fragment is either empty
    string or starts with " AND ".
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

    if not conditions:
        return "", ()
    return " AND ".join(conditions), tuple(params)


class FilterWidget(QWidget):
    """Reusable filter widget for category and subcategory filtering.

    Emits filters_applied(FilterState) when the user clicks "Aplicar".
    Each instance maintains its own independent filter state.
    """

    filters_applied = Signal(FilterState)

    def __init__(
        self,
        service: ExpenseService,
        parent: QWidget | None = None,
        include_date_filters: bool = False,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._include_date_filters = include_date_filters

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

        self.apply_button = QPushButton("Aplicar")
        self.apply_button.clicked.connect(self._emit_filters)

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

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("Filtrar por:"))
        layout.addWidget(self.filter_category_input)
        layout.addWidget(self.filter_subcategory_input)
        if self._include_date_filters:
            layout.addWidget(QLabel("Desde:"))
            layout.addWidget(self.date_from_input)
            layout.addWidget(QLabel("Hasta:"))
            layout.addWidget(self.date_to_input)
        layout.addWidget(self.apply_button)
        layout.addStretch()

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
        date_from = None
        date_to = None
        if self._include_date_filters:
            if self.date_from_input.date().isValid():
                date_from = self.date_from_input.date().toPython()
            if self.date_to_input.date().isValid():
                date_to = self.date_to_input.date().toPython()
        return FilterState(
            categories=tuple(categories),
            subcategories=tuple(subcategories),
            date_from=date_from,
            date_to=date_to,
        )

    def _emit_filters(self) -> None:
        state = self.get_state()
        if (
            not state.categories
            and state.date_from is None
            and state.date_to is None
        ):
            return
        self.filters_applied.emit(state)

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
