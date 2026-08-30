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
from kent.services import IncomingMessageService

_LOGGER = logging.getLogger(__name__)


async def start_handler(message: Message) -> Message:
    """Introduce the unfinished product honestly."""
    return await message.answer(START_MESSAGE)


async def help_handler(message: Message) -> Message:
    """Describe currently available commands."""
    return await message.answer(HELP_MESSAGE)


async def memory_handler(
    message: Message, incoming_service: IncomingMessageService
) -> Message:
    if message.from_user is None:
        return await message.answer("Не вижу пользователя Telegram.")
    text = message.text or ""
    parts = text.split(maxsplit=2)
    if len(parts) >= 3 and parts[1].casefold() == "why":
        return await message.answer(
            incoming_service.memory_why_text(message.from_user.id, parts[2])
        )
    return await message.answer(incoming_service.memory_text(message.from_user.id))


async def forget_handler(
    message: Message, incoming_service: IncomingMessageService
) -> Message:
    if message.from_user is None:
        return await message.answer("Не вижу пользователя Telegram.")
    arg = (message.text or "").split(maxsplit=1)
    return await message.answer(
        incoming_service.forget_text(
            message.from_user.id, arg[1] if len(arg) > 1 else ""
        )
    )


async def privacy_handler(
    message: Message, incoming_service: IncomingMessageService
) -> Message:
    if message.from_user is None:
        return await message.answer("Не вижу пользователя Telegram.")
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].casefold() == "on":
        return await message.answer(
            incoming_service.set_privacy_text(message.from_user.id, True)
        )
    if len(parts) == 2 and parts[1].casefold() == "off":
        return await message.answer(
            incoming_service.set_privacy_text(message.from_user.id, False)
        )
    return await message.answer(incoming_service.privacy_text(message.from_user.id))


async def kent_handler(
    message: Message, incoming_service: IncomingMessageService
) -> Message:
    text = (message.text or "").strip().casefold()
    if text == "/kent today":
        return await message.answer(incoming_service.kent_today_text())
    return await message.answer(incoming_service.kent_text())


async def status_handler(
    message: Message,
    incoming_service: IncomingMessageService | None = None,
    status_text: dict[str, object] | str = STATUS_MESSAGE,
) -> Message:
    """Report transport, persistence and configured AI status safely."""
    if isinstance(status_text, dict) and incoming_service is not None:
        return await message.answer(incoming_service.status_text(**status_text))
    return await message.answer(str(status_text))


async def text_handler(message: Message) -> None:
    """Leave ordinary text delivery to the durable conversation pipeline."""
    return None


async def voice_handler(
    message: Message, incoming_service: IncomingMessageService
) -> Message | None:
    """Acknowledge only the explicitly disabled feature; work is durable otherwise."""
    if not incoming_service.stt_enabled:
        return await message.answer("Голосовые пока отключены.")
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
    router.message.register(kent_handler, Command("kent"))
    router.message.register(memory_handler, Command("memory"))
    router.message.register(forget_handler, Command("forget"))
    router.message.register(privacy_handler, Command("privacy"))
    router.message.register(text_handler, F.text & (F.text.strip() != ""))
    router.message.register(voice_handler, F.voice)
    router.message.register(unsupported_handler)
    router.errors.register(error_handler)
    return router
