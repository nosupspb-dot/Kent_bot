# ruff: noqa: E501
"""Current state engine for Kent's simulated life."""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from kent.ai.versions import SCHEDULE_RULES_VERSION
from kent.db import Database
from kent.services.kent_schedule_service import KentScheduleService


@dataclass(frozen=True, slots=True)
class KentState:
    local_datetime: datetime
    activity: str
    location: str
    availability: str
    mood: str
    energy_level: int
    current_block_start: datetime
    current_block_end: datetime


class KentStateService:
    def __init__(self, database: Database, schedule: KentScheduleService) -> None:
        self._database = database
        self._schedule = schedule

    def state_at(
        self, when: datetime | None = None, *, update_snapshot: bool = False
    ) -> KentState:
        current = (when or datetime.now(UTC)).astimezone(UTC)
        with self._database.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            return self.state_at_in_connection(
                c, current, update_snapshot=update_snapshot
            )

    def state_at_in_connection(
        self,
        c: sqlite3.Connection,
        when: datetime,
        *,
        update_snapshot: bool = False,
    ) -> KentState:
        current = when.astimezone(UTC)
        block = self._schedule.current_block(c, current)
        energy = max(
            0, min(100, block.energy_level + (int(current.timestamp()) // 3600) % 5 - 2)
        )
        state = KentState(
            current.astimezone(self._schedule.tz),
            block.activity,
            block.location,
            block.availability,
            block.mood,
            energy,
            block.start_at,
            block.end_at,
        )
        if update_snapshot:
            now = current.isoformat()
            c.execute(
                "INSERT INTO kent_states(id, observed_at, local_date, schedule_block_id, activity, location, availability, energy_level, mood, state_version, created_at, updated_at) VALUES (1,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET observed_at=excluded.observed_at, local_date=excluded.local_date, schedule_block_id=excluded.schedule_block_id, activity=excluded.activity, location=excluded.location, availability=excluded.availability, energy_level=excluded.energy_level, mood=excluded.mood, state_version=excluded.state_version, updated_at=excluded.updated_at",
                (
                    now,
                    state.local_datetime.date().isoformat(),
                    block.id,
                    state.activity,
                    state.location,
                    state.availability,
                    state.energy_level,
                    state.mood,
                    SCHEDULE_RULES_VERSION,
                    now,
                    now,
                ),
            )
        return state
