"""Telegram update inbox and idempotency operations."""

import sqlite3


class TelegramUpdateRepository:
    """Claim each Telegram update id at most once."""

    def claim(
        self, connection: sqlite3.Connection, *, update_id: int, received_at: str
    ) -> bool:
        """Return true only when this update id was inserted by this call."""
        cursor = connection.execute(
            """INSERT INTO telegram_updates(update_id, received_at, status)
            VALUES (?, ?, 'received') ON CONFLICT(update_id) DO NOTHING""",
            (update_id, received_at),
        )
        return cursor.rowcount == 1

    def mark_processed(
        self, connection: sqlite3.Connection, *, update_id: int, processed_at: str
    ) -> None:
        """Mark a durably accepted update as processed."""
        connection.execute(
            """UPDATE telegram_updates SET status = 'processed', processed_at = ?
            WHERE update_id = ?""",
            (processed_at, update_id),
        )
