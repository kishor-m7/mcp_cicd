import sqlite3

import pytest

from cicd_mcp.database import DB_ENV_VAR, DatabaseError, FailureDatabase, default_db_path
from cicd_mcp.models import FailureCategory


def insert(db, name="web", category=FailureCategory.BUILD):
    return db.insert_report(
        pipeline_name=name, job_name="job", failure_category=category,
        error_summary="summary", root_cause="cause", recommended_fix="fix",
    )


def test_initialization_creates_schema(db):
    with sqlite3.connect(db.path) as connection:
        columns = [r[1] for r in connection.execute("PRAGMA table_info(failure_reports)")]
    assert columns == [
        "id", "pipeline_name", "job_name", "failure_category", "error_summary",
        "root_cause", "recommended_fix", "created_at",
    ]


def test_initialization_is_repeatable(db):
    insert(db)
    db.initialize()
    assert len(db.search_reports()) == 1


def test_insert_and_retrieve(db):
    report_id = insert(db)
    report = db.get_report(report_id)
    assert report is not None
    assert (report.pipeline_name, report.failure_category) == ("web", FailureCategory.BUILD)
    assert report.created_at.endswith("+00:00")
    assert db.get_report(999) is None


def test_search_by_name_category_and_recency(db):
    insert(db, "web-api", FailureCategory.BUILD)
    insert(db, "mobile", FailureCategory.TEST)
    insert(db, "web-ui", FailureCategory.TEST)
    assert [r.pipeline_name for r in db.search_reports()] == ["web-ui", "mobile", "web-api"]
    assert [r.pipeline_name for r in db.search_reports("WEB")] == ["web-ui", "web-api"]
    assert [r.pipeline_name for r in db.search_reports("web", FailureCategory.TEST)] == ["web-ui"]
    assert len(db.search_reports(limit=2)) == 2


@pytest.mark.parametrize("term", ["%", "_", "' OR 1=1 --"])
def test_search_treats_input_literally(db, term):
    insert(db)
    assert db.search_reports(term) == []
    assert len(db.search_reports()) == 1


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_invalid_limit(db, limit):
    with pytest.raises(ValueError):
        db.search_reports(limit=limit)


def test_unopenable_database_raises_database_error(tmp_path):
    with pytest.raises(DatabaseError):
        FailureDatabase(tmp_path).initialize()


def test_path_from_environment(monkeypatch, tmp_path):
    monkeypatch.setenv(DB_ENV_VAR, str(tmp_path / "x.db"))
    assert default_db_path() == tmp_path / "x.db"
