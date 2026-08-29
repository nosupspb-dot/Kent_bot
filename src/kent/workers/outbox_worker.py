# ruff: noqa: E501
"""Deliver durable outbox messages through Telegram."""

import asyncio
import logging

from aiogram import Bot
from aiogram.types import FSInputFile

from kent.db import Database
from kent.repositories import OutboxRepository
from kent.services import OutboxService

_LOGGER = logging.getLogger(__name__)


class MissingTelegramChatError(RuntimeError):
    """The persisted user has no Telegram delivery destination."""


class OutboxWorker:
    """Send claimed outbox entries and confirm only acknowledged deliveries."""

    def __init__(
        self, database: Database, bot: Bot, *, poll_interval: float = 0.5
    ) -> None:
        self._database = database
        self._bot = bot
        self._poll_interval = poll_interval
        self._outbox = OutboxService(database, OutboxRepository())

    async def process_once(self) -> bool:
        """Deliver at most one outbox item, applying bounded retry on failure."""
        item = self._outbox.claim()
        if item is None:
            return False
        try:
            with self._database.connect() as connection:
                row = connection.execute(
                    "SELECT telegram_chat_id FROM users WHERE id = ?", (item.user_id,)
                ).fetchone()
            if row is None or row[0] is None:
                raise MissingTelegramChatError("telegram chat id is unavailable")
            if item.delivery_type == "voice":
                if item.asset_path is None or item.asset_path == "pending":
                    raise FileNotFoundError("voice asset is not ready")
                sent = await self._bot.send_voice(
                    chat_id=int(row[0]), voice=FSInputFile(item.asset_path)
                )
            else:
                sent = await self._bot.send_message(
                    chat_id=int(row[0]), text=item.payload
                )
            self._outbox.confirm_sent(item.id, telegram_message_id=sent.message_id)
            with self._database.connect() as connection:
                now = (
                    __import__("datetime")
                    .datetime.now(__import__("datetime").UTC)
                    .isoformat()
                )
                connection.execute(
                    "UPDATE initiatives SET status='sent',sent_at=?,updated_at=? WHERE outbox_message_id=? AND status='generated'",
                    (now, now, item.id),
                )
                connection.execute(
                    "UPDATE voice_generations SET status='sent',updated_at=? WHERE outbox_message_id=?",
                    (now, item.id),
                )
            return True
        except asyncio.CancelledError:
            raise
        except Exception as exception:
            self._outbox.fail(item.id, exception)
            with self._database.connect() as connection:
                connection.execute(
                    """UPDATE initiatives SET status='failed',updated_at=CURRENT_TIMESTAMP
                    WHERE outbox_message_id=? AND status='generated' AND (SELECT status FROM outbox_messages WHERE id=?)='failed'""",
                    (item.id, item.id),
                )
            _LOGGER.warning(
                "outbox delivery failed (outbox_id=%s, stage=delivery, error_type=%s)",
                item.id,
                type(exception).__name__,
            )
            return True

    async def run(self) -> None:
        """Poll at a bounded rate until cancelled."""
        while True:
            processed = await self.process_once()
            if not processed:
                await asyncio.sleep(self._poll_interval)
