"""Integration tests for SQLite migrations and Telegram ingestion."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from aiogram.types import Chat, Message, Update, User

from kent.db import Database
from kent.repositories import (
    MessageRepository,
    TelegramUpdateRepository,
    UserRepository,
)
from kent.services import IncomingMessageService


def make_service(path: Path) -> tuple[Database, IncomingMessageService]:
    database = Database(str(path))
    database.initialize()
    return database, IncomingMessageService(
        database, UserRepository(), TelegramUpdateRepository(), MessageRepository()
    )


def text_update(
    update_id: int = 100, message_id: int = 200, text: str = "Bonjour !"
) -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=message_id,
            date=datetime(2026, 8, 3, tzinfo=UTC),
            chat=Chat(id=42, type="private"),
            from_user=User(
                id=42,
                is_bot=False,
                first_name="Jean",
                last_name="Test",
                language_code="fr",
            ),
            text=text,
        ),
    )


def test_initialization_applies_migration_and_enables_wal(tmp_path: Path) -> None:
    database, _ = make_service(tmp_path / "nested" / "kent.db")

    with database.connect() as connection:
        mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        version = connection.execute(
            "SELECT version FROM schema_migrations"
        ).fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    assert mode == "wal"
    assert version == 1
    assert {"users", "telegram_updates", "messages"} <= tables


def test_text_update_is_stored_and_duplicate_is_ignored(tmp_path: Path) -> None:
    database, service = make_service(tmp_path / "kent.db")
    update = text_update()

    assert service.ingest(update) is True
    assert service.ingest(update) is False

    with database.connect() as connection:
        user = connection.execute("SELECT * FROM users").fetchone()
        stored_update = connection.execute("SELECT * FROM telegram_updates").fetchone()
        message = connection.execute("SELECT * FROM messages").fetchone()
        counts = tuple(
            connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("users", "telegram_updates", "messages")
        )

    assert counts == (1, 1, 1)
    assert user["telegram_user_id"] == 42
    assert user["display_name"] == "Jean Test"
    assert stored_update["update_id"] == 100
    assert stored_update["status"] == "processed"
    assert message["telegram_message_id"] == 200
    assert message["text"] == "Bonjour !"
    assert message["status"] == "received"


def test_non_message_update_id_is_still_stored(tmp_path: Path) -> None:
    database, service = make_service(tmp_path / "kent.db")

    assert service.ingest(Update(update_id=777)) is True

    with database.connect() as connection:
        update_count = connection.execute(
            "SELECT COUNT(*) FROM telegram_updates"
        ).fetchone()[0]
        message_count = connection.execute("SELECT COUNT(*) FROM messages").fetchone()[
            0
        ]

    assert update_count == 1
    assert message_count == 0


def test_failed_ingestion_rolls_back_update_claim(tmp_path: Path) -> None:
    database, service = make_service(tmp_path / "kent.db")
    assert service.ingest(text_update(text="first")) is True

    conflicting = text_update(update_id=101, text="conflict")
    try:
        service.ingest(conflicting)
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("Expected duplicate Telegram message constraint")

    with database.connect() as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM telegram_updates WHERE update_id = 101"
        ).fetchone()[0]
    assert count == 0
