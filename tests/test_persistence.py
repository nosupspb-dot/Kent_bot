"""Integration tests for migrations and Telegram update lifecycle."""

import asyncio
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiogram.types import Chat, Message, TelegramObject, Update, User

from kent.bot.middleware import PersistUpdateMiddleware
from kent.db import Database
from kent.db.migrations import apply_migrations
from kent.repositories import (
    ConversationBufferRepository,
    MessageRepository,
    TelegramUpdateRepository,
    UserRepository,
)
from kent.services import IncomingMessageService


def make_service(path: Path) -> tuple[Database, IncomingMessageService]:
    database = Database(str(path))
    database.initialize()
    return database, IncomingMessageService(
        database,
        UserRepository(),
        TelegramUpdateRepository(),
        MessageRepository(),
        ConversationBufferRepository(),
    )


def text_update(update_id: int = 100, message_id: int = 200) -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=message_id,
            date=datetime(2026, 8, 3, tzinfo=UTC),
            chat=Chat(id=42, type="private"),
            from_user=User(
                id=42,
                is_bot=False,
                username="jean_test",
                first_name="Jean",
                last_name="Test",
                language_code="fr",
            ),
            text="Bonjour !",
        ),
    )


def outbound_message() -> Message:
    return Message(
        message_id=300,
        date=datetime(2026, 8, 3, tzinfo=UTC),
        chat=Chat(id=42, type="private"),
        from_user=User(id=7, is_bot=True, first_name="Kent"),
        text="Сообщение получено.",
    )


def table_columns(connection: sqlite3.Connection, table: str) -> list[str]:
    return [str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")]


def test_initialization_applies_named_sql_migration_and_enables_wal(
    tmp_path: Path,
) -> None:
    database, _ = make_service(tmp_path / "nested" / "kent.db")

    with database.connect() as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert [
            row[0]
            for row in connection.execute(
                "SELECT filename FROM schema_migrations ORDER BY filename"
            )
        ] == [
            "001_core.sql",
            "002_queues.sql",
            "003_ai.sql",
            "004_dialogue_core.sql",
            "005_memory_relationships.sql",
            "006_kent_life.sql",
            "007_initiative.sql",
            "008_voice.sql",
            "009_voice_rarity.sql",
            "010_voice_input.sql",
        ]
        assert table_columns(connection, "users") == [
            "id",
            "telegram_user_id",
            "username",
            "first_name",
            "last_name",
            "language_code",
            "created_at",
            "updated_at",
            "telegram_chat_id",
        ]
        assert table_columns(connection, "telegram_updates") == [
            "update_id",
            "telegram_user_id",
            "received_at",
            "processed_at",
            "status",
            "error_type",
        ]
        assert table_columns(connection, "messages") == [
            "id",
            "user_id",
            "telegram_update_id",
            "direction",
            "message_type",
            "text",
            "telegram_message_id",
            "created_at",
        ]


def test_migration_file_is_atomic(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    source = Path(__file__).parents[1] / "migrations" / "001_core.sql"
    shutil.copy(source, migrations / source.name)
    (migrations / "002_broken.sql").write_text(
        "CREATE TABLE should_roll_back (id INTEGER);\nINVALID SQL;\n",
        encoding="utf-8",
    )
    connection = sqlite3.connect(tmp_path / "atomic.db")

    with pytest.raises(sqlite3.OperationalError):
        apply_migrations(connection, migrations)

    assert (
        connection.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name = 'should_roll_back'"
        ).fetchone()[0]
        == 0
    )
    assert (
        connection.execute(
            "SELECT COUNT(*) FROM schema_migrations WHERE filename = '002_broken.sql'"
        ).fetchone()[0]
        == 0
    )
    connection.close()


def test_migration_004_preserves_old_user_with_null_chat_id(tmp_path: Path) -> None:
    old_migrations = tmp_path / "old_migrations"
    old_migrations.mkdir()
    source = Path(__file__).parents[1] / "migrations"
    for filename in ("001_core.sql", "002_queues.sql", "003_ai.sql"):
        shutil.copy(source / filename, old_migrations / filename)
    connection = sqlite3.connect(tmp_path / "old.db")
    apply_migrations(connection, old_migrations)
    now = datetime(2026, 8, 3, tzinfo=UTC).isoformat()
    connection.execute(
        """INSERT INTO users(telegram_user_id, telegram_chat_id, first_name,
        created_at, updated_at) VALUES (42, NULL, 'Legacy', ?, ?)""",
        (now, now),
    )
    connection.commit()

    apply_migrations(connection, source)

    legacy = connection.execute(
        "SELECT first_name, telegram_chat_id FROM users WHERE telegram_user_id=42"
    ).fetchone()
    assert legacy == ("Legacy", None)
    assert "next_attempt_at" in table_columns(connection, "outbox_messages")
    indexes = {
        row[1] for row in connection.execute("PRAGMA index_list(outbox_messages)")
    }
    assert "idx_outbox_pending_next_attempt" in indexes
    connection.close()


def test_success_flow_keeps_received_during_handler_then_saves_outbound(
    tmp_path: Path,
) -> None:
    database, service = make_service(tmp_path / "kent.db")
    middleware = PersistUpdateMiddleware(service)
    update = text_update()
    calls = 0

    async def handler(event: TelegramObject, data: dict[str, Any]) -> Message:
        nonlocal calls
        calls += 1
        with database.connect() as connection:
            stored = connection.execute(
                """SELECT status, processed_at FROM telegram_updates
                WHERE update_id = 100"""
            ).fetchone()
        assert tuple(stored) == ("received", None)
        return outbound_message()

    assert asyncio.run(middleware(handler, update, {})).text == "Сообщение получено."

    with database.connect() as connection:
        user = connection.execute("SELECT * FROM users").fetchone()
        stored_update = connection.execute("SELECT * FROM telegram_updates").fetchone()
        messages = connection.execute("SELECT * FROM messages ORDER BY id").fetchall()

    assert calls == 1
    assert user["telegram_user_id"] == 42
    assert user["username"] == "jean_test"
    assert user["first_name"] == "Jean"
    assert user["last_name"] == "Test"
    assert user["language_code"] == "fr"
    assert stored_update["telegram_user_id"] == 42
    assert stored_update["status"] == "processed"
    assert stored_update["processed_at"] is not None
    assert stored_update["error_type"] is None
    assert [message["direction"] for message in messages] == ["inbound", "outbound"]
    assert messages[0]["telegram_update_id"] == 100
    assert messages[0]["text"] == "Bonjour !"
    assert messages[1]["text"] == "Сообщение получено."
    assert messages[1]["telegram_message_id"] == 300


def test_duplicate_update_is_not_dispatched(tmp_path: Path) -> None:
    database, service = make_service(tmp_path / "kent.db")
    middleware = PersistUpdateMiddleware(service)
    update = text_update()
    calls = 0

    async def handler(event: TelegramObject, data: dict[str, Any]) -> Message:
        nonlocal calls
        calls += 1
        return outbound_message()

    asyncio.run(middleware(handler, update, {}))
    assert asyncio.run(middleware(handler, update, {})) is None
    assert calls == 1
    with database.connect() as connection:
        assert (
            connection.execute("SELECT COUNT(*) FROM scheduled_jobs").fetchone()[0] == 1
        )


def test_new_update_refreshes_missing_chat_id(tmp_path: Path) -> None:
    database, service = make_service(tmp_path / "kent.db")
    update = text_update()
    assert service.register(update) is True
    with database.connect() as connection:
        connection.execute("UPDATE users SET telegram_chat_id = NULL")
    refreshed = text_update(update_id=101, message_id=201)
    assert service.register(refreshed) is True
    with database.connect() as connection:
        chat_id = connection.execute(
            "SELECT telegram_chat_id FROM users WHERE telegram_user_id = 42"
        ).fetchone()[0]
    assert chat_id == 42


def test_handler_failure_marks_update_failed_with_exception_type_only(
    tmp_path: Path,
) -> None:
    database, service = make_service(tmp_path / "kent.db")
    middleware = PersistUpdateMiddleware(service)
    secret = "private exception detail"

    async def handler(event: TelegramObject, data: dict[str, Any]) -> None:
        raise RuntimeError(secret)

    with pytest.raises(RuntimeError, match=secret):
        asyncio.run(middleware(handler, text_update(), {}))

    with database.connect() as connection:
        stored = connection.execute("SELECT * FROM telegram_updates").fetchone()
        messages = connection.execute("SELECT * FROM messages").fetchall()

    assert stored["status"] == "failed"
    assert stored["processed_at"] is not None
    assert stored["error_type"] == "RuntimeError"
    assert secret not in tuple(value for value in stored if isinstance(value, str))
    assert [message["direction"] for message in messages] == ["inbound"]


def test_non_message_update_id_is_still_processed(tmp_path: Path) -> None:
    database, service = make_service(tmp_path / "kent.db")
    middleware = PersistUpdateMiddleware(service)

    async def handler(event: TelegramObject, data: dict[str, Any]) -> None:
        return None

    asyncio.run(middleware(handler, Update(update_id=777), {}))

    with database.connect() as connection:
        stored = connection.execute("SELECT * FROM telegram_updates").fetchone()
        assert stored["update_id"] == 777
        assert stored["telegram_user_id"] is None
        assert stored["status"] == "processed"
        assert connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
