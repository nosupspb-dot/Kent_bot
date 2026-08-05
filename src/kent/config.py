"""Application configuration loaded from environment variables."""

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

_DEFAULT_APP_ENV = "development"
_DEFAULT_LOG_LEVEL = "INFO"
_DEFAULT_KENT_DATABASE_PATH = "data/kent.db"
_DEFAULT_OPENAI_MODEL = "gpt-5-mini"
_DEFAULT_CONTEXT_MAX_MESSAGES = 12
_DEFAULT_CONTEXT_MAX_CHARACTERS = 6000
_DEFAULT_MEMORY_MIN_CONFIDENCE = 0.75
_DEFAULT_MEMORY_MIN_IMPORTANCE = 0.45
_DEFAULT_MEMORY_MAX_VALUE_LENGTH = 240
_DEFAULT_MEMORY_MAX_CANDIDATES = 5
_DEFAULT_MEMORY_FACT_LIMIT = 6
_DEFAULT_MEMORY_LOOP_LIMIT = 3
_DEFAULT_MEMORY_TOPIC_LIMIT = 3
_DEFAULT_MEMORY_SUMMARY_LIMIT = 2
_DEFAULT_MEMORY_CONTEXT_CHAR_LIMIT = 1800
_DEFAULT_SUMMARY_TRIGGER_MESSAGES = 8
_DEFAULT_SUMMARY_TRIGGER_CHARACTERS = 2500
_DEFAULT_SUMMARY_MAX_CHARACTERS = 800
_DEFAULT_SUMMARY_CONTEXT_LIMIT = 2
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
    context_max_messages: int = _DEFAULT_CONTEXT_MAX_MESSAGES
    context_max_characters: int = _DEFAULT_CONTEXT_MAX_CHARACTERS
    memory_min_confidence: float = _DEFAULT_MEMORY_MIN_CONFIDENCE
    memory_min_importance: float = _DEFAULT_MEMORY_MIN_IMPORTANCE
    memory_max_value_length: int = _DEFAULT_MEMORY_MAX_VALUE_LENGTH
    memory_max_candidates: int = _DEFAULT_MEMORY_MAX_CANDIDATES
    memory_fact_limit: int = _DEFAULT_MEMORY_FACT_LIMIT
    memory_loop_limit: int = _DEFAULT_MEMORY_LOOP_LIMIT
    memory_topic_limit: int = _DEFAULT_MEMORY_TOPIC_LIMIT
    memory_summary_limit: int = _DEFAULT_MEMORY_SUMMARY_LIMIT
    memory_context_char_limit: int = _DEFAULT_MEMORY_CONTEXT_CHAR_LIMIT
    summary_trigger_unsummarized_messages: int = _DEFAULT_SUMMARY_TRIGGER_MESSAGES
    summary_trigger_unsummarized_characters: int = _DEFAULT_SUMMARY_TRIGGER_CHARACTERS
    summary_max_characters: int = _DEFAULT_SUMMARY_MAX_CHARACTERS
    summary_context_limit: int = _DEFAULT_SUMMARY_CONTEXT_LIMIT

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
        try:
            context_max_messages = int(
                values.get("CONTEXT_MAX_MESSAGES", str(_DEFAULT_CONTEXT_MAX_MESSAGES))
            )
            context_max_characters = int(
                values.get(
                    "CONTEXT_MAX_CHARACTERS", str(_DEFAULT_CONTEXT_MAX_CHARACTERS)
                )
            )
            memory_max_value_length = int(
                values.get(
                    "MEMORY_MAX_VALUE_LENGTH", str(_DEFAULT_MEMORY_MAX_VALUE_LENGTH)
                )
            )
            memory_max_candidates = int(
                values.get("MEMORY_MAX_CANDIDATES", str(_DEFAULT_MEMORY_MAX_CANDIDATES))
            )
            memory_fact_limit = int(
                values.get("MEMORY_FACT_LIMIT", str(_DEFAULT_MEMORY_FACT_LIMIT))
            )
            memory_loop_limit = int(
                values.get("MEMORY_LOOP_LIMIT", str(_DEFAULT_MEMORY_LOOP_LIMIT))
            )
            memory_topic_limit = int(
                values.get("MEMORY_TOPIC_LIMIT", str(_DEFAULT_MEMORY_TOPIC_LIMIT))
            )
            memory_summary_limit = int(
                values.get("MEMORY_SUMMARY_LIMIT", str(_DEFAULT_MEMORY_SUMMARY_LIMIT))
            )
            memory_context_char_limit = int(
                values.get(
                    "MEMORY_CONTEXT_CHAR_LIMIT", str(_DEFAULT_MEMORY_CONTEXT_CHAR_LIMIT)
                )
            )
            summary_trigger_unsummarized_messages = int(
                values.get(
                    "SUMMARY_TRIGGER_UNSUMMARIZED_MESSAGES",
                    str(_DEFAULT_SUMMARY_TRIGGER_MESSAGES),
                )
            )
            summary_trigger_unsummarized_characters = int(
                values.get(
                    "SUMMARY_TRIGGER_UNSUMMARIZED_CHARACTERS",
                    str(_DEFAULT_SUMMARY_TRIGGER_CHARACTERS),
                )
            )
            summary_max_characters = int(
                values.get(
                    "SUMMARY_MAX_CHARACTERS", str(_DEFAULT_SUMMARY_MAX_CHARACTERS)
                )
            )
            summary_context_limit = int(
                values.get("SUMMARY_CONTEXT_LIMIT", str(_DEFAULT_SUMMARY_CONTEXT_LIMIT))
            )
            memory_min_confidence = float(
                values.get("MEMORY_MIN_CONFIDENCE", str(_DEFAULT_MEMORY_MIN_CONFIDENCE))
            )
            memory_min_importance = float(
                values.get("MEMORY_MIN_IMPORTANCE", str(_DEFAULT_MEMORY_MIN_IMPORTANCE))
            )
        except ValueError as exc:
            raise ValueError("Context limits must be integers") from exc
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
        if context_max_messages < 1 or context_max_characters < 1:
            raise ValueError("Context limits must be positive")

        if (
            min(memory_min_confidence, memory_min_importance) < 0
            or max(memory_min_confidence, memory_min_importance) > 1
        ):
            raise ValueError("Memory thresholds must be between 0 and 1")
        if (
            min(
                memory_max_value_length,
                memory_max_candidates,
                memory_fact_limit,
                memory_loop_limit,
                memory_topic_limit,
                memory_summary_limit,
                memory_context_char_limit,
                summary_trigger_unsummarized_messages,
                summary_trigger_unsummarized_characters,
                summary_max_characters,
                summary_context_limit,
            )
            < 1
        ):
            raise ValueError("Memory and summary limits must be positive")

        return cls(
            app_env=app_env,
            log_level=log_level,
            telegram_bot_token=telegram_bot_token,
            openai_api_key=openai_api_key,
            openai_model=openai_model,
            kent_database_path=kent_database_path,
            context_max_messages=context_max_messages,
            context_max_characters=context_max_characters,
            memory_min_confidence=memory_min_confidence,
            memory_min_importance=memory_min_importance,
            memory_max_value_length=memory_max_value_length,
            memory_max_candidates=memory_max_candidates,
            memory_fact_limit=memory_fact_limit,
            memory_loop_limit=memory_loop_limit,
            memory_topic_limit=memory_topic_limit,
            memory_summary_limit=memory_summary_limit,
            memory_context_char_limit=memory_context_char_limit,
            summary_trigger_unsummarized_messages=summary_trigger_unsummarized_messages,
            summary_trigger_unsummarized_characters=summary_trigger_unsummarized_characters,
            summary_max_characters=summary_max_characters,
            summary_context_limit=summary_context_limit,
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
