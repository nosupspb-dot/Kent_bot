"""Transactional persistence around Telegram update handling."""

import sqlite3
from datetime import UTC, datetime, timedelta

from aiogram.types import Message, Update

from kent.db import Database
from kent.repositories import (
    ConversationBufferRepository,
    MessageRepository,
    TelegramUpdateRepository,
    UserRepository,
)


class IncomingMessageService:
    """Persist update lifecycle and messages in short transactions."""

    def __init__(
        self,
        database: Database,
        users: UserRepository,
        updates: TelegramUpdateRepository,
        messages: MessageRepository,
        buffers: ConversationBufferRepository,
    ) -> None:
        self._database = database
        self._users = users
        self._updates = updates
        self._messages = messages
        self._buffers = buffers

    def register(self, update: Update) -> bool:
        """Persist an update and inbound text; return false for a duplicate id."""
        now = datetime.now(UTC).isoformat()
        message = update.message
        telegram_user = message.from_user if message is not None else None
        telegram_user_id = telegram_user.id if telegram_user is not None else None

        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if not self._updates.claim(
                connection,
                update_id=update.update_id,
                telegram_user_id=telegram_user_id,
                received_at=now,
            ):
                return False

            if telegram_user is not None:
                user_id = self._users.upsert(
                    connection,
                    telegram_user_id=telegram_user.id,
                    telegram_chat_id=message.chat.id
                    if message is not None
                    else telegram_user.id,
                    username=telegram_user.username,
                    first_name=telegram_user.first_name,
                    last_name=telegram_user.last_name,
                    language_code=telegram_user.language_code,
                    updated_at=now,
                )
                if message is not None and message.text is not None:
                    message_id = self._messages.add(
                        connection,
                        user_id=user_id,
                        telegram_update_id=update.update_id,
                        direction="inbound",
                        message_type="text",
                        text=message.text,
                        telegram_message_id=message.message_id,
                        created_at=message.date.astimezone(UTC).isoformat(),
                    )
                    current = datetime.now(UTC)
                    if not message.text.lstrip().startswith("/"):
                        self._buffers.append(
                            connection,
                            user_id=user_id,
                            message_id=message_id,
                            message_at=message.date.astimezone(UTC).isoformat(),
                            due_at=(current + timedelta(seconds=2)).isoformat(),
                            now=current.isoformat(),
                        )
        return True

    def complete(self, update: Update, response: Message | None) -> None:
        """Persist an optional outbound response and mark handling successful."""
        now = datetime.now(UTC).isoformat()
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if response is not None and response.text is not None:
                user_id = self._user_id(connection, update.update_id)
                if user_id is not None:
                    self._messages.add(
                        connection,
                        user_id=user_id,
                        telegram_update_id=update.update_id,
                        direction="outbound",
                        message_type="text",
                        text=response.text,
                        telegram_message_id=response.message_id,
                        created_at=response.date.astimezone(UTC).isoformat(),
                    )
            self._updates.mark_processed(
                connection, update_id=update.update_id, processed_at=now
            )

    def fail(self, update_id: int, exception: Exception) -> None:
        """Mark handling failed while retaining only the exception class name."""
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._updates.mark_failed(
                connection,
                update_id=update_id,
                processed_at=datetime.now(UTC).isoformat(),
                error_type=type(exception).__name__,
            )

    @staticmethod
    def _user_id(connection: sqlite3.Connection, update_id: int) -> int | None:
        row = connection.execute(
            """SELECT users.id FROM users
            JOIN telegram_updates
              ON telegram_updates.telegram_user_id = users.telegram_user_id
            WHERE telegram_updates.update_id = ?""",
            (update_id,),
        ).fetchone()
        return None if row is None else int(row[0])
