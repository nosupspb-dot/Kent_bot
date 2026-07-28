"""Minimal Kent application lifecycle."""

import logging

from kent.config import AppConfig

_LOGGER = logging.getLogger(__name__)


def run(config: AppConfig) -> None:
    """Run the foundation application without external services."""
    _LOGGER.info("Kent application started (environment=%s)", config.app_env)
