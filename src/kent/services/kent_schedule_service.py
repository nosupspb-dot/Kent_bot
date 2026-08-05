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
    def __init__(self, database: Database, timezone: str = PARIS_TZ) -> None:
        self._database = database
        self.timezone = timezone
        self.tz = ZoneInfo(timezone)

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
            if key == "2026-12-25"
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
            start: str, end: str, a: str, location: str, av: str, en: int, mood: str
        ) -> tuple[str, str, str, str, str, int, str]:
            end_h, end_m = map(int, end.split(":"))
            e = datetime.combine(
                d + (timedelta(days=1) if end <= start else timedelta()),
                time(end_h, end_m),
                self.tz,
            ).astimezone(UTC)
            return (
                a,
                location,
                av,
                iso(start).isoformat(),
                e.isoformat(),
                int(en),
                mood,
            )

        if day_type == "weekday":
            evening = [
                ("chores", "home", "normal", "calm", 55),
                ("cycling", "cycling_route", "limited", "good", 70),
                ("family", "family_home", "limited", "relaxed", 60),
                ("friends", "friend_home", "limited", "good", 65),
                ("tennis", "tennis_court", "limited", "good", 68),
                ("free", "home", "available", "relaxed", 62),
            ][int(seed[:2], 16) % 6]
            bed = "23:30" if int(seed[2:4], 16) % 2 else "23:00"
            base = [
                pack("00:00", "06:30", "sleeping", "home", "unavailable", 30, "calm"),
                pack("06:30", "07:15", "morning_routine", "home", "normal", 62, "calm"),
                pack("07:15", "08:00", "commuting", "road", "limited", 65, "focused"),
                pack("08:00", "12:00", "working", "garage", "limited", 74, "focused"),
                pack("12:00", "13:00", "lunch", "café", "available", 68, "good"),
                pack("13:00", "17:30", "working", "garage", "limited", 66, "focused"),
                pack("17:30", "18:15", "commuting", "road", "limited", 55, "tired"),
                pack(
                    "18:15",
                    bed,
                    evening[0],
                    evening[1],
                    evening[2],
                    evening[4],
                    evening[3],
                ),
            ]
            base.append(
                pack(bed, "00:00", "sleeping", "home", "unavailable", 35, "calm")
            )
            return base
        day = [
            ("cycling", "cycling_route", "limited", "good", 75),
            ("tennis", "tennis_court", "limited", "good", 72),
            ("family", "family_home", "limited", "relaxed", 64),
            ("friends", "friend_home", "limited", "good", 66),
            ("chores", "home", "normal", "calm", 56),
            ("relaxing", "home", "available", "relaxed", 58),
            ("watching_event", "home", "normal", "focused", 55),
        ][int(seed[:2], 16) % 7]
        return [
            pack("00:00", "08:30", "sleeping", "home", "unavailable", 32, "calm"),
            pack(
                "08:30", "10:00", "morning_routine", "home", "available", 60, "relaxed"
            ),
            pack("10:00", "12:30", day[0], day[1], day[2], day[4], day[3]),
            pack("12:30", "14:00", "lunch", "restaurant", "available", 68, "good"),
            pack("14:00", "18:30", day[0], day[1], day[2], day[4], day[3]),
            pack("18:30", "23:30", "relaxing", "home", "available", 58, "relaxed"),
            pack("23:30", "00:00", "sleeping", "home", "unavailable", 35, "calm"),
        ]

    @staticmethod
    def _seed(value: str) -> str:
        return hashlib.sha256(
            f"kent-life:{SCHEDULE_RULES_VERSION}:{value}".encode()
        ).hexdigest()
