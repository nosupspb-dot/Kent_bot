"""Voice v1 stays durable and completely offline under test."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

from aiogram import Bot

from kent.ai.response import OPENAI_RESPONSE_SCHEMA, RESPONSE_SCHEMA
from kent.db import Database
from kent.services.tts import SpeechAudio
from kent.services.voice import (
    enqueue_voice_generation,
    record_spontaneous_voice,
    wants_voice,
)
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
    assert not wants_voice(
        "voice",
        enabled=True,
        mode="auto",
        text="коротко",
        limit=600,
        user_text="Ответь текстом, пожалуйста",
    )
    assert wants_voice(
        "text",
        enabled=True,
        mode="always",
        text="коротко",
        limit=600,
        user_text="без голосового",
    )
    assert wants_voice(
        "voice",
        enabled=True,
        mode="auto",
        text="Aujourd'hui",
        limit=600,
        user_text="Как произнести aujourd’hui?",
    )
    assert wants_voice(
        "voice",
        enabled=True,
        mode="auto",
        text="Хорошо",
        limit=600,
        user_text="Скажи это голосом",
    )
    assert not wants_voice(
        "voice",
        enabled=True,
        mode="auto",
        text="Salut, ça va ?",
        limit=600,
        user_text="Как дела?",
    )


def test_spontaneous_voice_rarity_is_persisted_and_restart_safe(
    tmp_path: Path,
) -> None:
    database, user_id = seeded(tmp_path)
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    with database.connect() as connection:
        for number in range(15):
            connection.execute(
                """INSERT INTO outbox_messages(user_id,text,idempotency_key,status,
                sent_at,created_at,updated_at) VALUES(?,?,?,'sent',?,?,?)""",
                (
                    user_id,
                    f"reply {number}",
                    f"reply:{number}",
                    (now - timedelta(hours=2)).isoformat(),
                    (now - timedelta(hours=2)).isoformat(),
                    now.isoformat(),
                ),
            )
        assert wants_voice(
            "voice",
            enabled=True,
            mode="auto",
            text="ordinary",
            limit=600,
            connection=connection,
            user_id=user_id,
            now=now.isoformat(),
        )
        record_spontaneous_voice(
            connection,
            user_id=user_id,
            source_type="conversation",
            source_id=100,
            now=now.isoformat(),
        )
    # A new connection models a process restart; the 24-hour gate remains closed.
    with database.connect() as connection:
        assert not wants_voice(
            "voice",
            enabled=True,
            mode="auto",
            text="ordinary",
            limit=600,
            connection=connection,
            user_id=user_id,
            now=(now + timedelta(hours=23)).isoformat(),
        )


def test_initiative_voice_is_limited_to_once_per_seven_days(tmp_path: Path) -> None:
    database, user_id = seeded(tmp_path)
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    with database.connect() as connection:
        assert wants_voice(
            "voice",
            enabled=True,
            mode="auto",
            text="initiative",
            limit=600,
            connection=connection,
            user_id=user_id,
            source_type="initiative",
            now=now.isoformat(),
        )
        record_spontaneous_voice(
            connection,
            user_id=user_id,
            source_type="initiative",
            source_id=200,
            now=now.isoformat(),
        )
        assert not wants_voice(
            "voice",
            enabled=True,
            mode="auto",
            text="initiative",
            limit=600,
            connection=connection,
            user_id=user_id,
            source_type="initiative",
            now=(now + timedelta(days=6)).isoformat(),
        )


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
        waiting = connection.execute(
            "SELECT id,asset_path,status FROM outbox_messages WHERE idempotency_key=?",
            (f"voice-outbox:{voice_id}",),
        ).fetchone()
        assert tuple(waiting) == (waiting[0], "pending", "pending")
        assert connection.execute(
            "SELECT outbox_message_id FROM voice_generations WHERE id=?", (voice_id,)
        ).fetchone()[0] == waiting[0]
    # A durable voice row is invisible to delivery until synthesis completes.
    bot = SimpleNamespace(send_voice=AsyncMock(), send_message=AsyncMock())
    assert not asyncio.run(OutboxWorker(database, cast(Bot, bot)).process_once())
    provider = SimpleNamespace(
        synthesize=AsyncMock(return_value=SpeechAudio(b"OggS-opus"))
    )
    worker = VoiceSynthesisWorker(database, provider, str(tmp_path / "voice"))
    assert asyncio.run(worker.process_once())
    assert provider.synthesize.await_count == 1
    with database.connect() as connection:
        ready = connection.execute(
            "SELECT id,asset_path FROM outbox_messages WHERE idempotency_key=?",
            (f"voice-outbox:{voice_id}",),
        ).fetchone()
    assert ready[0] == waiting[0]
    assert ready[1] == str(tmp_path / "voice" / f"voice_{voice_id}.opus")
    assert (tmp_path / "voice" / f"voice_{voice_id}.opus").read_bytes() == b"OggS-opus"
    # There is no second synthesis job to claim after a restart.
    restarted = VoiceSynthesisWorker(database, provider, str(tmp_path / "voice"))
    assert not asyncio.run(restarted.process_once())
    assert provider.synthesize.await_count == 1


def test_three_voice_generations_have_distinct_delivery_outboxes(
    tmp_path: Path,
) -> None:
    database, user_id = seeded(tmp_path)
    now = datetime.now(UTC).isoformat()
    with database.connect() as connection:
        voice_ids = [
            enqueue_voice_generation(
                connection,
                user_id=user_id,
                source_type="conversation",
                source_id=source_id,
                transcript=f"Réponse {source_id}",
                model="gpt-4o-mini-tts",
                voice="cedar",
                audio_format="opus",
                now=now,
            )
            for source_id in (71, 73, 74)
        ]
        rows = connection.execute(
            "SELECT outbox_message_id FROM voice_generations ORDER BY id"
        ).fetchall()
    assert len(voice_ids) == 3
    assert len({int(row[0]) for row in rows}) == 3


def test_terminal_tts_failure_fails_waiting_outbox(tmp_path: Path) -> None:
    database, user_id = seeded(tmp_path)
    now = datetime.now(UTC).isoformat()
    with database.connect() as connection:
        voice_id = enqueue_voice_generation(
            connection,
            user_id=user_id,
            source_type="conversation",
            source_id=82,
            transcript="Réponse",
            model="gpt-4o-mini-tts",
            voice="cedar",
            audio_format="opus",
            now=now,
        )
        connection.execute(
            "UPDATE voice_generations SET attempts=2 WHERE id=?", (voice_id,)
        )
    provider = SimpleNamespace(synthesize=AsyncMock(side_effect=RuntimeError("tts")))
    assert asyncio.run(
        VoiceSynthesisWorker(database, provider, str(tmp_path / "voice")).process_once()
    )
    with database.connect() as connection:
        row = connection.execute(
            """SELECT v.status,o.status FROM voice_generations v
            JOIN outbox_messages o ON o.id=v.outbox_message_id WHERE v.id=?""",
            (voice_id,),
        ).fetchone()
    assert tuple(row) == ("failed", "failed")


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
