# ruff: noqa: E501
"""Deterministic, offline memory selection."""

import re
import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SelectedMemory:
    facts: tuple[tuple[int, str, str], ...]
    loops: tuple[tuple[int, str, str], ...]
    topics: tuple[tuple[int, str, str], ...]
    summaries: tuple[str, ...]
    char_limit: int = 1800

    @property
    def fact_ids(self) -> set[int]:
        return {item[0] for item in self.facts}

    @property
    def count(self) -> int:
        return (
            len(self.facts) + len(self.loops) + len(self.topics) + len(self.summaries)
        )


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[\w]{4,}", text.casefold(), re.UNICODE)}


class MemorySelector:
    def __init__(
        self,
        *,
        fact_limit: int = 6,
        loop_limit: int = 3,
        topic_limit: int = 3,
        summary_limit: int = 2,
        char_limit: int = 1800,
    ) -> None:
        self._fact_limit = fact_limit
        self._loop_limit = loop_limit
        self._topic_limit = topic_limit
        self._summary_limit = summary_limit
        self._char_limit = char_limit

    def select(
        self, connection: sqlite3.Connection, *, user_id: int, current_text: str
    ) -> SelectedMemory:
        current_tokens = _tokens(current_text)
        facts: list[tuple[float, int, str, str, str]] = []
        for r in connection.execute(
            "SELECT id, kind, value, normalized_value, importance, confirmation_count, last_confirmed_at FROM user_facts WHERE user_id=? AND status='active'",
            (user_id,),
        ):
            reason = "preferred_name" if str(r[1]) == "preferred_name" else ""
            overlap = bool(current_tokens & _tokens(f"{r[1]} {r[2]} {r[3]}"))
            if overlap:
                reason = "keyword_overlap"
            elif not reason and float(r[4]) >= 0.85:
                reason = "high_importance_recent"
            if not reason:
                continue
            score = (
                (10 if reason == "preferred_name" else 0)
                + (5 if overlap else 0)
                + float(r[4])
                + min(int(r[5]), 5) / 10
            )
            facts.append((score, int(r[0]), str(r[2]), reason, str(r[6])))
        facts.sort(key=lambda x: (-x[0], -x[1]))
        loops = [
            (int(r[0]), str(r[1]), "active_open_loop")
            for r in connection.execute(
                "SELECT id, value FROM open_loops WHERE user_id=? AND status='open' ORDER BY importance DESC, last_mentioned_at DESC LIMIT ?",
                (user_id, self._loop_limit),
            )
        ]
        topics = []
        for r in connection.execute(
            "SELECT id, topic, normalized_topic, weight FROM relationship_topics WHERE user_id=? AND status='active'",
            (user_id,),
        ):
            overlap = bool(current_tokens & _tokens(f"{r[1]} {r[2]}"))
            if overlap or float(r[3]) >= 0.8:
                topics.append(
                    (
                        float(r[3]) + (1 if overlap else 0),
                        int(r[0]),
                        str(r[1]),
                        "shared_topic_match" if overlap else "high_importance_recent",
                    )
                )
        topics.sort(key=lambda x: (-x[0], -x[1]))
        selected_summaries: list[str] = []
        chars = 0
        for r in connection.execute(
            "SELECT summary_text FROM dialogue_summaries WHERE user_id=? AND status='active' ORDER BY end_message_id DESC LIMIT ?",
            (user_id, self._summary_limit),
        ):
            text = str(r[0])
            if chars + len(text) > self._char_limit:
                continue
            selected_summaries.append(text)
            chars += len(text)
        selected_facts: list[tuple[int, str, str]] = []
        selected_loops: list[tuple[int, str, str]] = []
        selected_topics: list[tuple[int, str, str]] = []
        for _, fid, value, reason, _ in facts:
            if len(selected_facts) >= self._fact_limit:
                break
            if chars + len(value) > self._char_limit:
                continue
            selected_facts.append((fid, value, reason))
            chars += len(value)
        for lid, value, reason in loops:
            if len(selected_loops) >= self._loop_limit:
                break
            if chars + len(value) > self._char_limit:
                continue
            selected_loops.append((lid, value, reason))
            chars += len(value)
        for _, tid, topic, reason in topics:
            if len(selected_topics) >= self._topic_limit:
                break
            if chars + len(topic) > self._char_limit:
                continue
            selected_topics.append((tid, topic, reason))
            chars += len(topic)
        return SelectedMemory(
            tuple(selected_facts),
            tuple(selected_loops),
            tuple(selected_topics),
            tuple(selected_summaries),
            self._char_limit,
        )
