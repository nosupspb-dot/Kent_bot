# ruff: noqa: E501
"""Apply pending memory batches only after Telegram delivery is confirmed."""

import asyncio
import sqlite3
from datetime import UTC, datetime

from kent.db import Database
from kent.repositories import MemoryRepository
from kent.services.relationship_service import RelationshipService


class MemoryCommitWorker:
    def __init__(self, database: Database, *, poll_interval: float = 0.5) -> None:
        self._database = database
        self._poll_interval = poll_interval
        self._memory = MemoryRepository()
        self._relationships = RelationshipService()

    async def process_once(self) -> bool:
        now = datetime.now(UTC).isoformat()
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            batches = self._memory.actionable_batches(connection, limit=1)
            if not batches:
                return False
            batch = batches[0]
            row = connection.execute(
                "SELECT status FROM outbox_messages WHERE id=?",
                (batch.outbox_message_id,),
            ).fetchone()
            if row is None or str(row[0]) == "failed":
                self._discard(connection, batch.id, now)
                return True
            if str(row[0]) != "sent":
                return False
            if not self._memory.enabled(connection, batch.user_id, now):
                self._discard(connection, batch.id, now)
                return True
            self._commit(connection, batch.id, batch.user_id, now)
            self._relationships.update_after_sent(
                connection, user_id=batch.user_id, activity_date=now[:10], now=now
            )
            connection.execute(
                "UPDATE memory_batches SET status='committed', summary_text=NULL, summary_start_message_id=NULL, summary_end_message_id=NULL, committed_at=? WHERE id=? AND status='pending'",
                (now, batch.id),
            )
            connection.execute(
                "DELETE FROM memory_batch_items WHERE batch_id=?", (batch.id,)
            )
            return True

    def _discard(self, connection: sqlite3.Connection, batch_id: int, now: str) -> None:
        connection.execute(
            "DELETE FROM memory_batch_items WHERE batch_id=?", (batch_id,)
        )
        connection.execute(
            "UPDATE memory_batches SET status='discarded', summary_text=NULL, summary_start_message_id=NULL, summary_end_message_id=NULL, discarded_at=? WHERE id=? AND status='pending'",
            (now, batch_id),
        )

    def _commit(
        self, connection: sqlite3.Connection, batch_id: int, user_id: int, now: str
    ) -> None:
        for r in connection.execute(
            "SELECT candidate_type, fact_kind, value, normalized_value, source_message_id, source_quote, confidence, importance, target_id, due_at FROM memory_batch_items WHERE batch_id=? ORDER BY id",
            (batch_id,),
        ):
            ctype, kind, value, norm, msg_id, quote, conf, imp, target_id, due_at = r
            if ctype == "fact":
                self._commit_fact(
                    connection,
                    user_id,
                    str(kind),
                    str(value),
                    str(norm),
                    int(msg_id) if msg_id else None,
                    str(quote) if quote else "",
                    float(conf),
                    float(imp),
                    int(target_id) if target_id else None,
                    now,
                )
            elif ctype == "shared_topic":
                connection.execute(
                    """INSERT INTO relationship_topics(user_id, topic, normalized_topic, status, mention_count, weight, first_seen_at, last_seen_at, created_at, updated_at) VALUES (?, ?, ?, 'active', 1, ?, ?, ?, ?, ?) ON CONFLICT(user_id, normalized_topic) WHERE status='active' DO UPDATE SET mention_count=mention_count+1, weight=max(weight, excluded.weight), last_seen_at=excluded.last_seen_at, updated_at=excluded.updated_at""",
                    (user_id, value, norm, imp, now, now, now, now),
                )
            elif ctype == "open_loop":
                connection.execute(
                    """INSERT INTO open_loops(user_id, value, normalized_value, status, importance, source_message_id, due_at, first_seen_at, last_mentioned_at, created_at, updated_at) VALUES (?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_id, normalized_value) WHERE status='open'
                    DO UPDATE SET importance=max(importance, excluded.importance), last_mentioned_at=excluded.last_mentioned_at, updated_at=excluded.updated_at""",
                    (user_id, value, norm, imp, msg_id, due_at, now, now, now, now),
                )
            elif ctype == "resolve_open_loop" and target_id is not None:
                connection.execute(
                    "UPDATE open_loops SET status='resolved', resolved_at=?, updated_at=? WHERE id=? AND user_id=? AND status='open'",
                    (now, now, int(target_id), user_id),
                )
        row = connection.execute(
            "SELECT ai_generation_id, summary_text, summary_start_message_id, summary_end_message_id FROM memory_batches WHERE id=?",
            (batch_id,),
        ).fetchone()
        if row and row[1] is not None:
            buf = connection.execute(
                "SELECT id FROM conversation_buffers WHERE user_id=? AND id=(SELECT MIN(buffer_id) FROM conversation_buffer_messages WHERE message_id BETWEEN ? AND ?)",
                (user_id, int(row[2]), int(row[3])),
            ).fetchone()
            if buf is not None:
                connection.execute(
                    "INSERT OR IGNORE INTO dialogue_summaries(user_id, conversation_buffer_id, ai_generation_id, start_message_id, end_message_id, summary_text, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)",
                    (
                        user_id,
                        int(buf[0]),
                        int(row[0]),
                        int(row[2]),
                        int(row[3]),
                        str(row[1]),
                        now,
                        now,
                    ),
                )

    def _commit_fact(
        self,
        connection: sqlite3.Connection,
        user_id: int,
        kind: str,
        value: str,
        norm: str,
        msg_id: int | None,
        quote: str,
        conf: float,
        imp: float,
        target_id: int | None,
        now: str,
    ) -> None:
        dup = connection.execute(
            "SELECT id FROM user_facts WHERE user_id=? AND kind=? AND normalized_value=? AND status='active'",
            (user_id, kind, norm),
        ).fetchone()
        if dup is not None:
            fact_id = int(dup[0])
            connection.execute(
                "UPDATE user_facts SET confirmation_count=confirmation_count+1, last_confirmed_at=?, updated_at=? WHERE id=? AND user_id=?",
                (now, now, fact_id, user_id),
            )
            if msg_id is not None and quote:
                connection.execute(
                    "INSERT INTO user_fact_evidence(user_fact_id, message_id, source_quote, created_at) VALUES (?, ?, ?, ?)",
                    (fact_id, msg_id, quote, now),
                )
            return
        if target_id is not None:
            target = connection.execute(
                "SELECT user_id, kind, status FROM user_facts WHERE id=?", (target_id,)
            ).fetchone()
            if (
                target is not None
                and int(target[0]) == user_id
                and str(target[1]) == kind
                and str(target[2]) == "active"
            ):
                cur = connection.execute(
                    "INSERT INTO user_facts(user_id, kind, value, normalized_value, status, confidence, importance, privacy_level, source_message_id, first_observed_at, last_confirmed_at, confirmation_count, created_at, updated_at) VALUES (?, ?, ?, ?, 'active', ?, ?, 'ordinary', ?, ?, ?, 1, ?, ?)",
                    (user_id, kind, value, norm, conf, imp, msg_id, now, now, now, now),
                )
                if cur.lastrowid is None:
                    raise RuntimeError("fact insert missing id")
                new_id = int(cur.lastrowid)
                connection.execute(
                    "UPDATE user_facts SET status='superseded', superseded_by_fact_id=?, updated_at=? WHERE id=? AND user_id=?",
                    (new_id, now, target_id, user_id),
                )
                if msg_id is not None and quote:
                    connection.execute(
                        "INSERT INTO user_fact_evidence(user_fact_id, message_id, source_quote, created_at) VALUES (?, ?, ?, ?)",
                        (new_id, msg_id, quote, now),
                    )
            return
        cur = connection.execute(
            "INSERT INTO user_facts(user_id, kind, value, normalized_value, status, confidence, importance, privacy_level, source_message_id, first_observed_at, last_confirmed_at, confirmation_count, created_at, updated_at) VALUES (?, ?, ?, ?, 'active', ?, ?, 'ordinary', ?, ?, ?, 1, ?, ?)",
            (user_id, kind, value, norm, conf, imp, msg_id, now, now, now, now),
        )
        if msg_id is not None and quote:
            connection.execute(
                "INSERT INTO user_fact_evidence(user_fact_id, message_id, source_quote, created_at) VALUES (?, ?, ?, ?)",
                (int(cur.lastrowid or 0), msg_id, quote, now),
            )

    async def run(self) -> None:
        while True:
            processed = await self.process_once()
            if not processed:
                await asyncio.sleep(self._poll_interval)
