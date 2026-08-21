"""Voice v1 stays durable and completely offline under test."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

from aiogram import Bot

from kent.ai.response import OPENAI_RESPONSE_SCHEMA, RESPONSE_SCHEMA
from kent.db import Database
from kent.services.tts import SpeechAudio
from kent.services.voice import enqueue_voice_generation, wants_voice
from kent.workers import OutboxWorker, VoiceSynthesisWorker


def seeded(tmp_path: Path) -> tuple[Database, int]:
    database = Database(str(tmp_path / "kent.db"))
    database.initialize()
    now = datetime.now(UTC).isoformat()
    with database.connect() as connection:
        cursor = connection.execute(
            """INSERT INTO users(telegram_user_id,telegram_chat_id,first_name,
            created_at,updated_at) VALUES(42,4242,'Jean',?,?)""",
            (now, now),
        )
    assert cursor.lastrowid is not None
    return database, int(cursor.lastrowid)


def test_voice_decision_respects_disabled_mode_override_and_limit() -> None:
    assert not wants_voice(
        "voice", enabled=False, mode="auto", text="коротко", limit=600
    )
    assert not wants_voice(
        "voice", enabled=True, mode="auto", text="x" * 601, limit=600
    )
    assert wants_voice("text", enabled=True, mode="always", text="коротко", limit=600)
    assert not wants_voice("voice", enabled=True, mode="off", text="коротко", limit=600)


def test_structured_output_v4_requires_delivery_mode() -> None:
    assert "delivery_mode" in RESPONSE_SCHEMA["required"]
    assert OPENAI_RESPONSE_SCHEMA["properties"]["delivery_mode"]["enum"] == [
        "text",
        "voice",
    ]


def test_synthesis_is_idempotent_and_saves_opus(tmp_path: Path) -> None:
    database, user_id = seeded(tmp_path)
    now = datetime.now(UTC).isoformat()
    with database.connect() as connection:
        voice_id = enqueue_voice_generation(
            connection,
            user_id=user_id,
            source_type="conversation",
            source_id=9,
            transcript="Короткая реплика",
            model="gpt-4o-mini-tts",
            voice="cedar",
            audio_format="opus",
            now=now,
        )
        # Restart/replay cannot create another paid job.
        assert (
            enqueue_voice_generation(
                connection,
                user_id=user_id,
                source_type="conversation",
                source_id=9,
                transcript="Короткая реплика",
                model="gpt-4o-mini-tts",
                voice="cedar",
                audio_format="opus",
                now=now,
            )
            == voice_id
        )
    provider = SimpleNamespace(
        synthesize=AsyncMock(return_value=SpeechAudio(b"OggS-opus"))
    )
    worker = VoiceSynthesisWorker(database, provider, str(tmp_path / "voice"))
    assert asyncio.run(worker.process_once())
    assert provider.synthesize.await_count == 1
    assert (tmp_path / "voice" / f"voice_{voice_id}.opus").read_bytes() == b"OggS-opus"
    # There is no second synthesis job to claim after a restart.
    restarted = VoiceSynthesisWorker(database, provider, str(tmp_path / "voice"))
    assert not asyncio.run(restarted.process_once())
    assert provider.synthesize.await_count == 1


def test_telegram_voice_retry_reuses_asset_without_tts(tmp_path: Path) -> None:
    database, user_id = seeded(tmp_path)
    asset = tmp_path / "voice.opus"
    asset.write_bytes(b"OggS")
    now = datetime.now(UTC).isoformat()
    with database.connect() as connection:
        connection.execute(
            """INSERT INTO outbox_messages(user_id,text,idempotency_key,created_at,
            updated_at,delivery_type,asset_path) VALUES(?,?,?,?,?,'voice',?)""",
            (user_id, "transcript", "voice:1", now, now, str(asset)),
        )
    bot = SimpleNamespace(
        send_voice=AsyncMock(
            side_effect=[RuntimeError("telegram"), SimpleNamespace(message_id=77)]
        ),
        send_message=AsyncMock(),
    )
    worker = OutboxWorker(database, cast(Bot, bot))
    assert asyncio.run(worker.process_once())
    # Make bounded retry immediately due; delivery alone is retried.
    with database.connect() as connection:
        connection.execute("UPDATE outbox_messages SET next_attempt_at=?", (now,))
    assert asyncio.run(worker.process_once())
    assert bot.send_voice.await_count == 2
    bot.send_message.assert_not_awaited()
    with database.connect() as connection:
        row = connection.execute(
            "SELECT status,telegram_message_id FROM outbox_messages"
        ).fetchone()
    assert tuple(row) == ("sent", 77)


def test_voice_policy_language_and_spelling_guards() -> None:
    policy = (
        Path(__file__).parents[1] / "src/kent/resources/kent_voice_policy_v1.txt"
    ).read_text()
    assert "преимущественно на русском" in policy
    assert "Длинный монолог полностью на французском запрещён" in policy
    assert "естественным современным французским произношением" in policy
    assert "естественным русским произношением" in policy
    assert "Не исправляй и не комментируй опечатки или орфографию" in policy
