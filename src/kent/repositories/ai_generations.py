"""Safe metadata persistence for OpenAI generations."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kent.ai import AIResponse


class AIGenerationRepository:
    """Track a single generation for each scheduled conversation job."""

    def start(
        self, connection: sqlite3.Connection, *, job_id: int, model: str, now: str
    ) -> bool:
        cursor = connection.execute(
            """INSERT INTO ai_generations(
                scheduled_job_id, model, status, created_at, updated_at)
            VALUES (?, ?, 'processing', ?, ?)
            ON CONFLICT(scheduled_job_id) DO UPDATE SET
                status = CASE WHEN status = 'completed' THEN status
                    ELSE 'processing' END,
                error_type = CASE WHEN status = 'completed' THEN error_type
                    ELSE NULL END,
                updated_at = excluded.updated_at
            WHERE status != 'completed'""",
            (job_id, model, now, now),
        )
        row = connection.execute(
            "SELECT status FROM ai_generations WHERE scheduled_job_id = ?", (job_id,)
        ).fetchone()
        return cursor.rowcount > 0 and row is not None and row[0] == "processing"

    def complete(
        self,
        connection: sqlite3.Connection,
        *,
        job_id: int,
        response: AIResponse,
        now: str,
    ) -> None:
        connection.execute(
            """UPDATE ai_generations SET status = 'completed',
            openai_response_id = ?, input_tokens = ?, output_tokens = ?,
            error_type = NULL, updated_at = ? WHERE scheduled_job_id = ?""",
            (
                response.response_id,
                response.input_tokens,
                response.output_tokens,
                now,
                job_id,
            ),
        )

    def fail(
        self, connection: sqlite3.Connection, *, job_id: int, error_type: str, now: str
    ) -> None:
        connection.execute(
            """UPDATE ai_generations SET status = 'failed', error_type = ?,
            updated_at = ? WHERE scheduled_job_id = ? AND status != 'completed'""",
            (error_type, now, job_id),
        )
