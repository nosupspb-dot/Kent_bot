"""Telegram user persistence."""

import sqlite3


class UserRepository:
    """Upsert Telegram identities without exposing SQL to services."""

    def upsert(
        self,
        connection: sqlite3.Connection,
        *,
        telegram_user_id: int,
        display_name: str,
        locale: str | None,
        seen_at: str,
    ) -> int:
        """Create or refresh a user and return the internal id."""
        row = connection.execute(
            """INSERT INTO users(
                telegram_user_id, display_name, locale, created_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(telegram_user_id) DO UPDATE SET
                display_name = excluded.display_name,
                locale = excluded.locale,
                last_seen_at = excluded.last_seen_at
            RETURNING id""",
            (telegram_user_id, display_name, locale, seen_at, seen_at),
        ).fetchone()
        if row is None:
            raise RuntimeError("User upsert did not return an id")
        return int(row[0])
