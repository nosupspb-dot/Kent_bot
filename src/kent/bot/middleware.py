"""Database-backed Telegram update idempotency middleware."""

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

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
        if isinstance(event, Update) and not self._service.ingest(event):
            return None
        return await handler(event, data)
