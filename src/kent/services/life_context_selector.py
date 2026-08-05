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
    ) -> LifeContext:
        current = (now or datetime.now(UTC)).astimezone(UTC)
        rows = c.execute(
            """SELECT e.id,e.event_text,e.importance FROM kent_events e
        WHERE e.disclose_after<=? AND (e.expires_at IS NULL OR e.expires_at>?) AND e.occurred_at>=?
          AND NOT EXISTS(SELECT 1 FROM event_disclosures d WHERE d.kent_event_id=e.id AND d.user_id=? AND d.status='disclosed')
        ORDER BY e.importance DESC,e.occurred_at DESC,e.id DESC LIMIT ?""",
            (
                current.isoformat(),
                current.isoformat(),
                (current - timedelta(hours=self.max_age_hours)).isoformat(),
                user_id,
                self.limit,
            ),
        ).fetchall()
        events = []
        chars = 0
        for rank, r in enumerate(rows, 1):
            text = str(r[1])
            if chars + len(text) > self.char_limit:
                break
            reason = (
                "direct_user_question_about_kent"
                if "кент" in current_text.casefold()
                or "kent" in current_text.casefold()
                else ("high_importance" if int(r[2]) > 1 else "recent_event")
            )
            events.append(LifeEvent(int(r[0]), text, reason, rank))
            chars += len(text)
        sums = tuple(
            str(r[0])
            for r in c.execute(
                "SELECT canonical_summary FROM kent_storylines WHERE status='active' AND canonical_summary IS NOT NULL ORDER BY priority DESC,id LIMIT 2"
            )
        )
        return LifeContext(tuple(events), sums)
