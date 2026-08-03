"""Telegram user persistence."""

import sqlite3


class UserRepository:
    """Upsert Telegram identities without exposing SQL to services."""

    def upsert(
        self,
        connection: sqlite3.Connection,
        *,
        telegram_user_id: int,
        telegram_chat_id: int,
        username: str | None,
        first_name: str,
        last_name: str | None,
        language_code: str | None,
        updated_at: str,
    ) -> int:
        """Create or refresh a user and return the internal id."""
        row = connection.execute(
            """INSERT INTO users(
                telegram_user_id, username, first_name, last_name, language_code,
                telegram_chat_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(telegram_user_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name,
                last_name = excluded.last_name,
                language_code = excluded.language_code,
                telegram_chat_id = excluded.telegram_chat_id,
                updated_at = excluded.updated_at
            RETURNING id""",
            (
                telegram_user_id,
                username,
                first_name,
                last_name,
                language_code,
                telegram_chat_id,
                updated_at,
                updated_at,
            ),
        ).fetchone()
        if row is None:
            raise RuntimeError("User upsert did not return an id")
        return int(row[0])
