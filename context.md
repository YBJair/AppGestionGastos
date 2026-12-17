# AppGestionGastos — Documentación del Proyecto

## Objetivo
Aplicación de escritorio para gestión de gastos de economía del hogar. Construida con PySide6 y SQLite. El usuario importa gastos (CSV/PDF), los clasifica y visualiza estadísticas.

---

## Estructura del proyecto

```
AppGestionGastos/
├── src/app_gestion_gastos/
│   ├── __init__.py
    ├── __main__.py          # Punto de entrada (main.py)
    │   ├── database.py      # Persistencia SQLite y lógica de clasificación
    │   ├── models.py        # Dataclasses: Expense, ImportClassification, etc.
    │   ├── database.py      # Persistencia SQLite y lógica de clasificación
    │   ├── services.py      # Casos de uso (ExpenseService)
    │   ├── ui.py            # Ventana principal (MainWindow) y vistas
    │   ├── breakdown_view.py
    │   ├── chart_view.py
    │   ├── import_views.py  # Vistas de importación (ImportJobsView, PendingImportItemsView, DuplicateImportItemsView)
    │   ├── travel_views.py  # Vista de viajes y diálogo de creación
    │   ├── breakdown_view.py
    │   ├── chart_view.py
    │   ├── csv_importer.py      # Importador CSV legado (formato antiguo)
    │   ├── csv_importer_tr.py   # Importador CSV TR (banco, formato bancario)
    │   └── bbva_importer.py     # Importador Excel BBVA
├── tests/
│   ├── test_*.py
├── README.md
├── pyproject.toml
└── .gitignore
```

---

## Funcionalidades implementadas

### 1. Importación de gastos
- **CSV legacy**: `csv_importer.py`. Formato `fecha;categoría;subcategoría;importe;nota` (delimitador `;`). Importa como `identical`/`accepted` directamente en gastos.
- **CSV TR**: `csv_importer_tr.py`. Formato bancario con columnas: `fecha,descripción,categoría,subcategoría,importe,mcc_code`. Solo importa gastos (amount < 0), ignora ingresos (amount > 0). Usa `abs(amount)`.
- **BBVA**: `bbva_importer.py`. Lee el XLSX generado por BBVA, busca las columnas `Fecha`, `Concepto`, `Movimiento` e `Importe`, importa solo movimientos negativos y usa `Concepto` como descripción (o `Movimiento` si está vacío o si el concepto es `Bizum`).
- **PDF**: `pdf_importer.py`. Importación de extractos PDF.

### 2. Clasificación automática de importaciones
Cada línea importada (`import_item`) se clasifica al importar:
- **`identical`**: Coincidencia exacta de `raw_description`, `amount` y `expense_date` con un gasto existente → se crea el gasto automáticamente con `'accepted'`.
- **`similar`**: Coincidencia fuzzy (≥90) con gastos existentes → se crea `import_item` en `pending` con categoría/subcategoría sugeridas. Aparece en pestaña "Similares".
- **`unknown`**: Sin coincidencia → `pending` sin categoría. Aparece en "Nuevas".
- **`duplicated`**: Ya existe un `import_item` con mismos `raw_description`, `amount` y `expense_date`. Se marca como duplicado y va a pestaña "Duplicados".
- **MCC**: Los `unknown` pendientes con `mcc_code` reciben la categoría/subcategoría del gasto aprobado más reciente con ese MCC, pero siguen pendientes y sin aprobación automática.

### 3. Vistas de importación
- **Importaciones**: Lista de jobs de importación (fichero, tipo, fecha, estado). Doble clic para ver líneas.
- **Similares**: Líneas pendientes con clasificación `similar`. Editable (alias, categoría, subcategoría).
- **Nuevas**: Líneas pendientes con clasificación `unknown`. Editable; el botón Borrar elimina líneas pendientes.
- **Persistencia de campos editables**: Descripción, Alias, importe, categoría, subcategoría, fecha y genérico se guardan al terminar cada edición (Enter o pérdida de foco), sin escribir en BD por cada letra. Al editar el Alias, si coincide con un gasto existente y las categorías están vacías, rellena y guarda categoría/subcategoría.
- **Duplicados**: Líneas marcadas como `duplicated`. Botón "Borrar" y "Borrar todo" con confirmación.

### 4. Gestión de gastos
- Vista "Gastos": tabla editable con columnas Fecha, Descripción, Importe, Categoría, Subcategoría, Genérico (editable), Seleccionar.
- Botones: Aplicar (guarda cambios), Borrar (borra seleccionados), Dividir.
- Vista "Nuevo gasto": formulario con autocompletado de descripción y sugerencia automática de categoría/subcategoría.
- Vista "Desglose": jerarquía Mes → Categoría → Subcategoría. Gráfico opcional.
- Vista "Gráfico": barras por período (año/mes/semana), opcional desglose por categoría.

### 5. Filtros
- Cada vista filtrable tiene filtros independientes de categoría/subcategoría con autocompletado; los filtros aplicados se muestran en cajas eliminables.
- Categoría/subcategoría, fecha, importe y concepto se aplican de forma independiente con su propio botón.
- Los filtros se acumulan (múltiples categorías como alternativas).
- Vistas Gastos, Similares, Nuevas y Duplicados permiten filtrar por rango inclusivo de importe.
- Las mismas vistas permiten filtrar por concepto: busca el texto solicitado en cualquier posición de la descripción, sin distinguir mayúsculas/minúsculas ni tildes.
- Los campos de importe empiezan vacíos; al introducir un mínimo, el máximo se completa con el mismo valor si estaba vacío.
- Vista Gastos también tiene filtro de fecha desde/hasta (inicial: 1 de enero a fecha actual).

### 6. División de gastos
- Ventana "Dividir gasto": permite dividir un gasto en varias líneas con mismo o diferente importe, fecha, categoría y subcategoría.
- Modo "por semanas/mes": distribuye importes y fechas automáticamente.
- Modo "por categoría": cada línea puede tener categoría/subcategoría diferente.
- Validación: suma de importes debe coincidir con el original (±0.01).
- Al aplicar: crea gastos individuales con descripción `original (X/Y)`.

### 7. Viajes
- La vista "Viajes", situada a la derecha de "Importaciones", lista viajes por fecha desde.
- "Crear viaje" permite indicar nombre y fechas, filtra los gastos disponibles por el rango y suma los seleccionados.
- Doble clic en un viaje permite editar sus datos y gastos asociados.
- Cada gasto puede pertenecer a un único viaje. Los ya asignados no aparecen como disponibles para otro.
- El total se mantiene sincronizado al añadir, modificar o eliminar gastos asociados.

---

## Decisiones de diseño

| Decisión | Razón |
|----------|-------|
| `import_item.status` puede ser `pending`, `accepted`, `rejected`, `duplicated` | Permite rastrear estado de importación sin crear gasto inmediatamente |
| `import_item.category_id`/`subcategory_id` pueden ser `NULL` | Las importaciones no tienen categoría hasta que el usuario las acepta o clasifica |
| Import CSV/TR no usa `category`/`subcategory` del CSV para clasificación automática | Evita aceptación automática incorrecta; la clasificación usa solo descripción, importe y fecha |
| `generic` bool en `expenses` y `import_items` | Marca gastos genéricos (ej. "AMAZON") para evitar aceptación automática incorrecta |
| `generic` propaga a import_items similares pendientes | Cuando se acepta un gasto genérico, las importaciones similares pendientes heredan el flag |
| `Expense` usa `__init__` personalizado (no `@dataclass`) | Permite `category: str | None = None` como primer argumento posicional manteniendo compatibilidad con código existente |
| Alias existente con categorías vacías | Al aceptar, reutiliza categoría/subcategoría del gasto más reciente con ese alias |

---

## Requisitos técnicos

- Python 3.11+
- PySide6
- rapidfuzz (para clasificación fuzzy)
- matplotlib (para gráficos)
- openpyxl (para leer XLSX BBVA)
- Base de datos SQLite en `~/.app_gestion_gastos/gastos.sqlite3`

---

## Tablas principales

| Tabla | Columnas principales |
|-------|---------------------|
| `expenses` | id, description, amount, expense_date, category_id, subcategory_id, source, generic, import_job_id, import_item_id, travel_id |
| `import_items` | id, import_job_id, raw_description, user_description, normalized_description, amount, expense_date, category_id, subcategory_id, classification, status, generic, mcc_code |
| `categories` | id, name |
| `subcategories` | id, category_id, name |
| `import_jobs` | id, source_type, filename, imported_at, status |
| `travels` | id, name, date_from, date_to, total |

---

## Notas de desarrollo

- **Para modelos de IA**: actualiza este contexto tras cambios relevantes de funcionalidad, arquitectura, esquema o decisiones. Edita de forma concisa: modifica secciones existentes, elimina información obsoleta o duplicada y conserva solo lo útil para tareas futuras.
- Las pruebas están en `tests/`. Algunas asumen comportamiento antiguo (auto-aceptación) y pueden necesitar ajuste.
- El proyecto usa `pyproject.toml` para dependencias y empaquetado.
- La base de datos se crea automáticamente en `~/.app_gestion_gastos/gastos.sqlite3`.
- Los imports CSV/PDF crean un `import_job` con estado `pending` hasta que todos sus items son aceptados o rechazados, momento en que pasa a `completed`.