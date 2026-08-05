# ruff: noqa: E501
"""Durable deterministic response delay decisions."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from kent.ai.versions import DELAY_RULES_VERSION
from kent.db import Database
from kent.services.kent_schedule_service import KentScheduleService
from kent.services.kent_state_service import KentStateService


@dataclass(frozen=True, slots=True)
class DelayDecision:
    due_at: datetime
    base_delay_seconds: int
    jitter_seconds: int
    bypass_reason: str


class ResponseDelayPlanner:
    def __init__(
        self,
        database: Database,
        state_service: KentStateService,
        schedule_service: KentScheduleService,
        runtime_mode: str = "fast_test",
    ) -> None:
        self._database = database
        self._state = state_service
        self._schedule = schedule_service
        self._mode = runtime_mode

    def plan(
        self,
        *,
        scheduled_job_id: int,
        user_id: int,
        requested_at: datetime,
        idempotency_key: str,
        bypass_reason: str = "none",
    ) -> DelayDecision:
        current = requested_at.astimezone(UTC)
        with self._database.connect() as c:
            row = c.execute(
                "SELECT due_at, base_delay_seconds, jitter_seconds, bypass_reason FROM response_delay_decisions WHERE scheduled_job_id=?",
                (scheduled_job_id,),
            ).fetchone()
            if row:
                return DelayDecision(
                    datetime.fromisoformat(str(row[0])),
                    int(row[1]),
                    int(row[2]),
                    str(row[3]),
                )
            state = self._state.state_at(current)
            reason = (
                "no_delay_mode"
                if self._mode == "no_delay" and bypass_reason == "none"
                else bypass_reason
            )
            if reason in {"command", "urgent_safety", "no_delay_mode"}:
                base = jitter = 0
                due = current
            elif self._mode == "fast_test":
                base = {"available": 1, "normal": 2, "limited": 4, "unavailable": 7}[
                    state.availability
                ]
                if state.activity == "sleeping":
                    base = 7
                jitter = self._jitter(
                    idempotency_key,
                    0,
                    {"available": 1, "normal": 2, "limited": 3, "unavailable": 5}[
                        state.availability
                    ],
                )
                due = current + timedelta(seconds=base + jitter)
            else:
                prod = {
                    "working": 2700,
                    "commuting": 1200,
                    "lunch": 300,
                    "free": 180,
                    "chores": 900,
                    "family": 1800,
                    "friends": 1800,
                    "cycling": 2100,
                    "tennis": 2100,
                    "watching_event": 1500,
                    "relaxing": 420,
                    "morning_routine": 600,
                }
                if state.activity == "sleeping":
                    wake = self._schedule.next_available_after_sleep(c, current)
                    base = max(0, int((wake - current).total_seconds()))
                    jitter = self._jitter(idempotency_key, 300, 1800)
                    due = wake + timedelta(seconds=jitter)
                else:
                    base = prod.get(state.activity, 600)
                    jitter = self._jitter(idempotency_key, 30, 900)
                    due = current + timedelta(seconds=min(43200, base + jitter))
            c.execute(
                "INSERT INTO response_delay_decisions(scheduled_job_id,user_id,runtime_mode,requested_at,state_activity,state_location,state_availability,base_delay_seconds,jitter_seconds,due_at,bypass_reason,rules_version,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    scheduled_job_id,
                    user_id,
                    self._mode,
                    current.isoformat(),
                    state.activity,
                    state.location,
                    state.availability,
                    base,
                    jitter,
                    due.isoformat(),
                    reason,
                    DELAY_RULES_VERSION,
                    current.isoformat(),
                ),
            )
            c.execute(
                "UPDATE scheduled_jobs SET due_at=?, updated_at=? WHERE id=? AND due_at < ?",
                (
                    due.isoformat(),
                    current.isoformat(),
                    scheduled_job_id,
                    due.isoformat(),
                ),
            )
            return DelayDecision(due, base, jitter, reason)

    @staticmethod
    def _jitter(key: str, lo: int, hi: int) -> int:
        if hi <= lo:
            return lo
        n = int(
            hashlib.sha256(
                f"kent-delay:{DELAY_RULES_VERSION}:{key}".encode()
            ).hexdigest()[:12],
            16,
        )
        return lo + n % (hi - lo + 1)
