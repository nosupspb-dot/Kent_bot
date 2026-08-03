"""Ordered, append-only SQLite schema migrations."""

import sqlite3

_MIGRATIONS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        1,
        (
            """CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_user_id INTEGER NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                timezone TEXT,
                locale TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            )""",
            "CREATE INDEX idx_users_telegram_user_id ON users(telegram_user_id)",
            """CREATE TABLE telegram_updates (
                update_id INTEGER PRIMARY KEY,
                received_at TEXT NOT NULL,
                processed_at TEXT,
                status TEXT NOT NULL CHECK(
                    status IN ('received', 'processed', 'failed')
                )
            )""",
            "CREATE INDEX idx_telegram_updates_status ON telegram_updates(status)",
            """CREATE TABLE messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id),
                direction TEXT NOT NULL CHECK(direction IN ('incoming', 'outgoing')),
                telegram_message_id INTEGER,
                text TEXT NOT NULL,
                message_type TEXT NOT NULL,
                status TEXT NOT NULL CHECK(
                    status IN (
                        'received', 'buffered', 'processing', 'processed', 'failed'
                    )
                ),
                created_at TEXT NOT NULL,
                processed_at TEXT,
                reply_to_id INTEGER REFERENCES messages(id),
                UNIQUE(user_id, direction, telegram_message_id)
            )""",
            "CREATE INDEX idx_messages_user_id ON messages(user_id)",
            "CREATE INDEX idx_messages_status ON messages(status)",
        ),
    ),
)


def apply_migrations(connection: sqlite3.Connection) -> None:
    """Apply every unapplied migration exactly once, in order."""
    connection.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    applied = {
        int(row[0])
        for row in connection.execute("SELECT version FROM schema_migrations")
    }
    for version, statements in _MIGRATIONS:
        if version in applied:
            continue
        for statement in statements:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations(version) VALUES (?)", (version,)
        )
