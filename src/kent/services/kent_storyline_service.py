# ruff: noqa: E501
"""Deterministic global storyline engine."""

import hashlib
import sqlite3
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from kent.ai.versions import STORYLINE_RULES_VERSION
from kent.db import Database
from kent.resources.life import StorylineRules, load_storyline_rules


class KentStorylineService:
    def __init__(
        self,
        database: Database,
        active_limit: int = 2,
        *,
        timezone: str = "Europe/Paris",
        rules: StorylineRules | None = None,
    ) -> None:
        self._database = database
        self._limit = active_limit
        self._tz = ZoneInfo(timezone)
        self._rules = rules or load_storyline_rules()

    def maintain(self, now: datetime | None = None) -> None:
        current = (now or datetime.now(UTC)).astimezone(UTC)
        with self._database.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            self.maintain_in_connection(c, current)

    def maintain_in_connection(self, c: sqlite3.Connection, now: datetime) -> None:
        current = now.astimezone(UTC)
        active = int(
            c.execute(
                "SELECT COUNT(*) FROM kent_storylines WHERE status='active'"
            ).fetchone()[0]
        )
        local_date = current.astimezone(self._tz).date().isoformat()
        local_start = datetime.combine(
            current.astimezone(self._tz).date(), datetime.min.time(), self._tz
        ).astimezone(UTC)
        started_today = int(
            c.execute(
                "SELECT COUNT(*) FROM kent_storylines WHERE started_at>=?",
                (local_start.isoformat(),),
            ).fetchone()[0]
        )
        if active < self._limit and started_today == 0:
            names = sorted(self._rules.storylines)
            name = names[
                int(hashlib.sha256(local_date.encode()).hexdigest()[:4], 16)
                % len(names)
            ]
            recent = c.execute(
                "SELECT completed_at FROM kent_storylines WHERE storyline_type=? AND status='completed' ORDER BY completed_at DESC LIMIT 1",
                (name,),
            ).fetchone()
            if recent is None or datetime.fromisoformat(
                str(recent[0])
            ) < current - timedelta(days=self._rules.cooldown_days):
                template = self._rules.storylines[name]
                seed = hashlib.sha256(
                    f"story:{STORYLINE_RULES_VERSION}:{name}:{local_date}".encode()
                ).hexdigest()
                c.execute(
                    "INSERT OR IGNORE INTO kent_storylines(storyline_type,status,current_step,deterministic_seed,priority,started_at,next_event_due_at,progress_summary,created_at,updated_at) VALUES (?,'active',0,?, ?, ?, ?, NULL, ?, ?)",
                    (
                        name,
                        seed,
                        template.priority,
                        current.isoformat(),
                        current.isoformat(),
                        current.isoformat(),
                        current.isoformat(),
                    ),
                )
        rows = c.execute(
            "SELECT id,storyline_type,current_step,next_event_due_at FROM kent_storylines WHERE status='active' AND next_event_due_at<=? ORDER BY priority DESC,id",
            (current.isoformat(),),
        ).fetchall()
        for sid, typ, step, _ in rows:
            template = self._rules.storylines[str(typ)]
            idx = int(step)
            if idx >= len(template.steps):
                continue
            key = f"{typ}:{sid}:{idx}"
            text = template.steps[idx]
            summary = self._progress_summary(
                template.summary_name, template.steps[: idx + 1]
            )
            c.execute(
                "INSERT OR IGNORE INTO kent_events(storyline_id,event_type,event_key,occurred_at,disclose_after,event_text,importance,created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    sid,
                    typ,
                    key,
                    current.isoformat(),
                    current.isoformat(),
                    text,
                    2,
                    current.isoformat(),
                ),
            )
            nxt = idx + 1
            if nxt >= len(template.steps):
                c.execute(
                    "UPDATE kent_storylines SET status='completed',current_step=?,completed_at=?,canonical_summary=?,progress_summary=?,updated_at=? WHERE id=?",
                    (
                        nxt,
                        current.isoformat(),
                        summary,
                        summary,
                        current.isoformat(),
                        sid,
                    ),
                )
            else:
                c.execute(
                    "UPDATE kent_storylines SET current_step=?, next_event_due_at=?, progress_summary=?, updated_at=? WHERE id=?",
                    (
                        nxt,
                        (current + timedelta(hours=self._rules.step_hours)).isoformat(),
                        summary,
                        current.isoformat(),
                        sid,
                    ),
                )

    @staticmethod
    def _progress_summary(storyline_type: str, steps: tuple[str, ...]) -> str:
        joined = " ".join(step.rstrip(".") for step in steps[-2:])
        return f"У Кента продолжается {storyline_type}: {joined}."
