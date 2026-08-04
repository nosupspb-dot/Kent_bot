"""Offline tests for the Responses API boundary and durable workers."""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram import Bot

from kent.ai import AIResponse, OpenAIClient, load_canon
from kent.ai.client import EmptyAIResponseError
from kent.db import Database
from kent.repositories import ConversationBufferRepository, OutboxRepository
from kent.services import ConversationBufferService, OutboxService
from kent.services.context_builder import (
    ContextBuilder,
    DialogueContext,
    DialogueMessage,
)
from kent.workers import ConversationWorker, OutboxWorker


def builder() -> ContextBuilder:
    return ContextBuilder(load_canon(), "persona", "policy")


def valid_reply(text: str = "Oui !") -> str:
    return json.dumps(
        {
            "reply_text": text,
            "reply_language": "mixed",
            "correction": None,
            "used_memory_ids": [],
            "memory_candidates": [],
            "learning_observations": [],
            "storyline_suggestions": [],
            "conversation_summary_delta": None,
            "safety_flags": [],
        }
    )


def seeded_database(tmp_path: Path) -> tuple[Database, int]:
    database = Database(str(tmp_path / "kent.db"))
    database.initialize()
    now = datetime(2026, 8, 3, tzinfo=UTC).isoformat()
    with database.connect() as connection:
        cursor = connection.execute(
            """INSERT INTO users(telegram_user_id, telegram_chat_id, first_name,
            created_at, updated_at) VALUES (42, 4242, 'Jean', ?, ?)""",
            (now, now),
        )
    assert cursor.lastrowid is not None
    return database, cursor.lastrowid


def buffer_messages(
    database: Database, user_id: int, texts: list[str], now: datetime
) -> int:
    service = ConversationBufferService(
        database, ConversationBufferRepository(), quiet_period=timedelta(seconds=2)
    )
    buffer_id = 0
    message_ids: list[int] = []
    with database.connect() as connection:
        for index, text in enumerate(texts, start=1):
            connection.execute(
                """INSERT INTO telegram_updates(update_id, telegram_user_id,
                received_at, status) VALUES (?, 42, ?, 'processed')""",
                (index, now.isoformat()),
            )
            cursor = connection.execute(
                """INSERT INTO messages(user_id, telegram_update_id, direction,
                message_type, text, created_at)
                VALUES (?, ?, 'inbound', 'text', ?, ?)""",
                (user_id, index, text, now.isoformat()),
            )
            assert cursor.lastrowid is not None
            message_ids.append(cursor.lastrowid)
    for index, message_id in enumerate(message_ids, start=1):
        buffer_id = service.append(
            user_id=user_id,
            message_id=message_id,
            message_at=now + timedelta(milliseconds=index),
            now=now + timedelta(milliseconds=index),
        )
    return buffer_id


def test_responses_api_uses_model_store_false_and_output_text() -> None:
    responses = SimpleNamespace(create=AsyncMock())
    responses.create.return_value = SimpleNamespace(
        id="resp_1",
        output_text="  Bonjour !  ",
        usage=SimpleNamespace(input_tokens=12, output_tokens=3),
    )
    sdk = SimpleNamespace(responses=responses, close=AsyncMock())
    client = OpenAIClient("secret", "configured-model", client=cast(Any, sdk))

    context = DialogueContext(
        "instructions",
        (DialogueMessage("user", "premier"), DialogueMessage("user", "deuxième")),
    )
    result = asyncio.run(client.generate(context))

    assert result == AIResponse("Bonjour !", "resp_1", 12, 3)
    responses.create.assert_awaited_once()
    kwargs = responses.create.await_args.kwargs
    assert kwargs["model"] == "configured-model"
    assert kwargs["store"] is False
    assert kwargs["input"] == [
        {"role": "user", "content": "premier"},
        {"role": "user", "content": "deuxième"},
    ]
    assert kwargs["text"]["format"]["strict"] is True


def test_empty_output_text_is_an_error() -> None:
    sdk = SimpleNamespace(
        responses=SimpleNamespace(
            create=AsyncMock(return_value=SimpleNamespace(output_text="   "))
        ),
        close=AsyncMock(),
    )
    client = OpenAIClient("secret", "model", client=cast(Any, sdk))
    with pytest.raises(EmptyAIResponseError):
        asyncio.run(
            client.generate(
                DialogueContext("instructions", (DialogueMessage("user", "Bonjour"),))
            )
        )


def test_quick_messages_make_one_ordered_generation_and_outbox(
    tmp_path: Path,
) -> None:
    database, user_id = seeded_database(tmp_path)
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    buffer_messages(database, user_id, ["Salut", "Ça va ?"], now)
    ai = Mock(spec=OpenAIClient)
    ai.generate = AsyncMock(return_value=AIResponse(valid_reply(), "resp_1", 5, 2))
    worker = ConversationWorker(database, ai, "gpt-test", context_builder=builder())

    assert asyncio.run(worker.process_once(now + timedelta(seconds=3))) is True
    assert asyncio.run(worker.process_once(now + timedelta(seconds=3))) is False
    ai.generate.assert_awaited_once()
    assert [message.content for message in ai.generate.await_args.args[0].messages] == [
        "Salut",
        "Ça va ?",
    ]
    with database.connect() as connection:
        generation = connection.execute("SELECT * FROM ai_generations").fetchone()
        outbox = connection.execute("SELECT * FROM outbox_messages").fetchone()
        job = connection.execute("SELECT status FROM scheduled_jobs").fetchone()
    assert generation["status"] == "completed"
    assert generation["model"] == "gpt-test"
    assert generation["openai_response_id"] == "resp_1"
    assert outbox["text"] == "Oui !"
    assert outbox["idempotency_key"] == f"ai-job:{generation['scheduled_job_id']}"
    assert job["status"] == "sent"


def test_generation_failure_stores_only_exception_type(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    database, user_id = seeded_database(tmp_path)
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    buffer_messages(database, user_id, ["private input"], now)
    secret = "secret exception body"
    ai = Mock(spec=OpenAIClient)
    ai.generate = AsyncMock(side_effect=RuntimeError(secret))
    worker = ConversationWorker(database, ai, "gpt-test", context_builder=builder())

    with caplog.at_level(logging.WARNING):
        asyncio.run(worker.process_once(now + timedelta(seconds=3)))
    with database.connect() as connection:
        generation = connection.execute("SELECT * FROM ai_generations").fetchone()
        job = connection.execute("SELECT * FROM scheduled_jobs").fetchone()
    assert generation["status"] == "failed"
    assert generation["error_type"] == "RuntimeError"
    assert job["last_error_type"] == "RuntimeError"
    assert secret not in caplog.text
    assert secret not in tuple(value for value in generation if isinstance(value, str))


def test_outbox_worker_sends_and_records_telegram_message_id(tmp_path: Path) -> None:
    database, user_id = seeded_database(tmp_path)
    OutboxService(database, OutboxRepository()).enqueue(
        user_id=user_id, text="Bonjour", idempotency_key="ai-job:1"
    )
    bot = Mock(spec=Bot)
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=777))
    worker = OutboxWorker(database, bot)

    assert asyncio.run(worker.process_once()) is True
    bot.send_message.assert_awaited_once_with(chat_id=4242, text="Bonjour")
    with database.connect() as connection:
        row = connection.execute("SELECT * FROM outbox_messages").fetchone()
    assert row["status"] == "sent"
    assert row["telegram_message_id"] == 777
    assert asyncio.run(worker.process_once()) is False
    bot.send_message.assert_awaited_once()


def test_worker_run_is_cancellable_without_busy_loop(tmp_path: Path) -> None:
    database, _ = seeded_database(tmp_path)
    ai = Mock(spec=OpenAIClient)
    worker = ConversationWorker(
        database, ai, "model", context_builder=builder(), poll_interval=60
    )

    async def cancel_worker() -> None:
        task = asyncio.create_task(worker.run())
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_worker())
