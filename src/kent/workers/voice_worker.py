# ruff: noqa: E501
"""Create each paid speech asset once, then hand it to the existing outbox."""

import asyncio
import json
import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic

from kent.db import Database
from kent.repositories import ScheduledJobRepository
from kent.services import ScheduledJobService
from kent.services.tts import TTSProvider

_LOGGER = logging.getLogger(__name__)


class VoiceSynthesisWorker:
    def __init__(
        self,
        database: Database,
        provider: TTSProvider,
        directory: str,
        *,
        poll_interval: float = 0.5,
    ) -> None:
        self.database, self.provider = database, provider
        self.directory, self.interval = Path(directory), poll_interval
        self.jobs = ScheduledJobService(database, ScheduledJobRepository())

    async def process_once(self) -> bool:
        job = self.jobs.claim_due(job_type="voice_synthesis")
        if job is None:
            return False
        try:
            voice_id = int(json.loads(job.payload)["voice_generation_id"])
            with self.database.connect() as connection:
                row = connection.execute(
                    "SELECT transcript,status,local_audio_path FROM voice_generations WHERE id=?",
                    (voice_id,),
                ).fetchone()
            if row is None:
                raise ValueError("missing voice generation")
            transcript, status, existing = str(row[0]), str(row[1]), row[2]
            # A crash after the atomic file replace must never purchase speech again.
            path = self.directory / f"voice_{voice_id}.opus"
            if (
                status in {"synthesized", "sent"}
                or (existing and Path(str(existing)).is_file())
                or path.is_file()
            ):
                self._finalize(job.id, voice_id, path)
                return True
            started = monotonic()
            audio = await self.provider.synthesize(transcript)
            self.directory.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(audio.data)
            os.replace(temporary, path)
            latency = round((monotonic() - started) * 1000)
            self._finalize(
                job.id, voice_id, path, latency, audio.input_tokens, audio.output_tokens
            )
            _LOGGER.info(
                "voice synthesis succeeded (voice_id=%s, input_length=%s, latency_ms=%s)",
                voice_id,
                len(transcript),
                latency,
            )
            return True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            with self.database.connect() as connection:
                failed = connection.execute(
                    "UPDATE voice_generations SET attempts=attempts+1,error_type=?,status=CASE WHEN attempts+1>=max_attempts THEN 'failed' ELSE 'pending' END,updated_at=? WHERE id=(SELECT json_extract(payload_json,'$.voice_generation_id') FROM scheduled_jobs WHERE id=?)",
                    (type(exc).__name__, datetime.now(UTC).isoformat(), job.id),
                )
                if failed.rowcount:
                    connection.execute(
                        "UPDATE outbox_messages SET status='failed',locked_at=NULL,next_attempt_at=NULL,updated_at=? WHERE id=(SELECT outbox_message_id FROM voice_generations WHERE id=(SELECT json_extract(payload_json,'$.voice_generation_id') FROM scheduled_jobs WHERE id=?)) AND (SELECT status FROM voice_generations WHERE id=(SELECT json_extract(payload_json,'$.voice_generation_id') FROM scheduled_jobs WHERE id=?))='failed'",
                        (datetime.now(UTC).isoformat(), job.id, job.id),
                    )
            self.jobs.fail(job.id, exc)
            _LOGGER.warning(
                "voice synthesis failed (job_id=%s, error_type=%s)",
                job.id,
                type(exc).__name__,
            )
            return True

    def _finalize(
        self,
        job_id: int,
        voice_id: int,
        path: Path,
        latency_ms: int | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT outbox_message_id FROM voice_generations WHERE id=?",
                (voice_id,),
            ).fetchone()
            assert row is not None
            if row[0] is None:
                raise RuntimeError("voice generation has no durable outbox")
            outbox_id = int(row[0])
            connection.execute(
                "UPDATE outbox_messages SET asset_path=?,updated_at=? WHERE id=? AND delivery_type='voice'",
                (str(path), now, outbox_id),
            )
            connection.execute(
                "UPDATE voice_generations SET status='synthesized',local_audio_path=?,latency_ms=COALESCE(?,latency_ms),usage_input_tokens=COALESCE(?,usage_input_tokens),usage_output_tokens=COALESCE(?,usage_output_tokens),updated_at=? WHERE id=?",
                (
                    str(path),
                    latency_ms,
                    input_tokens,
                    output_tokens,
                    now,
                    voice_id,
                ),
            )
            connection.execute(
                "UPDATE initiatives SET outbox_message_id=? WHERE id=(SELECT source_id FROM voice_generations WHERE id=? AND source_type='initiative')",
                (outbox_id, voice_id),
            )
            ScheduledJobRepository().finish(connection, job_id=job_id, now=now)

    def cleanup(self, *, older_than_days: int = 7) -> int:
        cutoff = (datetime.now(UTC) - timedelta(days=older_than_days)).isoformat()
        removed = 0
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT local_audio_path FROM voice_generations WHERE status IN ('sent','failed') AND updated_at<? AND local_audio_path IS NOT NULL",
                (cutoff,),
            ).fetchall()
            for row in rows:
                path = Path(str(row[0]))
                if path.is_file():
                    path.unlink()
                    removed += 1
        return removed

    async def run(self) -> None:
        while True:
            if not await self.process_once():
                await asyncio.sleep(self.interval)


__all__ = ["VoiceSynthesisWorker"]
