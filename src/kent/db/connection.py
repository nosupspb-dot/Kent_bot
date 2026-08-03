"""SQLite connection lifecycle for Kent."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from kent.db.migrations import apply_migrations


class Database:
    """Create configured SQLite connections and initialize the schema."""

    def __init__(self, path: str) -> None:
        self._path = Path(path)

    def initialize(self) -> None:
        """Create the database directory and apply pending migrations."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            apply_migrations(connection)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a WAL-enabled connection with safe transaction semantics."""
        connection = sqlite3.connect(self._path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA journal_mode = WAL")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
