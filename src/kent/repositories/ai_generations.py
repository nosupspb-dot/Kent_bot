# ruff: noqa: E501
"""Safe metadata persistence for OpenAI generations."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from kent.ai.pricing import estimate_cost
from kent.ai.versions import (
    CANON_VERSION,
    DIALOGUE_POLICY_VERSION,
    MEMORY_POLICY_VERSION,
    PERSONA_PROMPT_VERSION,
    RESPONSE_SCHEMA_VERSION,
)

if TYPE_CHECKING:
    from kent.ai.client import AIResponse


class AIGenerationRepository:
    def start(
        self, connection: sqlite3.Connection, *, job_id: int, model: str, now: str
    ) -> bool:
        cursor = connection.execute(
            """INSERT INTO ai_generations(scheduled_job_id, model, status,
              canon_version, persona_prompt_version, dialogue_policy_version,
              response_schema_version, memory_policy_version, memory_enabled, selected_memory_count, created_at, updated_at)
            VALUES (?, ?, 'processing', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(scheduled_job_id) DO UPDATE SET status='processing',
              error_type=NULL, updated_at=excluded.updated_at
              WHERE status!='completed'""",
            (
                job_id,
                model,
                CANON_VERSION,
                PERSONA_PROMPT_VERSION,
                DIALOGUE_POLICY_VERSION,
                RESPONSE_SCHEMA_VERSION,
                MEMORY_POLICY_VERSION,
                1,
                0,
                now,
                now,
            ),
        )
        return cursor.rowcount > 0

    def generation_id(self, connection: sqlite3.Connection, *, job_id: int) -> int:
        row = connection.execute(
            "SELECT id FROM ai_generations WHERE scheduled_job_id=?", (job_id,)
        ).fetchone()
        if row is None:
            raise RuntimeError("generation missing")
        return int(row[0])

    def set_memory_context(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: int,
        memory_enabled: bool,
        selected_memory_count: int,
    ) -> None:
        connection.execute(
            "UPDATE ai_generations SET memory_enabled=?, selected_memory_count=? WHERE scheduled_job_id=?",
            (int(memory_enabled), selected_memory_count, job_id),
        )

    def record_memory_context(
        self,
        connection: sqlite3.Connection,
        *,
        generation_id: int,
        user_id: int,
        facts: tuple[tuple[int, str, str], ...],
        loops: tuple[tuple[int, str, str], ...],
        topics: tuple[tuple[int, str, str], ...],
        now: str,
    ) -> None:
        rank = 1
        for fact_id, _value, reason in facts:
            connection.execute(
                """INSERT INTO generation_memory_context(
                    ai_generation_id, user_fact_id, selection_reason, rank, created_at
                ) SELECT ?, id, ?, ?, ? FROM user_facts
                WHERE id=? AND user_id=? AND status='active'
                ON CONFLICT(ai_generation_id, user_fact_id) WHERE user_fact_id IS NOT NULL
                DO UPDATE SET selection_reason=excluded.selection_reason, rank=excluded.rank""",
                (generation_id, reason, rank, now, fact_id, user_id),
            )
            rank += 1
        for loop_id, _value, reason in loops:
            connection.execute(
                """INSERT INTO generation_memory_context(
                    ai_generation_id, open_loop_id, selection_reason, rank, created_at
                ) SELECT ?, id, ?, ?, ? FROM open_loops
                WHERE id=? AND user_id=? AND status='open'
                ON CONFLICT(ai_generation_id, open_loop_id) WHERE open_loop_id IS NOT NULL
                DO UPDATE SET selection_reason=excluded.selection_reason, rank=excluded.rank""",
                (generation_id, reason, rank, now, loop_id, user_id),
            )
            rank += 1
        for topic_id, _value, reason in topics:
            connection.execute(
                """INSERT INTO generation_memory_context(
                    ai_generation_id, relationship_topic_id, selection_reason, rank, created_at
                ) SELECT ?, id, ?, ?, ? FROM relationship_topics
                WHERE id=? AND user_id=? AND status='active'
                ON CONFLICT(ai_generation_id, relationship_topic_id)
                WHERE relationship_topic_id IS NOT NULL
                DO UPDATE SET selection_reason=excluded.selection_reason, rank=excluded.rank""",
                (generation_id, reason, rank, now, topic_id, user_id),
            )
            rank += 1

    def mark_used_memory(
        self,
        connection: sqlite3.Connection,
        *,
        generation_id: int,
        used_fact_ids: tuple[int, ...],
    ) -> None:
        connection.execute(
            "UPDATE generation_memory_context SET model_reported_used=0 WHERE ai_generation_id=?",
            (generation_id,),
        )
        for fact_id in used_fact_ids:
            connection.execute(
                """UPDATE generation_memory_context SET model_reported_used=1
                WHERE ai_generation_id=? AND user_fact_id=?""",
                (generation_id, fact_id),
            )

    def complete(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: int,
        response: AIResponse,
        now: str,
        latency_ms: int = 0,
        repair_attempted: bool = False,
        fallback_used: bool = False,
        validation_error_type: str | None = None,
        model_reported_used_memory_count: int = 0,
    ) -> None:
        row = connection.execute(
            "SELECT model FROM ai_generations WHERE scheduled_job_id=?", (job_id,)
        ).fetchone()
        cost = (
            None
            if row is None
            else estimate_cost(
                str(row[0]), response.input_tokens, response.output_tokens
            )
        )
        connection.execute(
            """UPDATE ai_generations SET status='completed', openai_response_id=?,
            input_tokens=?, output_tokens=?, latency_ms=?, repair_attempted=?,
            fallback_used=?,
            validation_error_type=?, estimated_cost_usd=?, model_reported_used_memory_count=?, error_type=NULL, updated_at=?
            WHERE scheduled_job_id=?""",
            (
                response.response_id,
                response.input_tokens,
                response.output_tokens,
                latency_ms,
                int(repair_attempted),
                int(fallback_used),
                validation_error_type,
                cost,
                model_reported_used_memory_count,
                now,
                job_id,
            ),
        )

    def set_life_context(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: int,
        kent_activity: str | None,
        kent_location: str | None,
        kent_availability: str | None,
        selected_life_event_count: int,
    ) -> None:
        from kent.ai.versions import (
            DELAY_RULES_VERSION,
            LIFE_POLICY_VERSION,
            SCHEDULE_RULES_VERSION,
            STORYLINE_RULES_VERSION,
        )

        connection.execute(
            """UPDATE ai_generations SET life_policy_version=?, schedule_rules_version=?, delay_rules_version=?, storyline_rules_version=?, kent_activity=?, kent_location=?, kent_availability=?, selected_life_event_count=? WHERE scheduled_job_id=?""",
            (
                LIFE_POLICY_VERSION,
                SCHEDULE_RULES_VERSION,
                DELAY_RULES_VERSION,
                STORYLINE_RULES_VERSION,
                kent_activity,
                kent_location,
                kent_availability,
                selected_life_event_count,
                job_id,
            ),
        )

    def record_life_context(
        self,
        connection: sqlite3.Connection,
        *,
        generation_id: int,
        events: tuple[tuple[int, str, str, int], ...],
        now: str,
    ) -> None:
        for event_id, _text, reason, rank in events:
            connection.execute(
                """INSERT INTO generation_life_context(ai_generation_id,kent_event_id,selection_reason,rank,created_at)
                SELECT ?, id, ?, ?, ? FROM kent_events WHERE id=?
                ON CONFLICT(ai_generation_id,kent_event_id) DO UPDATE SET selection_reason=excluded.selection_reason, rank=excluded.rank""",
                (generation_id, reason, rank, now, event_id),
            )

    def mark_used_life(
        self,
        connection: sqlite3.Connection,
        *,
        generation_id: int,
        used_event_ids: tuple[int, ...],
    ) -> None:
        connection.execute(
            "UPDATE generation_life_context SET model_reported_used=0 WHERE ai_generation_id=?",
            (generation_id,),
        )
        for event_id in used_event_ids:
            connection.execute(
                "UPDATE generation_life_context SET model_reported_used=1 WHERE ai_generation_id=? AND kent_event_id=?",
                (generation_id, event_id),
            )
        connection.execute(
            "UPDATE ai_generations SET model_reported_used_life_event_count=? WHERE id=?",
            (len(used_event_ids), generation_id),
        )

    def reserve_disclosures(
        self,
        connection: sqlite3.Connection,
        *,
        generation_id: int,
        user_id: int,
        outbox_message_id: int,
        used_event_ids: tuple[int, ...],
        now: str,
    ) -> None:
        for event_id in used_event_ids:
            connection.execute(
                """INSERT INTO event_disclosures(kent_event_id,user_id,ai_generation_id,outbox_message_id,status,selected_at,updated_at,created_at)
                VALUES (?, ?, ?, ?, 'reserved', ?, ?, ?)
                ON CONFLICT(kent_event_id,user_id) DO UPDATE SET status=CASE WHEN status='disclosed' THEN status ELSE 'reserved' END, ai_generation_id=CASE WHEN status='disclosed' THEN ai_generation_id ELSE excluded.ai_generation_id END, outbox_message_id=CASE WHEN status='disclosed' THEN outbox_message_id ELSE excluded.outbox_message_id END, selected_at=CASE WHEN status='disclosed' THEN selected_at ELSE excluded.selected_at END, updated_at=excluded.updated_at""",
                (event_id, user_id, generation_id, outbox_message_id, now, now, now),
            )

    def fail(
        self, connection: sqlite3.Connection, *, job_id: int, error_type: str, now: str
    ) -> None:
        connection.execute(
            """UPDATE ai_generations SET status='failed', error_type=?, updated_at=?
            WHERE scheduled_job_id=? AND status!='completed'""",
            (error_type, now, job_id),
        )
