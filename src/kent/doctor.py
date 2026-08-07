"""Offline startup diagnostics for a local Kent installation."""

from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Mapping
from importlib.resources import files
from pathlib import Path
from typing import TextIO

from kent.ai.canon import load_canon
from kent.config import AppConfig
from kent.db import Database
from kent.resources.life import (
    load_delay_rules,
    load_life_policy,
    load_schedule_rules,
    load_storyline_rules,
)
from kent.resources.loader import load_life_resources, load_prompts

_RESOURCE_NAMES = (
    "kent_canon.yaml",
    "persona_core_v1.txt",
    "dialogue_policy_v1.txt",
    "memory_policy_v1.txt",
    "relationship_rules_v1.yaml",
    "openai_pricing.yaml",
    "kent_schedule_templates_v1.yaml",
    "kent_delay_rules_v1.yaml",
    "kent_storyline_templates_v1.yaml",
    "kent_life_policy_v1.txt",
)


def _check_python() -> None:
    if sys.version_info < (3, 12):  # noqa: UP036 - doctor verifies the runtime
        raise RuntimeError("Python 3.12 or newer is required")


def _check_database(config: AppConfig) -> None:
    path = Path(config.kent_database_path)
    if path != Path(":memory:"):
        path.parent.mkdir(parents=True, exist_ok=True)
        probe = path.parent / ".kent-write-test"
        try:
            probe.write_text("", encoding="utf-8")
        finally:
            probe.unlink(missing_ok=True)
    Database(config.kent_database_path).initialize()


def _check_migrations(config: AppConfig) -> None:
    migrations = sorted(
        (Path(__file__).resolve().parents[2] / "migrations").glob(
            "[0-9][0-9][0-9]_*.sql"
        )
    )
    if not migrations:
        raise RuntimeError("No database migrations were found")
    with sqlite3.connect(config.kent_database_path) as connection:
        applied = {
            str(row[0])
            for row in connection.execute("SELECT filename FROM schema_migrations")
        }
    expected = {path.name for path in migrations}
    if not expected.issubset(applied):
        raise RuntimeError("Not all database migrations were applied")


def _check_resources() -> None:
    package = files("kent.resources")
    for name in _RESOURCE_NAMES:
        if not package.joinpath(name).read_text("utf-8").strip():
            raise RuntimeError(f"Packaged resource is empty: {name}")
    load_canon()
    if not all(part.strip() for part in load_prompts()):
        raise RuntimeError("Prompt resources are empty")
    if not package.joinpath("memory_policy_v1.txt").read_text("utf-8").strip():
        raise RuntimeError("Memory resources are empty")
    if not all(part.strip() for part in load_life_resources()):
        raise RuntimeError("Life resources are empty")
    load_schedule_rules()
    load_delay_rules()
    load_storyline_rules()
    load_life_policy()


def run_doctor(
    environ: Mapping[str, str] | None = None, output: TextIO | None = None
) -> int:
    """Run offline checks and return a process exit status without exposing secrets."""
    values = os.environ if environ is None else environ
    stream = sys.stdout if output is None else output
    try:
        _check_python()
        print("[OK] Python", file=stream)
        config = AppConfig.from_env(values)
        if config.telegram_bot_token is None:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
        print("[OK] Telegram token configured", file=stream)
        if config.openai_api_key is None:
            raise RuntimeError("OPENAI_API_KEY is not configured")
        print("[OK] OpenAI key configured", file=stream)
        _check_database(config)
        print("[OK] SQLite", file=stream)
        _check_migrations(config)
        print("[OK] Migrations", file=stream)
        _check_resources()
        print("[OK] Resources", file=stream)
        print("[OK] Kent configuration", file=stream)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=stream)
        return 1
    print("\nKent is ready to start.", file=stream)
    return 0


def main() -> None:
    """CLI entry point for ``python -m kent.doctor``."""
    raise SystemExit(run_doctor())


if __name__ == "__main__":
    main()
