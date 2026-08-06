# ruff: noqa: E501
"""Select controlled life events for trusted dialogue context."""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True, slots=True)
class LifeEvent:
    id: int
    text: str
    reason: str
    rank: int


@dataclass(frozen=True, slots=True)
class LifeContext:
    events: tuple[LifeEvent, ...]
    summaries: tuple[str, ...]


class LifeContextSelector:
    def __init__(
        self, limit: int = 2, max_age_hours: int = 168, char_limit: int = 1000
    ) -> None:
        self.limit = min(limit, 2)
        self.max_age_hours = max_age_hours
        self.char_limit = char_limit

    def select(
        self,
        c: sqlite3.Connection,
        *,
        user_id: int,
        current_text: str,
        now: datetime | None = None,
        reserved_chars: int = 0,
    ) -> LifeContext:
        current = (now or datetime.now(UTC)).astimezone(UTC)
        remaining = max(0, self.char_limit - reserved_chars)
        summaries: list[str] = []
        used_chars = 0
        for row in c.execute(
            """SELECT COALESCE(progress_summary, canonical_summary) FROM kent_storylines
            WHERE (status='active' OR (status='completed' AND completed_at>=?))
              AND COALESCE(progress_summary, canonical_summary) IS NOT NULL
            ORDER BY priority DESC,id LIMIT 2""",
            ((current - timedelta(hours=24)).isoformat(),),
        ):
            text = str(row[0])
            cost = len(text) + 1
            if used_chars + cost > remaining:
                continue
            summaries.append(text)
            used_chars += cost
        rows = c.execute(
            """SELECT e.id,e.event_text,e.importance FROM kent_events e
        LEFT JOIN event_disclosures d ON d.kent_event_id=e.id AND d.user_id=?
        WHERE e.disclose_after<=? AND (e.expires_at IS NULL OR e.expires_at>?) AND e.occurred_at>=?
          AND (d.id IS NULL OR d.status='available')
        ORDER BY e.importance DESC,e.occurred_at DESC,e.id DESC LIMIT ?""",
            (
                user_id,
                current.isoformat(),
                current.isoformat(),
                (current - timedelta(hours=self.max_age_hours)).isoformat(),
                self.limit * 4,
            ),
        ).fetchall()
        events: list[LifeEvent] = []
        for r in rows:
            if len(events) >= self.limit:
                break
            text = str(r[1])
            cost = len(text) + 12
            if used_chars + cost > remaining:
                continue
            reason = (
                "direct_user_question_about_kent"
                if "кент" in current_text.casefold()
                or "kent" in current_text.casefold()
                else ("high_importance" if int(r[2]) > 1 else "recent_event")
            )
            events.append(LifeEvent(int(r[0]), text, reason, len(events) + 1))
            used_chars += cost
        return LifeContext(tuple(events), tuple(summaries))
