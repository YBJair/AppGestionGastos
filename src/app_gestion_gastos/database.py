import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

from rapidfuzz import fuzz, process

from app_gestion_gastos.filters import build_where_conditions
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
from app_gestion_gastos.text_utils import normalize_text

IMPORT_MATCH_THRESHOLD = 90

SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS travels (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL CHECK (length(trim(name)) > 0),
        date_from TEXT NOT NULL,
        date_to TEXT NOT NULL,
        total INTEGER NOT NULL DEFAULT 0 CHECK (total >= 0),
        CHECK (date_from <= date_to)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS subcategories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
        name TEXT NOT NULL CHECK (length(trim(name)) > 0),
        UNIQUE (category_id, name)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS expenses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        description TEXT NOT NULL CHECK (length(trim(description)) > 0),
        import_description TEXT,
        expense_date TEXT NOT NULL,
        amount INTEGER NOT NULL CHECK (amount > 0),
        category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
        subcategory_id INTEGER REFERENCES subcategories(id) ON DELETE SET NULL,
        source TEXT NOT NULL DEFAULT 'manual',
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        import_job_id INTEGER REFERENCES import_jobs(id) ON DELETE SET NULL,
        import_item_id INTEGER REFERENCES import_items(id) ON DELETE SET NULL,
        generic INTEGER NOT NULL DEFAULT 0 CHECK (generic IN (0, 1)),
        travel_id INTEGER REFERENCES travels(id) ON DELETE SET NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS import_jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_type TEXT NOT NULL,
        filename TEXT,
        imported_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        status TEXT NOT NULL DEFAULT 'pending'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS import_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        import_job_id INTEGER NOT NULL REFERENCES import_jobs(id) ON DELETE CASCADE,
        raw_description TEXT NOT NULL,
        user_description TEXT,
        normalized_description TEXT,
        generic INTEGER NOT NULL DEFAULT 0 CHECK (generic IN (0, 1)),
        amount INTEGER NOT NULL CHECK (amount > 0),
        expense_date TEXT NOT NULL,
        category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
        subcategory_id INTEGER REFERENCES subcategories(id) ON DELETE SET NULL,
        classification TEXT NOT NULL DEFAULT 'unknown'
            CHECK (classification IN ('identical', 'similar', 'unknown')),
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'accepted', 'rejected', 'duplicated')),
        mcc_code TEXT
    )
    """,
)

INDEX_SCHEMA = (
    "CREATE INDEX IF NOT EXISTS idx_subcategories_category ON subcategories(category_id)",
    "CREATE INDEX IF NOT EXISTS idx_expenses_date ON expenses(expense_date)",
    "CREATE INDEX IF NOT EXISTS idx_expenses_category ON expenses(category_id)",
    "CREATE INDEX IF NOT EXISTS idx_expenses_import_job ON expenses(import_job_id)",
    "CREATE INDEX IF NOT EXISTS idx_expenses_import_item ON expenses(import_item_id)",
    "CREATE INDEX IF NOT EXISTS idx_expenses_travel ON expenses(travel_id)",
    "CREATE INDEX IF NOT EXISTS idx_import_items_job ON import_items(import_job_id)",
)

TRAVEL_TRIGGER_SCHEMA = (
    """
    CREATE TRIGGER IF NOT EXISTS expenses_add_to_travel_total
    AFTER INSERT ON expenses
    WHEN NEW.travel_id IS NOT NULL
    BEGIN
        UPDATE travels SET total = total + NEW.amount WHERE id = NEW.travel_id;
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS expenses_update_travel_total
    AFTER UPDATE OF travel_id, amount ON expenses
    BEGIN
        UPDATE travels SET total = total - OLD.amount
        WHERE id = OLD.travel_id AND OLD.travel_id IS NOT NULL;
        UPDATE travels SET total = total + NEW.amount
        WHERE id = NEW.travel_id AND NEW.travel_id IS NOT NULL;
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS expenses_remove_from_travel_total
    AFTER DELETE ON expenses
    WHEN OLD.travel_id IS NOT NULL
    BEGIN
        UPDATE travels SET total = total - OLD.amount WHERE id = OLD.travel_id;
    END
    """,
)


class SQLiteDatabase:
    def __init__(self, path: Path) -> None:
        self._path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self._path)
        connection.row_factory = sqlite3.Row
        connection.create_function("normalize_text", 1, normalize_text)
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connect() as connection:
            for statement in SCHEMA:
                connection.execute(statement)
            self._migrate(connection)
            for statement in INDEX_SCHEMA:
                connection.execute(statement)
            for statement in TRAVEL_TRIGGER_SCHEMA:
                connection.execute(statement)

    def list_travels(self) -> list[TravelSummary]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT id, name, date_from, date_to, total FROM travels "
                "ORDER BY date_from, id"
            ).fetchall()
        return [
            TravelSummary(
                id=row["id"],
                name=row["name"],
                date_from=date.fromisoformat(row["date_from"]),
                date_to=date.fromisoformat(row["date_to"]),
                total=Decimal(row["total"]) / 100,
            )
            for row in rows
        ]

    def list_unassigned_expenses(
        self, date_from: date | None = None, date_to: date | None = None
    ) -> list[TravelExpenseSummary]:
        if date_from is not None and date_to is not None and date_from > date_to:
            raise ValueError("La fecha desde no puede ser posterior a la fecha hasta.")
        conditions = ["travel_id IS NULL"]
        parameters: list[str] = []
        if date_from is not None:
            conditions.append("expense_date >= ?")
            parameters.append(date_from.isoformat())
        if date_to is not None:
            conditions.append("expense_date <= ?")
            parameters.append(date_to.isoformat())
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT id, description, expense_date, amount FROM expenses WHERE "
                + " AND ".join(conditions)
                + " ORDER BY expense_date, id",
                parameters,
            ).fetchall()
        return [
            TravelExpenseSummary(
                id=row["id"],
                alias=row["description"],
                expense_date=date.fromisoformat(row["expense_date"]),
                amount=Decimal(row["amount"]) / 100,
            )
            for row in rows
        ]

    def list_travel_expenses(
        self, travel_id: int, date_from: date, date_to: date
    ) -> list[TravelExpenseSummary]:
        if date_from > date_to:
            raise ValueError("La fecha desde no puede ser posterior a la fecha hasta.")
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT id, description, expense_date, amount, travel_id
                FROM expenses
                WHERE travel_id = ?
                    OR (
                        travel_id IS NULL
                        AND expense_date BETWEEN ? AND ?
                    )
                ORDER BY expense_date, id
                """,
                (travel_id, date_from.isoformat(), date_to.isoformat()),
            ).fetchall()
        return [
            TravelExpenseSummary(
                id=row["id"],
                alias=row["description"],
                expense_date=date.fromisoformat(row["expense_date"]),
                amount=Decimal(row["amount"]) / 100,
                travel_id=row["travel_id"],
            )
            for row in rows
        ]

    def create_travel(
        self, name: str, date_from: date, date_to: date, expense_ids: list[int]
    ) -> int:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("El nombre del viaje es obligatorio.")
        if date_from > date_to:
            raise ValueError("La fecha desde no puede ser posterior a la fecha hasta.")
        unique_ids = list(dict.fromkeys(expense_ids))
        with self.connect() as connection:
            if unique_ids:
                placeholders = ", ".join("?" for _ in unique_ids)
                eligible = connection.execute(
                    "SELECT id FROM expenses WHERE travel_id IS NULL "
                    "AND expense_date BETWEEN ? AND ? "
                    f"AND id IN ({placeholders})",
                    (date_from.isoformat(), date_to.isoformat(), *unique_ids),
                ).fetchall()
                if len(eligible) != len(unique_ids):
                    raise ValueError(
                        "Uno o varios gastos ya están asociados a un viaje "
                        "o no pertenecen al rango de fechas."
                    )

            cursor = connection.execute(
                "INSERT INTO travels (name, date_from, date_to) VALUES (?, ?, ?)",
                (clean_name, date_from.isoformat(), date_to.isoformat()),
            )
            travel_id = cursor.lastrowid
            if unique_ids:
                placeholders = ", ".join("?" for _ in unique_ids)
                connection.execute(
                    f"UPDATE expenses SET travel_id = ? WHERE id IN ({placeholders})",
                    (travel_id, *unique_ids),
                )
        return travel_id

    def update_travel(
        self,
        travel_id: int,
        name: str,
        date_from: date,
        date_to: date,
        expense_ids: list[int],
    ) -> None:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("El nombre del viaje es obligatorio.")
        if date_from > date_to:
            raise ValueError("La fecha desde no puede ser posterior a la fecha hasta.")
        unique_ids = list(dict.fromkeys(expense_ids))
        with self.connect() as connection:
            travel = connection.execute(
                "SELECT id FROM travels WHERE id = ?", (travel_id,)
            ).fetchone()
            if travel is None:
                raise ValueError(f"No existe el viaje {travel_id}.")

            if unique_ids:
                placeholders = ", ".join("?" for _ in unique_ids)
                eligible = connection.execute(
                    "SELECT id FROM expenses WHERE "
                    "(travel_id = ? OR (travel_id IS NULL AND expense_date BETWEEN ? AND ?)) "
                    f"AND id IN ({placeholders})",
                    (
                        travel_id,
                        date_from.isoformat(),
                        date_to.isoformat(),
                        *unique_ids,
                    ),
                ).fetchall()
                if len(eligible) != len(unique_ids):
                    raise ValueError(
                        "Uno o varios gastos ya pertenecen a otro viaje "
                        "o no están disponibles en el rango de fechas."
                    )

            connection.execute(
                "UPDATE travels SET name = ?, date_from = ?, date_to = ? WHERE id = ?",
                (clean_name, date_from.isoformat(), date_to.isoformat(), travel_id),
            )

            if unique_ids:
                placeholders = ", ".join("?" for _ in unique_ids)
                connection.execute(
                    "UPDATE expenses SET travel_id = NULL "
                    "WHERE travel_id = ? AND id NOT IN ("
                    + placeholders
                    + ")",
                    (travel_id, *unique_ids),
                )
                connection.execute(
                    "UPDATE expenses SET travel_id = ? "
                    f"WHERE travel_id IS NULL AND id IN ({placeholders})",
                    (travel_id, *unique_ids),
                )
            else:
                connection.execute(
                    "UPDATE expenses SET travel_id = NULL WHERE travel_id = ?",
                    (travel_id,),
                )

    def list_categories(self) -> list[str]:
        with self.connect() as connection:
            rows = connection.execute("SELECT name FROM categories ORDER BY name COLLATE NOCASE")
            return [row["name"] for row in rows]

    def list_import_jobs(self) -> list[ImportJobSummary]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT id, filename, source_type, imported_at, status "
                "FROM import_jobs ORDER BY imported_at DESC, id DESC"
            )
            return [
                ImportJobSummary(
                    id=row["id"],
                    filename=row["filename"],
                    source_type=row["source_type"],
                    imported_at=row["imported_at"],
                    status=row["status"],
                )
                for row in rows
            ]

    def list_import_items(self) -> list[ImportItemSummary]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT\n"
                "    import_items.id,\n"
                "    import_items.raw_description,\n"
                "    import_items.user_description,\n"
                "    import_items.amount,\n"
                "    categories.name AS category,\n"
                "    subcategories.name AS subcategory,\n"
                "    import_items.expense_date,\n"
                "    import_items.status\n"
                "FROM import_items\n"
                "LEFT JOIN categories ON categories.id = import_items.category_id\n"
                "LEFT JOIN subcategories ON subcategories.id = import_items.subcategory_id\n"
                "ORDER BY import_items.id DESC"
            )
            return [
                ImportItemSummary(
                    id=row["id"],
                    raw_description=row["raw_description"],
                    user_description=row["user_description"],
                    amount=Decimal(row["amount"]) / 100,
                    category=row["category"],
                    subcategory=row["subcategory"],
                    expense_date=date.fromisoformat(row["expense_date"]),
                    status=row["status"],
                )
                for row in rows
            ]

    def list_import_items_for_job(self, import_job_id: int) -> list[ImportItemSummary]:
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT
                    import_items.id,
                    import_items.raw_description,
                    import_items.user_description,
                    import_items.amount,
                    categories.name AS category,
                    subcategories.name AS subcategory,
                    import_items.expense_date,
                    import_items.status
                FROM import_items
                LEFT JOIN categories ON categories.id = import_items.category_id
                LEFT JOIN subcategories ON subcategories.id = import_items.subcategory_id
                WHERE import_items.import_job_id = ?
                ORDER BY
                    CASE WHEN import_items.status = 'pending' THEN 0 ELSE 1 END,
                    import_items.expense_date ASC,
                    import_items.id ASC
                """,
                (import_job_id,),
            )
            return [
                ImportItemSummary(
                    id=row["id"],
                    raw_description=row["raw_description"],
                    user_description=row["user_description"],
                    amount=Decimal(row["amount"]) / 100,
                    category=row["category"],
                    subcategory=row["subcategory"],
                    expense_date=date.fromisoformat(row["expense_date"]),
                    status=row["status"],
                )
                for row in rows
            ]

    def list_pending_import_items(
        self,
        classification: Literal["similar", "unknown"],
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
        amount_from: Decimal | None = None,
        amount_to: Decimal | None = None,
        concept: str | None = None,
    ) -> list[PendingImportItemSummary]:
        with self.connect() as connection:
            query = """
                SELECT
                    import_items.raw_description,
                    import_items.user_description,
                    import_items.id,
                    import_items.generic,
                    import_items.amount,
                    categories.name AS category,
                    subcategories.name AS subcategory,
                    import_items.expense_date
                FROM import_items
                LEFT JOIN categories ON categories.id = import_items.category_id
                LEFT JOIN subcategories ON subcategories.id = import_items.subcategory_id
                WHERE import_items.classification = ? AND import_items.status = 'pending'
            """
            params: list[object] = [classification]
            filter_sql, filter_params = build_where_conditions(
                categories,
                subcategories,
                amount_from=amount_from,
                amount_to=amount_to,
                amount_column="import_items.amount",
                concept=concept,
                description_column="import_items.raw_description",
            )
            if filter_sql:
                query += " AND " + filter_sql
                params.extend(filter_params)
            query += " ORDER BY import_items.id DESC"
            rows = connection.execute(query, tuple(params)).fetchall()
            return [
                PendingImportItemSummary(
                    raw_description=row["raw_description"],
                    user_description=row["user_description"],
                    amount=Decimal(row["amount"]) / 100,
                    category=row["category"],
                    subcategory=row["subcategory"],
                    expense_date=date.fromisoformat(row["expense_date"]),
                    id=row["id"],
                    generic=bool(row["generic"]),
                )
                for row in rows
            ]

    def list_duplicated_import_items(
        self,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
        amount_from: Decimal | None = None,
        amount_to: Decimal | None = None,
        concept: str | None = None,
    ) -> list[PendingImportItemSummary]:
        with self.connect() as connection:
            query = """
                SELECT
                    import_items.raw_description,
                    import_items.user_description,
                    import_items.id,
                    import_items.generic,
                    import_items.amount,
                    categories.name AS category,
                    subcategories.name AS subcategory,
                    import_items.expense_date
                FROM import_items
                LEFT JOIN categories ON categories.id = import_items.category_id
                LEFT JOIN subcategories ON subcategories.id = import_items.subcategory_id
                WHERE import_items.status = 'duplicated'
            """
            params: list[object] = []
            filter_sql, filter_params = build_where_conditions(
                categories,
                subcategories,
                amount_from=amount_from,
                amount_to=amount_to,
                amount_column="import_items.amount",
                concept=concept,
                description_column="import_items.raw_description",
            )
            if filter_sql:
                query += " AND " + filter_sql
                params.extend(filter_params)
            query += " ORDER BY import_items.id DESC"
            rows = connection.execute(query, tuple(params)).fetchall()
            return [
                PendingImportItemSummary(
                    raw_description=row["raw_description"],
                    user_description=row["user_description"],
                    amount=Decimal(row["amount"]) / 100,
                    category=row["category"],
                    subcategory=row["subcategory"],
                    expense_date=date.fromisoformat(row["expense_date"]),
                    id=row["id"],
                    generic=bool(row["generic"]),
                )
                for row in rows
            ]

    def list_subcategories(self, category: str) -> list[str]:
        if not category.strip():
            return []
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT subcategories.name
                FROM subcategories
                JOIN categories ON categories.id = subcategories.category_id
                WHERE categories.name = ?
                ORDER BY subcategories.name COLLATE NOCASE
                """,
                (category.strip(),),
            )
            return [row["name"] for row in rows]

    def list_expense_descriptions(self) -> list[str]:
        return sorted(
            {suggestion.description for suggestion in self.list_expense_suggestions()},
            key=str.casefold,
        )

    def list_expense_suggestions(self) -> list[ExpenseSuggestion]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT expenses.description, categories.name AS category, "
                "subcategories.name AS subcategory "
                "FROM expenses "
                "LEFT JOIN categories ON categories.id = expenses.category_id "
                "LEFT JOIN subcategories ON subcategories.id = expenses.subcategory_id "
                "WHERE description IS NOT NULL AND length(trim(description)) > 0 "
                "ORDER BY expenses.id DESC"
            )
            return [
                ExpenseSuggestion(
                    description=row["description"],
                    category=row["category"],
                    subcategory=row["subcategory"],
                )
                for row in rows
            ]

    def classify_import_description(
        self, normalized_description: str
    ) -> ImportClassification:
        normalized = normalize_text(normalized_description)
        with self.connect() as connection:
            return self._classify_import_description(connection, normalized)

    def add_import_item(
        self,
        import_job_id: int,
        raw_description: str,
        amount: Decimal,
        expense_date: date,
        mcc_code: str | None = None,
    ) -> ImportProcessingResult:
        if not raw_description.strip():
            raise ValueError("La descripcion importada es obligatoria.")
        if not amount.is_finite() or amount <= 0:
            raise ValueError("El importe debe ser mayor que cero.")
        amount_cents = int(amount * 100)
        if amount_cents != amount * 100:
            raise ValueError("El importe no puede tener mas de dos decimales.")

        with self.connect() as connection:
            existing = connection.execute(
                """
                SELECT id FROM import_items
                WHERE raw_description = ?
                  AND amount = ?
                  AND expense_date = ?
                """,
                (raw_description.strip(), amount_cents, expense_date.isoformat()),
            ).fetchone()
            if existing is not None:
                # Ya existe un item con mismos datos, marcar como duplicado
                # sin tocar el existente
                item_id = connection.execute(
                    """
                    INSERT INTO import_items (
                        import_job_id, raw_description, user_description,
                        normalized_description, amount, expense_date, category_id,
                        subcategory_id, classification, status, generic, mcc_code
                    ) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, 'unknown', 'duplicated', 0, ?)
                    """,
                    (
                        import_job_id,
                        raw_description.strip(),
                        raw_description.strip(),
                        normalize_text(raw_description),
                        amount_cents,
                        expense_date.isoformat(),
                        mcc_code,
                    ),
                ).lastrowid
                self._refresh_import_job_status(connection, import_job_id)
                return ImportProcessingResult(
                    import_item_id=item_id,
                    classification=ImportClassification(
                        classification="unknown",
                        status="duplicated",
                        user_description=None,
                        category_id=None,
                        subcategory_id=None,
                        create_expense=False,
                    ),
                    expense_id=None,
                )
            result = self._insert_classified_import_item(
                connection,
                import_job_id,
                raw_description,
                normalize_text(raw_description),
                int(amount_cents),
                expense_date,
                mcc_code,
            )
            self._refresh_import_job_status(connection, import_job_id)
        return result

    def import_csv_expenses(
        self, filename: str, rows: list[ParsedCsvExpense]
    ) -> tuple[int, int]:
        return self._import_expenses(filename, rows, "CSV")

    def import_bbva_expenses(
        self, filename: str, rows: list[ParsedCsvExpense]
    ) -> tuple[int, int]:
        return self._import_expenses(filename, rows, "BBVA")

    def _import_expenses(
        self,
        filename: str,
        rows: list[ParsedCsvExpense],
        source_type: str,
    ) -> tuple[int, int]:
        with self.connect() as connection:
            job_cursor = connection.execute(
                """
                    INSERT INTO import_jobs (source_type, filename, status)
                    VALUES (?, ?, 'pending')
                """,
                (source_type, Path(filename).name),
            )
            import_job_id = job_cursor.lastrowid

            for row in rows:
                normalized_description = row.normalized_description
                existing = connection.execute(
                    """
                    SELECT id FROM import_items
                    WHERE raw_description = ?
                    AND amount = ?
                    AND expense_date = ?
                    """,
                    (row.note.strip(), row.amount_cents, row.expense_date.isoformat()),
                ).fetchone()
                if existing is not None:
                    connection.execute(
                        """
                        INSERT INTO import_items (
                            import_job_id, raw_description, user_description,
                            normalized_description, amount, expense_date, category_id,
                            subcategory_id, classification, status, generic, mcc_code
                        ) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, 'unknown', 'duplicated', 0, ?)
                        """,
                        (
                            import_job_id,
                            row.note.strip(),
                            row.note.strip(),
                            row.normalized_description,
                            row.amount_cents,
                            row.expense_date.isoformat(),
                            row.mcc_code,
                        ),
                    )
                    self._refresh_import_job_status(connection, import_job_id)
                    continue
                classification = self._classify_import_description(
                    connection, normalized_description
                )
                classification = self._classification_with_mcc_category(
                    connection, classification, row.mcc_code
                )
                item_id = connection.execute(
                    """
                    INSERT INTO import_items (
                        import_job_id, raw_description, user_description,
                        normalized_description, amount, expense_date, category_id,
                        subcategory_id, classification, status, generic, mcc_code
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        import_job_id,
                        row.note.strip(),
                        classification.user_description,
                        normalized_description,
                        row.amount_cents,
                        row.expense_date.isoformat(),
                        classification.category_id,
                        classification.subcategory_id,
                        classification.classification,
                        classification.status,
                        int(classification.generic),
                        row.mcc_code,
                    ),
                ).lastrowid
                if classification.create_expense:
                    connection.execute(
                        """
                        INSERT INTO expenses (
                            description, import_description, expense_date, amount,
                            category_id, subcategory_id, source, import_job_id, import_item_id,
                            generic
                        ) VALUES (?, ?, ?, ?, ?, ?, 'import', ?, ?, ?)
                        """,
                        (
                            classification.user_description,
                            normalized_description,
                            row.expense_date.isoformat(),
                            row.amount_cents,
                            classification.category_id,
                            classification.subcategory_id,
                            import_job_id,
                            item_id,
                            int(classification.generic),
                        ),
                    )
            self._refresh_import_job_status(connection, import_job_id)
        return import_job_id, len(rows)



    def import_pdf_expenses(
        self, filename: str, rows: list[ParsedPdfTransaction]
    ) -> tuple[int, int]:
        if not rows:
            raise ValueError("El PDF no contiene salidas de dinero para importar.")
        with self.connect() as connection:
            job_id = connection.execute(
                """
                INSERT INTO import_jobs (source_type, filename, status)
                VALUES ('PDF', ?, 'pending')
                """,
                (Path(filename).name,),
            ).lastrowid
            for row in rows:
                self._insert_classified_import_item(
                    connection,
                    job_id,
                    row.description,
                    normalize_text(row.description),
                    row.amount_cents,
                    row.expense_date,
                )
            self._refresh_import_job_status(connection, job_id)
        return job_id, len(rows)

    def accept_import_item(self, import_item_id: int) -> None:
        with self.connect() as connection:
            item = connection.execute(
                "SELECT * FROM import_items WHERE id = ?", (import_item_id,)
            ).fetchone()
            if item is None:
                raise ValueError("No existe la línea de importación.")
            if item["status"] != "accepted":
                if (
                    not item["user_description"]
                    or not item["category_id"]
                    or not item["subcategory_id"]
                ):
                    raise ValueError("Completa alias, categoría y subcategoría antes de aceptar.")
                existing_expense = connection.execute(
                    "SELECT id FROM expenses WHERE import_item_id = ? LIMIT 1",
                    (import_item_id,),
                ).fetchone()
                if existing_expense is None:
                    connection.execute(
                        """
                        INSERT INTO expenses (
                            description, import_description, expense_date, amount,
                            category_id, subcategory_id, source, import_job_id, import_item_id,
                            generic
                        ) VALUES (?, ?, ?, ?, ?, ?, 'import', ?, ?, ?)
                        """,
                        (
                            item["user_description"],
                            item["normalized_description"],
                            item["expense_date"],
                            item["amount"],
                            item["category_id"],
                            item["subcategory_id"],
                            item["import_job_id"],
                            import_item_id,
                            item["generic"],
                        ),
                    )
            connection.execute(
                "UPDATE import_items SET status = 'accepted' WHERE id = ?",
                (import_item_id,),
            )
            self._refresh_import_job_status(connection, item["import_job_id"])

    def update_import_item_alias(
        self, import_item_id: int, user_description: str
    ) -> tuple[str | None, str | None]:
        alias = user_description.strip() or None
        with self.connect() as connection:
            item = connection.execute(
                """
                SELECT status, category_id, subcategory_id
                FROM import_items
                WHERE id = ?
                """,
                (import_item_id,),
            ).fetchone()
            if item is None:
                raise ValueError("No existe la línea de importación.")
            if item["status"] != "pending":
                raise ValueError("Solo se pueden editar líneas pendientes.")
            connection.execute(
                "UPDATE import_items SET user_description = ? WHERE id = ?",
                (alias, import_item_id),
            )
            if (
                alias
                and item["category_id"] is None
                and item["subcategory_id"] is None
            ):
                suggestion = connection.execute(
                    """
                    SELECT categories.id AS category_id,
                           subcategories.id AS subcategory_id,
                           categories.name AS category,
                           subcategories.name AS subcategory
                    FROM expenses
                    JOIN categories ON categories.id = expenses.category_id
                    JOIN subcategories ON subcategories.id = expenses.subcategory_id
                    WHERE expenses.description = ?
                    ORDER BY expenses.expense_date DESC, expenses.id DESC
                    LIMIT 1
                    """,
                    (alias,),
                ).fetchone()
                if suggestion is not None:
                    connection.execute(
                        """
                        UPDATE import_items
                        SET category_id = ?, subcategory_id = ?
                        WHERE id = ?
                        """,
                        (
                            suggestion["category_id"],
                            suggestion["subcategory_id"],
                            import_item_id,
                        ),
                    )
                    return suggestion["category"], suggestion["subcategory"]
            return None, None

    def update_import_item_description(
        self, import_item_id: int, raw_description: str
    ) -> None:
        raw_description = raw_description.strip()
        if not raw_description:
            raise ValueError("La descripción importada es obligatoria.")
        with self.connect() as connection:
            cursor = connection.execute(
                """
                UPDATE import_items
                SET raw_description = ?, normalized_description = ?
                WHERE id = ? AND status = 'pending'
                """,
                (
                    raw_description,
                    normalize_text(raw_description),
                    import_item_id,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("No existe una línea pendiente con ese identificador.")

    def update_import_item_expense_date(
        self, import_item_id: int, expense_date: date
    ) -> None:
        with self.connect() as connection:
            cursor = connection.execute(
                """
                UPDATE import_items
                SET expense_date = ?
                WHERE id = ? AND status = 'pending'
                """,
                (expense_date.isoformat(), import_item_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("No existe una línea pendiente con ese identificador.")

    def update_import_item_amount(
        self, import_item_id: int, amount_cents: int
    ) -> None:
        if amount_cents <= 0:
            raise ValueError("El importe debe ser mayor que cero.")
        with self.connect() as connection:
            cursor = connection.execute(
                """
                UPDATE import_items
                SET amount = ?
                WHERE id = ? AND status = 'pending'
                """,
                (amount_cents, import_item_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("No existe una línea pendiente con ese identificador.")

    def update_import_item_category(
        self, import_item_id: int, category: str
    ) -> None:
        category = category.strip()
        with self.connect() as connection:
            item = connection.execute(
                "SELECT status FROM import_items WHERE id = ?", (import_item_id,)
            ).fetchone()
            if item is None or item["status"] != "pending":
                raise ValueError("No existe una línea pendiente con ese identificador.")

            category_id = None
            if category:
                connection.execute(
                    "INSERT INTO categories (name) VALUES (?) ON CONFLICT(name) DO NOTHING",
                    (category,),
                )
                category_row = connection.execute(
                    "SELECT id FROM categories WHERE name = ?", (category,)
                ).fetchone()
                category_id = category_row["id"]
            connection.execute(
                """
                UPDATE import_items
                SET category_id = ?, subcategory_id = NULL
                WHERE id = ?
                """,
                (category_id, import_item_id),
            )

    def update_import_item_subcategory(
        self, import_item_id: int, subcategory: str
    ) -> None:
        subcategory = subcategory.strip()
        with self.connect() as connection:
            item = connection.execute(
                """
                SELECT status, category_id
                FROM import_items
                WHERE id = ?
                """,
                (import_item_id,),
            ).fetchone()
            if item is None or item["status"] != "pending":
                raise ValueError("No existe una línea pendiente con ese identificador.")

            subcategory_id = None
            if subcategory:
                if item["category_id"] is None:
                    raise ValueError("Selecciona una categoría antes de la subcategoría.")
                connection.execute(
                    """
                    INSERT INTO subcategories (category_id, name)
                    VALUES (?, ?) ON CONFLICT(category_id, name) DO NOTHING
                    """,
                    (item["category_id"], subcategory),
                )
                subcategory_row = connection.execute(
                    """
                    SELECT id FROM subcategories
                    WHERE category_id = ? AND name = ?
                    """,
                    (item["category_id"], subcategory),
                ).fetchone()
                subcategory_id = subcategory_row["id"]
            connection.execute(
                "UPDATE import_items SET subcategory_id = ? WHERE id = ?",
                (subcategory_id, import_item_id),
            )

    def update_import_item_generic(
        self, import_item_id: int, generic: bool
    ) -> None:
        with self.connect() as connection:
            cursor = connection.execute(
                """
                UPDATE import_items
                SET generic = ?
                WHERE id = ? AND status = 'pending'
                """,
                (int(generic), import_item_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("No existe una línea pendiente con ese identificador.")

    def accept_import_item_with_data(
        self,
        import_item_id: int,
        user_description: str,
        category: str,
        subcategory: str,
        generic: bool = False,
        amount_cents: int | None = None,
    ) -> None:
        with self.connect() as connection:
            item = connection.execute(
                "SELECT * FROM import_items WHERE id = ?", (import_item_id,)
            ).fetchone()
            if item is None:
                raise ValueError("No existe la línea de importación.")
            if item["status"] == "accepted":
                self._refresh_import_job_status(connection, item["import_job_id"])
                return

            user_description = user_description.strip()
            category = category.strip()
            subcategory = subcategory.strip()
            if not user_description or not category or not subcategory:
                raise ValueError("Completa alias, categoría y subcategoría antes de aceptar.")

            if amount_cents is not None and amount_cents <= 0:
                raise ValueError("El importe debe ser mayor que cero.")

            effective_amount = amount_cents if amount_cents is not None else item["amount"]

            connection.execute(
                "INSERT INTO categories (name) VALUES (?) ON CONFLICT(name) DO NOTHING",
                (category,),
            )
            category_row = connection.execute(
                "SELECT id FROM categories WHERE name = ?", (category,)
            ).fetchone()
            category_id = category_row["id"]
            connection.execute(
                """
                INSERT INTO subcategories (category_id, name) VALUES (?, ?)
                ON CONFLICT(category_id, name) DO NOTHING
                """,
                (category_id, subcategory),
            )
            subcategory_row = connection.execute(
                """
                SELECT id FROM subcategories
                WHERE category_id = ? AND name = ?
                """,
                (category_id, subcategory),
            ).fetchone()
            subcategory_id = subcategory_row["id"]

            connection.execute(
                """
                UPDATE import_items
                SET user_description = ?, category_id = ?, subcategory_id = ?,
                    generic = ?, amount = ?
                WHERE id = ?
                """,
                (
                    user_description,
                    category_id,
                    subcategory_id,
                    int(generic),
                    effective_amount,
                    import_item_id,
                ),
            )

            if item["classification"] == "unknown":
                connection.execute(
                    """
                    UPDATE import_items
                    SET user_description = ?, category_id = ?, subcategory_id = ?
                    WHERE import_job_id = ?
                      AND normalized_description = ?
                      AND status = 'pending'
                      AND classification = 'unknown'
                      AND id <> ?
                    """,
                    (
                        user_description,
                        category_id,
                        subcategory_id,
                        item["import_job_id"],
                        item["normalized_description"],
                        import_item_id,
                    ),
                )

            item = connection.execute(
                "SELECT * FROM import_items WHERE id = ?", (import_item_id,)
            ).fetchone()
            existing_expense = connection.execute(
                "SELECT id FROM expenses WHERE import_item_id = ? LIMIT 1",
                (import_item_id,),
            ).fetchone()
            if existing_expense is None:
                connection.execute(
                    """
                    INSERT INTO expenses (
                        description, import_description, expense_date, amount,
                        category_id, subcategory_id, source, import_job_id, import_item_id,
                        generic
                    ) VALUES (?, ?, ?, ?, ?, ?, 'import', ?, ?, ?)
                    """,
                    (
                        item["user_description"],
                        item["normalized_description"],
                        item["expense_date"],
                        item["amount"],
                        item["category_id"],
                        item["subcategory_id"],
                        item["import_job_id"],
                        import_item_id,
                        item["generic"],
                    ),
                )

            connection.execute(
                "UPDATE import_items SET status = 'accepted' WHERE id = ?",
                (import_item_id,),
            )
            self._refresh_import_job_status(connection, item["import_job_id"])
    def delete_import_items(self, import_item_ids: list[int]) -> None:
        if not import_item_ids:
            return
        with self.connect() as connection:
            placeholders = ", ".join("?" for _ in import_item_ids)
            job_rows = connection.execute(
                f"""SELECT DISTINCT import_job_id FROM import_items 
                    WHERE id IN ({placeholders}) 
                      AND status IN ('pending', 'duplicated')""",
                tuple(import_item_ids),
            ).fetchall()
            connection.execute(
                f"""DELETE FROM import_items 
                    WHERE id IN ({placeholders}) 
                      AND status IN ('pending', 'duplicated')""",
                tuple(import_item_ids),
            )
            for row in job_rows:
                self._refresh_import_job_status(connection, row["import_job_id"])

    def _insert_classified_import_item(
        self,
        connection: sqlite3.Connection,
        import_job_id: int,
        raw_description: str,
        normalized_description: str,
        amount_cents: int,
        expense_date: date,
        mcc_code: str | None = None,
    ) -> ImportProcessingResult:
        existing = connection.execute(
            """
            SELECT id FROM import_items
            WHERE raw_description = ?
              AND amount = ?
              AND expense_date = ?
            """,
            (raw_description.strip(), amount_cents, expense_date.isoformat()),
        ).fetchone()
        if existing is not None:
            item_id = connection.execute(
                """
                INSERT INTO import_items (
                    import_job_id, raw_description, user_description,
                    normalized_description, amount, expense_date, category_id,
                    subcategory_id, classification, status, generic, mcc_code
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, 'unknown', 'duplicated', 0, ?)
                """,
                (
                    import_job_id,
                    raw_description.strip(),
                    raw_description.strip(),
                    normalized_description,
                    amount_cents,
                    expense_date.isoformat(),
                    mcc_code,
                ),
            ).lastrowid
            self._refresh_import_job_status(connection, import_job_id)
            return ImportProcessingResult(
                import_item_id=item_id,
                classification=ImportClassification(
                    classification="unknown",
                    status="duplicated",
                    user_description=None,
                    category_id=None,
                    subcategory_id=None,
                    create_expense=False,
                ),
                expense_id=None,
            )
        classification = self._classify_import_description(connection, normalized_description)
        classification = self._classification_with_mcc_category(
            connection, classification, mcc_code
        )
        item_id = connection.execute(
            """
            INSERT INTO import_items (
                import_job_id, raw_description, user_description,
                normalized_description, amount, expense_date, category_id,
                subcategory_id, classification, status, generic, mcc_code
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                import_job_id,
                raw_description,
                classification.user_description,
                normalized_description,
                amount_cents,
                expense_date.isoformat(),
                classification.category_id,
                classification.subcategory_id,
                classification.classification,
                classification.status,
                int(classification.generic),
                mcc_code,
            ),
        ).lastrowid
        expense_id = None
        if classification.create_expense:
            expense_id = connection.execute(
                """
                INSERT INTO expenses (
                    description, import_description, expense_date, amount,
                    category_id, subcategory_id, source, import_job_id, import_item_id,
                    generic
                ) VALUES (?, ?, ?, ?, ?, ?, 'import', ?, ?, ?)
                """,
                (
                    classification.user_description,
                    normalized_description,
                    expense_date.isoformat(),
                    amount_cents,
                    classification.category_id,
                    classification.subcategory_id,
                    import_job_id,
                    item_id,
                    int(classification.generic),
                ),
            ).lastrowid
        return ImportProcessingResult(item_id, classification, expense_id)

    @staticmethod
    def _refresh_import_job_status(connection: sqlite3.Connection, import_job_id: int) -> None:
        counts = connection.execute(
            """
            SELECT COUNT(*) AS total,
                SUM(CASE WHEN status = 'accepted' THEN 0 ELSE 1 END) AS awaiting_acceptance
            FROM import_items
            WHERE import_job_id = ?
            """,
            (import_job_id,),
        ).fetchone()
        status = (
            "completed"
            if counts["total"] == 0 or (counts["total"] > 0 and counts["awaiting_acceptance"] == 0)
            else "pending"
        )
        connection.execute(
            "UPDATE import_jobs SET status = ? WHERE id = ?", (status, import_job_id)
        )

    def _classify_import_description(
        self, connection: sqlite3.Connection, normalized: str
    ) -> ImportClassification:
        unknown = ImportClassification("unknown", "pending", None, None, None, False)
        if not normalized:
            return unknown

        candidates = connection.execute(
            """
            SELECT import_description, description, category_id, subcategory_id, generic
            FROM expenses
            WHERE category_id IS NOT NULL
                AND subcategory_id IS NOT NULL
                AND (
                    (import_description IS NOT NULL AND length(trim(import_description)) > 0)
                    OR generic = 1
                )
            ORDER BY expense_date DESC, id DESC
            """
        ).fetchall()
        candidate_descriptions = [
            normalize_text(row["import_description"] or row["description"])
            for row in candidates
        ]

        generic_exact_index = next(
            (
                index
                for index, row in enumerate(candidates)
                if row["generic"] and candidate_descriptions[index] == normalized
            ),
            None,
        )
        if generic_exact_index is not None:
            generic_exact = candidates[generic_exact_index]
            return ImportClassification(
                classification="similar",
                status="pending",
                user_description=generic_exact["description"],
                category_id=generic_exact["category_id"],
                subcategory_id=generic_exact["subcategory_id"],
                create_expense=False,
                similarity=100.0,
                generic=True,
            )

        exact_index = next(
            (
                index
                for index, row in enumerate(candidates)
                if row["import_description"]
                and not row["generic"]
                and candidate_descriptions[index] == normalized
            ),
            None,
        )
        if exact_index is not None:
            exact = candidates[exact_index]
            return ImportClassification(
                classification="identical",
                status="accepted",
                user_description=exact["description"],
                category_id=exact["category_id"],
                subcategory_id=exact["subcategory_id"],
                create_expense=True,
                similarity=100.0,
                generic=False,
            )
        match = process.extractOne(
            normalized,
            candidate_descriptions,
            scorer=fuzz.ratio,
            score_cutoff=IMPORT_MATCH_THRESHOLD,
        )
        if match is None:
            return unknown

        matched_row = candidates[match[2]]
        return ImportClassification(
            classification="similar",
            status="pending",
            user_description=matched_row["description"],
            category_id=matched_row["category_id"],
            subcategory_id=matched_row["subcategory_id"],
            create_expense=False,
            similarity=match[1],
            generic=bool(matched_row["generic"]),
        )

    @staticmethod
    def _classification_with_mcc_category(
        connection: sqlite3.Connection,
        classification: ImportClassification,
        mcc_code: str | None,
    ) -> ImportClassification:
        if (
            classification.classification != "unknown"
            or classification.status != "pending"
            or not mcc_code
        ):
            return classification

        row = connection.execute(
            """
            SELECT expenses.category_id, expenses.subcategory_id
            FROM expenses
            JOIN import_items ON import_items.id = expenses.import_item_id
            WHERE import_items.mcc_code = ?
              AND import_items.status = 'accepted'
              AND expenses.category_id IS NOT NULL
              AND expenses.subcategory_id IS NOT NULL
            ORDER BY expenses.expense_date DESC, expenses.id DESC
            LIMIT 1
            """,
            (mcc_code,),
        ).fetchone()
        if row is None:
            return classification

        return replace(
            classification,
            category_id=row["category_id"],
            subcategory_id=row["subcategory_id"],
        )

    @staticmethod
    def _migrate(connection: sqlite3.Connection) -> None:
        expense_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(expenses)")
        }
        if "status" in expense_columns:
            connection.execute("ALTER TABLE expenses DROP COLUMN status")
        if "import_job_id" not in expense_columns:
            connection.execute(
                "ALTER TABLE expenses ADD COLUMN import_job_id INTEGER "
                "REFERENCES import_jobs(id) ON DELETE SET NULL"
            )
        if "import_item_id" not in expense_columns:
            connection.execute(
                "ALTER TABLE expenses ADD COLUMN import_item_id INTEGER "
                "REFERENCES import_items(id) ON DELETE SET NULL"
            )
        if "generic" not in expense_columns:
            connection.execute(
                "ALTER TABLE expenses ADD COLUMN generic INTEGER NOT NULL DEFAULT 0 "
                "CHECK (generic IN (0, 1))"
            )
        if "travel_id" not in expense_columns:
            connection.execute(
                "ALTER TABLE expenses ADD COLUMN travel_id INTEGER "
                "REFERENCES travels(id) ON DELETE SET NULL"
            )

        import_items_row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'import_items'"
        ).fetchone()
        import_items_schema = import_items_row["sql"]
        import_item_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(import_items)")
        }
        has_user_description = "user_description" in import_item_columns
        has_generic = "generic" in import_item_columns
        has_classification_check = "check (classification in" in import_items_schema.lower()
        has_duplicated_check = "duplicated" in import_items_schema.lower()
        if (
            not has_user_description
            or not has_generic
            or not has_classification_check
            or not has_duplicated_check
        ):
            user_description_source = "user_description" if has_user_description else "NULL"
            generic_source = "generic" if has_generic else "0"
            connection.execute(
                """
                CREATE TABLE import_items_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    import_job_id INTEGER NOT NULL REFERENCES import_jobs(id) ON DELETE CASCADE,
                    raw_description TEXT NOT NULL,
                    user_description TEXT,
                    normalized_description TEXT,
                    generic INTEGER NOT NULL DEFAULT 0 CHECK (generic IN (0, 1)),
                    amount INTEGER NOT NULL CHECK (amount > 0),
                    expense_date TEXT NOT NULL,
                    category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
                    subcategory_id INTEGER REFERENCES subcategories(id) ON DELETE SET NULL,
                    classification TEXT NOT NULL DEFAULT 'unknown'
                        CHECK (classification IN ('identical', 'similar', 'unknown')),
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'accepted', 'rejected', 'duplicated')),
                    mcc_code TEXT
                )
                """
            )
            connection.execute(
                f"""
                INSERT INTO import_items_new (
                    id, import_job_id, raw_description, user_description,
                    normalized_description, generic,
                    amount, expense_date, category_id, subcategory_id,
                    classification, status, mcc_code
                )
                SELECT
                    id, import_job_id, raw_description, {user_description_source},
                    normalized_description, {generic_source},
                    amount, expense_date, category_id, subcategory_id,
                    CASE WHEN classification IN ('identical', 'similar', 'unknown')
                        THEN classification ELSE 'unknown' END,
                    CASE WHEN status IN ('pending', 'accepted', 'rejected')
                        THEN status ELSE 'pending' END,
                    NULL AS mcc_code
                FROM import_items
                """
            )
            connection.execute("DROP TABLE import_items")
            connection.execute("ALTER TABLE import_items_new RENAME TO import_items")

    def add(self, expense: Expense) -> Expense:
        if not expense.subcategory or not expense.subcategory.strip():
            raise ValueError("La subcategoria es obligatoria.")
        amount_cents = expense.amount * 100
        if amount_cents != amount_cents.to_integral_value():
            raise ValueError("El importe no puede tener mas de dos decimales.")

        with self.connect() as connection:
            connection.execute(
                "INSERT INTO categories (name) VALUES (?) ON CONFLICT(name) DO NOTHING",
                (expense.category,),
            )
            category_id = connection.execute(
                "SELECT id FROM categories WHERE name = ?", (expense.category,)
            ).fetchone()["id"]
            subcategory_id = None
            if expense.subcategory:
                connection.execute(
                    """
                    INSERT INTO subcategories (category_id, name) VALUES (?, ?)
                    ON CONFLICT(category_id, name) DO NOTHING
                    """,
                    (category_id, expense.subcategory),
                )
                subcategory_id = connection.execute(
                    """
                    SELECT id FROM subcategories
                    WHERE category_id = ? AND name = ?
                    """,
                    (category_id, expense.subcategory),
                ).fetchone()["id"]
            cursor = connection.execute(
                """
                INSERT INTO expenses (
                    description, expense_date, amount, category_id, subcategory_id, source,
                    generic, travel_id
                )
                VALUES (?, ?, ?, ?, ?, 'manual', ?, ?)
                """,
                (
                    expense.description,
                    expense.spent_on.isoformat(),
                    int(amount_cents),
                    category_id,
                    subcategory_id,
                    int(expense.generic),
                    expense.travel_id,
                ),
            )
            expense_id = cursor.lastrowid
        return Expense(
            id=expense_id,
            category=expense.category,
            description=expense.description,
            amount=expense.amount,
            spent_on=expense.spent_on,
            subcategory=expense.subcategory,
            generic=expense.generic,
            travel_id=expense.travel_id,
        )

    def update_expenses(self, expenses: list[Expense]) -> None:
        if not expenses:
            return
        with self.connect() as connection:
            for expense in expenses:
                if expense.id is None:
                    raise ValueError("No se puede actualizar un gasto sin identificador.")
                if not expense.subcategory or not expense.subcategory.strip():
                    raise ValueError("La subcategoria es obligatoria.")
                amount_cents = expense.amount * 100
                if amount_cents != amount_cents.to_integral_value():
                    raise ValueError("El importe no puede tener mas de dos decimales.")

                category_row = connection.execute(
                    "SELECT id FROM categories WHERE name = ? COLLATE NOCASE",
                    (expense.category.strip(),),
                ).fetchone()
                category_id = (
                    category_row["id"]
                    if category_row
                    else connection.execute(
                        "INSERT INTO categories (name) VALUES (?)",
                        (expense.category.strip(),),
                    ).lastrowid
                )
                subcategory_row = connection.execute(
                    """
                    SELECT id FROM subcategories
                    WHERE category_id = ? AND name = ? COLLATE NOCASE
                    """,
                    (category_id, expense.subcategory.strip()),
                ).fetchone()
                subcategory_id = (
                    subcategory_row["id"]
                    if subcategory_row
                    else connection.execute(
                        "INSERT INTO subcategories (category_id, name) VALUES (?, ?)",
                        (category_id, expense.subcategory.strip()),
                    ).lastrowid
                )
                cursor = connection.execute(
                    """
                    UPDATE expenses
                    SET description = ?, expense_date = ?, amount = ?,
                        category_id = ?, subcategory_id = ?, generic = ?
                    WHERE id = ?
                    """,
                    (
                        expense.description.strip(),
                        expense.spent_on.isoformat(),
                        int(amount_cents),
                        category_id,
                        subcategory_id,
                        int(expense.generic),
                        expense.id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise ValueError(f"No existe el gasto {expense.id}.")

    def delete_expenses(self, expense_ids: list[int]) -> None:
        unique_ids = list(dict.fromkeys(expense_ids))
        if not unique_ids:
            return
        placeholders = ", ".join("?" for _ in unique_ids)
        with self.connect() as connection:
            affected = connection.execute(
                f"""
                SELECT category_id, subcategory_id
                FROM expenses
                WHERE id IN ({placeholders})
                """,
                unique_ids,
            ).fetchall()
            category_ids = {
                row["category_id"] for row in affected if row["category_id"] is not None
            }
            subcategory_ids = {
                row["subcategory_id"]
                for row in affected
                if row["subcategory_id"] is not None
            }
            connection.execute(
                f"DELETE FROM expenses WHERE id IN ({placeholders})", unique_ids
            )
            for subcategory_id in subcategory_ids:
                if (
                    connection.execute(
                        "SELECT 1 FROM expenses WHERE subcategory_id = ? LIMIT 1",
                        (subcategory_id,),
                    ).fetchone()
                    is None
                ):
                    connection.execute(
                        "DELETE FROM subcategories WHERE id = ?", (subcategory_id,)
                    )
            for category_id in category_ids:
                if (
                    connection.execute(
                        "SELECT 1 FROM expenses WHERE category_id = ? LIMIT 1",
                        (category_id,),
                    ).fetchone()
                    is None
                ):
                    connection.execute(
                        "DELETE FROM categories WHERE id = ?", (category_id,)
                    )

    def list_all(
        self,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        amount_from: Decimal | None = None,
        amount_to: Decimal | None = None,
        concept: str | None = None,
    ) -> list[Expense]:
        with self.connect() as connection:
            query = (
                "SELECT expenses.id, categories.name AS category, "
                "subcategories.name AS subcategory, "
                "expenses.description, expenses.amount, expenses.expense_date, "
                "expenses.import_job_id, expenses.import_item_id, expenses.generic, "
                "expenses.travel_id "
                "FROM expenses LEFT JOIN categories ON categories.id = expenses.category_id "
                "LEFT JOIN subcategories ON subcategories.id = expenses.subcategory_id"
            )
            where_sql, params = build_where_conditions(
                categories,
                subcategories,
                date_from,
                date_to,
                amount_from,
                amount_to,
                concept,
            )
            if where_sql:
                query += " WHERE " + where_sql
            query += " ORDER BY expenses.expense_date DESC, expenses.id DESC"
            rows = connection.execute(query, params).fetchall()
        return [
            Expense(
                id=row["id"],
                category=row["category"],
                description=row["description"],
                amount=Decimal(row["amount"]) / 100,
                spent_on=date.fromisoformat(row["expense_date"]),
                subcategory=row["subcategory"],
                import_job_id=row["import_job_id"],
                import_item_id=row["import_item_id"],
                generic=bool(row["generic"]),
                travel_id=row["travel_id"],
            )
            for row in rows
        ]

    def get_expenses_for_month(self, year: int, month: int) -> list[Expense]:
        start, end = self._month_bounds(year, month)
        return self._get_expenses(
            "expenses.expense_date >= ? AND expenses.expense_date < ?", (start, end)
        )

    def get_expenses_for_month_and_category(
        self, year: int, month: int, category_id: int
    ) -> list[Expense]:
        start, end = self._month_bounds(year, month)
        return self._get_expenses(
            "expenses.expense_date >= ? AND expenses.expense_date < ? "
            "AND expenses.category_id = ?",
            (start, end, category_id),
        )

    def get_expenses_for_month_and_subcategory(
        self, year: int, month: int, subcategory_id: int
    ) -> list[Expense]:
        start, end = self._month_bounds(year, month)
        return self._get_expenses(
            "expenses.expense_date >= ? AND expenses.expense_date < ? "
            "AND expenses.subcategory_id = ?",
            (start, end, subcategory_id),
        )

    def get_expenses_for_week(self, year: int, week: int) -> list[Expense]:
        start, end = self._week_bounds(year, week)
        return self._get_expenses(
            "expenses.expense_date >= ? AND expenses.expense_date < ?", (start, end)
        )

    def get_expenses_for_week_and_category(
        self, year: int, week: int, category_id: int
    ) -> list[Expense]:
        start, end = self._week_bounds(year, week)
        return self._get_expenses(
            "expenses.expense_date >= ? AND expenses.expense_date < ? "
            "AND expenses.category_id = ?",
            (start, end, category_id),
        )

    def get_total_between_dates(
        self,
        start_date: date,
        end_date: date,
        exclude_investments: bool = False,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
    ) -> Decimal:
        if end_date < start_date:
            raise ValueError("La fecha final debe ser igual o posterior a la inicial.")
        with self.connect() as connection:
            query = (
                "SELECT COALESCE(SUM(expenses.amount), 0) AS total "
                "FROM expenses "
                "LEFT JOIN categories ON categories.id = expenses.category_id "
                "LEFT JOIN subcategories ON subcategories.id = expenses.subcategory_id "
                "WHERE expenses.expense_date BETWEEN ? AND ?"
            )
            params: tuple[object, ...] = (start_date.isoformat(), end_date.isoformat())
            conditions: list[str] = []
            if exclude_investments:
                conditions.append(
                    "(categories.name IS NULL OR categories.name <> 'Inversiones')"
                )
            filter_sql, filter_params = build_where_conditions(
                categories, subcategories
            )
            if filter_sql:
                conditions.append(filter_sql)
                params += filter_params
            if conditions:
                query += " AND " + " AND ".join(conditions)
            row = connection.execute(query, params).fetchone()
        return Decimal(row["total"]) / 100

    def get_breakdown_between_dates(
        self,
        start_date: date,
        end_date: date,
        exclude_investments: bool = False,
        categories: list[str] | None = None,
        subcategories: list[str] | None = None,
    ) -> list[ExpenseBreakdown]:
        if end_date < start_date:
            raise ValueError("La fecha final debe ser igual o posterior a la inicial.")
        with self.connect() as connection:
            query = """
                SELECT
                    strftime('%Y-%m', expenses.expense_date) AS month,
                    COALESCE(categories.name, 'Sin categoria') AS category,
                    COALESCE(subcategories.name, 'Sin subcategoria') AS subcategory,
                    SUM(expenses.amount) AS amount
                FROM expenses
                LEFT JOIN categories ON categories.id = expenses.category_id
                LEFT JOIN subcategories ON subcategories.id = expenses.subcategory_id
                WHERE expenses.expense_date BETWEEN ? AND ?
            """
            params: tuple[object, ...] = (start_date.isoformat(), end_date.isoformat())
            conditions: list[str] = []
            if exclude_investments:
                conditions.append(
                    "(categories.name IS NULL OR categories.name <> 'Inversiones')"
                )
            filter_sql, filter_params = build_where_conditions(
                categories, subcategories
            )
            if filter_sql:
                conditions.append(filter_sql)
                params += filter_params
            if conditions:
                query += " AND " + " AND ".join(conditions)
            query += (
                " GROUP BY month, category, subcategory "
                "ORDER BY month, category COLLATE NOCASE, subcategory COLLATE NOCASE"
            )
            rows = connection.execute(query, params).fetchall()
        return [
            ExpenseBreakdown(
                month=row["month"],
                category=row["category"],
                subcategory=row["subcategory"],
                amount=Decimal(row["amount"]) / 100,
            )
            for row in rows
        ]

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
        if end_date < start_date:
            raise ValueError("La fecha final debe ser igual o posterior a la inicial.")
        if period_unit == "month":
            period_expression = "strftime('%Y-%m', expenses.expense_date)"
        elif period_unit == "week":
            period_expression = (
                "date(expenses.expense_date, '-' || "
                "((CAST(strftime('%w', expenses.expense_date) AS INTEGER) + 6) % 7) "
                "|| ' days')"
            )
        else:
            raise ValueError("El periodo debe ser 'month' o 'week'.")

        category_expression = "COALESCE(categories.name, 'Sin categoria')"
        category_select = f", {category_expression} AS category" if by_category else ""
        category_group = ", category" if by_category else ""
        category_join = (
            "LEFT JOIN categories ON categories.id = expenses.category_id "
            if by_category or exclude_investments or categories or subcategories
            else ""
        )
        subcategory_join = (
            "LEFT JOIN subcategories ON subcategories.id = expenses.subcategory_id "
            if subcategories
            else ""
        )
        category_order = ", category COLLATE NOCASE" if by_category else ""
        query = (
            f"SELECT {period_expression} AS period{category_select}, "
            "SUM(expenses.amount) AS amount "
            "FROM expenses "
            f"{category_join}"
            f"{subcategory_join}"
            "WHERE expenses.expense_date BETWEEN ? AND ? "
        )
        params: tuple[object, ...] = (start_date.isoformat(), end_date.isoformat())
        conditions: list[str] = []
        if exclude_investments:
            conditions.append(
                "(categories.name IS NULL OR categories.name <> 'Inversiones')"
            )
        filter_sql, filter_params = build_where_conditions(
            categories, subcategories
        )
        if filter_sql:
            conditions.append(filter_sql)
            params += filter_params
        if conditions:
            query += " AND " + " AND ".join(conditions)
        query += f"GROUP BY period{category_group} "
        query += f"ORDER BY period{category_order}"
        with self.connect() as connection:
            rows = connection.execute(
                query, params
            ).fetchall()
        return [
            ChartData(
                period=row["period"],
                category=row["category"] if by_category else None,
                amount=Decimal(row["amount"]) / 100,
            )
            for row in rows
        ]

    def _get_expenses(self, where_clause: str, parameters: tuple[object, ...]) -> list[Expense]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT expenses.id, COALESCE(categories.name, 'Sin categoria') AS category, "
                "COALESCE(subcategories.name, 'Sin subcategoria') AS subcategory, "
                "expenses.description, expenses.amount, expenses.expense_date, "
                "expenses.import_job_id, expenses.import_item_id, expenses.generic, "
                "expenses.travel_id "
                "FROM expenses "
                "LEFT JOIN categories ON categories.id = expenses.category_id "
                "LEFT JOIN subcategories ON subcategories.id = expenses.subcategory_id "
                f"WHERE {where_clause} "
                "ORDER BY expenses.expense_date DESC, expenses.id DESC",
                parameters,
            ).fetchall()
        return [
            Expense(
                id=row["id"],
                category=row["category"],
                description=row["description"],
                amount=Decimal(row["amount"]) / 100,
                spent_on=date.fromisoformat(row["expense_date"]),
                subcategory=row["subcategory"],
                import_job_id=row["import_job_id"],
                import_item_id=row["import_item_id"],
                generic=bool(row["generic"]),
                travel_id=row["travel_id"],
            )
            for row in rows
        ]

    @staticmethod
    def _month_bounds(year: int, month: int) -> tuple[str, str]:
        start = date(year, month, 1)
        if month == 12:
            end = date(year + 1, 1, 1)
        else:
            end = date(year, month + 1, 1)
        return start.isoformat(), end.isoformat()

    @staticmethod
    def _week_bounds(year: int, week: int) -> tuple[str, str]:
        start = date.fromisocalendar(year, week, 1)
        end = start + timedelta(days=7)
        return start.isoformat(), end.isoformat()