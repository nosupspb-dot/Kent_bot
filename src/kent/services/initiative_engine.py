# ruff: noqa: E501
"""Deterministic, API-free cadence and reason selection for Kent initiatives."""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True, slots=True)
class InitiativeCandidate:
    reason_type: str
    reference_id: int | None
    reason_text: str


class InitiativeEngine:
    """Apply hard cadence gates and persist one deterministic daily slot."""

    def __init__(self, timezone: str = "Europe/Moscow", runtime_mode: str = "production") -> None:
        self.tz = ZoneInfo(timezone)
        self.runtime_mode = runtime_mode

    @staticmethod
    def _number(key: str, modulo: int) -> int:
        return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") % modulo

    def is_quiet_day(self, user_id: int, local_day: date) -> bool:
        monday = local_day - timedelta(days=local_day.weekday())
        return local_day.weekday() == self._number(f"quiet:{user_id}:{monday}", 7)

    def planned_time(self, user_id: int, local_day: date, slot: int = 1) -> datetime:
        if self.runtime_mode == "fast_test":
            # Visible within 1–3 minutes, while all durable cadence gates remain active.
            base = datetime.now(UTC).astimezone(self.tz) + timedelta(
                minutes=1 + self._number(f"fast:{user_id}:{local_day}:{slot}", 3)
            )
            return base.astimezone(UTC)
        minute = 9 * 60 + self._number(f"initiative:{user_id}:{local_day}:{slot}", 751)
        return datetime.combine(local_day, time(minute // 60, minute % 60), self.tz).astimezone(UTC)

    def candidate(self, connection: sqlite3.Connection, user_id: int, now: datetime) -> InitiativeCandidate:
        row = connection.execute(
            """SELECT e.id,e.event_text FROM kent_events e
            WHERE e.disclose_after<=? AND (e.expires_at IS NULL OR e.expires_at>?)
            AND NOT EXISTS(SELECT 1 FROM event_disclosures d WHERE d.kent_event_id=e.id AND d.user_id=? AND d.status='disclosed')
            ORDER BY e.importance DESC,e.occurred_at DESC LIMIT 1""",
            (now.isoformat(), now.isoformat(), user_id),
        ).fetchone()
        if row:
            return InitiativeCandidate("life_event", int(row[0]), str(row[1]))
        row = connection.execute(
            "SELECT id,value FROM open_loops WHERE user_id=? AND status='open' ORDER BY importance DESC,last_mentioned_at LIMIT 1",
            (user_id,),
        ).fetchone()
        if row:
            return InitiativeCandidate("open_loop", int(row[0]), str(row[1]))
        row = connection.execute(
            "SELECT id,value FROM user_facts WHERE user_id=? AND status='active' AND kind IN ('plan','goal','move') ORDER BY importance DESC,id LIMIT 1",
            (user_id,),
        ).fetchone()
        if row:
            return InitiativeCandidate("user_plan", int(row[0]), str(row[1]))
        row = connection.execute(
            "SELECT id,topic FROM relationship_topics WHERE user_id=? AND status='active' ORDER BY weight DESC,last_seen_at LIMIT 1",
            (user_id,),
        ).fetchone()
        if row:
            return InitiativeCandidate("shared_topic", int(row[0]), str(row[1]))
        return InitiativeCandidate("check_in", None, "Редкий дружеский check-in без требования ответа")

    def allowed(self, connection: sqlite3.Connection, user_id: int, at: datetime, candidate: InitiativeCandidate) -> bool:
        local = at.astimezone(self.tz)
        if not (time(9) <= local.time() <= time(21, 30)) and self.runtime_mode != "fast_test":
            return False
        start = datetime.combine(local.date(), time.min, self.tz).astimezone(UTC)
        week = at - timedelta(days=7)
        daily = connection.execute("SELECT COUNT(*) FROM initiatives WHERE user_id=? AND sent_at>=?", (user_id, start.isoformat())).fetchone()[0]
        weekly = connection.execute("SELECT COUNT(*) FROM initiatives WHERE user_id=? AND sent_at>=?", (user_id, week.isoformat())).fetchone()[0]
        if int(daily) >= 2 or int(weekly) >= 6:
            return False
        state = connection.execute("SELECT ignored_streak,suppress_until FROM initiative_user_state WHERE user_id=?", (user_id,)).fetchone()
        if state and state[1] and datetime.fromisoformat(str(state[1])) > at:
            return False
        if state and int(state[0]) >= 3 and candidate.reason_type == "check_in":
            return False
        if candidate.reason_type == "check_in" and connection.execute("SELECT 1 FROM initiatives WHERE user_id=? AND reason_type='check_in' AND sent_at>=? LIMIT 1", (user_id, week.isoformat())).fetchone():
            return False
        outstanding = connection.execute("SELECT 1 FROM initiatives WHERE user_id=? AND status='sent' AND replied_at IS NULL LIMIT 1", (user_id,)).fetchone()
        if outstanding:
            return False
        last = connection.execute("SELECT sent_at,replied_at,reason_type,status FROM initiatives WHERE user_id=? AND sent_at IS NOT NULL ORDER BY sent_at DESC LIMIT 1", (user_id,)).fetchone()
        if int(daily) == 1 and last:
            sent = datetime.fromisoformat(str(last[0]))
            if at - sent < timedelta(hours=3) or str(last[2]) == candidate.reason_type:
                return False
        return True

    def plan_user(self, connection: sqlite3.Connection, user_id: int, now: datetime) -> int | None:
        unanswered = connection.execute("SELECT id,sent_at FROM initiatives WHERE user_id=? AND status='sent' AND replied_at IS NULL ORDER BY sent_at DESC LIMIT 1", (user_id,)).fetchone()
        if unanswered and now - datetime.fromisoformat(str(unanswered[1])) >= timedelta(hours=24):
            state = connection.execute("SELECT ignored_streak FROM initiative_user_state WHERE user_id=?", (user_id,)).fetchone()
            streak = (int(state[0]) if state else 0) + 1
            delay = timedelta(hours=72 if streak >= 2 else 36)
            stamp = now.isoformat()
            connection.execute("UPDATE initiatives SET status='ignored',ignored_at=?,updated_at=? WHERE id=?", (stamp,stamp,int(unanswered[0])))
            connection.execute("""INSERT INTO initiative_user_state(user_id,ignored_streak,suppress_until,updated_at) VALUES (?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET ignored_streak=excluded.ignored_streak,suppress_until=excluded.suppress_until,updated_at=excluded.updated_at""", (user_id,streak,(now+delay).isoformat(),stamp))
        local_day = now.astimezone(self.tz).date()
        if self.is_quiet_day(user_id, local_day):
            return None
        # Most days intentionally have no second slot; roughly one third have no slot at all.
        if self.runtime_mode != "fast_test" and self._number(f"skip:{user_id}:{local_day}", 3) == 0:
            return None
        candidate = self.candidate(connection, user_id, now)
        due = self.planned_time(user_id, local_day)
        if not self.allowed(connection, user_id, due, candidate):
            return None
        key = f"initiative:{user_id}:{local_day}:1"
        stamp = now.isoformat()
        connection.execute("""INSERT INTO scheduled_jobs(user_id,job_type,due_at,payload_json,idempotency_key,created_at,updated_at)
            VALUES (?,'initiative',?,'{}',?,?,?) ON CONFLICT(idempotency_key) DO NOTHING""", (user_id,due.isoformat(),key,stamp,stamp))
        job = connection.execute("SELECT id FROM scheduled_jobs WHERE idempotency_key=?", (key,)).fetchone()
        connection.execute("""INSERT INTO initiatives(user_id,scheduled_job_id,reason_type,reason_reference_id,planned_at,idempotency_key,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(idempotency_key) DO NOTHING""", (user_id,int(job[0]),candidate.reason_type,candidate.reference_id,due.isoformat(),key,stamp,stamp))
        row = connection.execute("SELECT id FROM initiatives WHERE idempotency_key=?", (key,)).fetchone()
        return int(row[0])

    def reconcile_user_activity(self, connection: sqlite3.Connection, user_id: int, at: datetime) -> None:
        stamp = at.isoformat()
        connection.execute("""INSERT INTO initiative_user_state(user_id,ignored_streak,last_user_message_at,updated_at)
            VALUES (?,0,?,?) ON CONFLICT(user_id) DO UPDATE SET ignored_streak=0,suppress_until=NULL,last_user_message_at=excluded.last_user_message_at,updated_at=excluded.updated_at""", (user_id,stamp,stamp))
        connection.execute("UPDATE initiatives SET replied_at=?,updated_at=? WHERE user_id=? AND status='sent' AND replied_at IS NULL AND sent_at<?", (stamp,stamp,user_id,stamp))
