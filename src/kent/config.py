"""Application configuration loaded from environment variables."""

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

_DEFAULT_APP_ENV = "development"
_DEFAULT_LOG_LEVEL = "INFO"
_DEFAULT_KENT_DATABASE_PATH = "data/kent.db"
_DEFAULT_OPENAI_MODEL = "gpt-5-mini"
_VALID_LOG_LEVELS = frozenset(logging.getLevelNamesMapping())


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Typed settings required by the foundation application."""

    app_env: str = _DEFAULT_APP_ENV
    log_level: str = _DEFAULT_LOG_LEVEL
    telegram_bot_token: str | None = field(default=None, repr=False)
    openai_api_key: str | None = field(default=None, repr=False)
    openai_model: str = _DEFAULT_OPENAI_MODEL
    kent_database_path: str = _DEFAULT_KENT_DATABASE_PATH

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "AppConfig":
        """Build settings from an environment mapping, or the process environment."""
        values = os.environ if environ is None else environ
        app_env = values.get("APP_ENV", _DEFAULT_APP_ENV)
        log_level = values.get("LOG_LEVEL", _DEFAULT_LOG_LEVEL).upper()
        telegram_bot_token = values.get("TELEGRAM_BOT_TOKEN")
        openai_api_key = values.get("OPENAI_API_KEY")
        openai_model = values.get("OPENAI_MODEL", _DEFAULT_OPENAI_MODEL).strip()
        kent_database_path = values.get(
            "KENT_DATABASE_PATH", _DEFAULT_KENT_DATABASE_PATH
        ).strip()
        if telegram_bot_token is not None:
            telegram_bot_token = telegram_bot_token.strip() or None
        if openai_api_key is not None:
            openai_api_key = openai_api_key.strip() or None

        if log_level not in _VALID_LOG_LEVELS:
            allowed = ", ".join(sorted(_VALID_LOG_LEVELS))
            raise ValueError(
                f"Invalid LOG_LEVEL {log_level!r}; expected one of: {allowed}"
            )
        if not kent_database_path:
            raise ValueError("KENT_DATABASE_PATH must not be empty")
        if not openai_model:
            raise ValueError("OPENAI_MODEL must not be empty")

        return cls(
            app_env=app_env,
            log_level=log_level,
            telegram_bot_token=telegram_bot_token,
            openai_api_key=openai_api_key,
            openai_model=openai_model,
            kent_database_path=kent_database_path,
        )

    def require_telegram_bot_token(self) -> str:
        """Return the Telegram token or fail before transport construction."""
        if self.telegram_bot_token is None:
            raise ValueError("TELEGRAM_BOT_TOKEN is required and must not be empty")
        return self.telegram_bot_token

    def require_openai_api_key(self) -> str:
        """Return the OpenAI key without ever including it in diagnostics."""
        if self.openai_api_key is None:
            raise ValueError("OPENAI_API_KEY is required and must not be empty")
        return self.openai_api_key
