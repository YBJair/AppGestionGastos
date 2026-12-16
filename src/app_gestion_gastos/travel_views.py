import sqlite3
from decimal import Decimal

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDateEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app_gestion_gastos.models import TravelSummary
from app_gestion_gastos.services import ExpenseService


class TravelDialog(QDialog):
    def __init__(
        self,
        service: ExpenseService,
        travel: TravelSummary | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._travel = travel
        self.setWindowTitle("Editar viaje" if travel is not None else "Crear viaje")
        self.resize(700, 500)

        self.name_input = QLineEdit()
        self.date_from_input = self._date_input()
        self.date_to_input = self._date_input()
        self._selected_ids: set[int] = set()
        if travel is not None:
            self.name_input.setText(travel.name)
            self.date_from_input.setDate(
                QDate(travel.date_from.year, travel.date_from.month, travel.date_from.day)
            )
            self.date_to_input.setDate(
                QDate(travel.date_to.year, travel.date_to.month, travel.date_to.day)
            )
            current_expenses = service.list_travel_expenses(
                travel.id, travel.date_from, travel.date_to
            )
            self._selected_ids = {
                expense.id
                for expense in current_expenses
                if expense.travel_id == travel.id
            }
        else:
            available_expenses = service.list_unassigned_expenses()
            if available_expenses:
                first_date = available_expenses[0].expense_date
                last_date = available_expenses[-1].expense_date
                self.date_from_input.setDate(
                    QDate(first_date.year, first_date.month, first_date.day)
                )
                self.date_to_input.setDate(
                    QDate(last_date.year, last_date.month, last_date.day)
                )

        self.total_input = QLineEdit("0.00 €")
        self.total_input.setReadOnly(True)

        form = QFormLayout()
        form.addRow("Nombre:", self.name_input)
        form.addRow("Fecha desde:", self.date_from_input)
        form.addRow("Fecha hasta:", self.date_to_input)
        form.addRow("Total:", self.total_input)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Alias", "Fecha", "Cantidad", "Seleccionar"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._selection_changed)

        self.apply_button = QPushButton("Aplicar")
        self.apply_button.clicked.connect(self._apply)
        cancel_button = QPushButton("Cancelar")
        cancel_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.apply_button)
        buttons.addWidget(cancel_button)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(
            QLabel(
                "Gastos del viaje y disponibles:"
                if travel is not None
                else "Gastos disponibles:"
            )
        )
        layout.addWidget(self.table)
        layout.addLayout(buttons)

        self.date_from_input.dateChanged.connect(self._date_from_changed)
        self.date_to_input.dateChanged.connect(self._date_to_changed)
        self._refresh_expenses()

    @staticmethod
    def _date_input() -> QDateEdit:
        date_input = QDateEdit()
        date_input.setCalendarPopup(True)
        date_input.setDisplayFormat("yyyy-MM-dd")
        date_input.setDate(QDate.currentDate())
        return date_input

    def _date_from_changed(self, value: QDate) -> None:
        if value > self.date_to_input.date():
            self.date_to_input.blockSignals(True)
            self.date_to_input.setDate(value)
            self.date_to_input.blockSignals(False)
        self._refresh_expenses()

    def _date_to_changed(self, value: QDate) -> None:
        if value < self.date_from_input.date():
            self.date_from_input.blockSignals(True)
            self.date_from_input.setDate(value)
            self.date_from_input.blockSignals(False)
        self._refresh_expenses()

    def _refresh_expenses(self) -> None:
        date_from = self.date_from_input.date().toPython()
        date_to = self.date_to_input.date().toPython()
        if self._travel is None:
            expenses = self._service.list_unassigned_expenses(date_from, date_to)
        else:
            expenses = self._service.list_travel_expenses(
                self._travel.id, date_from, date_to
            )
        visible_ids = {expense.id for expense in expenses}
        self._selected_ids.intersection_update(visible_ids)

        self.table.blockSignals(True)
        self.table.setRowCount(len(expenses))
        for row, expense in enumerate(expenses):
            alias_item = QTableWidgetItem(expense.alias)
            alias_item.setData(Qt.ItemDataRole.UserRole, expense.id)
            self.table.setItem(row, 0, alias_item)
            self.table.setItem(row, 1, QTableWidgetItem(expense.expense_date.isoformat()))

            amount_item = QTableWidgetItem(f"{expense.amount:.2f} €")
            amount_item.setData(Qt.ItemDataRole.UserRole, expense.amount)
            amount_item.setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            self.table.setItem(row, 2, amount_item)

            checkbox = QTableWidgetItem()
            checkbox.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            checkbox.setData(Qt.ItemDataRole.UserRole, expense.id)
            checkbox.setCheckState(
                Qt.CheckState.Checked
                if expense.id in self._selected_ids
                else Qt.CheckState.Unchecked
            )
            self.table.setItem(row, 3, checkbox)
        self.table.blockSignals(False)
        self._update_total()

    def _selection_changed(self, item: QTableWidgetItem) -> None:
        if item.column() == 3:
            expense_id = item.data(Qt.ItemDataRole.UserRole)
            if item.checkState() == Qt.CheckState.Checked:
                self._selected_ids.add(expense_id)
            else:
                self._selected_ids.discard(expense_id)
            self._update_total()

    def _update_total(self) -> None:
        total = Decimal("0")
        for row in range(self.table.rowCount()):
            checkbox = self.table.item(row, 3)
            amount = self.table.item(row, 2)
            if (
                checkbox is not None
                and amount is not None
                and checkbox.checkState() == Qt.CheckState.Checked
            ):
                total += amount.data(Qt.ItemDataRole.UserRole)
        self.total_input.setText(f"{total:.2f} €")

    def _apply(self) -> None:
        try:
            name = self.name_input.text()
            date_from = self.date_from_input.date().toPython()
            date_to = self.date_to_input.date().toPython()
            expense_ids = sorted(self._selected_ids)
            if self._travel is None:
                self._service.create_travel(name, date_from, date_to, expense_ids)
            else:
                self._service.update_travel(
                    self._travel.id, name, date_from, date_to, expense_ids
                )
        except (ValueError, sqlite3.Error) as error:
            QMessageBox.warning(self, "No se pudo guardar el viaje", str(error))
            return
        self.accept()


class TravelsView(QWidget):
    travel_saved = Signal()

    def __init__(self, service: ExpenseService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = service

        self.create_travel_button = QPushButton("Crear viaje")
        self.create_travel_button.clicked.connect(self._open_create_dialog)
        buttons = QHBoxLayout()
        buttons.addWidget(self.create_travel_button)
        buttons.addStretch()

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["Nombre", "Fecha desde", "Fecha hasta", "Total"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemDoubleClicked.connect(self._open_edit_dialog)

        layout = QVBoxLayout(self)
        layout.addLayout(buttons)
        layout.addWidget(self.table)
        self.refresh()

    def _open_create_dialog(self) -> None:
        dialog = TravelDialog(self._service, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.travel_saved.emit()

    def _open_edit_dialog(self, item: QTableWidgetItem) -> None:
        row = item.row()
        name_item = self.table.item(row, 0)
        if name_item is None:
            return
        travel_id = name_item.data(Qt.ItemDataRole.UserRole)
        travel = next(
            (travel for travel in self._service.list_travels() if travel.id == travel_id),
            None,
        )
        if travel is None:
            self.refresh()
            return
        dialog = TravelDialog(self._service, travel, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.travel_saved.emit()

    def refresh(self) -> None:
        travels = self._service.list_travels()
        self.table.setRowCount(len(travels))
        for row, travel in enumerate(travels):
            name_item = QTableWidgetItem(travel.name)
            name_item.setData(Qt.ItemDataRole.UserRole, travel.id)
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, QTableWidgetItem(travel.date_from.isoformat()))
            self.table.setItem(row, 2, QTableWidgetItem(travel.date_to.isoformat()))
            total_item = QTableWidgetItem(f"{travel.total:.2f} €")
            total_item.setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            self.table.setItem(row, 3, total_item)
