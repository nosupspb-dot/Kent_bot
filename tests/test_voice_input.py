"""Voice Input v1 durability and language-preserving regression tests."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
from aiogram.types import Chat, Message, Update, User, Voice

from kent.db import Database
from kent.repositories import (
    ConversationBufferRepository,
    MessageRepository,
    TelegramUpdateRepository,
    UserRepository,
)
from kent.services import IncomingMessageService
from kent.workers.voice_transcription_worker import VoiceTranscriptionWorker


class FakeTelegram:
    calls = 0

    async def download(self, file_id: str, destination: Path) -> None:
        self.calls += 1
        destination.write_bytes(b"OggS opus")


class FakeSTT:
    def __init__(self, text: str) -> None:
        self.text, self.calls = text, 0

    async def transcribe(self, path: Path) -> str:
        assert path.suffix == ".ogg"
        self.calls += 1
        return self.text


def service(
    tmp_path: Path, *, enabled: bool = True
) -> tuple[Database, IncomingMessageService]:
    database = Database(str(tmp_path / "kent.db"))
    database.initialize()
    return database, IncomingMessageService(
        database, UserRepository(), TelegramUpdateRepository(), MessageRepository(),
        ConversationBufferRepository(), stt_enabled=enabled,
    )


def voice_update(update_id: int = 501) -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=601, date=datetime(2026, 8, 30, tzinfo=UTC),
            chat=Chat(id=42, type="private"),
            from_user=User(id=42, is_bot=False, first_name="Jean"),
            voice=Voice(file_id="telegram-file", file_unique_id="unique", duration=12),
        ),
    )


def test_voice_registration_is_exactly_once(tmp_path: Path) -> None:
    database, incoming = service(tmp_path)
    assert incoming.register(voice_update()) is True
    assert incoming.register(voice_update()) is False
    with database.connect() as connection:
        count = connection.execute(
            "SELECT count(*) FROM voice_transcriptions"
        ).fetchone()[0]
        row = connection.execute(
            """SELECT count(*),idempotency_key FROM scheduled_jobs
            WHERE job_type='voice_transcription'"""
        ).fetchone()
    assert count == 1
    assert tuple(row) == (1, "voice-transcription:501")


@pytest.mark.parametrize(
    "transcript", ["Сегодня устал", "Ça va bien", "Сегодня je suis fatigué"]
)
def test_worker_preserves_transcript_and_deletes_audio(
    tmp_path: Path, transcript: str
) -> None:
    database, incoming = service(tmp_path)
    incoming.register(voice_update())
    stt, telegram = FakeSTT(transcript), FakeTelegram()
    worker = VoiceTranscriptionWorker(
        database, stt, telegram, incoming, str(tmp_path / "audio")
    )
    assert asyncio.run(worker.process_once()) is True
    with database.connect() as connection:
        message = connection.execute(
            "SELECT message_type,text,telegram_message_id FROM messages"
        ).fetchone()
        buffered = connection.execute(
            "SELECT count(*) FROM conversation_buffer_messages"
        ).fetchone()[0]
    assert tuple(message) == ("voice", transcript, 601)
    assert buffered == 1
    assert stt.calls == 1
    assert not list((tmp_path / "audio").glob("*"))


def test_retry_after_downstream_failure_reuses_transcript(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database, incoming = service(tmp_path)
    incoming.register(voice_update())
    stt = FakeSTT("Привет")
    worker = VoiceTranscriptionWorker(
        database, stt, FakeTelegram(), incoming, str(tmp_path / "audio")
    )
    original = incoming.ingest_inbound_message
    def fail(*args: object, **kwargs: object) -> int:
        raise RuntimeError

    monkeypatch.setattr(incoming, "ingest_inbound_message", fail)
    asyncio.run(worker.process_once())
    monkeypatch.setattr(incoming, "ingest_inbound_message", original)
    with database.connect() as connection:
        connection.execute(
            "UPDATE scheduled_jobs SET due_at='2000-01-01T00:00:00+00:00'"
        )
    asyncio.run(worker.process_once())
    assert stt.calls == 1
    with database.connect() as connection:
        status = connection.execute(
            "SELECT status FROM voice_transcriptions"
        ).fetchone()[0]
    assert status == "consumed"


def test_empty_transcript_never_enters_messages(tmp_path: Path) -> None:
    database, incoming = service(tmp_path)
    incoming.register(voice_update())
    worker = VoiceTranscriptionWorker(
        database, FakeSTT("   "), FakeTelegram(), incoming, str(tmp_path / "audio")
    )
    asyncio.run(worker.process_once())
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM messages").fetchone()[0] == 0
