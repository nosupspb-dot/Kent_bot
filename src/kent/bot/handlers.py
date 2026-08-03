"""Handlers belonging exclusively to the Telegram transport."""

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import ErrorEvent, Message

from kent.bot.messages import (
    ERROR_MESSAGE,
    HELP_MESSAGE,
    START_MESSAGE,
    STATUS_MESSAGE,
    UNSUPPORTED_MESSAGE,
)

_LOGGER = logging.getLogger(__name__)


async def start_handler(message: Message) -> Message:
    """Introduce the unfinished product honestly."""
    return await message.answer(START_MESSAGE)


async def help_handler(message: Message) -> Message:
    """Describe currently available commands."""
    return await message.answer(HELP_MESSAGE)


async def status_handler(
    message: Message, status_text: str = STATUS_MESSAGE
) -> Message:
    """Report transport, persistence and configured AI status safely."""
    return await message.answer(status_text)


async def text_handler(message: Message) -> None:
    """Leave ordinary text delivery to the durable conversation pipeline."""
    return None


async def unsupported_handler(message: Message) -> Message:
    """Reject attachments without downloading them."""
    return await message.answer(UNSUPPORTED_MESSAGE)


async def error_handler(event: ErrorEvent) -> bool:
    """Log safe diagnostics and, where possible, notify the user."""
    update = event.update
    message = update.message
    user_id = message.from_user.id if message and message.from_user else None
    _LOGGER.error(
        "handler error (update_id=%s, user_id=%s, error_type=%s)",
        update.update_id,
        user_id,
        type(event.exception).__name__,
    )
    if message is not None:
        try:
            await message.answer(ERROR_MESSAGE)
        except Exception as notification_error:  # transport failure must stay contained
            _LOGGER.error(
                "handler error notification failed (error_type=%s)",
                type(notification_error).__name__,
            )
    return True


def create_router() -> Router:
    """Create a router with deterministic command and fallback ordering."""
    router = Router(name="telegram_transport")
    router.message.register(start_handler, Command("start"))
    router.message.register(help_handler, Command("help"))
    router.message.register(status_handler, Command("status"))
    router.message.register(text_handler, F.text & (F.text.strip() != ""))
    router.message.register(unsupported_handler)
    router.errors.register(error_handler)
    return router
