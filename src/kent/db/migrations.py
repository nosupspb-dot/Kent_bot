"""Transactional runner for ordered SQL migration files."""

import sqlite3
from pathlib import Path

_DEFAULT_MIGRATIONS_PATH = Path(__file__).resolve().parents[3] / "migrations"


def _statements(sql: str) -> list[str]:
    """Split a migration using SQLite's own statement completeness parser."""
    statements: list[str] = []
    current = ""
    for line in sql.splitlines(keepends=True):
        current += line
        if sqlite3.complete_statement(current):
            if current.strip():
                statements.append(current)
            current = ""
    if current.strip():
        raise ValueError("Migration contains an incomplete SQL statement")
    return statements


def apply_migrations(
    connection: sqlite3.Connection,
    migrations_path: Path = _DEFAULT_MIGRATIONS_PATH,
) -> None:
    """Apply named ``.sql`` files in lexical order, one transaction per file."""
    connection.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
            filename TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    connection.commit()
    migration_files = sorted(migrations_path.glob("[0-9][0-9][0-9]_*.sql"))
    if not migration_files:
        raise RuntimeError(f"No migrations found in {migrations_path}")

    applied = {
        str(row[0])
        for row in connection.execute("SELECT filename FROM schema_migrations")
    }
    for migration_file in migration_files:
        if migration_file.name in applied:
            continue
        try:
            connection.execute("BEGIN IMMEDIATE")
            for statement in _statements(migration_file.read_text(encoding="utf-8")):
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migrations(filename) VALUES (?)",
                (migration_file.name,),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
