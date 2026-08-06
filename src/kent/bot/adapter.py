"""Construction and lifecycle of aiogram transport objects."""

import logging

from aiogram import Bot, Dispatcher

from kent.bot.handlers import create_router
from kent.bot.middleware import PersistUpdateMiddleware
from kent.services import IncomingMessageService

_LOGGER = logging.getLogger(__name__)


def create_telegram(
    token: str,
    incoming_service: IncomingMessageService,
    *,
    status_text: str | dict[str, object],
) -> tuple[Bot, Dispatcher]:
    """Construct isolated Telegram SDK objects and register handlers."""
    bot = Bot(token=token)
    dispatcher = Dispatcher()
    dispatcher["status_text"] = status_text
    dispatcher["incoming_service"] = incoming_service
    dispatcher.update.outer_middleware(PersistUpdateMiddleware(incoming_service))
    dispatcher.include_router(create_router())
    return bot, dispatcher


async def run_polling(bot: Bot, dispatcher: Dispatcher) -> None:
    """Poll until stopped and always close the bot HTTP session."""
    try:
        _LOGGER.info("polling started")
        await dispatcher.start_polling(bot, close_bot_session=False)
    finally:
        await bot.session.close()
        _LOGGER.info("polling stopped")
