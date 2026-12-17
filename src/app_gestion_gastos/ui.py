from datetime import date
from decimal import Decimal, InvalidOperation

from PySide6.QtCore import QDate, QEvent, QObject, QStringListModel, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from rapidfuzz import fuzz, process

from app_gestion_gastos.breakdown_view import ExpenseBreakdownView
from app_gestion_gastos.chart_view import ExpenseChartView
from app_gestion_gastos.divide_expense import DivideExpenseDialog
from app_gestion_gastos.filters import FilterState, FilterWidget
from app_gestion_gastos.import_views import (
    DuplicateImportItemsView,
    ImportJobsView,
    PendingImportItemsView,
)
from app_gestion_gastos.models import Expense
from app_gestion_gastos.services import ExpenseService
from app_gestion_gastos.sortable_table import (
    SortableTableWidget,
    SortableTableWidgetItem,
    set_description_column_widths,
)
from app_gestion_gastos.text_utils import normalize_text
from app_gestion_gastos.travel_views import TravelsView

FUZZY_MATCH_THRESHOLD = 90


class DescriptionLineEdit(QLineEdit):
    committed = Signal(str)

    def __init__(self, descriptions: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._focus_target: QWidget | None = None
        self._completer = QCompleter(self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchStartsWith)
        self._completer.setModelSorting(
            QCompleter.ModelSorting.CaseInsensitivelySortedModel
        )
        self.update_completions(descriptions)
        self.setCompleter(self._completer)
        self._completer.activated.connect(self._accept_completion)
        self.installEventFilter(self)

    def set_focus_target(self, widget: QWidget) -> None:
        self._focus_target = widget

    def update_completions(self, descriptions: list[str]) -> None:
        sorted_descriptions = sorted(set(descriptions), key=str.casefold)
        self._completer.setModel(QStringListModel(sorted_descriptions, self._completer))

    def eventFilter(self, watched, event) -> bool:
        if watched is self and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                popup = self._completer.popup()
                if popup.isVisible():
                    completion = self._completer.currentCompletion()
                    if completion:
                        self._accept_completion(completion)
                    else:
                        self.committed.emit(self.text())
                        self._move_focus_to_amount()
                    return True
                self.committed.emit(self.text())
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self._move_focus_to_amount()
                    return True
                self._move_focus_to_amount()
                return True
        return super().eventFilter(watched, event)

    def _accept_completion(self, completion: str) -> None:
        self.setText(completion)
        self.committed.emit(completion)
        self._completer.popup().hide()
        self._move_focus_to_amount()

    def _move_focus_to_amount(self) -> None:
        if self._focus_target is not None:
            QTimer.singleShot(0, self._focus_target.setFocus)


class EnterToNextFieldFilter(QObject):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._next_by_widget: dict[int, QWidget] = {}

    def add(self, widget: QWidget, next_widget: QWidget) -> None:
        self._next_by_widget[id(widget)] = next_widget
        widget.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        if event.type() != QEvent.Type.KeyPress or event.key() not in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            return False
        next_widget = self._next_by_widget.get(id(watched))
        if next_widget is None:
            return False
        parent = watched.parent()
        if isinstance(parent, QComboBox) and parent.view().isVisible():
            return False
        QTimer.singleShot(0, next_widget.setFocus)
        return True


class AmountSpinBox(QDoubleSpinBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setRange(0, 1_000_000_000)
        self.setDecimals(2)
        self._zero_placeholder = self.locale().toString(0.0, "f", self.decimals())
        self.setSpecialValueText(self._zero_placeholder)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        if self.value() == self.minimum():
            self.setSpecialValueText(" ")

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        if self.value() == self.minimum():
            self.setSpecialValueText(self._zero_placeholder)


class ExpenseEntryView(QWidget):
    expense_saved = Signal()

    def __init__(self, service: ExpenseService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = service

        self.description_input = DescriptionLineEdit([])
        self._category_by_normalized_description: dict[str, tuple[str, str]] = {}
        self._load_expense_suggestions()
        self.description_input.committed.connect(self._apply_description_classification)
        self.category_input = QComboBox()
        self.category_input.setEditable(True)
        self.category_input.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.category_input.lineEdit().setPlaceholderText("Escribe o selecciona una categoria")
        self.category_input.addItems(self._service.list_categories())
        self.category_input.setCurrentIndex(-1)
        self.category_input.lineEdit().clear()

        self.subcategory_input = QComboBox()
        self.subcategory_input.setEditable(True)
        self.subcategory_input.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.subcategory_input.lineEdit().setPlaceholderText(
            "Escribe o selecciona una subcategoria"
        )
        self.subcategory_input.setEnabled(False)

        self.amount_input = AmountSpinBox()
        self.description_input.set_focus_target(self.amount_input)
        self.date_input = QDateEdit(QDate.currentDate())
        self.date_input.setCalendarPopup(True)
        self.date_input.setDisplayFormat("yyyy-MM-dd")
        today_button = QPushButton("Hoy")
        today_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        today_button.clicked.connect(self._set_today)

        date_row = QHBoxLayout()
        date_row.addWidget(self.date_input, 1)
        date_row.addWidget(today_button)

        form = QFormLayout(self)
        form.addRow("Descripcion", self.description_input)
        form.addRow("Importe", self.amount_input)
        form.addRow("Fecha", date_row)
        form.addRow("Categoria", self.category_input)
        form.addRow("Subcategoria", self.subcategory_input)

        self.category_input.currentTextChanged.connect(self._category_changed)
        self._category_changed(self.category_input.currentText())

        self.save_button = QPushButton("Guardar")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        self.status_label = QLabel()
        form.addRow(self.save_button)
        form.addRow(self.status_label)

        self._enter_filter = EnterToNextFieldFilter(self)
        self._enter_filter.add(self.amount_input, self.date_input)
        self._enter_filter.add(self.date_input, self.category_input.lineEdit())
        self._enter_filter.add(self.date_input.lineEdit(), self.category_input.lineEdit())
        self._enter_filter.add(self.category_input.lineEdit(), self.subcategory_input.lineEdit())
        self._enter_filter.add(self.subcategory_input.lineEdit(), self.save_button)

    def _save(self) -> None:
        try:
            self._service.register_expense(
                category=self.category_input.currentText(),
                description=self.description_input.text(),
                amount=Decimal(str(self.amount_input.value())),
                spent_on=date.fromisoformat(self.date_input.date().toString("yyyy-MM-dd")),
                subcategory=self.subcategory_input.currentText(),
            )
        except ValueError as error:
            QMessageBox.warning(self, "Datos no validos", str(error))
            self._focus_invalid_field(str(error))
            return
        self._reset_form()
        self.status_label.setText("Gasto guardado")
        self.expense_saved.emit()
        self.description_input.setFocus()

    def _focus_invalid_field(self, error: str) -> None:
        message = error.casefold()
        if "descripcion" in message:
            target = self.description_input
        elif "importe" in message:
            target = self.amount_input
        elif "categoria" in message:
            target = self.category_input.lineEdit()
        else:
            target = self.subcategory_input.lineEdit()
        target.setFocus()

    def _reset_form(self) -> None:
        self.description_input.clear()
        self.amount_input.setValue(0)
        self.date_input.setDate(QDate.currentDate())
        self.category_input.clear()
        self.category_input.addItems(self._service.list_categories())
        self.category_input.setCurrentIndex(-1)
        self.category_input.lineEdit().clear()
        self.subcategory_input.clear()
        self.subcategory_input.setEnabled(False)
        self._load_expense_suggestions()

    def _load_expense_suggestions(self) -> None:
        suggestions = self._service.list_expense_suggestions()
        self.description_input.update_completions(
            [suggestion.description for suggestion in suggestions]
        )
        self._category_by_normalized_description = {}
        for suggestion in suggestions:
            if not suggestion.category or not suggestion.subcategory:
                continue
            normalized = normalize_text(suggestion.description)
            if normalized:
                self._category_by_normalized_description.setdefault(
                    normalized, (suggestion.category, suggestion.subcategory)
                )

    def _apply_description_classification(self, description: str) -> None:
        normalized = normalize_text(description)
        classification = self._category_by_normalized_description.get(normalized)
        if classification is None and normalized:
            match = process.extractOne(
                normalized,
                list(self._category_by_normalized_description),
                scorer=fuzz.ratio,
                score_cutoff=FUZZY_MATCH_THRESHOLD,
            )
            if match is not None:
                classification = self._category_by_normalized_description[match[0]]
        if classification is None:
            return
        category, subcategory = classification
        self.category_input.setEditText(category)
        self.subcategory_input.setEditText(subcategory)

    def _set_today(self) -> None:
        self.date_input.setDate(QDate.currentDate())

    def _category_changed(self, category: str) -> None:
        self.subcategory_input.clear()
        subcategories = self._service.list_subcategories(category)
        self.subcategory_input.addItems(subcategories)
        self.subcategory_input.setCurrentIndex(-1)
        self.subcategory_input.lineEdit().clear()
        self.subcategory_input.setEnabled(bool(category.strip()))


class MainWindow(QMainWindow):
    def __init__(self, service: ExpenseService) -> None:
        super().__init__()
        self._service = service
        self.setWindowTitle("AppGestionGastos")
        self.resize(1200, 600)

        self.table = SortableTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Fecha", "Descripcion", "Importe", "Categoria", "Subcategoria", "Generico", "Seleccionar"]
        )
        set_description_column_widths(self.table, description_column=1)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.set_non_sortable_columns({6})
        self._loading_table = False
        self.table.itemChanged.connect(self._expense_cell_changed)

        self.filter_widget = FilterWidget(
            service,
            include_date_filters=True,
            include_amount_filters=True,
            include_concept_filters=True,
        )
        self.filter_widget.filters_changed.connect(self._on_filters_changed)
        self.filter_widget.set_categories(service.list_categories())

        self.categories_filter: list[str] = []
        self.subcategories_filter: list[str] = []
        self.date_from_filter: date | None = None
        self.date_to_filter: date | None = None
        self.amount_from_filter: Decimal | None = None
        self.amount_to_filter: Decimal | None = None
        self.concept_filter: str | None = None

        self.apply_changes_button = QPushButton("Aplicar")
        self.apply_changes_button.clicked.connect(self._apply_selected_changes)
        self.delete_expenses_button = QPushButton("Borrar")
        self.delete_expenses_button.clicked.connect(self._delete_selected_expenses)
        self.divide_expense_button = QPushButton("Dividir")
        self.divide_expense_button.clicked.connect(self._divide_selected_expense)
        expense_actions = QHBoxLayout()
        expense_actions.addStretch()
        expense_actions.addWidget(self.apply_changes_button)
        expense_actions.addWidget(self.delete_expenses_button)
        expense_actions.addWidget(self.divide_expense_button)

        layout = QVBoxLayout()
        layout.addWidget(self.filter_widget)
        layout.addLayout(expense_actions)
        layout.addWidget(self.table)
        container = QWidget()
        container.setLayout(layout)
        self.tabs = QTabWidget()
        self.chart_view = ExpenseChartView(service)
        self.tabs.addTab(self.chart_view, "Gráfico")
        self.breakdown_view = ExpenseBreakdownView(service)
        self.tabs.addTab(self.breakdown_view, "Desglose")
        self.tabs.addTab(container, "Gastos")
        self.expense_view = ExpenseEntryView(service)
        self.tabs.addTab(self.expense_view, "Nuevo gasto")
        self.import_jobs_view = ImportJobsView(service)
        self.tabs.addTab(self.import_jobs_view, "Importaciones")
        self.travels_view = TravelsView(service)
        self.tabs.addTab(self.travels_view, "Viajes")
        self.travels_view.travel_saved.connect(self.refresh)
        self.similar_import_items_view = PendingImportItemsView(service, "similar")
        self.tabs.addTab(self.similar_import_items_view, "Similares")
        self.new_import_items_view = PendingImportItemsView(service, "unknown")
        self.tabs.addTab(self.new_import_items_view, "Nuevas")
        self.duplicate_import_items_view = DuplicateImportItemsView(service)
        self.tabs.addTab(self.duplicate_import_items_view, "Duplicados")
        self.tabs.setTabVisible(self.tabs.indexOf(self.duplicate_import_items_view), False)
        self.expense_view.expense_saved.connect(self.refresh)
        self.import_jobs_view.import_completed.connect(self.refresh)
        self.similar_import_items_view.import_completed.connect(self.refresh)
        self.new_import_items_view.import_completed.connect(self.refresh)
        self.duplicate_import_items_view.import_completed.connect(self.refresh)
        self.tabs.setCurrentWidget(self.chart_view)
        self.tabs.currentChanged.connect(self._main_tab_changed)
        self.setCentralWidget(self.tabs)
        self.refresh()

    def refresh(self) -> None:
        expenses = self._service.list_expenses(
            self.categories_filter,
            self.subcategories_filter,
            self.date_from_filter,
            self.date_to_filter,
            self.amount_from_filter,
            self.amount_to_filter,
            self.concept_filter,
        )
        self._loading_table = True
        self.table.setRowCount(len(expenses))
        for row_index, expense in enumerate(expenses):
            values = (
                expense.spent_on.isoformat(),
                expense.description,
                f"{expense.amount:.2f}",
                expense.category,
                expense.subcategory or "",
            )
            for column_index, value in enumerate(values):
                item_class = SortableTableWidgetItem if column_index == 2 else QTableWidgetItem
                item = item_class(value)
                if column_index == 0:
                    item.setData(Qt.ItemDataRole.UserRole, expense.spent_on)
                elif column_index == 2:
                    item.setData(Qt.ItemDataRole.UserRole, expense.amount)
                    alignment = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    item.setTextAlignment(alignment)
                self.table.setItem(row_index, column_index, item)
            generic_item = QTableWidgetItem()
            generic_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            generic_item.setCheckState(
                Qt.CheckState.Checked if expense.generic else Qt.CheckState.Unchecked
            )
            generic_item.setData(Qt.ItemDataRole.UserRole, expense.generic)
            self.table.setItem(row_index, 5, generic_item)

            checked_item = QTableWidgetItem()
            checked_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            checked_item.setCheckState(Qt.CheckState.Unchecked)
            checked_item.setData(Qt.ItemDataRole.UserRole, expense.id)
            self.table.setItem(row_index, 6, checked_item)
        self.table.apply_saved_sort()
        self._loading_table = False
        self.chart_view.refresh()
        self.import_jobs_view.refresh()
        self.breakdown_view.refresh()
        self.similar_import_items_view.refresh()
        self.new_import_items_view.refresh()
        self.duplicate_import_items_view.refresh()
        self.travels_view.refresh()
        self.tabs.setTabVisible(
            self.tabs.indexOf(self.duplicate_import_items_view),
            self.duplicate_import_items_view.items_count > 0,
        )

    def _expense_cell_changed(self, item: QTableWidgetItem) -> None:
        if self._loading_table or item.column() == 6:
            return
        checked_item = self.table.item(item.row(), 6)
        if checked_item.checkState() != Qt.CheckState.Checked:
            self.table.blockSignals(True)
            checked_item.setCheckState(Qt.CheckState.Checked)
            self.table.blockSignals(False)

    def _selected_expense_rows(self) -> list[int]:
        return [
            row
            for row in range(self.table.rowCount())
            if self.table.item(row, 6).checkState() == Qt.CheckState.Checked
        ]

    def _on_filters_changed(self, state: FilterState) -> None:
        self.categories_filter = list(state.categories)
        self.subcategories_filter = list(state.subcategories)
        self.date_from_filter = state.date_from
        self.date_to_filter = state.date_to
        self.amount_from_filter = state.amount_from
        self.amount_to_filter = state.amount_to
        self.concept_filter = state.concept
        self.refresh()

    def _delete_selected_expenses(self) -> None:
        rows = self._selected_expense_rows()
        if not rows:
            return
        answer = QMessageBox.question(
            self,
            "Confirmar borrado",
            f"¿Estás seguro de querer borrar {len(rows)} líneas?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        expense_ids = [
            self.table.item(row, 6).data(Qt.ItemDataRole.UserRole) for row in rows
        ]
        self._service.delete_expenses(expense_ids)
        self.refresh()

    def _apply_selected_changes(self) -> None:
        rows = self._selected_expense_rows()
        if not rows:
            return
        try:
            expenses = [self._expense_from_row(row) for row in rows]
        except (ValueError, InvalidOperation) as error:
            QMessageBox.warning(self, "Datos no válidos", str(error))
            return

        answer = QMessageBox.question(
            self,
            "Confirmar cambios",
            f"¿Estás seguro de querer aplicar los cambios de {len(rows)} líneas?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._service.update_expenses(expenses)
        except ValueError as error:
            QMessageBox.warning(self, "No se pudieron aplicar los cambios", str(error))
            return
        self.refresh()

    def _expense_from_row(self, row: int) -> Expense:
        expense_id = self.table.item(row, 6).data(Qt.ItemDataRole.UserRole)
        date_text = self.table.item(row, 0).text().strip()
        description = self.table.item(row, 1).text().strip()
        amount_text = (
            self.table.item(row, 2).text().strip().replace("€", "").replace(" ", "")
        )
        if "," in amount_text:
            amount_text = amount_text.replace(".", "").replace(",", ".")
        amount = Decimal(amount_text)
        return Expense(
            category=self.table.item(row, 3).text().strip(),
            description=description,
            amount=amount,
            spent_on=date.fromisoformat(date_text),
            id=expense_id,
            subcategory=self.table.item(row, 4).text().strip(),
            generic=self.table.item(row, 5).checkState() == Qt.CheckState.Checked,
        )

    def _divide_selected_expense(self) -> None:
        rows = self._selected_expense_rows()
        if len(rows) != 1:
            QMessageBox.warning(
                self,
                "Dividir gasto",
                "Selecciona exactamente un gasto para dividir.",
            )
            return

        row = rows[0]
        expense_id = self.table.item(row, 6).data(Qt.ItemDataRole.UserRole)
        expenses = self._service.list_expenses()
        expense = next((e for e in expenses if e.id == expense_id), None)
        if expense is None:
            QMessageBox.warning(
                self,
                "Dividir gasto",
                "No se pudo encontrar el gasto seleccionado.",
            )
            return

        try:
            dialog = DivideExpenseDialog(self._service, expense, self)
            result = dialog.exec_()
        except Exception as e:
            QMessageBox.critical(
                self,
                "Error al abrir diálogo",
                f"Se produjo un error al abrir el diálogo de dividir:\n{str(e)}",
            )
            return
        if result == QDialog.DialogCode.Accepted:
            self.refresh()

    def _main_tab_changed(self, index: int) -> None:
        if self.tabs.widget(index) is self.chart_view:
            self.chart_view.refresh()
