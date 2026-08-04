"""User-isolated persisted context selection tests."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from kent.ai import load_canon
from kent.db import Database
from kent.services.context_builder import ContextBuilder


def setup_context_database(tmp_path: Path) -> tuple[Database, int, int, int]:
    database = Database(str(tmp_path / "context.db"))
    database.initialize()
    base = datetime(2026, 8, 4, tzinfo=UTC)
    with database.connect() as connection:
        user_ids = []
        for telegram_id in (10, 20):
            row = connection.execute(
                """INSERT INTO users(
                telegram_user_id, first_name, created_at, updated_at)
                VALUES (?, 'User', ?, ?)""",
                (telegram_id, base.isoformat(), base.isoformat()),
            )
            user_ids.append(int(row.lastrowid or 0))
        first, second = user_ids
        buffer_ids: dict[str, int] = {}
        update_id = 1
        for index, (user_id, state, text) in enumerate(
            [
                (first, "sent", "old sent"),
                (first, "failed", "failed private"),
                (first, "processing", "processing private"),
                (second, "sent", "other user private"),
                (first, "pending", "current one"),
                (first, "pending", "current two"),
            ]
        ):
            at = (base + timedelta(seconds=index)).isoformat()
            connection.execute(
                """INSERT INTO telegram_updates(update_id, received_at, status)
                VALUES (?, ?, 'processed')""",
                (update_id, at),
            )
            message = connection.execute(
                """INSERT INTO messages(user_id, telegram_update_id, direction,
                message_type, text, created_at)
                VALUES (?, ?, 'inbound', 'text', ?, ?)""",
                (user_id, update_id, text, at),
            )
            update_id += 1
            key = f"{user_id}:{state}"
            if state == "pending" and key in buffer_ids:
                buffer_id = buffer_ids[key]
            else:
                job = connection.execute(
                    """INSERT INTO scheduled_jobs(user_id, job_type, due_at,
                    payload_json, status, idempotency_key, created_at, updated_at)
                    VALUES (?, 'conversation', ?, '{}', ?, ?, ?, ?)""",
                    (
                        user_id,
                        at,
                        "sent" if state == "sent" else state,
                        f"job:{index}",
                        at,
                        at,
                    ),
                )
                buffer = connection.execute(
                    """INSERT INTO conversation_buffers(user_id, first_message_at,
                    last_message_at, scheduled_job_id, state, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (user_id, at, at, int(job.lastrowid or 0), state, at, at),
                )
                buffer_id = int(buffer.lastrowid or 0)
                buffer_ids[key] = buffer_id
            connection.execute(
                """INSERT INTO conversation_buffer_messages(buffer_id, message_id)
                VALUES (?, ?)""",
                (buffer_id, int(message.lastrowid or 0)),
            )
        sent_at = (base + timedelta(milliseconds=500)).isoformat()
        connection.execute(
            """INSERT INTO outbox_messages(user_id, text, status, idempotency_key,
            created_at, updated_at)
            VALUES (?, 'assistant sent', 'sent', 'sent:1', ?, ?)""",
            (first, sent_at, sent_at),
        )
        connection.execute(
            """INSERT INTO outbox_messages(user_id, text, status, idempotency_key,
            created_at, updated_at)
            VALUES (?, 'failed assistant', 'failed', 'failed:1', ?, ?)""",
            (first, sent_at, sent_at),
        )
    return database, first, second, buffer_ids[f"{first}:pending"]


def test_context_only_contains_sent_history_and_current_buffer(tmp_path: Path) -> None:
    database, user_id, _, current_buffer = setup_context_database(tmp_path)
    builder = ContextBuilder(load_canon(), "persona", "policy")
    with database.connect() as connection:
        context = builder.build(connection, user_id=user_id, buffer_id=current_buffer)
    assert [(item.role, item.content) for item in context.messages] == [
        ("user", "old sent"),
        ("assistant", "assistant sent"),
        ("user", "current one"),
        ("user", "current two"),
    ]
    combined = " ".join(item.content for item in context.messages)
    assert "failed" not in combined and "processing" not in combined
    assert combined.count("current one") == 1
    assert "other user" not in combined


def test_context_limits_prefer_newest_messages(tmp_path: Path) -> None:
    database, user_id, _, current_buffer = setup_context_database(tmp_path)
    with database.connect() as connection:
        limited = ContextBuilder(
            load_canon(), "persona", "policy", max_messages=2, max_characters=100
        ).build(connection, user_id=user_id, buffer_id=current_buffer)
        characters = ContextBuilder(
            load_canon(), "persona", "policy", max_messages=12, max_characters=11
        ).build(connection, user_id=user_id, buffer_id=current_buffer)
    assert [item.content for item in limited.messages] == ["current one", "current two"]
    assert [item.content for item in characters.messages] == ["current two"]
