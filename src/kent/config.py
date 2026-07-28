"""Application configuration loaded from environment variables."""

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass

_DEFAULT_APP_ENV = "development"
_DEFAULT_LOG_LEVEL = "INFO"
_VALID_LOG_LEVELS = frozenset(logging.getLevelNamesMapping())


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Typed settings required by the foundation application."""

    app_env: str = _DEFAULT_APP_ENV
    log_level: str = _DEFAULT_LOG_LEVEL

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "AppConfig":
        """Build settings from an environment mapping, or the process environment."""
        values = os.environ if environ is None else environ
        app_env = values.get("APP_ENV", _DEFAULT_APP_ENV)
        log_level = values.get("LOG_LEVEL", _DEFAULT_LOG_LEVEL).upper()

        if log_level not in _VALID_LOG_LEVELS:
            allowed = ", ".join(sorted(_VALID_LOG_LEVELS))
            raise ValueError(
                f"Invalid LOG_LEVEL {log_level!r}; expected one of: {allowed}"
            )

        return cls(app_env=app_env, log_level=log_level)
