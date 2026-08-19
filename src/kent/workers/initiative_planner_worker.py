# ruff: noqa: E501
"""Supervised, bounded initiative planner loop; it never calls an external API."""

import asyncio
from datetime import UTC, datetime

from kent.db import Database
from kent.services.initiative_engine import InitiativeEngine


class InitiativePlannerWorker:
    def __init__(self, database: Database, engine: InitiativeEngine, *, interval_seconds: float = 900) -> None:
        self.database, self.engine, self.interval = database, engine, interval_seconds

    def process_once(self, now: datetime | None = None) -> int:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        count = 0
        with self.database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for row in connection.execute("SELECT id FROM users ORDER BY id"):
                count += self.engine.plan_user(connection, int(row[0]), current) is not None
        return count

    async def run(self) -> None:
        while True:
            self.process_once()
            await asyncio.sleep(self.interval)
