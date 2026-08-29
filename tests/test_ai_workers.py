"""Offline tests for the Responses API boundary and durable workers."""

import asyncio
import json
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram import Bot
from aiogram.types import Chat, Message, Update, User

from kent.ai import AIResponse, OpenAIClient, load_canon
from kent.ai.client import EmptyAIResponseError
from kent.db import Database
from kent.repositories import (
    ConversationBufferRepository,
    MessageRepository,
    OutboxRepository,
    TelegramUpdateRepository,
    UserRepository,
)
from kent.services import (
    ConversationBufferService,
    IncomingMessageService,
    OutboxService,
)
from kent.services.context_builder import (
    ContextBuilder,
    DialogueContext,
    DialogueMessage,
)
from kent.services.tts import SpeechAudio
from kent.workers import ConversationWorker, OutboxWorker, VoiceSynthesisWorker


def builder() -> ContextBuilder:
    return ContextBuilder(load_canon(), "persona", "policy")


def valid_reply(text: str = "Oui !") -> str:
    return json.dumps(
        {
            "reply_text": text,
            "delivery_mode": "text",
            "reply_language": "mixed",
            "correction": None,
            "used_memory_ids": [],
            "used_life_event_ids": [],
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
        first_update_id = int(
            connection.execute(
                "SELECT COALESCE(MAX(update_id), 0) + 1 FROM telegram_updates"
            ).fetchone()[0]
        )
        for index, text in enumerate(texts, start=1):
            update_id = first_update_id + index - 1
            connection.execute(
                """INSERT INTO telegram_updates(update_id, telegram_user_id,
                received_at, status) VALUES (?, 42, ?, 'processed')""",
                (update_id, now.isoformat()),
            )
            cursor = connection.execute(
                """INSERT INTO messages(user_id, telegram_update_id, direction,
                message_type, text, created_at)
                VALUES (?, ?, 'inbound', 'text', ?, ?)""",
                (user_id, update_id, text, now.isoformat()),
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
    ai.repair = AsyncMock()
    worker = ConversationWorker(database, ai, "gpt-test", context_builder=builder())

    assert asyncio.run(worker.process_once(now + timedelta(seconds=3))) is True
    assert asyncio.run(worker.process_once(now + timedelta(seconds=3))) is False
    ai.generate.assert_awaited_once()
    ai.repair.assert_not_awaited()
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
    assert generation["estimated_cost_usd"] is None
    assert generation["repair_attempted"] == 0
    assert generation["fallback_used"] == 0
    assert outbox["text"] == "Oui !"
    assert outbox["idempotency_key"] == f"ai-job:{generation['scheduled_job_id']}"
    assert job["status"] == "sent"


def test_auto_downgrades_ordinary_model_voice_without_second_llm_call(
    tmp_path: Path,
) -> None:
    database, user_id = seeded_database(tmp_path)
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    buffer_messages(database, user_id, ["Как дела?"], now)
    payload = json.loads(valid_reply("Salut !"))
    payload["delivery_mode"] = "voice"
    ai = Mock(spec=OpenAIClient)
    ai.generate = AsyncMock(
        return_value=AIResponse(json.dumps(payload), "resp_1", 5, 2)
    )
    ai.repair = AsyncMock()
    worker = ConversationWorker(
        database,
        ai,
        "gpt-test",
        context_builder=builder(),
        tts_enabled=True,
        voice_mode="auto",
    )

    assert asyncio.run(worker.process_once(now + timedelta(seconds=3)))
    assert ai.generate.await_count == 1
    with database.connect() as connection:
        outbox = connection.execute(
            "SELECT delivery_type,text FROM outbox_messages"
        ).fetchone()
        voice_count = connection.execute(
            "SELECT COUNT(*) FROM voice_generations"
        ).fetchone()[0]
    assert tuple(outbox) == ("text", "Salut !")
    assert voice_count == 0


def test_three_delivered_voice_conversations_use_unique_real_outboxes(
    tmp_path: Path,
) -> None:
    database, user_id = seeded_database(tmp_path)
    base = datetime(2026, 8, 3, 12, tzinfo=UTC)
    payload = json.loads(valid_reply())
    payload["delivery_mode"] = "voice"
    ai = Mock(spec=OpenAIClient)
    ai.generate = AsyncMock(
        side_effect=[
            AIResponse(
                json.dumps(payload | {"reply_text": f"Réponse {number}"}),
                f"resp_{number}",
                5,
                2,
            )
            for number in (1, 2, 3)
        ]
    )
    ai.repair = AsyncMock()
    conversation = ConversationWorker(
        database,
        ai,
        "gpt-test",
        context_builder=builder(),
        tts_enabled=True,
        voice_mode="always",
    )
    provider = SimpleNamespace(
        synthesize=AsyncMock(return_value=SpeechAudio(b"OggS-opus"))
    )
    bot = SimpleNamespace(
        send_voice=AsyncMock(side_effect=lambda **_: SimpleNamespace(message_id=90)),
        send_message=AsyncMock(side_effect=lambda **_: SimpleNamespace(message_id=91)),
    )

    for number in (1, 2, 3):
        at = base + timedelta(minutes=number)
        buffer_messages(database, user_id, [f"Message {number}"], at)
        assert asyncio.run(conversation.process_once(at + timedelta(seconds=3)))
        assert asyncio.run(
            VoiceSynthesisWorker(
                database, provider, str(tmp_path / "voice")
            ).process_once()
        )
        delivery = OutboxWorker(database, cast(Bot, bot))
        # First use also delivers the independent disclosure row.
        while asyncio.run(delivery.process_once()):
            pass

    with database.connect() as connection:
        voices = connection.execute(
            "SELECT outbox_message_id,status FROM voice_generations ORDER BY id"
        ).fetchall()
        disclosure = connection.execute(
            """SELECT id FROM outbox_messages
            WHERE idempotency_key LIKE 'voice-disclosure:%'"""
        ).fetchall()
        memory_outboxes = {
            int(row[0])
            for row in connection.execute(
                "SELECT outbox_message_id FROM memory_batches"
            ).fetchall()
        }
    voice_outboxes = {int(row[0]) for row in voices}
    assert len(voices) == len(voice_outboxes) == 3
    assert {str(row[1]) for row in voices} == {"sent"}
    assert provider.synthesize.await_count == 3
    assert bot.send_voice.await_count == 3
    assert len(disclosure) == 1
    assert memory_outboxes == voice_outboxes
    assert int(disclosure[0][0]) not in memory_outboxes


def test_post_llm_persistence_failure_never_repeats_paid_generation(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    database, user_id = seeded_database(tmp_path)
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    buffer_messages(database, user_id, ["secret-user-text"], now)
    ai = Mock(spec=OpenAIClient)
    ai.generate = AsyncMock(
        return_value=AIResponse(valid_reply("validated reply"), "resp_1", 5, 2)
    )
    ai.repair = AsyncMock()
    worker = ConversationWorker(database, ai, "gpt-test", context_builder=builder())
    worker._memory.create_batch = Mock(  # type: ignore[method-assign]
        side_effect=sqlite3.IntegrityError("secret persistence details")
    )

    with caplog.at_level(logging.WARNING):
        assert asyncio.run(worker.process_once(now + timedelta(seconds=3)))
        assert not asyncio.run(worker.process_once(now + timedelta(seconds=10)))

    assert ai.generate.await_count == 1
    with database.connect() as connection:
        job = connection.execute(
            """SELECT status,last_error_type FROM scheduled_jobs
            WHERE job_type='conversation'"""
        ).fetchone()
    assert tuple(job) == ("failed", "IntegrityError")
    assert "stage=persistence" in caplog.text
    assert "worker=conversation" in caplog.text
    assert "secret-user-text" not in caplog.text
    assert "secret persistence details" not in caplog.text


def test_invalid_generation_is_repaired_once_and_metrics_are_summed(
    tmp_path: Path,
) -> None:
    database, user_id = seeded_database(tmp_path)
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    buffer_messages(database, user_id, ["Salut"], now)
    ai = Mock(spec=OpenAIClient)
    ai.generate = AsyncMock(return_value=AIResponse("invalid", "first", 10, 4))
    ai.repair = AsyncMock(
        return_value=AIResponse(valid_reply("Réparé"), "repair", 20, 8)
    )
    worker = ConversationWorker(
        database, ai, "test-priced-model", context_builder=builder()
    )

    assert asyncio.run(worker.process_once(now + timedelta(seconds=3))) is True
    ai.generate.assert_awaited_once()
    ai.repair.assert_awaited_once()
    with database.connect() as connection:
        generation = connection.execute("SELECT * FROM ai_generations").fetchone()
        outbox = connection.execute("SELECT * FROM outbox_messages").fetchone()
    assert outbox["text"] == "Réparé"
    assert generation["repair_attempted"] == 1
    assert generation["fallback_used"] == 0
    assert generation["validation_error_type"] == "invalid_json"
    assert (generation["input_tokens"], generation["output_tokens"]) == (30, 12)
    assert generation["estimated_cost_usd"] == "0.000054"


def test_second_invalid_generation_uses_fallback_without_second_repair(
    tmp_path: Path,
) -> None:
    database, user_id = seeded_database(tmp_path)
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    buffer_messages(database, user_id, ["Salut"], now)
    ai = Mock(spec=OpenAIClient)
    ai.generate = AsyncMock(return_value=AIResponse("invalid", "first", 1, 1))
    ai.repair = AsyncMock(return_value=AIResponse("still invalid", "repair", 2, 2))
    worker = ConversationWorker(database, ai, "unknown", context_builder=builder())

    assert asyncio.run(worker.process_once(now + timedelta(seconds=3))) is True
    ai.repair.assert_awaited_once()
    with database.connect() as connection:
        generation = connection.execute("SELECT * FROM ai_generations").fetchone()
        outbox = connection.execute("SELECT * FROM outbox_messages").fetchone()
    assert outbox["text"] == (
        "Не получилось нормально сформулировать ответ. Напиши ещё раз, пожалуйста."
    )
    assert generation["repair_attempted"] == 1
    assert generation["fallback_used"] == 1
    assert generation["validation_error_type"] == "invalid_json"
    assert generation["estimated_cost_usd"] is None


def test_missing_chat_id_does_not_call_openai(tmp_path: Path) -> None:
    database, user_id = seeded_database(tmp_path)
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    buffer_messages(database, user_id, ["Salut"], now)
    with database.connect() as connection:
        connection.execute("UPDATE users SET telegram_chat_id = NULL")
    ai = Mock(spec=OpenAIClient)
    ai.generate = AsyncMock()
    ai.repair = AsyncMock()
    worker = ConversationWorker(database, ai, "model", context_builder=builder())

    assert asyncio.run(worker.process_once(now + timedelta(seconds=3))) is True
    ai.generate.assert_not_awaited()
    ai.repair.assert_not_awaited()


def test_duplicate_telegram_update_causes_only_one_ai_call(tmp_path: Path) -> None:
    database = Database(str(tmp_path / "duplicate.db"))
    database.initialize()
    service = IncomingMessageService(
        database,
        UserRepository(),
        TelegramUpdateRepository(),
        MessageRepository(),
        ConversationBufferRepository(),
    )
    now = datetime.now(UTC)
    update = Update(
        update_id=900,
        message=Message(
            message_id=901,
            date=now,
            chat=Chat(id=4242, type="private"),
            from_user=User(id=42, is_bot=False, first_name="Jean"),
            text="Salut",
        ),
    )
    assert service.register(update) is True
    assert service.register(update) is False
    ai = Mock(spec=OpenAIClient)
    ai.generate = AsyncMock(return_value=AIResponse(valid_reply(), "response", 1, 1))
    ai.repair = AsyncMock()
    worker = ConversationWorker(database, ai, "unknown", context_builder=builder())

    assert asyncio.run(worker.process_once(now + timedelta(seconds=5))) is True
    assert asyncio.run(worker.process_once(now + timedelta(seconds=5))) is False
    ai.generate.assert_awaited_once()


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
