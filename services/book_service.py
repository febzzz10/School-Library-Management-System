"""Book business logic: add, edit, delete, search, quantity helpers."""

from app import config, database, utils, validators
from services import ServiceError


def get_books(search: str = "", status: str = None, availability: str = None):
    """Return books matching the given search text and filters.

    - ``search`` matches title/author/category (case-insensitive).
    - ``status`` filters ACTIVE/INACTIVE (None = all).
    - ``availability`` may be 'available' or 'issued' (issued = some copies out).
    """
    clauses = []
    params = []

    if search and search.strip():
        like = utils.like_pattern(search)
        clauses.append(
            "(title LIKE ? ESCAPE '\\' OR author LIKE ? ESCAPE '\\' "
            "OR category LIKE ? ESCAPE '\\')"
        )
        params.extend([like, like, like])

    if status in (config.STATUS_ACTIVE, config.STATUS_INACTIVE):
        clauses.append("status = ?")
        params.append(status)

    if availability == "available":
        clauses.append("available_quantity > 0")
    elif availability == "issued":
        clauses.append("available_quantity < total_quantity")

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    query = f"SELECT * FROM books {where} ORDER BY title ASC"
    try:
        rows = database.fetch_all(query, tuple(params))
    except database.DatabaseError as exc:
        raise ServiceError("Unable to load books.") from exc
    return [dict(r) for r in rows]


def get_book(book_id: int):
    """Return a single book as a dict, or None."""
    try:
        row = database.fetch_one("SELECT * FROM books WHERE id = ?", (book_id,))
    except database.DatabaseError as exc:
        raise ServiceError("Unable to load book.") from exc
    return utils.row_to_dict(row)


def get_active_available_books(search: str = ""):
    """Active books that currently have at least one available copy."""
    like = utils.like_pattern(search) if search else "%"
    query = (
        "SELECT * FROM books WHERE status = 'ACTIVE' AND available_quantity > 0 "
        "AND (title LIKE ? ESCAPE '\\' OR author LIKE ? ESCAPE '\\' "
        "OR category LIKE ? ESCAPE '\\') ORDER BY title ASC"
    )
    try:
        rows = database.fetch_all(query, (like, like, like))
    except database.DatabaseError as exc:
        raise ServiceError("Unable to load available books.") from exc
    return [dict(r) for r in rows]


def add_book(data: dict) -> int:
    """Validate and insert a new book. Returns the new book id.

    ``available_quantity`` defaults to ``total_quantity`` when not supplied.
    Duplicate detection uses the normalized composite key.
    """
    title = (data.get("title") or "").strip()
    total_raw = data.get("total_quantity")
    available_raw = data.get("available_quantity")
    price_raw = data.get("price")

    result = validators.validate_book_form(title, total_raw, available_raw, price_raw)
    if not result:
        raise ServiceError(result.message)

    total = int(str(total_raw).strip())
    if available_raw is None or str(available_raw).strip() == "":
        available = total
    else:
        available = int(str(available_raw).strip())

    price = _parse_price(price_raw)

    existing = find_by_normalized_key(
        title, data.get("author"), data.get("category")
    )
    if existing:
        raise ServiceError(
            "A book with this title, author, and category already exists."
        )

    book_key = _compute_book_key(title, data.get("author"), data.get("category"))
    status = data.get("status")
    if status not in (config.STATUS_ACTIVE, config.STATUS_INACTIVE):
        status = config.STATUS_ACTIVE
    now = utils.now_timestamp()
    try:
        book_id = database.execute(
            "INSERT INTO books (title, author, category, book_key, "
            "total_quantity, available_quantity, price, stock_no, status, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                title,
                (data.get("author") or "").strip() or None,
                (data.get("category") or "").strip() or None,
                book_key,
                total,
                available,
                price,
                (data.get("stock_no") or "").strip() or None,
                status,
                now,
                now,
            ),
        )
    except database.DatabaseError as exc:
        raise ServiceError(_friendly_db_error(exc)) from exc

    utils.log_activity("BOOK_ADDED", f"Book added: {title}")
    return book_id


def update_book(book_id: int, data: dict) -> None:
    """Validate and update an existing book.

    Total quantity cannot drop below the number of copies currently issued.
    Available quantity is adjusted so ``total - available == issued`` stays true.
    """
    book = get_book(book_id)
    if book is None:
        raise ServiceError("Book not found.")

    title = (data.get("title") or "").strip()
    total_raw = data.get("total_quantity")
    price_raw = data.get("price")
    result = validators.validate_book_form(title, total_raw, price=price_raw)
    if not result:
        raise ServiceError(result.message)
    new_total = int(str(total_raw).strip())

    price = _parse_price(price_raw) if price_raw is not None else book.get("price", 0.0)

    issued = get_issued_count(book_id)
    if new_total < issued:
        raise ServiceError(
            f"Total quantity cannot be less than currently issued copies ({issued})."
        )

    # Keep issued count constant: available = total - issued.
    new_available = new_total - issued

    author = (data.get("author") or "").strip() or None
    category = (data.get("category") or "").strip() or None
    book_key = _compute_book_key(title, author, category)

    # Absent key = keep current value; present (possibly empty) = set/clear it.
    if "stock_no" in data:
        stock_no = (data.get("stock_no") or "").strip() or None
    else:
        stock_no = book.get("stock_no")

    status = data.get("status")
    if status not in (config.STATUS_ACTIVE, config.STATUS_INACTIVE):
        status = book["status"]

    try:
        database.execute(
            "UPDATE books SET title = ?, author = ?, category = ?, "
            "book_key = ?, total_quantity = ?, "
            "available_quantity = ?, price = ?, stock_no = ?, status = ?, updated_at = ? WHERE id = ?",
            (
                title,
                author,
                category,
                book_key,
                new_total,
                new_available,
                price,
                stock_no,
                status,
                utils.now_timestamp(),
                book_id,
            ),
        )
    except database.DatabaseError as exc:
        raise ServiceError(_friendly_db_error(exc)) from exc

    utils.log_activity("BOOK_UPDATED", f"Book updated: {title}")


def delete_book(book_id: int) -> None:
    """Permanently delete a book and all its issue/return history.

    Refused if any copies of the book are currently issued.
    All operations run inside a single transaction.
    """
    book = get_book(book_id)
    if book is None:
        raise ServiceError("Book not found.")
    if get_issued_count(book_id) > 0:
        raise ServiceError(
            "This book cannot be deleted because one or more copies are "
            "currently issued. Return all copies before deleting the book."
        )
    try:
        with database.transaction() as conn:
            conn.execute(
                "DELETE FROM book_issues WHERE book_id = ?", (book_id,)
            )
            conn.execute(
                "DELETE FROM books WHERE id = ?", (book_id,)
            )
    except database.DatabaseError as exc:
        raise ServiceError(_friendly_db_error(exc)) from exc

    utils.log_activity(
        "BOOK_DELETED",
        f"Book deleted: {book['title']} (id={book_id})",
    )


def get_issued_count(book_id: int) -> int:
    """How many copies of this book are currently issued out."""
    try:
        val = database.fetch_value(
            "SELECT COUNT(*) FROM book_issues WHERE book_id = ? AND status = 'ISSUED'",
            (book_id,),
            default=0,
        )
    except database.DatabaseError as exc:
        raise ServiceError("Unable to load issued count.") from exc
    return int(val)


# ---------------------------------------------------------------------------
# Duplicate-aware import (used by Excel import)
# ---------------------------------------------------------------------------

def find_by_normalized_key(title: str, author: str = None,
                           category: str = None) -> dict | None:
    """Return an existing book matching the normalized composite key, or None."""
    key = _compute_book_key(title, author, category)
    if not key:
        return None
    try:
        row = database.fetch_one(
            "SELECT * FROM books WHERE book_key = ?", (key,)
        )
    except database.DatabaseError as exc:
        raise ServiceError("Unable to look up existing book.") from exc
    return dict(row) if row else None


def import_books_batch(books: list[dict]) -> dict:
    """Import many books in a single transaction.

    Each dict needs ``title`` and ``total_quantity``; ``author``/``category``
    are optional and ``row`` is only used for result messages. Returns counts
    plus ``results`` as ``(row, kind, reason)`` tuples where kind is one of
    ``imported``, ``updated``, ``skipped`` or ``error``.
    """
    imported = updated = skipped = errors = 0
    results = []

    try:
        existing = {
            r["book_key"]: dict(r)
            for r in database.fetch_all("SELECT * FROM books")
            if r["book_key"]
        }
    except database.DatabaseError as exc:
        raise ServiceError("Unable to load existing books.") from exc

    now = utils.now_timestamp()
    try:
        with database.transaction() as conn:
            for data in books:
                row_number = data.get("row")
                title = (data.get("title") or "").strip()
                if not title:
                    skipped += 1
                    results.append((row_number, "skipped", "Missing book title."))
                    continue
                author = (data.get("author") or "").strip() or None
                category = (data.get("category") or "").strip() or None
                try:
                    total = int(str(data.get("total_quantity")).strip())
                except (ValueError, TypeError):
                    errors += 1
                    results.append((row_number, "error",
                                    "Total quantity is not a valid number."))
                    continue
                if total < 0:
                    errors += 1
                    results.append((row_number, "error",
                                    "Total quantity cannot be negative."))
                    continue

                key = _compute_book_key(title, author, category)
                existing_book = existing.get(key)

                has_price = bool(data.get("has_price"))
                has_price_value = has_price and str(
                    data.get("price") or ""
                ).strip() != ""
                price = 0.0
                if has_price_value:
                    price_check = validators.validate_price(data.get("price"))
                    if not price_check:
                        errors += 1
                        results.append((row_number, "error", price_check.message))
                        continue
                    price = _parse_price(data.get("price"))

                has_stock = bool(data.get("has_stock"))
                stock_no = (data.get("stock_no") or "").strip() or None

                if existing_book:
                    if not has_price_value:
                        price = existing_book.get("price", 0.0)
                    if not has_stock:
                        stock_no = existing_book.get("stock_no")

                    issued = conn.execute(
                        "SELECT COUNT(*) FROM book_issues WHERE book_id = ? "
                        "AND status = 'ISSUED'",
                        (existing_book["id"],),
                    ).fetchone()[0]
                    if total < issued:
                        errors += 1
                        results.append((row_number, "error",
                                        f"Total quantity cannot be reduced below "
                                        f"the {issued} currently issued copies."))
                        continue
                    if (existing_book["total_quantity"] == total
                            and float(existing_book.get("price", 0.0)) == price
                            and (existing_book.get("stock_no") or None) == stock_no):
                        skipped += 1
                        results.append((row_number, "skipped",
                                        "Book already exists and no values changed."))
                        continue
                    conn.execute(
                        "UPDATE books SET title = ?, author = ?, category = ?, "
                        "total_quantity = ?, available_quantity = ?, book_key = ?, "
                        "price = ?, stock_no = ?, updated_at = ? WHERE id = ?",
                        (title, author, category, total, total - issued,
                         key, price, stock_no, now, existing_book["id"]),
                    )
                    existing_book["total_quantity"] = total
                    existing_book["price"] = price
                    existing_book["stock_no"] = stock_no
                    updated += 1
                    results.append((row_number, "updated",
                                    "Existing book quantity/content changed."))
                else:
                    cursor = conn.execute(
                        "INSERT INTO books (title, author, category, book_key, "
                        "total_quantity, available_quantity, price, stock_no, "
                        "status, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (title, author, category, key, total, total,
                         price, stock_no, config.STATUS_ACTIVE, now, now),
                    )
                    existing[key] = {
                        "id": cursor.lastrowid,
                        "total_quantity": total,
                        "price": price,
                        "stock_no": stock_no,
                    }
                    imported += 1
                    results.append((row_number, "imported", ""))
    except database.DatabaseError as exc:
        raise ServiceError("Error during batch book import.") from exc

    return {
        "imported": imported,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _compute_book_key(title: str, author: str = None,
                      category: str = None) -> str:
    """Build the normalized unique key for a book."""
    parts = [
        utils.normalize_key(title or ""),
        utils.normalize_key(author or ""),
        utils.normalize_key(category or ""),
    ]
    return "|".join(parts)
def _parse_price(value) -> float:
    if value is None or str(value).strip() == "":
        return 0.0
    try:
        return round(float(str(value).strip()), 2)
    except (ValueError, TypeError):
        return 0.0


def _friendly_db_error(exc: Exception) -> str:
    text = str(exc).lower()
    if "unique" in text:
        return "A book with this title, author, and category already exists."
    if "check" in text:
        return "Invalid quantity values. Please check the numbers entered."
    return "Unable to save the book. Please try again."
