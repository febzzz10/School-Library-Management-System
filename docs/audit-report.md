# Codebase Audit Report

**Project:** School Library Management System
**Scope:** Whole repo (code, tests, schema, config)
**Date:** 2026-11-23
**Assumed load:** One librarian on one offline Windows PC, a few hundred to ~10,000 books/students and up to ~50,000 issue rows (the scale the tests already use).

## What this repo does

An offline desktop app (PySide6 + SQLite) for a school library. It manages books, students, issue/return, reports, Excel import/export, and database backup/restore.

Baseline at audit time: `194 passed, 22 deselected` (`pytest -m "not slow"`).

## Findings

### Must fix

#### 1. Editing a book leaves its duplicate key stale
- **What this is:** Each book stores a normalized `book_key` (`title|author|category`) used to block duplicates (`services/book_service.py:331`).
- **Problem:** `update_book` writes title/author/category but never recomputes `book_key` (`services/book_service.py:158-174`). Rename "Old Title" to "New Title", then add "New Title" — it is accepted (reproduced: two rows, keys `old title|a|c` and `new title|a|c`).
- **Fix:** Recompute `book_key` in the UPDATE and handle the unique-constraint error.
- **If we skip it:** Duplicate books build up and inventory reports drift.

#### 2. Migration v1→v2 can stop the app from starting
- **What this is:** On first launch the app merges duplicate book rows and moves their issue history to one canonical book (`app/database.py:187-219`).
- **Problem:** If the same student had both duplicate copies issued, both issue rows move to the same book and break the new unique index (`app/database.py:247`). Reproduced: `DatabaseError: UNIQUE constraint failed: book_issues.student_id, book_issues.book_id`.
- **Fix:** Detect conflicting active issues and flag that group for manual review instead of aborting.
- **If we skip it:** Affected users are locked out of the app after updating.

#### 3. Student issue-history report shows Status under "Remarks"
- **What this is:** `report_student_history` returns 6 columns but each row has 7 fields (`services/report_service.py:169-173`, `services/student_service.py:191-201`). Rendering/export match by position.
- **Problem:** Reproduced: the "Remarks" column contains `ISSUED` and the real remark is lost on screen and in Excel.
- **Fix:** Build row dicts with keys that match the columns.
- **If we skip it:** A report silently shows wrong data.

### Should fix

#### 4. Restore can corrupt the live database
- **What this is:** `restore_database` copies the backup over `library.db` (`services/backup_service.py:110-116`).
- **Problem:** The copy is not atomic; a half-finished copy leaves the live DB broken. A stale `library.db-wal`/`-shm` from a crash gets replayed onto the new file.
- **Fix:** Copy to a temp file then `os.replace`, and remove sidecar files first.

#### 5. You cannot clear a book's stock number
- **What this is:** Editing a book with an empty Stock no field.
- **Problem:** Empty becomes `None`, then falls back to the old value (`services/book_service.py:154-169`). Reproduced: `S1` stayed after clearing.
- **Fix:** Take the form value directly (empty → `None`).

#### 6. Backup/export folders are relative to the launch directory
- **What this is:** The seeded setting is `"backups"` and is passed straight to the services (`ui/main_window.py:298-299`).
- **Problem:** After saving settings without browsing, backups land in a `backups` folder relative to the exe's launch directory (possibly `Program Files`, read-only).
- **Fix:** Resolve relative paths against `config.DATA_DIR`.

#### 7. Book Excel import is one commit and one connection per row
- **What this is:** Books import row by row (`services/excel_service.py:138-194`); students use one batched transaction.
- **Problem:** Large book sheets do thousands of open/commit/close cycles and slow down badly. No batch performance test exists.
- **Fix:** Add a batched book import like `import_students_batch`.

#### 8. Correcting a book's author on import creates a new book
- **What this is:** The lookup key includes author and category.
- **Problem:** Importing "Book A / Author B" when "Book A / Author A" exists inserts a second book, but the docstring claims metadata changes are updated.
- **Fix:** Document the real behavior (author/category are part of identity).

#### 9. Overdue counts disagree near midnight
- **What this is:** Dashboard/overdue report use SQLite `date('now')` (UTC); pending list uses local `datetime.now()`.
- **Problem:** In timezones ahead of UTC the dashboard count and the tables disagree by one day for hours each night.
- **Fix:** Use the local `today_str()` as a bound parameter everywhere.

#### 10. Books/Students pages are heavy at scale
- **What this is:** Every row gets its own widget, and the books page calls `resizeColumnsToContents()` over all rows.
- **Problem:** At thousands of rows this re-measures every column on each search keystroke.
- **Fix:** Use fixed column widths instead of full re-measure.

### Nice to have

#### 11. Dead code
`student_service.import_student`, `theme.wait_cursor`, `book_service.stock_label`, `issue_service.has_active_issue` (tests only), and an unused `traceback` import in `main.py`.

#### 12. Duplicate copy of the project
`school-library-management/` is 16 stale tracked files (762 lines, identical `main.py`) next to the real root.

#### 13. Backup connections leak on error
`services/backup_service.py:43-53` has no `finally`; a failed backup leaves both SQLite connections open.

#### 14. Excel full backup overwrites itself
The filename is date-only (`services/excel_service.py:424-425`), so a second backup the same day replaces the first.

#### 15. Search treats `%` and `_` as wildcards
User-typed `%` matches everything in book/student/issue/report searches.

#### 16. Reports page never refreshes after data changes
`ReportsPage` has no `refresh`, so `refresh_all` skips it and it shows stale results until Generate is clicked.

## Fix status

| # | Finding | Status |
|---|---------|--------|
| 1 | Stale book_key | pending |
| 2 | Migration crash | pending |
| 3 | Student history misalignment | pending |
| 4 | Restore corruption | pending |
| 5 | stock_no cannot be cleared | pending |
| 6 | Relative paths | pending |
| 7 | Book import perf | pending |
| 8 | Import docstring | pending |
| 9 | UTC vs local overdue | pending |
| 10 | Page perf | pending |
| 11 | Dead code | pending |
| 12 | Nested duplicate folder | pending |
| 13 | Connection leak | pending |
| 14 | Same-day backup overwrite | pending |
| 15 | LIKE wildcards | pending |
| 16 | Reports refresh | pending |

## Verdict

Healthy tests, but fix #1 and #2 first — one silently grows duplicates, the other locks users out on upgrade.

## Not checked

UI was not run interactively; installer/build scripts and docs were not reviewed; 22 slow tests were deselected.
