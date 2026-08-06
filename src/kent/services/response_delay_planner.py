# ruff: noqa: E501
"""Durable deterministic response delay decisions."""

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from kent.ai.versions import DELAY_RULES_VERSION
from kent.db import Database
from kent.resources.life import DelayRules, load_delay_rules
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
        rules: DelayRules | None = None,
    ) -> None:
        self._database = database
        self._state = state_service
        self._schedule = schedule_service
        self._mode = runtime_mode
        self._rules = rules or load_delay_rules()

    def plan(
        self,
        *,
        scheduled_job_id: int,
        user_id: int,
        requested_at: datetime,
        idempotency_key: str,
        bypass_reason: str = "none",
        minimum_due_at: datetime | None = None,
    ) -> DelayDecision:
        current = requested_at.astimezone(UTC)
        with self._database.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            return self.plan_in_connection(
                c,
                scheduled_job_id=scheduled_job_id,
                user_id=user_id,
                requested_at=current,
                idempotency_key=idempotency_key,
                bypass_reason=bypass_reason,
                minimum_due_at=minimum_due_at,
            )

    def plan_in_connection(
        self,
        c: sqlite3.Connection,
        *,
        scheduled_job_id: int,
        user_id: int,
        requested_at: datetime,
        idempotency_key: str,
        bypass_reason: str = "none",
        minimum_due_at: datetime | None = None,
    ) -> DelayDecision:
        current = requested_at.astimezone(UTC)
        row = c.execute(
            "SELECT due_at, base_delay_seconds, jitter_seconds, bypass_reason FROM response_delay_decisions WHERE scheduled_job_id=?",
            (scheduled_job_id,),
        ).fetchone()
        if row:
            due = datetime.fromisoformat(str(row[0]))
            if minimum_due_at is not None and due < minimum_due_at.astimezone(UTC):
                due = minimum_due_at.astimezone(UTC)
                c.execute(
                    "UPDATE scheduled_jobs SET due_at=?, updated_at=? WHERE id=? AND due_at < ?",
                    (
                        due.isoformat(),
                        current.isoformat(),
                        scheduled_job_id,
                        due.isoformat(),
                    ),
                )
                c.execute(
                    "UPDATE response_delay_decisions SET due_at=? WHERE scheduled_job_id=? AND due_at < ?",
                    (due.isoformat(), scheduled_job_id, due.isoformat()),
                )
            return DelayDecision(due, int(row[1]), int(row[2]), str(row[3]))
        state = self._state.state_at_in_connection(c, current)
        reason = (
            "no_delay_mode"
            if self._mode == "no_delay" and bypass_reason == "none"
            else bypass_reason
        )
        if reason in {"command", "urgent_safety", "no_delay_mode"}:
            base = jitter = 0
            due = current
        elif self._mode == "fast_test":
            rule = self._rules.fast_test[state.availability]
            base = rule.base
            jitter = self._jitter(idempotency_key, rule.jitter_min, rule.jitter_max)
            due = current + timedelta(seconds=base + jitter)
        else:
            rule = self._rules.production.get(
                state.activity, self._rules.production["morning_routine"]
            )
            if state.activity == "sleeping":
                wake = self._schedule.next_available_after_sleep(c, current)
                base = max(0, int((wake - current).total_seconds()))
                jitter = self._jitter(idempotency_key, rule.jitter_min, rule.jitter_max)
                due = wake + timedelta(seconds=jitter)
            else:
                base = rule.base
                jitter = self._jitter(idempotency_key, rule.jitter_min, rule.jitter_max)
                due = current + timedelta(
                    seconds=min(self._rules.max_delay_seconds, base + jitter)
                )
        if minimum_due_at is not None and due < minimum_due_at.astimezone(UTC):
            due = minimum_due_at.astimezone(UTC)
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
            (due.isoformat(), current.isoformat(), scheduled_job_id, due.isoformat()),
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
