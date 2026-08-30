"""Offline tests for the local startup doctor."""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path
from unittest.mock import patch

from kent.doctor import run_doctor


def _environment(tmp_path: Path) -> dict[str, str]:
    return {
        "TELEGRAM_BOT_TOKEN": "telegram-super-secret",
        "OPENAI_API_KEY": "openai-super-secret",
        "OPENAI_MODEL": "gpt-5-mini",
        "KENT_RUNTIME_MODE": "fast_test",
        "KENT_TIMEZONE": "Europe/Paris",
        "KENT_DATABASE_PATH": str(tmp_path / "kent.db"),
    }


def test_doctor_succeeds_with_valid_configuration(tmp_path: Path) -> None:
    output = io.StringIO()

    result = run_doctor(_environment(tmp_path), output)

    assert result == 0
    assert "[OK] Migrations" in output.getvalue()
    assert "[OK] Resources" in output.getvalue()
    assert output.getvalue().endswith("Kent is ready to start.\n")


def test_doctor_fails_without_telegram_token(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    del environment["TELEGRAM_BOT_TOKEN"]
    output = io.StringIO()

    assert run_doctor(environment, output) == 1
    assert "TELEGRAM_BOT_TOKEN is not configured" in output.getvalue()


def test_doctor_fails_without_openai_key(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    del environment["OPENAI_API_KEY"]
    output = io.StringIO()

    assert run_doctor(environment, output) == 1
    assert "OPENAI_API_KEY is not configured" in output.getvalue()


def test_doctor_never_discloses_secrets(tmp_path: Path) -> None:
    environment = _environment(tmp_path)
    output = io.StringIO()

    run_doctor(environment, output)

    assert environment["TELEGRAM_BOT_TOKEN"] not in output.getvalue()
    assert environment["OPENAI_API_KEY"] not in output.getvalue()


def test_doctor_applies_every_migration(tmp_path: Path) -> None:
    environment = _environment(tmp_path)

    assert run_doctor(environment, io.StringIO()) == 0
    with sqlite3.connect(environment["KENT_DATABASE_PATH"]) as connection:
        applied = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()
    assert applied is not None
    assert applied[0] == 10


def test_doctor_checks_packaged_resources(tmp_path: Path) -> None:
    with patch("kent.doctor.load_canon", side_effect=ValueError("canon unavailable")):
        output = io.StringIO()
        result = run_doctor(_environment(tmp_path), output)

    assert result == 1
    assert "canon unavailable" in output.getvalue()
    assert "Kent is ready" not in output.getvalue()
