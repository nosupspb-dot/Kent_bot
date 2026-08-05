# ruff: noqa: E501
"""Background maintenance for Kent's deterministic life."""

import asyncio
from datetime import UTC, datetime

from kent.services.kent_schedule_service import KentScheduleService
from kent.services.kent_state_service import KentStateService
from kent.services.kent_storyline_service import KentStorylineService


class LifeMaintenanceWorker:
    def __init__(
        self,
        schedule_service: KentScheduleService,
        state_service: KentStateService,
        storyline_service: KentStorylineService,
        *,
        interval_seconds: int = 60,
        days_ahead: int = 2,
    ) -> None:
        self._schedule = schedule_service
        self._state = state_service
        self._story = storyline_service
        self._interval = interval_seconds
        self._days = days_ahead

    async def process_once(self, now: datetime | None = None) -> bool:
        current = now or datetime.now(UTC)
        self._schedule.ensure_today_and_tomorrow(current, self._days)
        self._state.state_at(current, update_snapshot=True)
        self._story.maintain(current)
        return True

    async def run(self) -> None:
        while True:
            await self.process_once()
            await asyncio.sleep(self._interval)
