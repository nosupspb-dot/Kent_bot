"""Tests for application configuration."""

import pytest

from kent.config import AppConfig


def test_config_uses_defaults() -> None:
    assert AppConfig.from_env({}) == AppConfig(
        app_env="development",
        log_level="INFO",
        telegram_bot_token=None,
        kent_database_path="data/kent.db",
    )


def test_config_reads_environment() -> None:
    config = AppConfig.from_env(
        {
            "APP_ENV": "test",
            "LOG_LEVEL": "debug",
            "TELEGRAM_BOT_TOKEN": "123456:secret",
            "KENT_DATABASE_PATH": "/tmp/kent-test.db",
        }
    )

    assert config.app_env == "test"
    assert config.log_level == "DEBUG"
    assert config.telegram_bot_token == "123456:secret"
    assert config.kent_database_path == "/tmp/kent-test.db"


@pytest.mark.parametrize("value", ["", "   "])
def test_config_rejects_empty_database_path(value: str) -> None:
    with pytest.raises(ValueError, match="KENT_DATABASE_PATH"):
        AppConfig.from_env({"KENT_DATABASE_PATH": value})


@pytest.mark.parametrize("value", [None, "", "   "])
def test_config_rejects_missing_or_empty_token_at_transport_start(
    value: str | None,
) -> None:
    environ = {} if value is None else {"TELEGRAM_BOT_TOKEN": value}

    with pytest.raises(ValueError, match="required and must not be empty"):
        AppConfig.from_env(environ).require_telegram_bot_token()


def test_config_repr_never_contains_token() -> None:
    token = "123456:very-secret-token"

    assert token not in repr(AppConfig.from_env({"TELEGRAM_BOT_TOKEN": token}))


def test_config_rejects_invalid_log_level() -> None:
    with pytest.raises(ValueError, match="Invalid LOG_LEVEL"):
        AppConfig.from_env({"LOG_LEVEL": "verbose"})
