"""Standard-library logging configuration."""

import logging

from kent.config import AppConfig

_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"


def configure_logging(config: AppConfig) -> None:
    """Configure application logging using validated settings."""
    logging.basicConfig(
        level=config.log_level,
        format=_LOG_FORMAT,
        datefmt="%Y-%m-%dT%H:%M:%S%z",
        force=True,
    )
