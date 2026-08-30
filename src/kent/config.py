"""Application configuration loaded from environment variables."""

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
_DEFAULT_KENT_RUNTIME_MODE = "fast_test"
_DEFAULT_KENT_TIMEZONE = "Europe/Paris"
_VALID_LOG_LEVELS = frozenset(logging.getLevelNamesMapping())
_DEFAULT_TTS_MODEL = "gpt-4o-mini-tts"
_DEFAULT_TTS_VOICE = "cedar"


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
    kent_runtime_mode: str = _DEFAULT_KENT_RUNTIME_MODE
    kent_timezone: str = _DEFAULT_KENT_TIMEZONE
    user_timezone: str = "Europe/Moscow"
    initiative_planner_interval_seconds: int = 900
    life_maintenance_interval_seconds: int = 60
    life_plan_days_ahead: int = 2
    life_event_context_limit: int = 2
    life_active_storyline_limit: int = 2
    life_event_max_age_hours: int = 168
    life_context_char_limit: int = 1000
    buffer_quiet_seconds: int = 2
    kent_tts_enabled: bool = False
    kent_tts_model: str = _DEFAULT_TTS_MODEL
    kent_tts_voice: str = _DEFAULT_TTS_VOICE
    kent_tts_format: str = "opus"
    kent_voice_mode: str = "auto"
    kent_voice_max_characters: int = 600
    kent_voice_directory: str = "data/voice"
    kent_stt_enabled: bool = False
    kent_stt_model: str = "gpt-transcribe"
    kent_stt_directory: str = "data/incoming_voice"
    kent_stt_max_duration_seconds: int = 300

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
            life_maintenance_interval_seconds = int(
                values.get("LIFE_MAINTENANCE_INTERVAL_SECONDS", "60")
            )
            life_plan_days_ahead = int(values.get("LIFE_PLAN_DAYS_AHEAD", "2"))
            life_event_context_limit = int(values.get("LIFE_EVENT_CONTEXT_LIMIT", "2"))
            life_active_storyline_limit = int(
                values.get("LIFE_ACTIVE_STORYLINE_LIMIT", "2")
            )
            life_event_max_age_hours = int(
                values.get("LIFE_EVENT_MAX_AGE_HOURS", "168")
            )
            life_context_char_limit = int(values.get("LIFE_CONTEXT_CHAR_LIMIT", "1000"))
            buffer_quiet_seconds = int(values.get("BUFFER_QUIET_SECONDS", "2"))
        except ValueError as exc:
            raise ValueError("Context limits must be integers") from exc
        kent_runtime_mode = values.get(
            "KENT_RUNTIME_MODE", _DEFAULT_KENT_RUNTIME_MODE
        ).strip()
        kent_timezone = values.get("KENT_TIMEZONE", _DEFAULT_KENT_TIMEZONE).strip()
        user_timezone = values.get("USER_TIMEZONE", "Europe/Moscow").strip()
        initiative_planner_interval_seconds = int(
            values.get("INITIATIVE_PLANNER_INTERVAL_SECONDS", "900")
        )
        kent_tts_enabled = values.get("KENT_TTS_ENABLED", "false").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        kent_tts_model = values.get("KENT_TTS_MODEL", _DEFAULT_TTS_MODEL).strip()
        kent_tts_voice = values.get("KENT_TTS_VOICE", _DEFAULT_TTS_VOICE).strip()
        kent_tts_format = values.get("KENT_TTS_FORMAT", "opus").strip().lower()
        kent_voice_mode = values.get("KENT_VOICE_MODE", "auto").strip().lower()
        kent_voice_max_characters = int(values.get("KENT_VOICE_MAX_CHARACTERS", "600"))
        kent_voice_directory = values.get("KENT_VOICE_DIRECTORY", "data/voice").strip()
        kent_stt_enabled = values.get("KENT_STT_ENABLED", "false").strip().lower() in {
            "1", "true", "yes", "on",
        }
        kent_stt_model = values.get("KENT_STT_MODEL", "gpt-transcribe").strip()
        kent_stt_directory = values.get(
            "KENT_STT_DIRECTORY", "data/incoming_voice"
        ).strip()
        kent_stt_max_duration_seconds = int(
            values.get("KENT_STT_MAX_DURATION_SECONDS", "300")
        )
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
        if kent_runtime_mode not in {"production", "fast_test", "no_delay"}:
            raise ValueError(
                "Invalid KENT_RUNTIME_MODE; expected production, fast_test, or no_delay"
            )
        if not kent_timezone:
            raise ValueError("KENT_TIMEZONE must not be empty")
        try:
            ZoneInfo(kent_timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid KENT_TIMEZONE {kent_timezone!r}") from exc
        try:
            ZoneInfo(user_timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid USER_TIMEZONE {user_timezone!r}") from exc
        if initiative_planner_interval_seconds < 60:
            raise ValueError("INITIATIVE_PLANNER_INTERVAL_SECONDS must be at least 60")
        if kent_voice_mode not in {"off", "auto", "always"}:
            raise ValueError("Invalid KENT_VOICE_MODE; expected off, auto, or always")
        if kent_tts_format != "opus":
            raise ValueError("Voice v1 requires KENT_TTS_FORMAT=opus")
        if (
            not kent_tts_model
            or not kent_tts_voice
            or not kent_voice_directory
            or kent_voice_max_characters < 1
        ):
            raise ValueError("TTS settings must be non-empty and voice limit positive")
        if (not kent_stt_model or not kent_stt_directory
                or kent_stt_max_duration_seconds < 1):
            raise ValueError("STT settings must be non-empty and duration positive")
        if (
            min(
                life_maintenance_interval_seconds,
                life_plan_days_ahead,
                life_event_context_limit,
                life_active_storyline_limit,
                life_event_max_age_hours,
                life_context_char_limit,
                buffer_quiet_seconds,
            )
            < 1
        ):
            raise ValueError("Life configuration values must be positive")
        if life_event_context_limit > 2 or life_active_storyline_limit > 2:
            raise ValueError("Life event and active storyline limits must not exceed 2")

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
            kent_runtime_mode=kent_runtime_mode,
            kent_timezone=kent_timezone,
            user_timezone=user_timezone,
            initiative_planner_interval_seconds=initiative_planner_interval_seconds,
            life_maintenance_interval_seconds=life_maintenance_interval_seconds,
            life_plan_days_ahead=life_plan_days_ahead,
            life_event_context_limit=life_event_context_limit,
            life_active_storyline_limit=life_active_storyline_limit,
            life_event_max_age_hours=life_event_max_age_hours,
            life_context_char_limit=life_context_char_limit,
            buffer_quiet_seconds=buffer_quiet_seconds,
            kent_tts_enabled=kent_tts_enabled,
            kent_tts_model=kent_tts_model,
            kent_tts_voice=kent_tts_voice,
            kent_tts_format=kent_tts_format,
            kent_voice_mode=kent_voice_mode,
            kent_voice_max_characters=kent_voice_max_characters,
            kent_voice_directory=kent_voice_directory,
            kent_stt_enabled=kent_stt_enabled,
            kent_stt_model=kent_stt_model,
            kent_stt_directory=kent_stt_directory,
            kent_stt_max_duration_seconds=kent_stt_max_duration_seconds,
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
