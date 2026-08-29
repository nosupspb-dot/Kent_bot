"""SQL persistence for durable buffers, jobs, and outgoing messages."""

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class QueueItem:
    """A claimed job or outbox item."""

    id: int
    user_id: int
    payload: str
    attempts: int
    delivery_type: str = "text"
    asset_path: str | None = None


class ConversationBufferRepository:
    """Combine unprocessed messages from one user into one pending buffer."""

    def append(
        self,
        connection: sqlite3.Connection,
        *,
        user_id: int,
        message_id: int,
        message_at: str,
        due_at: str,
        now: str,
    ) -> int:
        connection.execute(
            """UPDATE conversation_buffers SET state='processing', updated_at=?
            WHERE state='pending' AND user_id=? AND scheduled_job_id IN (
                SELECT id FROM scheduled_jobs WHERE status!='pending')""",
            (now, user_id),
        )
        row = connection.execute(
            """SELECT cb.id, cb.scheduled_job_id FROM conversation_buffers cb
            JOIN scheduled_jobs sj ON sj.id = cb.scheduled_job_id
            WHERE cb.user_id = ? AND cb.state = 'pending' AND sj.status = 'pending'""",
            (user_id,),
        ).fetchone()
        if row is None:
            key = f"conversation:{user_id}:{message_id}"
            job = connection.execute(
                """INSERT INTO scheduled_jobs(
                    user_id, job_type, due_at, payload_json, idempotency_key,
                    created_at, updated_at
                ) VALUES (?, 'conversation', ?, '{}', ?, ?, ?)""",
                (user_id, due_at, key, now, now),
            )
            if job.lastrowid is None:
                raise RuntimeError("Scheduled job insert did not return an id")
            job_id = job.lastrowid
            buffer_cursor = connection.execute(
                """INSERT INTO conversation_buffers(
                    user_id, first_message_at, last_message_at, scheduled_job_id,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (user_id, message_at, message_at, job_id, now, now),
            )
            if buffer_cursor.lastrowid is None:
                raise RuntimeError("Conversation buffer insert did not return an id")
            buffer_id = buffer_cursor.lastrowid
            connection.execute(
                "UPDATE scheduled_jobs SET payload_json = ? WHERE id = ?",
                (f'{{"buffer_id":{buffer_id}}}', job_id),
            )
        else:
            buffer_id, job_id = int(row[0]), int(row[1])
            connection.execute(
                """UPDATE conversation_buffers
                SET last_message_at = ?, updated_at = ? WHERE id = ?""",
                (message_at, now, buffer_id),
            )
            connection.execute(
                """UPDATE scheduled_jobs
                SET due_at = CASE WHEN due_at > ? THEN due_at ELSE ? END,
                    updated_at = ?
                WHERE id = ? AND status = 'pending'""",
                (due_at, due_at, now, job_id),
            )
        connection.execute(
            """INSERT INTO conversation_buffer_messages(buffer_id, message_id)
            VALUES (?, ?) ON CONFLICT(message_id) DO NOTHING""",
            (buffer_id, message_id),
        )
        return buffer_id

    def texts(self, connection: sqlite3.Connection, buffer_id: int) -> list[str]:
        rows = connection.execute(
            """SELECT messages.text FROM conversation_buffer_messages
            JOIN messages ON messages.id = conversation_buffer_messages.message_id
            WHERE buffer_id = ? ORDER BY messages.id""",
            (buffer_id,),
        )
        return [str(row[0]) for row in rows if row[0] is not None]


class ScheduledJobRepository:
    """Claim due work atomically and apply bounded retry transitions."""

    def claim_due(
        self,
        connection: sqlite3.Connection,
        *,
        now: str,
        stale_before: str,
        job_type: str = "conversation",
    ) -> QueueItem | None:
        connection.execute(
            """UPDATE scheduled_jobs
            SET status = 'failed', locked_at = NULL, updated_at = ?
            WHERE status = 'processing' AND locked_at <= ? AND job_type = ?
                AND attempts >= max_attempts""",
            (now, stale_before, job_type),
        )
        connection.execute(
            """UPDATE conversation_buffers SET state = 'failed', updated_at = ?
            WHERE state = 'processing' AND scheduled_job_id IN (
                SELECT id FROM scheduled_jobs WHERE status = 'failed')""",
            (now,),
        )
        row = connection.execute(
            """UPDATE scheduled_jobs SET status = 'processing', locked_at = ?,
                attempts = attempts + 1, updated_at = ?
            WHERE id = (SELECT id FROM scheduled_jobs
                WHERE job_type = ? AND attempts < max_attempts AND (
                    (status = 'pending' AND due_at <= ?)
                    OR (status = 'processing' AND locked_at <= ?)
                ) ORDER BY due_at, id LIMIT 1)
            RETURNING id, user_id, payload_json, attempts""",
            (now, now, job_type, now, stale_before),
        ).fetchone()
        if row is not None:
            connection.execute(
                """UPDATE conversation_buffers SET state = 'processing', updated_at = ?
                WHERE scheduled_job_id = ? AND state = 'pending'""",
                (now, int(row[0])),
            )
        return (
            None
            if row is None
            else QueueItem(int(row[0]), int(row[1]), str(row[2]), int(row[3]))
        )

    def finish(self, connection: sqlite3.Connection, *, job_id: int, now: str) -> None:
        connection.execute(
            """UPDATE scheduled_jobs SET status = 'sent', locked_at = NULL,
            updated_at = ? WHERE id = ? AND status = 'processing'""",
            (now, job_id),
        )
        connection.execute(
            """UPDATE conversation_buffers SET state = 'sent', updated_at = ?
            WHERE scheduled_job_id = ? AND state = 'processing'""",
            (now, job_id),
        )

    def retry(
        self, connection: sqlite3.Connection, *, job_id: int, now: str, error_type: str
    ) -> None:
        connection.execute(
            """UPDATE scheduled_jobs
            SET status = CASE
                    WHEN attempts >= max_attempts THEN 'failed' ELSE 'pending' END,
                locked_at = NULL, last_error_type = ?, updated_at = ?
            WHERE id = ? AND status = 'processing'""",
            (error_type, now, job_id),
        )
        connection.execute(
            """UPDATE scheduled_jobs
            SET due_at = strftime('%Y-%m-%dT%H:%M:%S', ?, '+5 seconds') || '+00:00'
            WHERE id = ? AND status = 'pending'""",
            (now, job_id),
        )
        connection.execute(
            """UPDATE conversation_buffers
            SET state = CASE
                WHEN (SELECT status FROM scheduled_jobs WHERE id = ?) = 'failed'
                THEN 'failed' ELSE 'pending' END,
                updated_at = ?
            WHERE scheduled_job_id = ? AND state = 'processing'""",
            (job_id, now, job_id),
        )

    def fail_terminal(
        self, connection: sqlite3.Connection, *, job_id: int, now: str, error_type: str
    ) -> None:
        """Fail claimed work without making another paid attempt possible."""
        connection.execute(
            """UPDATE scheduled_jobs
            SET status = 'failed', locked_at = NULL, last_error_type = ?, updated_at = ?
            WHERE id = ? AND status = 'processing'""",
            (error_type, now, job_id),
        )
        connection.execute(
            """UPDATE conversation_buffers SET state = 'failed', updated_at = ?
            WHERE scheduled_job_id = ? AND state = 'processing'""",
            (now, job_id),
        )


class OutboxRepository:
    """Persist responses until a transport confirms delivery."""

    def enqueue(
        self,
        connection: sqlite3.Connection,
        *,
        user_id: int,
        text: str,
        idempotency_key: str,
        now: str,
        reply_to_message_id: int | None = None,
        delivery_type: str = "text",
        asset_path: str | None = None,
    ) -> int:
        connection.execute(
            """INSERT INTO outbox_messages(user_id, text, reply_to_message_id,
            idempotency_key, created_at, updated_at, delivery_type, asset_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(idempotency_key) DO NOTHING""",
            (
                user_id,
                text,
                reply_to_message_id,
                idempotency_key,
                now,
                now,
                delivery_type,
                asset_path,
            ),
        )
        row = connection.execute(
            "SELECT id FROM outbox_messages WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Outbox enqueue did not return an id")
        return int(row[0])

    def claim(
        self, connection: sqlite3.Connection, *, now: str, stale_before: str
    ) -> QueueItem | None:
        connection.execute(
            """UPDATE outbox_messages
            SET status = 'failed', locked_at = NULL, next_attempt_at = NULL,
                updated_at = ?
            WHERE status = 'processing' AND locked_at <= ?
                AND attempts >= max_attempts""",
            (now, stale_before),
        )
        row = connection.execute(
            """UPDATE outbox_messages
                SET status = 'processing', attempts = attempts + 1,
                locked_at = ?, updated_at = ?
                WHERE id = (SELECT id FROM outbox_messages
                WHERE attempts < max_attempts AND (
                    (status = 'pending' AND (
                        next_attempt_at IS NULL OR next_attempt_at <= ?))
                    OR (status = 'processing' AND locked_at <= ?)
                ) AND NOT (delivery_type = 'voice' AND
                    (asset_path IS NULL OR asset_path = 'pending'))
                ORDER BY created_at, id LIMIT 1)
            RETURNING id, user_id, text, attempts, delivery_type, asset_path""",
            (now, now, now, stale_before),
        ).fetchone()
        return (
            None
            if row is None
            else QueueItem(
                int(row[0]),
                int(row[1]),
                str(row[2]),
                int(row[3]),
                str(row[4]),
                None if row[5] is None else str(row[5]),
            )
        )

    def sent(
        self,
        connection: sqlite3.Connection,
        *,
        outbox_id: int,
        telegram_message_id: int,
        now: str,
    ) -> None:
        connection.execute(
            """UPDATE outbox_messages SET status = 'sent', sent_at = ?,
            telegram_message_id = ?, locked_at = NULL, next_attempt_at = NULL,
            updated_at = ?
            WHERE id = ? AND status = 'processing'""",
            (now, telegram_message_id, now, outbox_id),
        )

    def retry(
        self,
        connection: sqlite3.Connection,
        *,
        outbox_id: int,
        now: str,
        error_type: str,
    ) -> None:
        connection.execute(
            """UPDATE outbox_messages
            SET status = CASE
                    WHEN attempts >= max_attempts THEN 'failed' ELSE 'pending' END,
                locked_at = NULL, last_error_type = ?, updated_at = ?,
                next_attempt_at = CASE WHEN attempts >= max_attempts THEN NULL
                    ELSE strftime('%Y-%m-%dT%H:%M:%S', ?, '+5 seconds')
                        || '+00:00' END
            WHERE id = ? AND status = 'processing'""",
            (error_type, now, now, outbox_id),
        )
