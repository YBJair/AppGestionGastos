from datetime import date
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from app_gestion_gastos.models import Expense
from app_gestion_gastos.services import ExpenseService

PERIOD_OPTIONS = [
    ("Mensual", 1),
    ("Trimestral", 3),
    ("Cuatrimestral", 4),
    ("Semestral", 6),
    ("Anual", 12),
]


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

        self.setWindowTitle("Dividir gasto")
        self.setModal(True)
        self.resize(500, 400)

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
        self.period_input.currentTextChanged.connect(self._rebuild_table)

        form = QHBoxLayout()
        form.addWidget(QLabel("Fecha inicial:"))
        form.addWidget(self.date_input)
        form.addWidget(QLabel("Cantidad:"))
        form.addWidget(self.count_input)
        form.addWidget(QLabel("Periodo:"))
        form.addWidget(self.period_input)
        form.addStretch()

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Nº", "Importe", "Fecha"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._on_table_item_changed)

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

    def _period_months(self) -> int:
        index = self.period_input.currentIndex()
        return PERIOD_OPTIONS[index][1]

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
            row_date = start_date + relativedelta(months=i * months)

            cents = base_cents
            if i == count - 1:
                cents += remainder_cents
            row_amount = Decimal(cents) / 100

            num_item = QTableWidgetItem(str(i + 1))
            num_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(i, 0, num_item)

            amount_item = QTableWidgetItem(self._format_amount(row_amount))
            self.table.setItem(i, 1, amount_item)

            date_item = QTableWidgetItem(row_date.isoformat())
            self.table.setItem(i, 2, date_item)

        self.table.blockSignals(False)

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 1:
            return

        row = item.row()
        count = self.table.rowCount()

        try:
            new_text = item.text().strip().replace("€", "").replace(" ", "")
            if "," in new_text:
                new_text = new_text.replace(".", "").replace(",", ".")
            new_amount = Decimal(new_text)
        except Exception:
            return

        others_sum = Decimal("0")
        for i in range(count):
            if i == row:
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
        if row != last_row:
            last_cell = self.table.item(last_row, 1)
            if last_cell is not None:
                self.table.blockSignals(True)
                last_cell.setText(self._format_amount(remaining))
                self.table.blockSignals(False)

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
            num_cell = self.table.item(i, 0)
            amount_cell = self.table.item(i, 1)
            date_cell = self.table.item(i, 2)

            row_num = int(num_cell.text()) if num_cell else i + 1
            amount_text = (
                amount_cell.text().strip().replace("€", "").replace(" ", "")
                if amount_cell
                else "0"
            )
            if "," in amount_text:
                amount_text = amount_text.replace(".", "").replace(",", ".")
            row_amount = Decimal(amount_text)
            row_date = date.fromisoformat(date_cell.text()) if date_cell else self._original_date

            description = f"{self._original_description} ({row_num}/{count})"

            self._service.register_expense(
                category=self._expense.category,
                description=description,
                amount=row_amount,
                spent_on=row_date,
                subcategory=self._expense.subcategory or "",
            )

        self.accept()