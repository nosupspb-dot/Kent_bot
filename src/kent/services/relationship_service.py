# ruff: noqa: E501
"""Deterministic relationship stage progression."""

import json
import sqlite3
from importlib.resources import files

STAGES = ("new", "familiar", "friendly", "trusted")


class RelationshipService:
    def __init__(self) -> None:
        self._rules = json.loads(
            files("kent.resources")
            .joinpath("relationship_rules_v1.yaml")
            .read_text("utf-8")
        )["transitions"]

    def update_after_sent(
        self,
        connection: sqlite3.Connection,
        *,
        user_id: int,
        activity_date: str,
        now: str,
    ) -> None:
        connection.execute(
            "INSERT INTO relationship_activity_days(user_id, activity_date, created_at) VALUES (?, ?, ?) ON CONFLICT(user_id, activity_date) DO NOTHING",
            (user_id, activity_date, now),
        )
        active_days = int(
            connection.execute(
                "SELECT COUNT(*) FROM relationship_activity_days WHERE user_id=?",
                (user_id,),
            ).fetchone()[0]
        )
        meaningful = int(
            connection.execute(
                "SELECT COUNT(*) FROM user_facts WHERE user_id=? AND status='active' AND importance>=0.45",
                (user_id,),
            ).fetchone()[0]
        )
        meaningful += int(
            connection.execute(
                "SELECT COUNT(*) FROM relationship_topics WHERE user_id=? AND status='active'",
                (user_id,),
            ).fetchone()[0]
        )
        meaningful += int(
            connection.execute(
                "SELECT COUNT(*) FROM open_loops WHERE user_id=? AND status='open'",
                (user_id,),
            ).fetchone()[0]
        )
        connection.execute(
            """INSERT INTO relationship_states(user_id, stage, score, active_days, successful_conversations, meaningful_memory_count, last_active_date, created_at, updated_at)
        VALUES (?, 'new', 0, ?, 1, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET successful_conversations=successful_conversations+1, active_days=?, meaningful_memory_count=?, last_active_date=?, updated_at=?""",
            (
                user_id,
                active_days,
                meaningful,
                activity_date,
                now,
                now,
                active_days,
                meaningful,
                activity_date,
                now,
            ),
        )
        row = connection.execute(
            "SELECT stage, successful_conversations FROM relationship_states WHERE user_id=?",
            (user_id,),
        ).fetchone()
        stage = str(row[0])
        conv = int(row[1])
        new_stage = stage
        for candidate in ("familiar", "friendly", "trusted"):
            rule = self._rules[candidate]
            if (
                conv >= int(rule["successful_conversations"])
                and active_days >= int(rule["active_days"])
                and meaningful >= int(rule["meaningful_memory_count"])
            ):
                new_stage = candidate
        if STAGES.index(new_stage) > STAGES.index(stage):
            connection.execute(
                "UPDATE relationship_states SET stage=?, score=?, updated_at=? WHERE user_id=?",
                (new_stage, float(STAGES.index(new_stage)), now, user_id),
            )
