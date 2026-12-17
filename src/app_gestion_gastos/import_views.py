import sqlite3
from datetime import date
from decimal import Decimal

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStyledItemDelegate,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app_gestion_gastos.bbva_importer import BbvaImportError, parse_bbva_xlsx
from app_gestion_gastos.csv_importer import CsvImportError
from app_gestion_gastos.csv_importer_tr import parse_expense_csv_tr
from app_gestion_gastos.filters import FilterState, FilterWidget
from app_gestion_gastos.models import ImportItemSummary, ImportJobSummary
from app_gestion_gastos.pdf_importer import PdfImportError
from app_gestion_gastos.services import ExpenseService
from app_gestion_gastos.sortable_table import (
    SortableTableWidget,
    SortableTableWidgetItem,
    set_description_column_widths,
)


class ImportJobsView(QWidget):
    import_completed = Signal()

    def __init__(self, service: ExpenseService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._service = service

#        self.import_csv_legacy_button = QPushButton("Importar CSV (Legacy)")
        self.import_csv_button = QPushButton("Importar CSV (TR)")
        self.import_bbva_button = QPushButton("Importar BBVA")
        self.import_pdf_button = QPushButton("Importar PDF")
        self.import_csv_button.clicked.connect(self._select_csv_tr_file)
        self.import_bbva_button.clicked.connect(self._select_bbva_file)
#        self.import_csv_legacy_button.clicked.connect(self._select_csv_file)
        self.import_pdf_button.clicked.connect(self._select_pdf_file)

        buttons = QHBoxLayout()
        buttons.addWidget(self.import_csv_button)
        buttons.addWidget(self.import_bbva_button)
        buttons.addWidget(self.import_pdf_button)
        buttons.addStretch()

        self.table = SortableTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Fichero", "Tipo", "Fecha", "Estado"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemDoubleClicked.connect(self._open_items_popup)

        self.table._sort_column = 2
        self.table._sort_order = Qt.SortOrder.DescendingOrder

        layout = QVBoxLayout(self)
        layout.addLayout(buttons)
        layout.addWidget(self.table)
        self.refresh()

    def _open_items_popup(self, item: QTableWidgetItem) -> None:
        row = item.row()
        jobs = self._service.list_import_jobs()
        target = jobs[row]
        dialog = ImportItemsPopup(self._service, target, self)
        dialog.exec()

    def refresh(self) -> None:
        jobs = self._service.list_import_jobs()
        self.table.setRowCount(len(jobs))
        for row_index, job in enumerate(jobs):
            date_text = job.imported_at.replace("T", " ").removesuffix("Z")
            values = (
                job.filename or "",
                job.source_type.upper(),
                date_text,
                job.status,
            )
            for column_index, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column_index == 2:
                    item.setData(Qt.ItemDataRole.UserRole, date_text)
                self.table.setItem(row_index, column_index, item)
        self.table.apply_saved_sort()

    def _select_csv_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Importar gastos desde CSV",
            "",
            "Archivos CSV (*.csv)",
        )
        if not filename:
            return
        try:
            _, imported_count = self._service.import_csv_file(filename)
        except (CsvImportError, ValueError, sqlite3.Error) as error:
            QMessageBox.warning(self, "No se pudo importar el CSV", str(error))
            return
        self.import_completed.emit()
        QMessageBox.information(
            self,
            "Importación completada",
            f"Se importaron {imported_count} gastos.",
        )

    def _select_csv_tr_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Importar gastos desde CSV TR",
            "",
            "Archivos CSV TR (*.csv)",
        )
        if not filename:
            return
        try:
            rows = parse_expense_csv_tr(filename)
            _, imported_count = self._service.import_csv_tr_expenses(filename, rows)
        except (CsvImportError, ValueError, sqlite3.Error) as error:
            QMessageBox.warning(self, "No se pudo importar el CSV TR", str(error))
            return
        self.import_completed.emit()
        QMessageBox.information(
            self,
            "Importación completada",
            f"Se importaron {imported_count} gastos.",
        )

    def _select_bbva_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Importar gastos desde Excel BBVA",
            "",
            "Archivos Excel BBVA (*.xlsx)",
        )
        if not filename:
            return
        try:
            rows = parse_bbva_xlsx(filename)
            _, imported_count = self._service.import_bbva_expenses(filename, rows)
        except (BbvaImportError, ValueError, sqlite3.Error) as error:
            QMessageBox.warning(self, "No se pudo importar el Excel BBVA", str(error))
            return
        self.import_completed.emit()
        QMessageBox.information(
            self,
            "Importación completada",
            f"Se importaron {imported_count} gastos.",
        )


    def _select_pdf_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Importar movimientos desde PDF",
            "",
            "Archivos PDF (*.pdf)",
        )
        if not filename:
            return
        try:
            _, imported_count = self._service.import_pdf_file(filename)
        except (PdfImportError, ValueError, sqlite3.Error) as error:
            QMessageBox.warning(self, "No se pudo importar el PDF", str(error))
            return
        self.import_completed.emit()
        QMessageBox.information(
            self,
            "Importación completada",
            f"Se procesaron {imported_count} salidas de dinero.",
        )


class AliasDelegate(QStyledItemDelegate):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self._service = service

    def createEditor(self, parent, option, index):
        editor = QLineEdit(parent)
        completer = QCompleter(self._service.list_expense_descriptions(), editor)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        editor.setCompleter(completer)
        return editor

    def setEditorData(self, editor, index):
        value = index.model().data(index, Qt.ItemDataRole.DisplayRole)
        editor.setText(value if value is not None else "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.text(), Qt.ItemDataRole.DisplayRole)


class CategoryDelegate(QStyledItemDelegate):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self._service = service

    def createEditor(self, parent, option, index):
        editor = QComboBox(parent)
        editor.setEditable(True)
        editor.addItems(self._service.list_categories())
        return editor

    def setEditorData(self, editor, index):
        value = index.model().data(index, Qt.ItemDataRole.DisplayRole)
        editor.setCurrentText(value if value is not None else "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), Qt.ItemDataRole.DisplayRole)


class SubcategoryDelegate(QStyledItemDelegate):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self._service = service

    def createEditor(self, parent, option, index):
        category_index = index.sibling(index.row(), 3)
        category = ""
        if category_index.isValid():
            value = index.model().data(category_index, Qt.ItemDataRole.DisplayRole)
            category = value if value is not None else ""
        editor = QComboBox(parent)
        editor.setEditable(True)
        editor.addItems(self._service.list_subcategories(category))
        return editor

    def setEditorData(self, editor, index):
        value = index.model().data(index, Qt.ItemDataRole.DisplayRole)
        editor.setCurrentText(value if value is not None else "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), Qt.ItemDataRole.DisplayRole)


class DuplicateImportItemsView(QWidget):
    import_completed = Signal()

    def __init__(
        self,
        service: ExpenseService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self.categories_filter: list[str] = []
        self.subcategories_filter: list[str] = []
        self.amount_from_filter: Decimal | None = None
        self.amount_to_filter: Decimal | None = None
        self.concept_filter: str | None = None

        self.filter_widget = FilterWidget(
            service, include_amount_filters=True, include_concept_filters=True
        )
        self.filter_widget.filters_changed.connect(self._on_filters_changed)
        self.filter_widget.set_categories(service.list_categories())

        self.table = SortableTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["Descripción", "Alias", "Cantidad", "Categoría", "Subcategoría", "Fecha", "Genérico", "OK"]
        )
        set_description_column_widths(
            self.table, description_column=0, alias_column=1
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.set_non_sortable_columns({7})
        self.table._sort_column = 5
        self.table._sort_order = Qt.SortOrder.DescendingOrder
        self.table.setItemDelegateForColumn(1, AliasDelegate(service))
        self.table.setItemDelegateForColumn(3, CategoryDelegate(service))
        self.table.setItemDelegateForColumn(4, SubcategoryDelegate(service))
        self._loading = False
        self.table.itemChanged.connect(self._item_changed)

        self.delete_all_button = QPushButton("Borrar todo")
        self.delete_all_button.clicked.connect(self._delete_all)
        self.delete_button = QPushButton("Borrar")
        self.delete_button.clicked.connect(self._delete_selected)
        buttons = QHBoxLayout()
        buttons.addWidget(self.delete_button)
        buttons.addWidget(self.delete_all_button)
        buttons.addWidget(self.filter_widget)
        buttons.addStretch()

        layout = QVBoxLayout(self)
        layout.addLayout(buttons)
        layout.addWidget(self.table)
        self.refresh()

    def _on_filters_changed(self, state: FilterState) -> None:
        self.categories_filter = list(state.categories)
        self.subcategories_filter = list(state.subcategories)
        self.amount_from_filter = state.amount_from
        self.amount_to_filter = state.amount_to
        self.concept_filter = state.concept
        self.refresh()

    def refresh(self) -> None:
        self._loading = True
        items = self._service.list_duplicated_import_items(
            self.categories_filter,
            self.subcategories_filter,
            self.amount_from_filter,
            self.amount_to_filter,
            self.concept_filter,
        )
        self.table.setRowCount(len(items))
        for row_index, item in enumerate(items):
            values = (
                item.raw_description,
                item.user_description or "",
                f"{item.amount:.2f}",
                item.category or "",
                item.subcategory or "",
                item.expense_date.isoformat(),
            )
            for column_index, value in enumerate(values):
                item_class = SortableTableWidgetItem if column_index == 2 else QTableWidgetItem
                cell = item_class(value)
                cell.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsEditable
                )
                if column_index == 2:
                    cell.setData(Qt.ItemDataRole.UserRole, item.amount)
                elif column_index == 5:
                    cell.setData(Qt.ItemDataRole.UserRole, item.expense_date)
                self.table.setItem(row_index, column_index, cell)

            generic_item = QTableWidgetItem()
            generic_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            generic_item.setCheckState(
                Qt.CheckState.Checked if item.generic else Qt.CheckState.Unchecked
            )
            generic_item.setData(Qt.ItemDataRole.UserRole, item.generic)
            self.table.setItem(row_index, 6, generic_item)

            ok_item = QTableWidgetItem()
            ok_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            ok_item.setCheckState(Qt.CheckState.Unchecked)
            ok_item.setData(Qt.ItemDataRole.UserRole, item.id)
            self.table.setItem(row_index, 7, ok_item)
        self.table.apply_saved_sort()
        self._loading = False
        self.items_count = len(items)

    def _item_changed(self, item: QTableWidgetItem) -> None:
        from PySide6.QtWidgets import QMessageBox

        if self._loading or item.column() != 7:
            return
        if item.checkState() != Qt.CheckState.Checked:
            return
        row = item.row()
        try:
            alias = self.table.item(row, 1).text().strip()
            if not alias:
                alias = self.table.item(row, 0).text().strip()
            category = self.table.item(row, 3).text().strip()
            subcategory = self.table.item(row, 4).text().strip()
            generic = self.table.item(row, 6).checkState() == Qt.CheckState.Checked
            import_item_id = self.table.item(row, 7).data(Qt.ItemDataRole.UserRole)

            amount_text = (
                self.table.item(row, 2).text().strip().replace("€", "").replace(" ", "")
            )
            if "," in amount_text:
                amount_text = amount_text.replace(".", "").replace(",", ".")
            amount_cents = int(Decimal(amount_text) * 100)

            self._service.accept_import_item_with_data(
                import_item_id, alias, category, subcategory, generic, amount_cents
            )
        except Exception as error:
            self.table.blockSignals(True)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.table.blockSignals(False)
            QMessageBox.warning(self, "No se pudo aceptar", str(error))
            return
        self.refresh()
        self.import_completed.emit()

    def _delete_all(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        items = self._service.list_duplicated_import_items(
            self.categories_filter,
            self.subcategories_filter,
            self.amount_from_filter,
            self.amount_to_filter,
            self.concept_filter,
        )
        if not items:
            return

        item_ids = [item.id for item in items]
        descriptions = [item.raw_description for item in items]

        answer = QMessageBox.question(
            self,
            "Confirmar borrado",
            f"¿Estás seguro de querer borrar {len(items)} líneas?\n\n"
            + "\n".join(f"• {d}" for d in descriptions[:10])
            + (f"\n... y {len(descriptions) - 10} más" if len(descriptions) > 10 else ""),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            self._service.delete_import_items(item_ids)
        except Exception as error:
            QMessageBox.warning(self, "No se pudo borrar", str(error))
            return

        self.refresh()
        self.import_completed.emit()

    def _delete_selected(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        selected_rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        if not selected_rows and self.table.currentRow() >= 0:
            selected_rows = [self.table.currentRow()]
        if not selected_rows:
            return

        item_ids = [self.table.item(row, 7).data(Qt.ItemDataRole.UserRole) for row in selected_rows]
        item_ids = [item_id for item_id in item_ids if item_id is not None]
        if not item_ids:
            return

        answer = QMessageBox.question(
            self,
            "Confirmar borrado",
            f"¿Estás seguro de querer borrar {len(item_ids)} líneas?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            self._service.delete_import_items(item_ids)
        except Exception as error:
            QMessageBox.warning(self, "No se pudo borrar", str(error))
            return

        self.refresh()
        self.import_completed.emit()


class ImportItemsPopup(QDialog):
    def __init__(
        self,
        service: ExpenseService,
        job: ImportJobSummary,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self.setWindowTitle(f"Líneas de importación — {job.filename or 'sin nombre'}")
        self.setModal(True)
        self.resize(700, 400)

        self.table = SortableTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Descripción", "Alias", "Cantidad", "Categoría", "Subcategoría", "Fecha", "Estado"]
        )
        set_description_column_widths(
            self.table, description_column=0, alias_column=1
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)

        self._load_items(job)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.table)
        layout.addWidget(buttons)

    def _load_items(self, job: ImportJobSummary) -> None:
        items = self._service.list_import_items_for_job(job.id)
        self._fill_table(items)

    def _fill_table(self, items: list[ImportItemSummary]) -> None:
        self.table.setRowCount(len(items))
        for row_index, item in enumerate(items):
            values = (
                item.raw_description,
                item.user_description or "",
                f"{item.amount:.2f}",
                item.category or "",
                item.subcategory or "",
                item.expense_date.isoformat(),
                item.status,
            )
            for column_index, value in enumerate(values):
                item_class = SortableTableWidgetItem if column_index == 2 else QTableWidgetItem
                cell = item_class(value)
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                if column_index == 2:
                    cell.setData(Qt.ItemDataRole.UserRole, item.amount)
                self.table.setItem(row_index, column_index, cell)

    import_completed = Signal()

class PendingImportItemsView(QWidget):
    import_completed = Signal()

    def __init__(
        self,
        service: ExpenseService,
        classification: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._classification = classification
        self.categories_filter: list[str] = []
        self.subcategories_filter: list[str] = []
        self.amount_from_filter: Decimal | None = None
        self.amount_to_filter: Decimal | None = None
        self.concept_filter: str | None = None

        self.filter_widget = FilterWidget(
            service, include_amount_filters=True, include_concept_filters=True
        )
        self.filter_widget.filters_changed.connect(self._on_filters_changed)
        self.filter_widget.set_categories(service.list_categories())

        self.table = SortableTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["Descripción", "Alias", "Cantidad", "Categoría", "Subcategoría", "Fecha", "Genérico", "OK"]
        )
        set_description_column_widths(
            self.table, description_column=0, alias_column=1
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.set_non_sortable_columns({7})
        self.table._sort_column = 5
        self.table._sort_order = Qt.SortOrder.DescendingOrder
        self.table.setItemDelegateForColumn(1, AliasDelegate(service))
        self.table.setItemDelegateForColumn(3, CategoryDelegate(service))
        self.table.setItemDelegateForColumn(4, SubcategoryDelegate(service))
        self._loading = False
        self.table.itemChanged.connect(self._item_changed)
        self.delete_button = QPushButton("Borrar")
        self.delete_button.clicked.connect(self._delete_selected)
        buttons = QHBoxLayout()
        buttons.addWidget(self.delete_button)
        buttons.addWidget(self.filter_widget)
        buttons.addStretch()
        layout = QVBoxLayout(self)
        layout.addLayout(buttons)
        layout.addWidget(self.table)
        self.refresh()

    def _on_filters_changed(self, state: FilterState) -> None:
        self.categories_filter = list(state.categories)
        self.subcategories_filter = list(state.subcategories)
        self.amount_from_filter = state.amount_from
        self.amount_to_filter = state.amount_to
        self.concept_filter = state.concept
        self.refresh()

    def refresh(self) -> None:
        self._loading = True
        items = self._service.list_pending_import_items(
            self._classification,
            self.categories_filter,
            self.subcategories_filter,
            self.amount_from_filter,
            self.amount_to_filter,
            self.concept_filter,
        )
        self.table.setRowCount(len(items))
        for row_index, item in enumerate(items):
            values = (
                item.raw_description,
                item.user_description or "",
                f"{item.amount:.2f}",
                item.category or "",
                item.subcategory or "",
                item.expense_date.isoformat(),
            )
            for column_index, value in enumerate(values):
                item_class = SortableTableWidgetItem if column_index == 2 else QTableWidgetItem
                cell = item_class(value)
                cell.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsEditable
                )
                if column_index == 2:
                    cell.setData(Qt.ItemDataRole.UserRole, item.amount)
                elif column_index == 5:
                    cell.setData(Qt.ItemDataRole.UserRole, item.expense_date)
                self.table.setItem(row_index, column_index, cell)

            generic_item = QTableWidgetItem()
            generic_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            generic_item.setCheckState(
                Qt.CheckState.Checked if item.generic else Qt.CheckState.Unchecked
            )
            generic_item.setData(Qt.ItemDataRole.UserRole, item.generic)
            self.table.setItem(row_index, 6, generic_item)

            ok_item = QTableWidgetItem()
            ok_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            ok_item.setCheckState(Qt.CheckState.Unchecked)
            ok_item.setData(Qt.ItemDataRole.UserRole, item.id)
            self.table.setItem(row_index, 7, ok_item)
        self.table.apply_saved_sort()
        self._loading = False

    def _item_changed(self, item):
        from PySide6.QtWidgets import QMessageBox
        if self._loading:
            return
        if item.column() == 0:
            try:
                import_item_id = self.table.item(item.row(), 7).data(
                    Qt.ItemDataRole.UserRole
                )
                self._service.update_import_item_description(
                    import_item_id, item.text()
                )
            except Exception as error:
                QMessageBox.warning(
                    self, "No se pudo guardar la descripción", str(error)
                )
            return
        if item.column() == 1:
            try:
                import_item_id = self.table.item(item.row(), 7).data(
                    Qt.ItemDataRole.UserRole
                )
                category, subcategory = self._service.update_import_item_alias(
                    import_item_id, item.text()
                )
                if category is not None and subcategory is not None:
                    self.table.blockSignals(True)
                    self.table.item(item.row(), 3).setText(category)
                    self.table.item(item.row(), 4).setText(subcategory)
                    self.table.blockSignals(False)
            except Exception as error:
                QMessageBox.warning(self, "No se pudo guardar el alias", str(error))
            return
        if item.column() == 2:
            try:
                amount_text = item.text().strip().replace("€", "").replace(" ", "")
                if "," in amount_text:
                    amount_text = amount_text.replace(".", "").replace(",", ".")
                amount_cents = int(Decimal(amount_text) * 100)
                import_item_id = self.table.item(item.row(), 7).data(
                    Qt.ItemDataRole.UserRole
                )
                self._service.update_import_item_amount(
                    import_item_id, amount_cents
                )
            except Exception as error:
                QMessageBox.warning(self, "No se pudo guardar el importe", str(error))
            return
        if item.column() == 3:
            try:
                import_item_id = self.table.item(item.row(), 7).data(
                    Qt.ItemDataRole.UserRole
                )
                self._service.update_import_item_category(
                    import_item_id, item.text()
                )
                self.table.blockSignals(True)
                self.table.item(item.row(), 4).setText("")
                self.table.blockSignals(False)
            except Exception as error:
                QMessageBox.warning(
                    self, "No se pudo guardar la categoría", str(error)
                )
            return
        if item.column() == 4:
            try:
                import_item_id = self.table.item(item.row(), 7).data(
                    Qt.ItemDataRole.UserRole
                )
                self._service.update_import_item_subcategory(
                    import_item_id, item.text()
                )
            except Exception as error:
                QMessageBox.warning(
                    self, "No se pudo guardar la subcategoría", str(error)
                )
            return
        if item.column() == 5:
            try:
                import_item_id = self.table.item(item.row(), 7).data(
                    Qt.ItemDataRole.UserRole
                )
                expense_date = date.fromisoformat(item.text().strip())
                self._service.update_import_item_expense_date(
                    import_item_id, expense_date
                )
            except Exception as error:
                QMessageBox.warning(self, "No se pudo guardar la fecha", str(error))
            return
        if item.column() == 6:
            try:
                import_item_id = self.table.item(item.row(), 7).data(
                    Qt.ItemDataRole.UserRole
                )
                self._service.update_import_item_generic(
                    import_item_id,
                    item.checkState() == Qt.CheckState.Checked,
                )
            except Exception as error:
                QMessageBox.warning(
                    self, "No se pudo guardar el campo genérico", str(error)
                )
            return
        if item.column() != 7:
            return
        if item.checkState() != Qt.CheckState.Checked:
            return
        row = item.row()
        try:
            alias = self.table.item(row, 1).text().strip()
            if not alias:
                alias = self.table.item(row, 0).text().strip()
            category = self.table.item(row, 3).text().strip()
            subcategory = self.table.item(row, 4).text().strip()
            generic = self.table.item(row, 6).checkState() == Qt.CheckState.Checked
            import_item_id = self.table.item(row, 7).data(Qt.ItemDataRole.UserRole)

            amount_text = (
                self.table.item(row, 2).text().strip().replace("€", "").replace(" ", "")
            )
            if "," in amount_text:
                amount_text = amount_text.replace(".", "").replace(",", ".")
            amount_cents = int(Decimal(amount_text) * 100)

            self._service.accept_import_item_with_data(
                import_item_id, alias, category, subcategory, generic, amount_cents
            )
        except Exception as error:
            self.table.blockSignals(True)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.table.blockSignals(False)
            QMessageBox.warning(self, 'No se pudo aceptar', str(error))
            return
        self.refresh()
        self.import_completed.emit()
    def _delete_selected(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        selected_rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        if not selected_rows and self.table.currentRow() >= 0:
            selected_rows = [self.table.currentRow()]
        if not selected_rows:
            return

        item_ids = [self.table.item(row, 7).data(Qt.ItemDataRole.UserRole) for row in selected_rows]
        item_ids = [item_id for item_id in item_ids if item_id is not None]
        if not item_ids:
            return

        answer = QMessageBox.question(
            self,
            "Confirmar borrado",
            f"¿Estás seguro de querer borrar {len(item_ids)} líneas?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            self._service.delete_import_items(item_ids)
        except Exception as error:
            QMessageBox.warning(self, "No se pudo borrar", str(error))
            return

        self.refresh()
        self.import_completed.emit()

