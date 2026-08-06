"""Privacy-conscious console and rotating-file logging configuration."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from kent.config import AppConfig

_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
_MAX_LOG_BYTES = 5 * 1024 * 1024


class SecretRedactionFilter(logging.Filter):
    """Remove configured secrets if a dependency accidentally logs one."""

    def __init__(self, secrets: tuple[str, ...]) -> None:
        super().__init__()
        self._secrets = tuple(secret for secret in secrets if secret)

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        for secret in self._secrets:
            message = message.replace(secret, "[REDACTED]")
        record.msg = message
        record.args = ()
        return True


def configure_logging(config: AppConfig, log_directory: Path | None = None) -> None:
    """Configure safe console and 5 MB rotating UTF-8 file handlers."""
    directory = Path("logs") if log_directory is None else log_directory
    directory.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(_LOG_FORMAT, datefmt="%Y-%m-%dT%H:%M:%S%z")
    redactor = SecretRedactionFilter(
        tuple(
            value
            for value in (config.telegram_bot_token, config.openai_api_key)
            if value is not None
        )
    )
    console = logging.StreamHandler()
    file_handler = RotatingFileHandler(
        directory / "kent.log",
        maxBytes=_MAX_LOG_BYTES,
        backupCount=3,
        encoding="utf-8",
    )
    for handler in (console, file_handler):
        handler.setFormatter(formatter)
        handler.addFilter(redactor)
    root = logging.getLogger()
    for existing_handler in root.handlers:
        existing_handler.close()
    root.handlers = [console, file_handler]
    root.setLevel(config.log_level)
