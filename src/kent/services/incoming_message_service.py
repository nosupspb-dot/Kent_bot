"""Transactional ingestion of Telegram updates."""

from datetime import UTC, datetime

from aiogram.types import Update

from kent.db import Database
from kent.repositories import (
    MessageRepository,
    TelegramUpdateRepository,
    UserRepository,
)


class IncomingMessageService:
    """Persist an update and its text message before transport handling."""

    def __init__(
        self,
        database: Database,
        users: UserRepository,
        updates: TelegramUpdateRepository,
        messages: MessageRepository,
    ) -> None:
        self._database = database
        self._users = users
        self._updates = updates
        self._messages = messages

    def ingest(self, update: Update) -> bool:
        """Atomically persist an update; return false when it is a duplicate."""
        now = datetime.now(UTC).isoformat()
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if not self._updates.claim(
                connection, update_id=update.update_id, received_at=now
            ):
                return False

            message = update.message
            if message is not None and message.from_user is not None:
                telegram_user = message.from_user
                user_id = self._users.upsert(
                    connection,
                    telegram_user_id=telegram_user.id,
                    display_name=telegram_user.full_name,
                    locale=telegram_user.language_code,
                    seen_at=now,
                )
                if message.text is not None and message.text.strip():
                    self._messages.add_incoming(
                        connection,
                        user_id=user_id,
                        telegram_message_id=message.message_id,
                        text=message.text,
                        created_at=message.date.astimezone(UTC).isoformat(),
                    )

            self._updates.mark_processed(
                connection, update_id=update.update_id, processed_at=now
            )
        return True
