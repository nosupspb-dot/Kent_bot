"""Application bootstrap for the Telegram transport."""

import asyncio
import logging

from kent.bot.adapter import create_telegram, run_polling
from kent.config import AppConfig

_LOGGER = logging.getLogger(__name__)


async def run_async(config: AppConfig) -> None:
    """Build and run the Telegram application."""
    _LOGGER.info("Telegram application starting")
    bot, dispatcher = create_telegram(config.require_telegram_bot_token())
    await run_polling(bot, dispatcher)


def run(config: AppConfig) -> None:
    """Run the asynchronous application from a synchronous entry point."""
    asyncio.run(run_async(config))


__all__ = ["run", "run_async"]
