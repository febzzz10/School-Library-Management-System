# School Library Management System — Audit Fix Report

**Date:** 2026-11-25
**Companion report:** `docs/audit-report-2026-11-25.md`
**Scope:** All 16 findings from the audit, applied to the working tree.
**Assumed load:** one librarian, ~10,000 books/students and ~50,000 issue rows.

## Result

| # | Finding | Status |
|---|---------|--------|
| 1 | Pre-versioning DB breaks on upgrade | Fixed |
| 2 | Real database bundled into installer | Fixed |
| 3 | Large lists freeze the UI | Fixed |
| 4 | Migrations swallow every error | Fixed |
| 5 | Student IDs are case-sensitive | Fixed |
| 6 | Startup error dialog crashes when DB fails | Fixed |
| 7 | Book form cannot set Status | Fixed |
| 8 | Books export blocks the UI | Fixed |
| 9 | Report dates default to today | Fixed |
| 10 | Excel book import drops Price and Stock no | Fixed |
| 11 | Dead code | Fixed |
| 12 | LIKE wildcards in search are not escaped | Fixed |
| 13 | Reports page never refreshes | Fixed |
| 14 | Return row "Return" button only selects the row | Fixed |
| 15 | Confirmation dialog defaults to Confirm | Fixed |
| 16 | Installer version is stale | Fixed |

**Tests:** baseline `200 passed, 23 deselected`; final `215 passed, 23 deselected`
plus `23 passed` for the slow marker — **238 tests passing**.
**UI timing at 10,000 rows (offscreen):** Books `0.214 s`, Students `0.458 s`
(previously `4.33 s` and `14.99 s`).

---

## Details

### 1. Existing (pre-versioning) databases break on upgrade
- **Fix:** `initialize_database` now decides "fresh" from `sqlite_master` (does a
  `books` table exist?), not from `user_version == 0`. A DB with data at
  version 0 is stamped to v1 and runs the normal migration chain. The version is
  only advanced after the migrations succeed. Fresh DBs create
  `idx_books_book_key` directly.
- **Files:** `app/database.py`.
- **Verified:** `tests/test_database.py::TestMigrationPaths::test_v0_db_with_data_upgrades_instead_of_being_stamped_current`
  (data preserved, `book_key`/`price`/`stock_no` present, version 5) and
  `test_fresh_db_starts_directly_at_v5` (index present).

### 2. A real database is bundled into the installer
- **Fix:** Removed `database/library.db` from both PyInstaller specs and the
  one-file command in `BUILD.md`. Removed the now-dead `_maybe_copy_bundled_db`
  helper and its `shutil`/`sys` imports. The app creates an empty schema on
  first run.
- **Files:** `school_library_management.spec`,
  `school_library_management_onefile.spec`, `BUILD.md`, `app/database.py`.
- **Verified:** no `library.db` reference remains in the specs or `BUILD.md`.
  The local dev DB was kept for development but is no longer packaged.

### 3. Large lists freeze the UI
- **Fix:** Added `config.MAX_TABLE_ROWS = 500`. Books, Students and Return
  pages now debounce search by 250 ms and render at most 500 rows, showing
  `"Showing first 500 of N ... Refine your search."` when truncated. Reports
  render the same cap (export still uses the full result set). Each cap has a
  `shortcut:` comment explaining when to replace it.
- **Files:** `app/config.py`, `ui/books_page.py`, `ui/students_page.py`,
  `ui/return_book_page.py`, `ui/reports_page.py`.
- **Verified:** offscreen run at 10,000 books/students — Books `0.214 s`,
  Students `0.458 s`, row count exactly 500, status text correct; reports
  `"Showing first 500 of 10000"`; `refresh()` after adding a book updates it to
  `"Showing first 500 of 10001"`.

### 4. Migrations swallow every error
- **Fix:** `_migrate_v3_to_v4` and `_migrate_v4_to_v5` check
  `PRAGMA table_info(books)` for the column and only add it when missing. Real
  errors now propagate instead of being logged as "already exists".
- **Files:** `app/database.py`.
- **Verified:** all migration-path tests pass (v1, v2, v3, v0, failure rollback).

### 5. Student IDs are case-sensitive
- **Fix:** `add_student`, `update_student` and `import_students_batch` uppercase
  codes on write; `_code_exists` compares with `UPPER(student_code)`; the
  import lookup map is keyed by uppercase code.
- **Files:** `services/student_service.py`.
- **Verified:** `tests/test_student_service.py` — uppercase on add, duplicate
  detection on add/update, case-insensitive import match.

### 6. Startup error dialog crashes when the DB fails
- **Fix:** `QApplication` is created before `database.initialize_database()`, so
  `show_error(None, ...)` has a live application object.
- **Files:** `main.py`.
- **Verified:** forced-failure smoke run of `main.py` exits with code 1,
  `QApplication.instance()` is non-null when the error dialog is invoked, and
  the dialog text contains the failure.

### 7. Book form cannot set Status
- **Fix:** `add_book` honours a valid `status` (default `ACTIVE`, invalid values
  normalised); `update_book` normalises status; `BookFormDialog` has a Status
  combo that loads the current value and is included in `_save`.
- **Files:** `services/book_service.py`, `ui/books_page.py`.
- **Verified:** `tests/test_book_service.py` — add with `INACTIVE`, invalid
  status falls back to `ACTIVE`, update changes status.

### 8. Books export blocks the UI
- **Fix:** `BooksPage._export_excel` fetches the rows synchronously (so service
  errors can be shown immediately) and then calls `run_worker` with
  `excel_service.export_books`, matching the Students page.
- **Files:** `ui/books_page.py`.
- **Verified:** code path inspection; worker helper is already exercised by the
  Students page and its tests.

### 9. Report dates default to today
- **Fix:** From defaults to `2000-01-01`; To defaults to today.
- **Files:** `ui/reports_page.py`.
- **Verified:** offscreen assertion of both defaults.

### 10. Excel book import drops Price and Stock no
- **Fix:** `import_books` detects optional `Price` and `Stock no` columns and
  forwards them with `has_price`/`has_stock` flags. `import_books_batch`
  validates price, keeps existing values when a column is absent, clears stock
  when the cell is blank, skips only when quantity + price + stock are
  unchanged, and writes both fields on insert and update.
- **Files:** `services/excel_service.py`, `services/book_service.py`.
- **Verified:** 5 tests in `tests/test_excel_service.py` — imported, updated,
  absent column keeps values, invalid price is an error, blank stock clears.

### 11. Dead code
- **Fix:** Deleted `book_service.import_book`, `utils.add_days`,
  `utils.get_setting_int`, `backup_service.list_backups`,
  `LogoLabel.set_size`, `config.BUILD_DATE` and `config.ISSUE_STATUS_*`.
  Removed unused imports (`QApplication`/`QColor` in `ui/theme.py`,
  `QApplication` in `ui/main_window.py`, `traceback` in `ui/workers.py`,
  `time` in `services/excel_service.py`, `Qt` in `ui/settings_page.py` and
  `ui/reports_page.py`). Removed the tests that only kept dead code alive and
  rewrote the `import_book` tests to use `import_books_batch`.
- **Files:** `services/book_service.py`, `app/utils.py`,
  `services/backup_service.py`, `ui/theme.py`, `app/config.py`, plus the
  import clean-ups above.
- **Verified:** repo-wide search finds no references outside the audit report;
  full suite passes.

### 12. LIKE wildcards in search are not escaped
- **Fix:** Added `utils.like_pattern()` (escapes `\`, `%`, `_`). Every LIKE
  clause in `book_service`, `student_service`, `issue_service` and
  `report_service` now uses `ESCAPE '\'`.
- **Files:** `app/utils.py`, `services/book_service.py`,
  `services/student_service.py`, `services/issue_service.py`,
  `services/report_service.py`.
- **Verified:** new tests in `tests/test_utils.py` and the service test suites
  cover `%`/`_` searches; full suite passes.

### 13. Reports page never refreshes
- **Fix:** Added `ReportsPage.refresh()`: it re-runs the student search for
  student history, otherwise regenerates the currently displayed report.
  `MainWindow.refresh_all()` already calls `refresh()` on every page, so reports
  now update after add/edit/issue/return.
- **Files:** `ui/reports_page.py`.
- **Verified:** offscreen run — generate "All Books", add a book, call
  `refresh()`, row count and status update to the new total.

### 14. Return row "Return" button only selects the row
- **Fix:** The per-row button now calls `_return_record(rec)`, which selects the
  record and performs the return immediately. The detail-panel "Return Book"
  button is unchanged.
- **Files:** `ui/return_book_page.py`.
- **Verified:** offscreen run — create an issue, click the row button, assert the
  issue status becomes `RETURNED`.

### 15. Confirmation dialog defaults to Confirm
- **Fix:** `theme.confirm` sets Cancel as both the default and escape button.
- **Files:** `ui/theme.py`.
- **Verified:** offscreen construction with `QMessageBox.exec` stubbed — the
  default button text is `Cancel` and it is the escape button.

### 16. Installer version is stale
- **Fix:** `installer.iss` bumped to `1.0.1`; `BUILD.md` installer filename
  updated to `SchoolLibraryManagement_Setup_1.0.1.exe`; the data-path comment
  now matches the actual `%LOCALAPPDATA%\School Library Management System`.
- **Files:** `installer.iss`, `BUILD.md`.
- **Verified:** search finds no `1.0.0` in the installer or build guide.

---

## Verification performed

1. `.\venv\Scripts\python.exe -m pytest -m "not slow" -q`
   → **215 passed, 23 deselected** (44.39 s).
2. `.\venv\Scripts\python.exe -m pytest -m "slow" -q`
   → **23 passed, 215 deselected** (19.51 s).
3. Offscreen UI script against a temporary 10,000-book / 10,000-student
   database:
   - Books refresh `0.214 s`, Students refresh `0.458 s` (500 rows each).
   - Truncation messages correct on Books, Students and Reports.
   - Reports date defaults correct; `refresh()` reflects new data.
   - Row "Return" click actually returns the issue.
   - `theme.confirm` default/escape button is Cancel.
4. Forced startup failure of `main.py`: exits 1, `QApplication` exists, error
   dialog invoked with the DB error.
5. Import check of every app/service/UI module and `main.py` succeeds.

## Not verified / remaining notes

- **Installer and EXE were not built** in this environment. The spec and version
  changes were verified statically (no bundled DB, version `1.0.1`). Run the
  normal build once on the target machine before shipping.
- **The real GUI was not visually inspected.** UI behavior (caps, refresh,
  row return, confirm default) was exercised offscreen; check layout once on a
  normal desktop.
- **Reports generation** still builds the full result list in memory; only the
  table rendering is capped. Exports run in a worker and use the full list.
- The local `database/library.db` remains for development; it is no longer part
  of the packaged application.
