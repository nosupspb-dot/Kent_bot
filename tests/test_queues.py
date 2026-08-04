"""Integration tests for durable buffers, scheduled work, and outbox delivery."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from kent.db import Database
from kent.repositories import (
    ConversationBufferRepository,
    OutboxRepository,
    ScheduledJobRepository,
)
from kent.services import (
    ConversationBufferService,
    OutboxService,
    ScheduledJobService,
)


def database_with_user(tmp_path: Path) -> tuple[Database, int]:
    database = Database(str(tmp_path / "kent.db"))
    database.initialize()
    now = datetime(2026, 8, 3, tzinfo=UTC).isoformat()
    with database.connect() as connection:
        cursor = connection.execute(
            """INSERT INTO users(telegram_user_id, first_name, created_at, updated_at)
            VALUES (42, 'Jean', ?, ?)""",
            (now, now),
        )
    assert cursor.lastrowid is not None
    return database, cursor.lastrowid


def add_inbound_message(
    connection: sqlite3.Connection, user_id: int, update_id: int, now: datetime
) -> int:
    connection.execute(
        """INSERT INTO telegram_updates(
            update_id, telegram_user_id, received_at, status)
        VALUES (?, 42, ?, 'received')""",
        (update_id, now.isoformat()),
    )
    cursor = connection.execute(
        """INSERT INTO messages(user_id, telegram_update_id, direction,
        message_type, text, created_at) VALUES (?, ?, 'inbound', 'text', ?, ?)""",
        (user_id, update_id, f"message {update_id}", now.isoformat()),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def test_quick_messages_share_one_buffer_and_move_due_time(tmp_path: Path) -> None:
    database, user_id = database_with_user(tmp_path)
    service = ConversationBufferService(
        database, ConversationBufferRepository(), quiet_period=timedelta(seconds=5)
    )
    first = datetime(2026, 8, 3, 12, tzinfo=UTC)
    with database.connect() as connection:
        first_id = add_inbound_message(connection, user_id, 1, first)
        second_id = add_inbound_message(
            connection, user_id, 2, first + timedelta(seconds=1)
        )

    buffer_id = service.append(
        user_id=user_id, message_id=first_id, message_at=first, now=first
    )
    assert (
        service.append(
            user_id=user_id,
            message_id=second_id,
            message_at=first + timedelta(seconds=1),
            now=first + timedelta(seconds=1),
        )
        == buffer_id
    )

    with database.connect() as connection:
        assert ConversationBufferRepository().texts(connection, buffer_id) == [
            "message 1",
            "message 2",
        ]
        assert (
            connection.execute("SELECT COUNT(*) FROM conversation_buffers").fetchone()[
                0
            ]
            == 1
        )
        due_at = connection.execute("SELECT due_at FROM scheduled_jobs").fetchone()[0]
    assert due_at == (first + timedelta(seconds=6)).isoformat()


def test_future_job_survives_reopening_database(tmp_path: Path) -> None:
    database, user_id = database_with_user(tmp_path)
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    with database.connect() as connection:
        message_id = add_inbound_message(connection, user_id, 1, now)
    ConversationBufferService(database, ConversationBufferRepository()).append(
        user_id=user_id, message_id=message_id, message_at=now, now=now
    )

    reopened = Database(str(tmp_path / "kent.db"))
    reopened.initialize()
    jobs = ScheduledJobService(reopened, ScheduledJobRepository())
    assert jobs.claim_due(now + timedelta(seconds=1)) is None
    claimed = jobs.claim_due(now + timedelta(seconds=3))
    assert claimed is not None
    assert claimed.user_id == user_id
    assert claimed.payload == '{"buffer_id":1}'


def test_stale_processing_job_is_reclaimed_after_restart(tmp_path: Path) -> None:
    database, user_id = database_with_user(tmp_path)
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    with database.connect() as connection:
        message_id = add_inbound_message(connection, user_id, 1, now)
    ConversationBufferService(database, ConversationBufferRepository()).append(
        user_id=user_id, message_id=message_id, message_at=now, now=now
    )
    first_worker = ScheduledJobService(
        database,
        ScheduledJobRepository(),
        lease_duration=timedelta(seconds=30),
    )
    first_claim = first_worker.claim_due(now + timedelta(seconds=2))
    assert first_claim is not None
    assert first_claim.attempts == 1

    reopened = Database(str(tmp_path / "kent.db"))
    reopened.initialize()
    restarted_worker = ScheduledJobService(
        reopened,
        ScheduledJobRepository(),
        lease_duration=timedelta(seconds=30),
    )
    assert restarted_worker.claim_due(now + timedelta(seconds=31)) is None
    reclaimed = restarted_worker.claim_due(now + timedelta(seconds=33))
    assert reclaimed is not None
    assert reclaimed.id == first_claim.id
    assert reclaimed.attempts == 2

    restarted_worker.finish(reclaimed.id, now + timedelta(seconds=34))
    with reopened.connect() as connection:
        row = connection.execute(
            "SELECT status, locked_at FROM scheduled_jobs WHERE id = ?",
            (reclaimed.id,),
        ).fetchone()
    assert tuple(row) == ("sent", None)


def test_outbox_is_idempotent_and_waits_for_confirmation(tmp_path: Path) -> None:
    database, user_id = database_with_user(tmp_path)
    outbox = OutboxService(database, OutboxRepository())
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    first_id = outbox.enqueue(
        user_id=user_id, text="Bonjour", idempotency_key="reply:1", now=now
    )
    assert (
        outbox.enqueue(
            user_id=user_id,
            text="ignored duplicate",
            idempotency_key="reply:1",
            now=now,
        )
        == first_id
    )

    claimed = outbox.claim(now)
    assert claimed is not None
    assert claimed.payload == "Bonjour"
    with database.connect() as connection:
        assert (
            connection.execute(
                "SELECT status FROM outbox_messages WHERE id = ?", (first_id,)
            ).fetchone()[0]
            == "processing"
        )

    outbox.confirm_sent(first_id, telegram_message_id=900, now=now)
    with database.connect() as connection:
        row = connection.execute(
            "SELECT status, telegram_message_id, sent_at FROM outbox_messages"
        ).fetchone()
    assert tuple(row) == ("sent", 900, now.isoformat())


def test_outbox_retry_is_bounded_and_records_only_error_type(tmp_path: Path) -> None:
    database, user_id = database_with_user(tmp_path)
    outbox = OutboxService(database, OutboxRepository())
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    outbox_id = outbox.enqueue(
        user_id=user_id, text="Bonjour", idempotency_key="reply:retry", now=now
    )

    with database.connect() as connection:
        created_at = connection.execute(
            "SELECT created_at FROM outbox_messages WHERE id = ?", (outbox_id,)
        ).fetchone()[0]

    for attempt in range(3):
        attempt_at = now + timedelta(seconds=attempt * 6)
        assert outbox.claim(attempt_at) is not None
        outbox.fail(outbox_id, RuntimeError("private data"), attempt_at)
        if attempt == 0:
            assert outbox.claim(attempt_at + timedelta(seconds=4)) is None
            assert outbox.claim(attempt_at + timedelta(seconds=5)) is not None
            # Return the probe claim to pending before continuing the bounded loop.
            outbox.fail(
                outbox_id,
                RuntimeError("private data"),
                attempt_at + timedelta(seconds=5),
            )
            break

    with database.connect() as connection:
        row = connection.execute(
            """SELECT status, attempts, last_error_type, created_at, next_attempt_at
            FROM outbox_messages"""
        ).fetchone()
    assert tuple(row[:4]) == ("pending", 2, "RuntimeError", created_at)
    assert row[4] is not None

    final_at = now + timedelta(seconds=11)
    assert outbox.claim(final_at) is not None
    outbox.fail(outbox_id, RuntimeError("private data"), final_at)
    assert outbox.claim(final_at + timedelta(minutes=1)) is None
    with database.connect() as connection:
        terminal = connection.execute(
            """SELECT status, attempts, created_at, next_attempt_at
            FROM outbox_messages"""
        ).fetchone()
    assert tuple(terminal) == ("failed", 3, created_at, None)


def test_stale_processing_outbox_is_reclaimed_after_restart(tmp_path: Path) -> None:
    database, user_id = database_with_user(tmp_path)
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    first_worker = OutboxService(
        database, OutboxRepository(), lease_duration=timedelta(seconds=30)
    )
    outbox_id = first_worker.enqueue(
        user_id=user_id, text="Bonjour", idempotency_key="reply:restart", now=now
    )
    first_claim = first_worker.claim(now)
    assert first_claim is not None
    assert first_claim.attempts == 1

    reopened = Database(str(tmp_path / "kent.db"))
    reopened.initialize()
    restarted_worker = OutboxService(
        reopened, OutboxRepository(), lease_duration=timedelta(seconds=30)
    )
    assert restarted_worker.claim(now + timedelta(seconds=29)) is None
    reclaimed = restarted_worker.claim(now + timedelta(seconds=31))
    assert reclaimed is not None
    assert reclaimed.id == outbox_id
    assert reclaimed.attempts == 2

    restarted_worker.confirm_sent(
        reclaimed.id, telegram_message_id=901, now=now + timedelta(seconds=32)
    )
    with reopened.connect() as connection:
        row = connection.execute(
            "SELECT status, locked_at FROM outbox_messages WHERE id = ?",
            (reclaimed.id,),
        ).fetchone()
    assert tuple(row) == ("sent", None)


def test_retry_does_not_reorder_sent_conversation_history(tmp_path: Path) -> None:
    database, user_id = database_with_user(tmp_path)
    outbox = OutboxService(database, OutboxRepository())
    now = datetime(2026, 8, 3, 12, tzinfo=UTC)
    first = outbox.enqueue(
        user_id=user_id, text="first", idempotency_key="history:first", now=now
    )
    assert outbox.claim(now) is not None
    outbox.fail(first, RuntimeError(), now)
    with database.connect() as connection:
        connection.execute(
            """UPDATE outbox_messages SET status='sent', next_attempt_at=NULL
            WHERE id=?""",
            (first,),
        )
    second = outbox.enqueue(
        user_id=user_id,
        text="second",
        idempotency_key="history:second",
        now=now + timedelta(seconds=1),
    )
    with database.connect() as connection:
        connection.execute(
            "UPDATE outbox_messages SET status='sent' WHERE id=?", (second,)
        )
        history = connection.execute(
            """SELECT text FROM outbox_messages WHERE status='sent'
            ORDER BY created_at, id"""
        ).fetchall()
    assert [row[0] for row in history] == ["first", "second"]
