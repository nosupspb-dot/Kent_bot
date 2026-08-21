"""Transactional application services for durable message queues."""

import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Protocol

from kent.db import Database
from kent.repositories import (
    ConversationBufferRepository,
    OutboxRepository,
    QueueItem,
    ScheduledJobRepository,
)


class DelayPlannerProtocol(Protocol):
    def plan(
        self,
        *,
        scheduled_job_id: int,
        user_id: int,
        requested_at: datetime,
        idempotency_key: str,
        bypass_reason: str = "none",
    ) -> object: ...

    def plan_in_connection(
        self,
        connection: sqlite3.Connection,
        *,
        scheduled_job_id: int,
        user_id: int,
        requested_at: datetime,
        idempotency_key: str,
        bypass_reason: str = "none",
        minimum_due_at: datetime | None = None,
    ) -> object: ...


class UrgencyClassifierProtocol(Protocol):
    def is_urgent_safety(self, text: str) -> bool: ...


class ConversationBufferService:
    """Group quick consecutive inbound messages and schedule their processing."""

    def __init__(
        self,
        database: Database,
        buffers: ConversationBufferRepository,
        *,
        quiet_period: timedelta = timedelta(seconds=2),
        delay_planner: DelayPlannerProtocol | None = None,
        urgency_classifier: UrgencyClassifierProtocol | None = None,
    ) -> None:
        self._database = database
        self._buffers = buffers
        self._quiet_period = quiet_period
        self._delay_planner = delay_planner
        self._urgency_classifier = urgency_classifier

    def append(
        self,
        *,
        user_id: int,
        message_id: int,
        message_at: datetime,
        now: datetime | None = None,
    ) -> int:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self.append_in_connection(
                connection,
                user_id=user_id,
                message_id=message_id,
                message_text=None,
                message_at=message_at,
                now=current,
            )

    def append_in_connection(
        self,
        connection: sqlite3.Connection,
        *,
        user_id: int,
        message_id: int,
        message_text: str | None,
        message_at: datetime,
        now: datetime,
    ) -> int:
        """Append and plan delay atomically on an existing write connection."""
        current = now.astimezone(UTC)
        quiet_due = current + self._quiet_period
        buffer_id = self._buffers.append(
            connection,
            user_id=user_id,
            message_id=message_id,
            message_at=message_at.astimezone(UTC).isoformat(),
            due_at=quiet_due.isoformat(),
            now=current.isoformat(),
        )
        if self._delay_planner is not None:
            row = connection.execute(
                "SELECT scheduled_job_id FROM conversation_buffers WHERE id=?",
                (buffer_id,),
            ).fetchone()
            job_id = int(row[0])
            key = connection.execute(
                "SELECT idempotency_key FROM scheduled_jobs WHERE id=?", (job_id,)
            ).fetchone()[0]
            bypass = (
                "urgent_safety"
                if self._urgency_classifier is not None
                and self._urgency_classifier.is_urgent_safety(message_text or "")
                else "none"
            )
            self._delay_planner.plan_in_connection(
                connection,
                scheduled_job_id=job_id,
                user_id=user_id,
                requested_at=current,
                idempotency_key=str(key),
                bypass_reason=bypass,
                minimum_due_at=quiet_due,
            )
        return buffer_id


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

    def claim_due(
        self, now: datetime | None = None, *, job_type: str = "conversation"
    ) -> QueueItem | None:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._jobs.claim_due(
                connection,
                now=current.isoformat(),
                stale_before=(current - self._lease_duration).isoformat(),
                job_type=job_type,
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
        delivery_type: str = "text",
        asset_path: str | None = None,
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
                delivery_type=delivery_type,
                asset_path=asset_path,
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
