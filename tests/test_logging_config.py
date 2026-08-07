"""Tests for safe local logging."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from kent.config import AppConfig
from kent.logging_config import configure_logging


def _config(tmp_path: Path) -> AppConfig:
    return AppConfig.from_env(
        {
            "TELEGRAM_BOT_TOKEN": "telegram-super-secret",
            "OPENAI_API_KEY": "openai-super-secret",
            "KENT_DATABASE_PATH": str(tmp_path / "kent.db"),
        }
    )


def test_log_directory_is_created(tmp_path: Path) -> None:
    log_directory = tmp_path / "nested" / "logs"

    configure_logging(_config(tmp_path), log_directory)

    assert log_directory.is_dir()
    assert (log_directory / "kent.log").is_file()


def test_rotating_file_handler_is_configured(tmp_path: Path) -> None:
    configure_logging(_config(tmp_path), tmp_path / "logs")

    handlers = [
        handler
        for handler in logging.getLogger().handlers
        if isinstance(handler, RotatingFileHandler)
    ]
    assert len(handlers) == 1
    assert handlers[0].maxBytes == 5 * 1024 * 1024
    assert handlers[0].backupCount == 3
    assert handlers[0].encoding is not None
    assert handlers[0].encoding.lower().replace("-", "") == "utf8"


def test_user_text_and_secrets_are_absent_from_diagnostic_log(tmp_path: Path) -> None:
    log_directory = tmp_path / "logs"
    configure_logging(_config(tmp_path), log_directory)
    logger = logging.getLogger("kent.diagnostic")
    full_user_text = "Это полный приватный текст пользователя"

    logger.info(
        "diagnostic completed; accidental secret=%s",
        "telegram-super-secret",
        extra={"user_text": full_user_text},
    )
    for handler in logging.getLogger().handlers:
        handler.flush()
    content = (log_directory / "kent.log").read_text(encoding="utf-8")

    assert full_user_text not in content
    assert "telegram-super-secret" not in content
    assert "[REDACTED]" in content
