"""Consume due conversation jobs and generate durable Kent replies."""

import asyncio
import json
import logging
from datetime import UTC, datetime

from kent.ai import OpenAIClient
from kent.db import Database
from kent.repositories import (
    AIGenerationRepository,
    ConversationBufferRepository,
    OutboxRepository,
    ScheduledJobRepository,
)
from kent.services import ScheduledJobService

_LOGGER = logging.getLogger(__name__)


class InvalidJobPayloadError(ValueError):
    """A scheduled conversation payload lacks a valid buffer identifier."""


class ConversationWorker:
    """Turn one claimed conversation buffer into one idempotent outbox item."""

    def __init__(
        self,
        database: Database,
        ai_client: OpenAIClient,
        model: str,
        *,
        poll_interval: float = 0.5,
    ) -> None:
        self._database = database
        self._ai_client = ai_client
        self._model = model
        self._poll_interval = poll_interval
        self._jobs = ScheduledJobService(database, ScheduledJobRepository())
        self._buffers = ConversationBufferRepository()
        self._generations = AIGenerationRepository()
        self._outbox = OutboxRepository()

    async def process_once(self, now: datetime | None = None) -> bool:
        """Process at most one due job; contain failures for the main loop."""
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        job = self._jobs.claim_due(current)
        if job is None:
            return False
        try:
            buffer_id = self._buffer_id(job.payload)
            with self._database.connect() as connection:
                messages = self._buffers.texts(connection, buffer_id)
                if not messages:
                    raise InvalidJobPayloadError("conversation buffer is empty")
                self._generations.start(
                    connection,
                    job_id=job.id,
                    model=self._model,
                    now=current.isoformat(),
                )

            # Deliberately no SQLite transaction is held across this network await.
            response = await self._ai_client.generate(messages)

            completed_at = datetime.now(UTC).isoformat()
            with self._database.connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                self._generations.complete(
                    connection, job_id=job.id, response=response, now=completed_at
                )
                self._outbox.enqueue(
                    connection,
                    user_id=job.user_id,
                    text=response.text,
                    idempotency_key=f"ai-job:{job.id}",
                    now=completed_at,
                )
                ScheduledJobRepository().finish(
                    connection, job_id=job.id, now=completed_at
                )
            return True
        except asyncio.CancelledError:
            raise
        except Exception as exception:
            error_type = type(exception).__name__
            failed_at = datetime.now(UTC).isoformat()
            with self._database.connect() as connection:
                self._generations.fail(
                    connection,
                    job_id=job.id,
                    error_type=error_type,
                    now=failed_at,
                )
            self._jobs.fail(job.id, exception)
            _LOGGER.warning(
                "conversation job failed (job_id=%s, error_type=%s)",
                job.id,
                error_type,
            )
            return True

    async def run(self) -> None:
        """Poll at a bounded rate until cancelled."""
        while True:
            processed = await self.process_once()
            if not processed:
                await asyncio.sleep(self._poll_interval)

    @staticmethod
    def _buffer_id(payload: str) -> int:
        try:
            parsed = json.loads(payload)
            buffer_id = parsed["buffer_id"]
        except (json.JSONDecodeError, KeyError, TypeError) as exception:
            raise InvalidJobPayloadError(
                "invalid conversation job payload"
            ) from exception
        if (
            isinstance(buffer_id, bool)
            or not isinstance(buffer_id, int)
            or buffer_id <= 0
        ):
            raise InvalidJobPayloadError("invalid conversation buffer id")
        return int(buffer_id)
