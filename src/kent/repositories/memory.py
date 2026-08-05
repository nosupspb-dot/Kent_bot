# ruff: noqa: E501
"""SQLite helpers for user memory, summaries, and relationships."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MemoryBatch:
    id: int
    user_id: int
    ai_generation_id: int
    outbox_message_id: int
    status: str


class MemoryRepository:
    def enabled(self, connection: sqlite3.Connection, user_id: int, now: str) -> bool:
        connection.execute(
            """INSERT INTO user_memory_settings(user_id, memory_enabled, created_at, updated_at)
            VALUES (?, 1, ?, ?) ON CONFLICT(user_id) DO NOTHING""",
            (user_id, now, now),
        )
        row = connection.execute(
            "SELECT memory_enabled FROM user_memory_settings WHERE user_id=?",
            (user_id,),
        ).fetchone()
        return row is None or int(row[0]) == 1

    def set_enabled(
        self, connection: sqlite3.Connection, user_id: int, enabled: bool, now: str
    ) -> None:
        connection.execute(
            """INSERT INTO user_memory_settings(user_id, memory_enabled, created_at, updated_at)
            VALUES (?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET memory_enabled=excluded.memory_enabled, updated_at=excluded.updated_at""",
            (user_id, int(enabled), now, now),
        )

    def create_batch(
        self,
        connection: sqlite3.Connection,
        *,
        user_id: int,
        ai_generation_id: int,
        outbox_message_id: int,
        summary_text: str | None,
        summary_range: tuple[int, int] | None,
        now: str,
    ) -> int:
        start_id = summary_range[0] if summary_range else None
        end_id = summary_range[1] if summary_range else None
        connection.execute(
            """INSERT INTO memory_batches(user_id, ai_generation_id, outbox_message_id, status, summary_text, summary_start_message_id, summary_end_message_id, created_at)
            VALUES (?, ?, ?, 'pending', ?, ?, ?, ?) ON CONFLICT(ai_generation_id) DO NOTHING""",
            (
                user_id,
                ai_generation_id,
                outbox_message_id,
                summary_text,
                start_id,
                end_id,
                now,
            ),
        )
        row = connection.execute(
            "SELECT id FROM memory_batches WHERE ai_generation_id=?",
            (ai_generation_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("memory batch missing")
        return int(row[0])

    def add_item(
        self,
        connection: sqlite3.Connection,
        *,
        batch_id: int,
        candidate_type: str,
        fact_kind: str | None,
        value: str,
        normalized_value: str,
        source_message_id: int | None,
        source_quote: str | None,
        confidence: float,
        importance: float,
        target_id: int | None,
        due_at: str | None,
        now: str,
    ) -> None:
        connection.execute(
            """INSERT INTO memory_batch_items(batch_id, candidate_type, fact_kind, value, normalized_value, source_message_id, source_quote, confidence, importance, target_id, due_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                batch_id,
                candidate_type,
                fact_kind,
                value,
                normalized_value,
                source_message_id,
                source_quote,
                confidence,
                importance,
                target_id,
                due_at,
                now,
            ),
        )

    def actionable_batches(
        self, connection: sqlite3.Connection, limit: int = 10
    ) -> list[MemoryBatch]:
        rows = connection.execute(
            """SELECT mb.id, mb.user_id, mb.ai_generation_id, mb.outbox_message_id, mb.status
            FROM memory_batches mb LEFT JOIN outbox_messages ob
              ON ob.id = mb.outbox_message_id
            WHERE mb.status='pending' AND (ob.id IS NULL OR ob.status IN ('sent', 'failed'))
            ORDER BY mb.created_at, mb.id LIMIT ?""",
            (limit,),
        ).fetchall()
        return [
            MemoryBatch(int(r[0]), int(r[1]), int(r[2]), int(r[3]), str(r[4]))
            for r in rows
        ]

    def forget_all(
        self, connection: sqlite3.Connection, user_id: int, now: str
    ) -> None:
        fact_ids = [
            int(r[0])
            for r in connection.execute(
                "SELECT id FROM user_facts WHERE user_id=?", (user_id,)
            )
        ]
        if fact_ids:
            placeholders = ",".join("?" for _ in fact_ids)
            connection.execute(
                f"DELETE FROM user_fact_evidence WHERE user_fact_id IN ({placeholders})",
                tuple(fact_ids),
            )
            connection.execute(
                f"DELETE FROM generation_memory_context WHERE user_fact_id IN ({placeholders})",
                tuple(fact_ids),
            )
        connection.execute(
            "UPDATE user_facts SET status='deleted', updated_at=? WHERE user_id=?",
            (now, user_id),
        )
        connection.execute(
            "UPDATE dialogue_summaries SET status='deleted', summary_text='', updated_at=? WHERE user_id=?",
            (now, user_id),
        )
        connection.execute(
            "UPDATE relationship_topics SET status='deleted', updated_at=? WHERE user_id=?",
            (now, user_id),
        )
        connection.execute(
            "UPDATE open_loops SET status='deleted', updated_at=? WHERE user_id=?",
            (now, user_id),
        )
        batch_ids = [
            int(r[0])
            for r in connection.execute(
                "SELECT id FROM memory_batches WHERE user_id=?", (user_id,)
            )
        ]
        if batch_ids:
            placeholders = ",".join("?" for _ in batch_ids)
            connection.execute(
                f"DELETE FROM memory_batch_items WHERE batch_id IN ({placeholders})",
                tuple(batch_ids),
            )
        connection.execute(
            "UPDATE memory_batches SET status=CASE WHEN status='pending' THEN 'discarded' ELSE status END, summary_text=NULL, summary_start_message_id=NULL, summary_end_message_id=NULL, discarded_at=CASE WHEN status='pending' THEN ? ELSE discarded_at END WHERE user_id=?",
            (now, user_id),
        )
        connection.execute(
            "DELETE FROM generation_memory_context WHERE ai_generation_id IN (SELECT id FROM ai_generations WHERE scheduled_job_id IN (SELECT id FROM scheduled_jobs WHERE user_id=?))",
            (user_id,),
        )
        connection.execute(
            "DELETE FROM relationship_activity_days WHERE user_id=?", (user_id,)
        )
        connection.execute(
            """INSERT INTO relationship_states(user_id, stage, score, active_days, successful_conversations, meaningful_memory_count, created_at, updated_at)
            VALUES (?, 'new', 0, 0, 0, 0, ?, ?) ON CONFLICT(user_id) DO UPDATE SET stage='new', score=0, active_days=0, successful_conversations=0, meaningful_memory_count=0, updated_at=excluded.updated_at""",
            (user_id, now, now),
        )

    def forget_one(
        self,
        connection: sqlite3.Connection,
        user_id: int,
        prefix: str,
        item_id: int,
        now: str,
    ) -> bool:
        table = {"F": "user_facts", "T": "relationship_topics", "L": "open_loops"}.get(
            prefix
        )
        if table is None:
            return False
        col = "status='deleted'" if prefix != "L" else "status='deleted'"
        cur = connection.execute(
            f"UPDATE {table} SET {col}, updated_at=? WHERE id=? AND user_id=?",
            (now, item_id, user_id),
        )
        if cur.rowcount > 0 and prefix == "F":
            connection.execute(
                "DELETE FROM user_fact_evidence WHERE user_fact_id=?", (item_id,)
            )
            connection.execute(
                "DELETE FROM generation_memory_context WHERE user_fact_id=?", (item_id,)
            )
        return cur.rowcount > 0
