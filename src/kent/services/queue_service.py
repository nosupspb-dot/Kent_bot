"""Transactional application services for durable message queues."""

from datetime import UTC, datetime, timedelta

from kent.db import Database
from kent.repositories import (
    ConversationBufferRepository,
    OutboxRepository,
    QueueItem,
    ScheduledJobRepository,
)


class ConversationBufferService:
    """Group quick consecutive inbound messages and schedule their processing."""

    def __init__(
        self,
        database: Database,
        buffers: ConversationBufferRepository,
        *,
        quiet_period: timedelta = timedelta(seconds=2),
    ) -> None:
        self._database = database
        self._buffers = buffers
        self._quiet_period = quiet_period

    def append(
        self,
        *,
        user_id: int,
        message_id: int,
        message_at: datetime,
        now: datetime | None = None,
    ) -> int:
        """Append to the user's pending buffer and move its due time forward."""
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        due_at = current + self._quiet_period
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._buffers.append(
                connection,
                user_id=user_id,
                message_id=message_id,
                message_at=message_at.astimezone(UTC).isoformat(),
                due_at=due_at.isoformat(),
                now=current.isoformat(),
            )


class ScheduledJobService:
    """Expose durable job claiming and bounded retry as short transactions."""

    def __init__(
        self,
        database: Database,
        jobs: ScheduledJobRepository,
        *,
        lease_duration: timedelta = timedelta(minutes=5),
    ) -> None:
        self._database = database
        self._jobs = jobs
        self._lease_duration = lease_duration

    def claim_due(self, now: datetime | None = None) -> QueueItem | None:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._jobs.claim_due(
                connection,
                now=current.isoformat(),
                stale_before=(current - self._lease_duration).isoformat(),
            )

    def finish(self, job_id: int, now: datetime | None = None) -> None:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        with self._database.connect() as connection:
            self._jobs.finish(connection, job_id=job_id, now=current.isoformat())

    def fail(
        self, job_id: int, exception: Exception, now: datetime | None = None
    ) -> None:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        with self._database.connect() as connection:
            self._jobs.retry(
                connection,
                job_id=job_id,
                now=current.isoformat(),
                error_type=type(exception).__name__,
            )


class OutboxService:
    """Keep transport-ready responses durable until confirmed as sent."""

    def __init__(
        self,
        database: Database,
        outbox: OutboxRepository,
        *,
        lease_duration: timedelta = timedelta(minutes=5),
    ) -> None:
        self._database = database
        self._outbox = outbox
        self._lease_duration = lease_duration

    def enqueue(
        self,
        *,
        user_id: int,
        text: str,
        idempotency_key: str,
        reply_to_message_id: int | None = None,
        now: datetime | None = None,
    ) -> int:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        with self._database.connect() as connection:
            return self._outbox.enqueue(
                connection,
                user_id=user_id,
                text=text,
                idempotency_key=idempotency_key,
                reply_to_message_id=reply_to_message_id,
                now=current.isoformat(),
            )

    def claim(self, now: datetime | None = None) -> QueueItem | None:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._outbox.claim(
                connection,
                now=current.isoformat(),
                stale_before=(current - self._lease_duration).isoformat(),
            )

    def confirm_sent(
        self,
        outbox_id: int,
        telegram_message_id: int,
        now: datetime | None = None,
    ) -> None:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        with self._database.connect() as connection:
            self._outbox.sent(
                connection,
                outbox_id=outbox_id,
                telegram_message_id=telegram_message_id,
                now=current.isoformat(),
            )

    def fail(
        self, outbox_id: int, exception: Exception, now: datetime | None = None
    ) -> None:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        with self._database.connect() as connection:
            self._outbox.retry(
                connection,
                outbox_id=outbox_id,
                now=current.isoformat(),
                error_type=type(exception).__name__,
            )
