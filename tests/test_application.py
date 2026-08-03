"""Tests for application bootstrap and Telegram lifecycle."""

import asyncio
from typing import cast
from unittest.mock import ANY, AsyncMock, Mock, patch

import pytest
from aiogram import Bot, Dispatcher

from kent.application import run_async
from kent.bot.adapter import run_polling
from kent.config import AppConfig


def test_application_builds_and_runs_transport_without_network() -> None:
    bot = Mock(spec=Bot)
    dispatcher = Mock(spec=Dispatcher)
    config = AppConfig(
        telegram_bot_token="123456:secret", kent_database_path=":memory:"
    )

    with (
        patch(
            "kent.application.create_telegram", return_value=(bot, dispatcher)
        ) as create,
        patch("kent.application.run_polling", new=AsyncMock()) as polling,
    ):
        asyncio.run(run_async(config))

    create.assert_called_once_with("123456:secret", ANY, status_text=ANY)
    polling.assert_awaited_once_with(bot, dispatcher)


def test_application_rejects_missing_token_before_construction() -> None:
    with (
        patch("kent.application.create_telegram") as create,
        pytest.raises(ValueError, match="TELEGRAM_BOT_TOKEN"),
    ):
        asyncio.run(run_async(AppConfig()))

    create.assert_not_called()


def test_polling_is_called_and_bot_session_is_closed() -> None:
    bot = Mock(spec=Bot)
    bot.session = Mock()
    bot.session.close = AsyncMock()
    dispatcher = Mock(spec=Dispatcher)
    dispatcher.start_polling = AsyncMock()

    asyncio.run(run_polling(cast(Bot, bot), cast(Dispatcher, dispatcher)))

    dispatcher.start_polling.assert_awaited_once_with(bot, close_bot_session=False)
    bot.session.close.assert_awaited_once_with()


def test_bot_closes_when_polling_fails() -> None:
    bot = Mock(spec=Bot)
    bot.session = Mock()
    bot.session.close = AsyncMock()
    dispatcher = Mock(spec=Dispatcher)
    dispatcher.start_polling = AsyncMock(side_effect=RuntimeError("poll failed"))

    with pytest.raises(RuntimeError, match="poll failed"):
        asyncio.run(run_polling(cast(Bot, bot), cast(Dispatcher, dispatcher)))

    bot.session.close.assert_awaited_once_with()
