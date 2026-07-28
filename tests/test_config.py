"""Tests for application configuration."""

import pytest

from kent.config import AppConfig


def test_config_uses_defaults() -> None:
    assert AppConfig.from_env({}) == AppConfig(
        app_env="development",
        log_level="INFO",
    )


def test_config_reads_environment() -> None:
    config = AppConfig.from_env({"APP_ENV": "test", "LOG_LEVEL": "debug"})

    assert config.app_env == "test"
    assert config.log_level == "DEBUG"


def test_config_rejects_invalid_log_level() -> None:
    with pytest.raises(ValueError, match="Invalid LOG_LEVEL"):
        AppConfig.from_env({"LOG_LEVEL": "verbose"})
