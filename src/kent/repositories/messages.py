"""Incoming and outgoing message persistence."""

import sqlite3


class MessageRepository:
    """Store Telegram message content and processing state."""

    def add(
        self,
        connection: sqlite3.Connection,
        *,
        user_id: int,
        telegram_update_id: int,
        direction: str,
        message_type: str,
        text: str | None,
        telegram_message_id: int | None,
        created_at: str,
    ) -> None:
        """Persist one inbound or outbound Telegram message."""
        connection.execute(
            """INSERT INTO messages(
                user_id, telegram_update_id, direction, message_type, text,
                telegram_message_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id,
                telegram_update_id,
                direction,
                message_type,
                text,
                telegram_message_id,
                created_at,
            ),
        )
