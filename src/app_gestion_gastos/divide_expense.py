from datetime import date
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from app_gestion_gastos.models import Expense
from app_gestion_gastos.services import ExpenseService
from app_gestion_gastos.sortable_table import set_description_column_widths

PERIOD_OPTIONS = [
    ("Mensual", 1),
    ("Categoría", None),
    ("Trimestral", 3),
    ("Cuatrimestral", 4),
    ("Semestral", 6),
    ("Anual", 12),
]


class CategoryComboDelegate(QStyledItemDelegate):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self._service = service

    def createEditor(self, parent, option, index):
        editor = QComboBox(parent)
        editor.setEditable(True)
        categories = self._service.list_categories()
        editor.addItems(categories)
        completer = QCompleter(categories, editor)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        editor.setCompleter(completer)
        return editor

    def setEditorData(self, editor, index):
        value = index.model().data(index, Qt.ItemDataRole.EditRole)
        editor.setCurrentText(value if value is not None else "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), Qt.ItemDataRole.EditRole)


class SubcategoryComboDelegate(QStyledItemDelegate):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self._service = service

    def createEditor(self, parent, option, index):
        editor = QComboBox(parent)
        editor.setEditable(True)
        row = index.row()
        cat_index = index.model().index(row, 2)
        category = ""
        if cat_index.isValid():
            cat_value = index.model().data(cat_index, Qt.ItemDataRole.EditRole)
            category = cat_value if cat_value is not None else ""
        subcats = self._service.list_subcategories(category) if category else []
        editor.addItems(subcats)
        completer = QCompleter(subcats, editor)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        editor.setCompleter(completer)
        return editor

    def setEditorData(self, editor, index):
        value = index.model().data(index, Qt.ItemDataRole.EditRole)
        editor.setCurrentText(value if value is not None else "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), Qt.ItemDataRole.EditRole)


class DivideExpenseDialog(QDialog):
    def __init__(
        self,
        service: ExpenseService,
        expense: Expense,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._expense = expense
        self._original_amount = expense.amount
        self._original_description = expense.description
        self._original_date = expense.spent_on
        self._is_category_mode = False

        self.setWindowTitle("Dividir gasto")
        self.setModal(True)
        self.resize(600, 450)

        amount_label = QLabel(f"Importe: {self._format_amount(self._original_amount)}")
        desc_label = QLabel(f"Descripción: {self._original_description}")

        self.date_input = QDateEdit()
        self.date_input.setCalendarPopup(True)
        self.date_input.setDisplayFormat("yyyy-MM-dd")
        self.date_input.setDate(QDate(self._original_date.year, self._original_date.month, self._original_date.day))
        self.date_input.dateChanged.connect(self._rebuild_table)

        self.count_input = QSpinBox()
        self.count_input.setRange(1, 100)
        self.count_input.setValue(1)
        self.count_input.valueChanged.connect(self._rebuild_table)

        self.period_input = QComboBox()
        self.period_input.addItems([name for name, _ in PERIOD_OPTIONS])
        self.period_input.currentTextChanged.connect(self._on_period_changed)

        form = QHBoxLayout()
        form.addWidget(QLabel("Fecha inicial:"))
        form.addWidget(self.date_input)
        form.addWidget(QLabel("Cantidad:"))
        form.addWidget(self.count_input)
        form.addWidget(QLabel("Periodo:"))
        form.addWidget(self.period_input)
        form.addStretch()

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Descripción", "Importe", "Categoría", "Subcategoría", "Fecha"])
        set_description_column_widths(self.table, description_column=0)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._on_table_item_changed)
        self.table.setItemDelegateForColumn(2, CategoryComboDelegate(service, self.table))
        self.table.setItemDelegateForColumn(3, SubcategoryComboDelegate(service, self.table))

        self.apply_button = QPushButton("Aplicar")
        self.apply_button.clicked.connect(self._apply)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel
        )
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(amount_label)
        layout.addWidget(desc_label)
        layout.addLayout(form)
        layout.addWidget(self.table)
        layout.addWidget(self.apply_button)
        layout.addWidget(buttons)

        self._rebuild_table()

    def _format_amount(self, amount: Decimal) -> str:
        formatted = f"{amount:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
        return f"{formatted} €"

    def _period_months(self) -> int | None:
        index = self.period_input.currentIndex()
        return PERIOD_OPTIONS[index][1]

    def _is_category_mode(self) -> bool:
        return self._period_months() is None

    def _on_period_changed(self, text: str) -> None:
        self._is_category_mode = text == "Categoría"
        self._rebuild_table()

    def _rebuild_table(self) -> None:
        self.table.blockSignals(True)
        count = self.count_input.value()

        self.table.setRowCount(count)

        base_amount = self._original_amount / count
        base_cents = int(base_amount * 100)
        total_cents = int(self._original_amount * 100)
        remainder_cents = total_cents - base_cents * count

        start_date = self.date_input.date().toPython()
        months = self._period_months()

        for i in range(count):
            row_date = start_date if self._is_category_mode else start_date + relativedelta(months=i * months)

            cents = base_cents
            if i == count - 1:
                cents += remainder_cents
            row_amount = Decimal(cents) / 100

            desc_text = self._original_description if self._is_category_mode else f"{self._original_description} ({i + 1}/{count})"
            desc_item = QTableWidgetItem(desc_text)
            self.table.setItem(i, 0, desc_item)

            amount_item = QTableWidgetItem(self._format_amount(row_amount))
            self.table.setItem(i, 1, amount_item)

            cat_item = QTableWidgetItem(self._expense.category)
            self.table.setItem(i, 2, cat_item)

            sub_item = QTableWidgetItem(self._expense.subcategory or "")
            self.table.setItem(i, 3, sub_item)

            date_item = QTableWidgetItem(row_date.isoformat())
            self.table.setItem(i, 4, date_item)

        self.table.blockSignals(False)

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() == 1:
            self._adjust_remaining_amount(item.row())
        elif item.column() == 2:
            self._on_category_changed_in_row(item.row(), item.text())

    def _adjust_remaining_amount(self, edited_row: int) -> None:
        count = self.table.rowCount()

        try:
            new_text = self.table.item(edited_row, 1).text().strip().replace("€", "").replace(" ", "")
            if "," in new_text:
                new_text = new_text.replace(".", "").replace(",", ".")
            new_amount = Decimal(new_text)
        except Exception:
            return

        others_sum = Decimal("0")
        for i in range(count):
            if i == edited_row:
                continue
            cell = self.table.item(i, 1)
            if cell is None:
                continue
            try:
                txt = cell.text().strip().replace("€", "").replace(" ", "")
                if "," in txt:
                    txt = txt.replace(".", "").replace(",", ".")
                others_sum += Decimal(txt)
            except Exception:
                pass

        remaining = self._original_amount - others_sum
        last_row = count - 1
        if edited_row != last_row:
            last_cell = self.table.item(last_row, 1)
            if last_cell is not None:
                self.table.blockSignals(True)
                last_cell.setText(self._format_amount(remaining))
                self.table.blockSignals(False)

    def _on_category_changed_in_row(self, row: int, category_text: str) -> None:
        if not category_text.strip():
            return
        subcategories = self._service.list_subcategories(category_text.strip())
        sub_item = self.table.item(row, 3)
        if sub_item is None:
            sub_item = QTableWidgetItem("")
            self.table.setItem(row, 3, sub_item)
        if subcategories:
            sub_item.setText(subcategories[0])
        else:
            sub_item.setText("")

    def _validate(self) -> tuple[bool, str | None]:
        total = Decimal("0")
        for i in range(self.table.rowCount()):
            cell = self.table.item(i, 1)
            if cell is None:
                continue
            try:
                txt = cell.text().strip().replace("€", "").replace(" ", "")
                if "," in txt:
                    txt = txt.replace(".", "").replace(",", ".")
                total += Decimal(txt)
            except Exception:
                return False, "Importe inválido en una fila"

        diff = abs(total - self._original_amount)
        if diff > Decimal("0.01"):
            return False, f"Diferencia de {self._format_amount(diff)} entre la suma de los importes y el importe original."
        return True, None

    def _apply(self) -> None:
        valid, error = self._validate()
        if not valid:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.warning(self, "Error de validación", error)
            return

        self._service.delete_expenses([self._expense.id])

        count = self.table.rowCount()
        for i in range(count):
            desc_cell = self.table.item(i, 0)
            amount_cell = self.table.item(i, 1)
            cat_cell = self.table.item(i, 2)
            sub_cell = self.table.item(i, 3)
            date_cell = self.table.item(i, 4)

            amount_text = (
                amount_cell.text().strip().replace("€", "").replace(" ", "")
                if amount_cell
                else "0"
            )
            if "," in amount_text:
                amount_text = amount_text.replace(".", "").replace(",", ".")
            row_amount = Decimal(amount_text)

            category = cat_cell.text().strip() if cat_cell else self._expense.category
            subcategory = sub_cell.text().strip() if sub_cell else ""
            row_date = date.fromisoformat(date_cell.text()) if date_cell else self._original_date

            description = desc_cell.text().strip() if desc_cell else self._original_description

            self._service.register_expense(
                category=category,
                description=description,
                amount=row_amount,
                spent_on=row_date,
                subcategory=subcategory,
                travel_id=self._expense.travel_id,
            )

        self.accept()