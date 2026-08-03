"""Incoming and outgoing message persistence."""

import sqlite3


class MessageRepository:
    """Store Telegram message content and processing state."""

    def add_incoming(
        self,
        connection: sqlite3.Connection,
        *,
        user_id: int,
        telegram_message_id: int,
        text: str,
        created_at: str,
    ) -> None:
        """Persist one incoming text message in received state."""
        connection.execute(
            """INSERT INTO messages(
                user_id, direction, telegram_message_id, text,
                message_type, status, created_at
            ) VALUES (?, 'incoming', ?, ?, 'text', 'received', ?)""",
            (user_id, telegram_message_id, text, created_at),
        )
