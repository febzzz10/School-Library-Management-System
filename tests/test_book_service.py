"""Integration tests for services/book_service.py."""

import pytest

from app import config
from services import ServiceError, book_service


class TestBookService:
    def test_add_valid_book(self, fresh_db):
        bid = book_service.add_book({
            "title": "Mathematics", "author": "R.D. Sharma",
            "category": "Academic", "total_quantity": 5,
        })
        assert bid > 0
        book = book_service.get_book(bid)
        assert book["title"] == "Mathematics"
        assert book["total_quantity"] == 5
        assert book["available_quantity"] == 5
        assert book["status"] == config.STATUS_ACTIVE

    def test_add_book_sets_available_equal_total(self, fresh_db):
        bid = book_service.add_book({"title": "Science", "total_quantity": 10})
        book = book_service.get_book(bid)
        assert book["available_quantity"] == 10

    def test_add_book_without_title_raises(self, fresh_db):
        with pytest.raises(ServiceError, match="title"):
            book_service.add_book({"title": "", "total_quantity": 5})

    def test_add_book_with_negative_quantity_raises(self, fresh_db):
        with pytest.raises(ServiceError):
            book_service.add_book({"title": "Test", "total_quantity": -1})

    def test_add_book_can_be_inactive(self, fresh_db):
        bid = book_service.add_book({
            "title": "Retired", "total_quantity": 1,
            "status": config.STATUS_INACTIVE,
        })
        assert book_service.get_book(bid)["status"] == config.STATUS_INACTIVE

    def test_add_book_ignores_invalid_status(self, fresh_db):
        bid = book_service.add_book({
            "title": "Weird", "total_quantity": 1, "status": "BOGUS",
        })
        assert book_service.get_book(bid)["status"] == config.STATUS_ACTIVE

    def test_update_book_changes_status(self, fresh_db, sample_book):
        book_service.update_book(sample_book["id"], {
            "title": sample_book["title"],
            "total_quantity": sample_book["total_quantity"],
            "status": config.STATUS_INACTIVE,
        })
        assert book_service.get_book(sample_book["id"])["status"] == config.STATUS_INACTIVE

    def test_get_books_all(self, fresh_db):
        book_service.add_book({"title": "Alpha", "total_quantity": 1})
        book_service.add_book({"title": "Beta", "total_quantity": 1})
        books = book_service.get_books()
        assert len(books) == 2

    def test_search_by_title(self, fresh_db):
        book_service.add_book({"title": "Mathematics", "total_quantity": 1})
        book_service.add_book({"title": "Science", "total_quantity": 1})
        books = book_service.get_books(search="Math")
        assert len(books) == 1
        assert books[0]["title"] == "Mathematics"

    def test_search_by_partial_title(self, fresh_db):
        book_service.add_book({"title": "Mathematics", "total_quantity": 1})
        books = book_service.get_books(search="Mat")
        assert len(books) == 1

    def test_search_percent_is_literal(self, fresh_db):
        book_service.add_book({"title": "100% Pure", "total_quantity": 1})
        book_service.add_book({"title": "100 Pure", "total_quantity": 1})
        books = book_service.get_books(search="100%")
        assert [b["title"] for b in books] == ["100% Pure"]

    def test_search_underscore_is_literal(self, fresh_db):
        book_service.add_book({"title": "Book_A", "total_quantity": 1})
        book_service.add_book({"title": "BookXA", "total_quantity": 1})
        books = book_service.get_books(search="Book_A")
        assert [b["title"] for b in books] == ["Book_A"]

    def test_update_book_quantity(self, fresh_db, sample_book):
        book_service.update_book(sample_book["id"], {
            "title": sample_book["title"],
            "total_quantity": 10,
        })
        updated = book_service.get_book(sample_book["id"])
        assert updated["total_quantity"] == 10
        assert updated["available_quantity"] == 10

    def test_update_cannot_reduce_total_below_issued(self, fresh_db, sample_issue):
        book_id = sample_issue["book_id"]
        with pytest.raises(ServiceError, match="issued"):
            book_service.update_book(book_id, {
                "title": sample_issue["book_title"],
                "total_quantity": 0,
            })

    def test_update_book_refreshes_book_key(self, fresh_db, sample_book):
        book_service.update_book(sample_book["id"], {
            "title": "Renamed Book",
            "author": "R.D. Sharma",
            "category": "Academic",
            "total_quantity": 5,
        })
        updated = book_service.get_book(sample_book["id"])
        assert updated["book_key"] == "renamed book|r.d. sharma|academic"

    def test_cannot_add_duplicate_after_rename(self, fresh_db, sample_book):
        book_service.update_book(sample_book["id"], {
            "title": "Renamed Book",
            "author": "R.D. Sharma",
            "category": "Academic",
            "total_quantity": 5,
        })
        with pytest.raises(ServiceError, match="already exists"):
            book_service.add_book({
                "title": "Renamed Book", "author": "R.D. Sharma",
                "category": "Academic", "total_quantity": 2,
            })

    def test_update_book_clears_stock_no(self, fresh_db):
        bid = book_service.add_book({
            "title": "Stocked", "total_quantity": 5, "stock_no": "S1",
        })
        book_service.update_book(bid, {
            "title": "Stocked", "total_quantity": 5, "stock_no": "",
        })
        assert book_service.get_book(bid)["stock_no"] is None

    def test_delete_book(self, fresh_db, sample_book):
        book_service.delete_book(sample_book["id"])
        assert book_service.get_book(sample_book["id"]) is None

    def test_delete_book_with_active_issue_raises(self, fresh_db, sample_issue):
        with pytest.raises(ServiceError, match="issued"):
            book_service.delete_book(sample_issue["book_id"])

    def test_get_issued_count(self, fresh_db, sample_issue):
        count = book_service.get_issued_count(sample_issue["book_id"])
        assert count == 1

    def test_get_active_available_books(self, fresh_db, sample_book):
        books = book_service.get_active_available_books()
        assert len(books) >= 1


class TestBookImportBatch:
    def test_batch_import_counts(self, fresh_db):
        result = book_service.import_books_batch([
            {"row": 2, "title": "Book A", "author": "X",
             "category": "C", "total_quantity": 5},
            {"row": 3, "title": "Book B", "author": "Y",
             "category": "C", "total_quantity": 3},
        ])
        assert result["imported"] == 2
        assert len(book_service.get_books()) == 2

    def test_batch_import_is_idempotent(self, fresh_db):
        rows = [
            {"row": 2, "title": "Book A", "author": "X",
             "category": "C", "total_quantity": 5},
            {"row": 3, "title": "Book B", "author": "Y",
             "category": "C", "total_quantity": 3},
        ]
        book_service.import_books_batch(rows)
        result = book_service.import_books_batch([
            {"row": 2, "title": "Book A", "author": "X",
             "category": "C", "total_quantity": 10},
            {"row": 3, "title": "Book B", "author": "Y",
             "category": "C", "total_quantity": 3},
        ])
        assert result["updated"] == 1
        assert result["skipped"] == 1
        assert len(book_service.get_books()) == 2
