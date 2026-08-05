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

    def fail(
        self, connection: sqlite3.Connection, *, job_id: int, error_type: str, now: str
    ) -> None:
        connection.execute(
            """UPDATE ai_generations SET status='failed', error_type=?, updated_at=?
            WHERE scheduled_job_id=? AND status!='completed'""",
            (error_type, now, job_id),
        )
