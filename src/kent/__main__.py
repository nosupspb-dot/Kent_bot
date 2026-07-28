"""Command-line entry point for ``python -m kent``."""

from kent.application import run
from kent.config import AppConfig
from kent.logging_config import configure_logging


def main() -> None:
    """Load configuration, configure logging, and run Kent."""
    config = AppConfig.from_env()
    configure_logging(config)
    run(config)


if __name__ == "__main__":
    main()
