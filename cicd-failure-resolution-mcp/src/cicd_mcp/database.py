"""SQLite persistence for failure reports."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from cicd_mcp.models import FailureCategory, FailureReport

DB_ENV_VAR = "CICD_MCP_DB_PATH"
MAX_LIMIT = 100

_SCHEMA = """
CREATE TABLE IF NOT EXISTS failure_reports (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    pipeline_name    TEXT NOT NULL,
    job_name         TEXT,
    failure_category TEXT NOT NULL,
    error_summary    TEXT NOT NULL,
    root_cause       TEXT NOT NULL,
    recommended_fix  TEXT NOT NULL,
    created_at       TEXT NOT NULL
)
"""


class DatabaseError(RuntimeError):
    """Raised when a database operation fails."""


def default_db_path() -> Path:
    """Return the database path.

    Order: ``CICD_MCP_DB_PATH``; the project's ``data`` folder when running
    from a source checkout; otherwise ``~/.cicd_mcp``.
    """
    configured = os.getenv(DB_ENV_VAR)
    if configured:
        return Path(configured).expanduser()
    project_root = Path(__file__).resolve().parents[2]
    if (project_root / "pyproject.toml").is_file():
        return project_root / "data" / "failure_reports.db"
    return Path.home() / ".cicd_mcp" / "failure_reports.db"


class FailureDatabase:
    """Repository for the ``failure_reports`` table."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else default_db_path()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection, commit or roll back, and always close it."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path, timeout=10)
        except (OSError, sqlite3.Error) as exc:
            raise DatabaseError(f"Cannot open database: {exc}") from exc
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        except sqlite3.Error as exc:
            raise DatabaseError(f"Database operation failed: {exc}") from exc
        finally:
            connection.close()

    def initialize(self) -> None:
        """Create the table if it does not exist."""
        with self._connect() as connection:
            connection.execute(_SCHEMA)

    def insert_report(
        self,
        *,
        pipeline_name: str,
        job_name: str | None,
        failure_category: FailureCategory,
        error_summary: str,
        root_cause: str,
        recommended_fix: str,
    ) -> int:
        """Insert a report and return its id."""
        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._connect() as connection:
            connection.execute(_SCHEMA)
            cursor = connection.execute(
                "INSERT INTO failure_reports (pipeline_name, job_name, failure_category, "
                "error_summary, root_cause, recommended_fix, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (pipeline_name, job_name, failure_category.value, error_summary,
                 root_cause, recommended_fix, created_at),
            )
            return int(cursor.lastrowid or 0)

    def get_report(self, report_id: int) -> FailureReport | None:
        """Return one report, or None if the id does not exist."""
        with self._connect() as connection:
            connection.execute(_SCHEMA)
            row = connection.execute(
                "SELECT * FROM failure_reports WHERE id = ?", (report_id,)
            ).fetchone()
        return FailureReport(**dict(row)) if row else None

    def search_reports(
        self,
        pipeline_name: str | None = None,
        category: FailureCategory | None = None,
        limit: int = 10,
    ) -> list[FailureReport]:
        """Return reports, newest first.

        ``pipeline_name`` is a case-insensitive substring; ``%`` and ``_``
        are treated literally.

        Raises:
            ValueError: if ``limit`` is outside 1..100.
        """
        if not 1 <= limit <= MAX_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_LIMIT}.")
        clauses: list[str] = []
        parameters: list[str | int] = []
        if pipeline_name:
            escaped = (pipeline_name.replace("\\", "\\\\")
                       .replace("%", "\\%").replace("_", "\\_"))
            clauses.append("pipeline_name LIKE ? ESCAPE '\\'")
            parameters.append(f"%{escaped}%")
        if category:
            clauses.append("failure_category = ?")
            parameters.append(category.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        parameters.append(limit)
        with self._connect() as connection:
            connection.execute(_SCHEMA)
            rows = connection.execute(
                # `where` contains only fixed clause text; values are bound.
                f"SELECT * FROM failure_reports {where} ORDER BY id DESC LIMIT ?",
                parameters,
            ).fetchall()
        return [FailureReport(**dict(row)) for row in rows]
