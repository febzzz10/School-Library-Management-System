# School Library Management System — Full Code Audit

**Date:** 2026-11-25
**Scope:** Current working tree (not just the last commit) — `app/`, `services/`, `ui/`, `tests/`, build specs, installer, bundled data.
**Assumed load:** one librarian, up to ~10,000 books/students and ~50,000 issue rows (the scale the repo's own tests use).
**Baseline:** `pytest -m "not slow"` → **200 passed, 23 deselected**.

This report lists issues only. Fixes are tracked in `docs/fix-report-2026-11-25.md`.

---

## Must fix

### 1. Existing (pre-versioning) databases break on upgrade
- **What this is:** A database created before `user_version` was introduced has data but `user_version = 0`. The code treats `0` as "fresh", stamps it as the current version, and never runs the migrations that add `book_key`, `price`, and `stock_no`.
- **Problem:** On the next launch the app reports success but every book lookup fails with `no such column: book_key`. The user's real data is effectively unusable.
- **Reproduced:** v0 DB → `DatabaseError: Could not initialize database: no such column: book_key`; DB stamped `user_version=5` with old columns; second launch "succeeds" but `add_book` fails.
- **Fix:** Detect freshness by whether the `books` table exists, not by `user_version`. Treat an existing table at version 0 as v1 and run migrations. Stamp the version only after success.
- **If we skip it:** Any school upgrading from an older build loses access to its library data.

### 2. A real database is bundled into the installer
- **What this is:** Both PyInstaller specs ship `database/library.db`, which on this machine contains 33 books, 31 students, 19 issues and 83 logs — including real-looking student names.
- **Problem:** On a fresh packaged install the app copies that database into `%LOCALAPPDATA%`, so a new school starts with someone else's records. It also leaks personal data in the installer.
- **Fix:** Remove `database/library.db` from both specs and from the manual one-file command in `BUILD.md`. The app already creates an empty schema on first run.
- **If we skip it:** Every install starts with foreign/private data, and the installer leaks PII.

### 3. Large lists freeze the UI
- **What this is:** Books, Students and Return pages build one widget set per row on every keystroke, with no debounce.
- **Measured (offscreen):** Books `_populate` 4.33 s and Students `_populate` 14.99 s at 10,000 rows; Return is similar.
- **Problem:** Typing in search locks the window for seconds; the app looks hung.
- **Fix:** Debounce search (250 ms) and cap the rows rendered per screen (500) with a clear "showing first N of M" message.
- **If we skip it:** The app is unusable at the data volume its own tests target.

---

## Should fix

### 4. Migrations swallow every error
- **What this is:** `_migrate_v3_to_v4` / `_migrate_v4_to_v5` wrap `ALTER TABLE` in `except Exception` and log "already exists" for any failure.
- **Problem:** A real failure (disk, lock, corruption) is hidden and the schema version still advances.
- **Fix:** Check `PRAGMA table_info(books)` for the column; add it only when missing. Let real errors propagate.

### 5. Student IDs are case-sensitive
- **What this is:** `STU001` and `stu001` are treated as different students in add/update/import.
- **Problem:** Duplicate student records; issue history splits across two rows.
- **Fix:** Normalize codes to uppercase on write and compare case-insensitively (`UPPER(student_code)`), including import lookups.
- **If we skip it:** Duplicate students and split history.

### 6. Startup error dialog crashes when the DB fails
- **What this is:** `main.py` initialises the database before creating `QApplication`, then calls `show_error(None, ...)`.
- **Problem:** Without a `QApplication`, the dialog aborts the process (`0xC0000409`) instead of showing the error.
- **Fix:** Create `QApplication` before database initialisation.

### 7. Book form cannot set Status
- **What this is:** `BookFormDialog` has no Status field; `add_book` always writes `ACTIVE` even if data contains `INACTIVE`.
- **Problem:** Inactive books can only be created by editing the database; the "Inactive" filter is mostly useless.
- **Fix:** Add a Status combo to the form and honour `data["status"]` in `add_book` (validated to ACTIVE/INACTIVE).

### 8. Books export blocks the UI
- **What this is:** `BooksPage._export_excel` calls `excel_service.export_books` synchronously.
- **Problem:** Exporting thousands of books freezes the window, while Students already uses a worker.
- **Fix:** Use the existing `run_worker` helper for books too.

### 9. Report dates default to today
- **What this is:** Reports open with From = To = today, and always pass both dates.
- **Problem:** "Issued Books" and "Date-wise" reports look empty on first use; users think data is missing.
- **Fix:** Default From to a broad start (2000-01-01) and To to today.

### 10. Excel book import drops Price and Stock no
- **What this is:** `import_books` reads only title/author/category/quantity; `import_books_batch` writes price 0 and stock_no NULL.
- **Problem:** Round-tripping an export loses price and stock number.
- **Fix:** Read optional Price / Stock no columns and apply them on insert and update (keep existing values when the column is absent).

### 11. Dead code
- **What this is:** `book_service.import_book`, `utils.add_days`, `utils.get_setting_int`, `backup_service.list_backups`, `LogoLabel.set_size`, `config.BUILD_DATE`, `config.ISSUE_STATUS_*`, plus unused imports.
- **Problem:** More surface to read, test and break; some is only kept alive by tests.
- **Fix:** Delete them and their tests; remove unused imports.

### 12. LIKE wildcards in search are not escaped
- **What this is:** User search text is dropped straight into `%...%` LIKE patterns.
- **Problem:** Searching `%` or `_` matches everything (or the wrong rows).
- **Fix:** Escape `\`, `%`, `_` and use `ESCAPE '\'`.

---

## Nice to have

### 13. Reports page never refreshes
- **What this is:** `ReportsPage` has no `refresh()`; `refresh_all()` skips it.
- **Problem:** After issuing/returning, an open report shows stale rows until "Generate" is pressed.
- **Fix:** Add `refresh()` that regenerates the current report (or student list) when data is already displayed.

### 14. Return row "Return" button only selects the row
- **What this is:** The per-row button calls `_select_and_return`, which only selects the row.
- **Problem:** Users click "Return" and nothing is returned.
- **Fix:** Make the row button perform the return for that record; keep the detail-panel button.

### 15. Confirmation dialog defaults to Confirm
- **What this is:** `theme.confirm` does not set a default button.
- **Problem:** Pressing Enter can confirm a destructive action.
- **Fix:** Make Cancel the default and escape button.

### 16. Installer version is stale
- **What this is:** `installer.iss` says `1.0.0`; `config.APP_VERSION` is `1.0.1`; `BUILD.md` names the 1.0.0 installer.
- **Problem:** Confusing builds; the wrong version is installed/displayed.
- **Fix:** Bump the installer to `1.0.1` and update `BUILD.md`.

---

## Verified as *not* bugs

- **Cell widgets and sorting:** In this PySide6 version, `setCellWidget` widgets move with `sortItems`. The action-button columns are safe.
- **Issue/return transactions:** Both are atomic and correctly adjust `available_quantity`.
- **Duplicate book merge:** v1→v2 uses `MAX(total_quantity)` (not SUM) and preserves history.
- **Student division normalization:** Already uppercased consistently.
