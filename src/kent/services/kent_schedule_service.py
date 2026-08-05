# ruff: noqa: E501
"""Deterministic global schedule for Kent's simulated life."""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from kent.ai.versions import SCHEDULE_RULES_VERSION
from kent.db import Database
from kent.resources.life import ActivityChoice, ScheduleRules, load_schedule_rules

PARIS_TZ = "Europe/Paris"


@dataclass(frozen=True, slots=True)
class ScheduleBlock:
    id: int
    activity: str
    location: str
    availability: str
    start_at: datetime
    end_at: datetime
    energy_level: int
    mood: str


class KentScheduleService:
    def __init__(
        self,
        database: Database,
        timezone: str = PARIS_TZ,
        rules: ScheduleRules | None = None,
    ) -> None:
        self._database = database
        self._rules = rules or load_schedule_rules()
        self.timezone = timezone or self._rules.timezone
        self.tz = ZoneInfo(self.timezone)

    def ensure_today_and_tomorrow(
        self, now: datetime | None = None, days_ahead: int = 2
    ) -> None:
        current = (now or datetime.now(UTC)).astimezone(self.tz).date()
        for offset in range(days_ahead):
            self.ensure_plan(current + timedelta(days=offset))
        self.update_statuses(now or datetime.now(UTC))

    def ensure_plan(self, local_date: date) -> int:
        with self._database.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            return self.ensure_plan_in_connection(c, local_date)

    def ensure_plan_in_connection(self, c: sqlite3.Connection, local_date: date) -> int:
        key = local_date.isoformat()
        row = c.execute(
            "SELECT id FROM kent_daily_plans WHERE local_date=?", (key,)
        ).fetchone()
        if row:
            return int(row[0])
        now = datetime.now(UTC).isoformat()
        seed = self._seed(key)
        day_type = (
            "special"
            if key in self._rules.special_dates
            else ("weekend" if local_date.weekday() >= 5 else "weekday")
        )
        cur = c.execute(
            "INSERT INTO kent_daily_plans(local_date, timezone, day_type, template_version, deterministic_seed, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'planned', ?, ?)",
            (key, self.timezone, day_type, SCHEDULE_RULES_VERSION, seed, now, now),
        )
        plan_id = int(cur.lastrowid or 0)
        for i, b in enumerate(self._blocks(local_date, day_type, seed), start=1):
            c.execute(
                "INSERT INTO kent_schedule_blocks(daily_plan_id, block_key, activity, location, availability, start_at, end_at, energy_level, mood, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (plan_id, f"b{i:02d}", *b, now, now),
            )
        return plan_id

    def current_block(self, c: sqlite3.Connection, when: datetime) -> ScheduleBlock:
        utc = when.astimezone(UTC)
        local_date = utc.astimezone(self.tz).date()
        self.ensure_plan_in_connection(c, local_date)
        row = c.execute(
            "SELECT b.id,b.activity,b.location,b.availability,b.start_at,b.end_at,b.energy_level,b.mood FROM kent_schedule_blocks b JOIN kent_daily_plans p ON p.id=b.daily_plan_id WHERE p.local_date=? AND b.start_at<=? AND b.end_at>? ORDER BY b.start_at LIMIT 1",
            (local_date.isoformat(), utc.isoformat(), utc.isoformat()),
        ).fetchone()
        if row is None:
            raise RuntimeError("schedule does not cover local day")
        return ScheduleBlock(
            int(row[0]),
            str(row[1]),
            str(row[2]),
            str(row[3]),
            datetime.fromisoformat(str(row[4])),
            datetime.fromisoformat(str(row[5])),
            int(row[6]),
            str(row[7]),
        )

    def next_available_after_sleep(
        self, c: sqlite3.Connection, when: datetime
    ) -> datetime:
        local_date = when.astimezone(self.tz).date()
        for offset in range(2):
            self.ensure_plan_in_connection(c, local_date + timedelta(days=offset))
        row = c.execute(
            "SELECT end_at FROM kent_schedule_blocks WHERE activity='sleeping' AND start_at<=? AND end_at>? ORDER BY end_at LIMIT 1",
            (when.astimezone(UTC).isoformat(), when.astimezone(UTC).isoformat()),
        ).fetchone()
        return (
            when.astimezone(UTC) if row is None else datetime.fromisoformat(str(row[0]))
        )

    def update_statuses(self, now: datetime) -> None:
        current = now.astimezone(UTC).isoformat()
        with self._database.connect() as c:
            c.execute(
                "UPDATE kent_daily_plans SET status='completed', updated_at=? WHERE status!='completed' AND local_date < ?",
                (current, now.astimezone(self.tz).date().isoformat()),
            )
            c.execute(
                "UPDATE kent_daily_plans SET status='active', updated_at=? WHERE local_date = ?",
                (current, now.astimezone(self.tz).date().isoformat()),
            )

    def day_summary(self, local_date: date) -> str:
        self.ensure_plan(local_date)
        with self._database.connect() as c:
            rows = c.execute(
                "SELECT activity, location, start_at, end_at FROM kent_schedule_blocks b JOIN kent_daily_plans p ON p.id=b.daily_plan_id WHERE p.local_date=? ORDER BY start_at",
                (local_date.isoformat(),),
            ).fetchall()
        parts = []
        for label, acts in [
            ("Утро", {"morning_routine", "commuting"}),
            ("Работа", {"working"}),
            ("Обед", {"lunch"}),
            (
                "Вечер",
                {
                    "free",
                    "family",
                    "friends",
                    "cycling",
                    "tennis",
                    "chores",
                    "watching_event",
                    "relaxing",
                },
            ),
            ("Сон", {"sleeping"}),
        ]:
            found = [str(r[0]) for r in rows if str(r[0]) in acts]
            parts.append(
                f"{label}: "
                + (", ".join(dict.fromkeys(found)) if found else "спокойно")
            )
        return "\n".join(parts)

    def _blocks(
        self, d: date, day_type: str, seed: str
    ) -> list[tuple[str, str, str, str, str, int, str]]:
        def iso(hm: str) -> datetime:
            h, m = map(int, hm.split(":"))
            return datetime.combine(d, time(h, m), self.tz).astimezone(UTC)

        def pack(
            start: str, end: str, choice: ActivityChoice
        ) -> tuple[str, str, str, str, str, int, str]:
            end_h, end_m = map(int, end.split(":"))
            e = datetime.combine(
                d + (timedelta(days=1) if end <= start else timedelta()),
                time(end_h, end_m),
                self.tz,
            ).astimezone(UTC)
            return (
                choice.activity,
                choice.location,
                choice.availability,
                iso(start).isoformat(),
                e.isoformat(),
                choice.energy,
                choice.mood,
            )

        if day_type == "weekday":
            evening = self._rules.weekday_evenings[
                int(seed[:2], 16) % len(self._rules.weekday_evenings)
            ]
            bed = self._rules.weekday_bedtimes[
                int(seed[2:4], 16) % len(self._rules.weekday_bedtimes)
            ]
            base = [
                pack(rule.start, rule.end, rule.choice)
                for rule in self._rules.weekday_blocks
            ]
            base.append(pack("18:15", bed, evening))
            base.append(
                pack(
                    bed,
                    "00:00",
                    ActivityChoice("sleeping", "home", "unavailable", "calm", 35),
                )
            )
            return base
        day = self._rules.weekend_days[
            int(seed[:2], 16) % len(self._rules.weekend_days)
        ]
        return (
            [
                pack(rule.start, rule.end, rule.choice)
                for rule in self._rules.weekend_blocks[:2]
            ]
            + [
                pack("10:00", "12:30", day),
                pack(
                    self._rules.weekend_blocks[2].start,
                    self._rules.weekend_blocks[2].end,
                    self._rules.weekend_blocks[2].choice,
                ),
                pack("14:00", "18:30", day),
            ]
            + [
                pack(rule.start, rule.end, rule.choice)
                for rule in self._rules.weekend_blocks[3:]
            ]
        )

    @staticmethod
    def _seed(value: str) -> str:
        return hashlib.sha256(
            f"kent-life:{SCHEDULE_RULES_VERSION}:{value}".encode()
        ).hexdigest()
