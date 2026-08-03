"""Database-backed Telegram update idempotency middleware."""

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject, Update

from kent.services import IncomingMessageService


class PersistUpdateMiddleware(BaseMiddleware):
    """Persist updates before dispatch and discard already-seen ids."""

    def __init__(self, service: IncomingMessageService) -> None:
        self._service = service

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        """Continue dispatch only for newly persisted updates."""
        if not isinstance(event, Update):
            return await handler(event, data)
        if not self._service.register(event):
            return None
        try:
            result = await handler(event, data)
            response = result if isinstance(result, Message) else None
            self._service.complete(event, response)
            return result
        except Exception as exception:
            self._service.fail(event.update_id, exception)
            raise
