"""Application bootstrap for the Telegram transport."""

import asyncio
import logging

from kent.bot.adapter import create_telegram, run_polling
from kent.config import AppConfig
from kent.db import Database
from kent.repositories import (
    ConversationBufferRepository,
    MessageRepository,
    TelegramUpdateRepository,
    UserRepository,
)
from kent.services import IncomingMessageService

_LOGGER = logging.getLogger(__name__)


async def run_async(config: AppConfig) -> None:
    """Build and run the Telegram application."""
    _LOGGER.info("Telegram application starting")
    token = config.require_telegram_bot_token()
    database = Database(config.kent_database_path)
    database.initialize()
    service = IncomingMessageService(
        database,
        UserRepository(),
        TelegramUpdateRepository(),
        MessageRepository(),
        ConversationBufferRepository(),
    )
    bot, dispatcher = create_telegram(token, service)
    await run_polling(bot, dispatcher)


def run(config: AppConfig) -> None:
    """Run the asynchronous application from a synchronous entry point."""
    asyncio.run(run_async(config))


__all__ = ["run", "run_async"]
