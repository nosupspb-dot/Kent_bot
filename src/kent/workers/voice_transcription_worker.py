"""Durable inbound voice download, transcription, and conversation ingestion."""

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from aiogram import Bot

from kent.db import Database
from kent.repositories import ScheduledJobRepository
from kent.services.incoming_message_service import IncomingMessageService
from kent.services.queue_service import ScheduledJobService
from kent.services.stt import STTProvider

_LOGGER = logging.getLogger(__name__)
_FAILURE_TEXT = "Не смог разобрать голосовое. Попробуй отправить ещё раз."


class TelegramFileProvider(Protocol):
    async def download(self, file_id: str, destination: Path) -> None: ...


class AiogramTelegramFileProvider:
    def __init__(self, bot: Bot) -> None:
        self._bot = bot

    async def download(self, file_id: str, destination: Path) -> None:
        telegram_file = await self._bot.get_file(file_id)
        if telegram_file.file_path is None:
            raise RuntimeError("Telegram file path is missing")
        await self._bot.download_file(telegram_file.file_path, destination=destination)


class VoiceTranscriptionWorker:
    def __init__(
        self, database: Database, provider: STTProvider,
        telegram: TelegramFileProvider, incoming: IncomingMessageService,
        directory: str, *, poll_interval: float = 0.5,
    ) -> None:
        self.database, self.provider, self.telegram, self.incoming = (
            database, provider, telegram, incoming
        )
        self.directory = Path(directory)
        self.interval = poll_interval
        self.jobs = ScheduledJobService(database, ScheduledJobRepository())

    async def process_once(self) -> bool:
        job = self.jobs.claim_due(job_type="voice_transcription")
        if job is None:
            return False
        voice_id = int(json.loads(job.payload)["voice_transcription_id"])
        path = self.directory / f"voice_{voice_id}.ogg"
        try:
            with self.database.connect() as connection:
                row = connection.execute(
                    """SELECT user_id,telegram_update_id,telegram_message_id,
                    telegram_file_id,status,transcript,created_at
                    FROM voice_transcriptions WHERE id=?""", (voice_id,)
                ).fetchone()
            if row is None:
                raise RuntimeError("Voice transcription is missing")
            user_id, update_id, message_id = int(row[0]), int(row[1]), int(row[2])
            transcript = None if row[5] is None else str(row[5])
            if transcript is None:
                self.directory.mkdir(parents=True, exist_ok=True)
                await self.telegram.download(str(row[3]), path)
                transcript = (await self.provider.transcribe(path)).strip()
                if not transcript:
                    raise ValueError("EmptyTranscript")
                now = datetime.now(UTC).isoformat()
                with self.database.connect() as connection:
                    connection.execute(
                        """UPDATE voice_transcriptions SET transcript=?,
                        status='transcribed',transcribed_at=?,updated_at=?,locked_at=NULL
                        WHERE id=? AND transcript IS NULL""",
                        (transcript, now, now, voice_id),
                    )
                path.unlink(missing_ok=True)
            with self.database.connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                exists = connection.execute(
                    """SELECT 1 FROM messages
                    WHERE telegram_update_id=? AND message_type='voice'""",
                    (update_id,),
                ).fetchone()
                if exists is None:
                    self.incoming.ingest_inbound_message(
                        connection, user_id=user_id, telegram_update_id=update_id,
                        telegram_message_id=message_id, message_type="voice",
                        text=transcript, message_at=datetime.fromisoformat(str(row[6])),
                    )
                now = datetime.now(UTC).isoformat()
                connection.execute(
                    """UPDATE voice_transcriptions SET status='consumed',consumed_at=?,
                    updated_at=?,locked_at=NULL WHERE id=?""", (now, now, voice_id)
                )
                ScheduledJobRepository().finish(connection, job_id=job.id, now=now)
            _LOGGER.info(
                "voice transcription consumed (worker=voice-transcription "
                "voice_transcription_id=%s telegram_update_id=%s "
                "status=consumed attempt=%s)",
                voice_id, update_id, job.attempts,
            )
            return True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            path.unlink(missing_ok=True)
            self._fail(job.id, voice_id, exc)
            return True

    def _fail(self, job_id: int, voice_id: int, exc: Exception) -> None:
        now = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """UPDATE voice_transcriptions SET attempts=attempts+1,
                status=CASE WHEN attempts+1>=max_attempts THEN 'failed' ELSE
                CASE WHEN transcript IS NULL THEN 'pending' ELSE 'transcribed' END END,
                last_error_type=?,locked_at=NULL,updated_at=? WHERE id=?""",
                (type(exc).__name__, now, voice_id),
            )
            row = connection.execute(
                """SELECT user_id,telegram_update_id,status,attempts
                FROM voice_transcriptions WHERE id=?""",
                (voice_id,),
            ).fetchone()
            terminal = row is not None and str(row[2]) == "failed"
            if terminal:
                connection.execute(
                    """UPDATE scheduled_jobs SET status='failed',locked_at=NULL,
                    last_error_type=?,updated_at=? WHERE id=?""",
                    (type(exc).__name__, now, job_id),
                )
                connection.execute(
                    """INSERT INTO outbox_messages(user_id,text,status,idempotency_key,
                    created_at,updated_at) VALUES (?,?,'pending',?,?,?)
                    ON CONFLICT(idempotency_key) DO NOTHING""",
                    (int(row[0]), _FAILURE_TEXT,
                     f"voice-transcription-failed:{voice_id}", now, now),
                )
            else:
                ScheduledJobRepository().retry(
                    connection, job_id=job_id, now=now,
                    error_type=type(exc).__name__,
                )
        _LOGGER.warning(
            "voice transcription failed (worker=voice-transcription "
            "voice_transcription_id=%s telegram_update_id=%s status=%s "
            "error_type=%s attempt=%s)",
            voice_id, None if row is None else row[1],
            "failed" if terminal else "pending", type(exc).__name__,
            None if row is None else row[3],
        )

    async def run(self) -> None:
        while True:
            if not await self.process_once():
                await asyncio.sleep(self.interval)


__all__ = [
    "AiogramTelegramFileProvider",
    "TelegramFileProvider",
    "VoiceTranscriptionWorker",
]
