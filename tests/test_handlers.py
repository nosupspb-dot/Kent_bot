"""Offline tests for Telegram handlers and safe error handling."""

import asyncio
import logging
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import cast
from unittest.mock import AsyncMock, Mock, patch

import pytest
from aiogram.types import Chat, ErrorEvent, Message, Update, User

from kent.bot.handlers import (
    create_router,
    error_handler,
    help_handler,
    start_handler,
    status_handler,
    text_handler,
    unsupported_handler,
)
from kent.bot.messages import (
    ERROR_MESSAGE,
    HELP_MESSAGE,
    START_MESSAGE,
    STATUS_MESSAGE,
    UNSUPPORTED_MESSAGE,
)


def fake_message() -> tuple[Message, AsyncMock]:
    message = Mock(spec=Message)
    answer = AsyncMock()
    message.answer = answer
    return cast(Message, message), answer


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (start_handler, START_MESSAGE),
        (help_handler, HELP_MESSAGE),
        (status_handler, STATUS_MESSAGE),
        (unsupported_handler, UNSUPPORTED_MESSAGE),
    ],
)
def test_message_handlers_send_fixed_safe_reply(
    handler: Callable[[Message], Coroutine[object, object, Message]], expected: str
) -> None:
    message, answer = fake_message()

    asyncio.run(handler(message))

    answer.assert_awaited_once_with(expected)


def test_router_registers_all_handlers() -> None:
    router = create_router()

    assert len(router.message.handlers) == 10
    assert len(router.errors.handlers) == 1


def test_text_handler_does_not_send_immediate_placeholder() -> None:
    message, answer = fake_message()
    assert asyncio.run(text_handler(message)) is None
    answer.assert_not_awaited()


def test_error_handler_logs_only_safe_metadata(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "123456:secret-token"
    private_text = "private user message"
    answer = AsyncMock()
    message = Message(
        message_id=8,
        date=datetime.now(UTC),
        chat=Chat(id=42, type="private"),
        from_user=User(id=99, is_bot=False, first_name="Private Name"),
        text=private_text,
    )
    update = Update(update_id=123, message=message)
    event = ErrorEvent(update=update, exception=RuntimeError(secret))

    with caplog.at_level(logging.ERROR), patch.object(Message, "answer", new=answer):
        handled = asyncio.run(error_handler(event))

    assert handled is True
    answer.assert_awaited_once_with(ERROR_MESSAGE)
    log_text = caplog.text
    assert "update_id=123" in log_text
    assert "user_id=99" in log_text
    assert "RuntimeError" in log_text
    assert private_text not in log_text
    assert secret not in log_text
    assert "Private Name" not in log_text
