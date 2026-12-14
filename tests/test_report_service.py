"""Integration tests for services/report_service.py."""

from services import report_service


class TestReportService:
    def test_dashboard_summary_empty(self, fresh_db):
        summary = report_service.dashboard_summary()
        assert summary["total_books"] == 0
        assert summary["available_books"] == 0
        assert summary["issued_books"] == 0
        assert summary["total_students"] == 0
        assert summary["pending_returns"] == 0
        assert summary["overdue_books"] == 0
    def test_dashboard_summary_with_data(self, fresh_db, sample_issue):
        summary = report_service.dashboard_summary()
        assert summary["total_books"] > 0
        assert summary["issued_books"] >= 1
        assert summary["total_students"] >= 1

    def test_recent_issues(self, fresh_db, sample_issue):
        issues = report_service.recent_issues()
        assert len(issues) >= 1
        assert issues[0]["book_title"] == sample_issue["book_title"]

    def test_recent_returns(self, fresh_db, sample_issue):
        from services.issue_service import return_book
        return_book(sample_issue["id"], return_date="2026-07-05")
        returns = report_service.recent_returns()
        assert len(returns) >= 1

    def test_overdue_uses_local_today(
        self, fresh_db, sample_book, sample_student, monkeypatch
    ):
        from app import utils
        from services.issue_service import get_overdue_books, issue_book
        monkeypatch.setattr(utils, "today_str", lambda: "2099-01-02")
        issue_book(
            sample_student["id"], sample_book["id"],
            issue_date="2099-01-01", due_date="2099-01-01",
        )
        assert report_service.dashboard_summary()["overdue_books"] == 1
        overdue = get_overdue_books()
        assert len(overdue) == 1
        assert overdue[0]["overdue_days"] == 1

    def test_report_all_books(self, fresh_db, sample_book):
        columns, rows = report_service.report_all_books()
        assert len(rows) >= 1
        assert "Title" in columns
        assert "Total Qty" in columns

    def test_report_available_books(self, fresh_db, sample_book):
        columns, rows = report_service.report_available_books()
        assert len(rows) >= 1

    def test_report_issued_books(self, fresh_db, sample_issue):
        columns, rows = report_service.report_issued_books()
        assert len(rows) >= 1

    def test_report_returned_books(self, fresh_db, sample_issue):
        from services.issue_service import return_book
        return_book(sample_issue["id"], return_date="2026-07-05")
        columns, rows = report_service.report_returned_books()
        assert len(rows) >= 1

    def test_report_pending_returns(self, fresh_db, sample_issue):
        columns, rows = report_service.report_pending_returns()
        assert len(rows) >= 1

    def test_report_overdue(self, fresh_db, sample_book, sample_student):
        from services.issue_service import issue_book
        issue_book(sample_student["id"], sample_book["id"],
                    issue_date="2020-01-01", due_date="2020-01-08")
        columns, rows = report_service.report_overdue()
        assert len(rows) >= 1

    def test_report_students(self, fresh_db, sample_student):
        columns, rows = report_service.report_students()
        assert len(rows) >= 1

    def test_report_student_history(self, fresh_db, sample_issue):
        columns, rows = report_service.report_student_history(
            sample_issue["student_id"]
        )
        assert len(rows) >= 1
        assert rows[0]["book_title"] == sample_issue["book_title"]

    def test_report_student_history_remarks_not_status(
        self, fresh_db, sample_book, sample_student
    ):
        from services.issue_service import issue_book
        issue_book(
            sample_student["id"], sample_book["id"],
            issue_date="2026-07-01", due_date="2026-07-08", remarks="MY NOTE",
        )
        columns, rows = report_service.report_student_history(
            sample_student["id"]
        )
        assert columns[-1] == "Remarks"
        assert "status" not in rows[0]
        assert list(rows[0].values())[len(columns) - 1] == "MY NOTE"

    def test_date_wise_issue(self, fresh_db, sample_issue):
        columns, rows = report_service.report_date_wise_issue(
            date_from="2026-07-01", date_to="2026-07-31"
        )
        assert len(rows) >= 1
