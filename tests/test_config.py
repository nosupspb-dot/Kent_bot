"""Tests for application configuration."""

import pytest

from kent.config import AppConfig


def test_config_uses_defaults() -> None:
    assert AppConfig.from_env({}) == AppConfig(
        app_env="development",
        log_level="INFO",
        telegram_bot_token=None,
        openai_api_key=None,
        openai_model="gpt-5-mini",
        kent_database_path="data/kent.db",
    )


def test_config_reads_environment() -> None:
    config = AppConfig.from_env(
        {
            "APP_ENV": "test",
            "LOG_LEVEL": "debug",
            "TELEGRAM_BOT_TOKEN": "123456:secret",
            "KENT_DATABASE_PATH": "/tmp/kent-test.db",
            "OPENAI_API_KEY": "sk-private",
            "OPENAI_MODEL": "gpt-test",
        }
    )

    assert config.app_env == "test"
    assert config.log_level == "DEBUG"
    assert config.telegram_bot_token == "123456:secret"
    assert config.kent_database_path == "/tmp/kent-test.db"
    assert config.openai_api_key == "sk-private"
    assert config.openai_model == "gpt-test"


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


def test_openai_key_never_appears_in_config_repr() -> None:
    key = "sk-extremely-private"
    assert key not in repr(AppConfig.from_env({"OPENAI_API_KEY": key}))


def test_config_rejects_invalid_log_level() -> None:
    with pytest.raises(ValueError, match="Invalid LOG_LEVEL"):
        AppConfig.from_env({"LOG_LEVEL": "verbose"})
