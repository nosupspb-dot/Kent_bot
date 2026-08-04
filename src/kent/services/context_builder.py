"""Bounded, user-isolated dialogue context restored from SQLite."""

import sqlite3
from dataclasses import dataclass

from kent.ai.canon import KentCanon


@dataclass(frozen=True, slots=True)
class DialogueMessage:
    role: str
    content: str


@dataclass(frozen=True, slots=True)
class DialogueContext:
    instructions: str
    messages: tuple[DialogueMessage, ...]


class ContextBuilder:
    def __init__(
        self,
        canon: KentCanon,
        persona: str,
        policy: str,
        *,
        max_messages: int = 12,
        max_characters: int = 6000,
    ) -> None:
        if max_messages < 1 or max_characters < 1:
            raise ValueError("context limits must be positive")
        self._instructions = (
            f"{canon.compact()}\n\n{persona.strip()}\n\n{policy.strip()}"
        )
        self._max_messages = max_messages
        self._max_characters = max_characters

    def build(
        self, connection: sqlite3.Connection, *, user_id: int, buffer_id: int
    ) -> DialogueContext:
        current_ids = {
            int(row[0])
            for row in connection.execute(
                """SELECT message_id FROM conversation_buffer_messages
                WHERE buffer_id = ?""",
                (buffer_id,),
            )
        }
        rows = connection.execute(
            """SELECT m.id, 'user', m.text, m.created_at FROM messages m
            JOIN conversation_buffer_messages cbm ON cbm.message_id = m.id
            JOIN conversation_buffers cb ON cb.id = cbm.buffer_id
            WHERE m.user_id = ? AND cb.user_id = ? AND cb.state = 'sent'
              AND m.direction = 'inbound' AND m.message_type = 'text'
              AND m.text IS NOT NULL AND m.text NOT LIKE '/%'
            UNION ALL
            SELECT id, 'assistant', text, created_at FROM outbox_messages
            WHERE user_id = ? AND status = 'sent'
            ORDER BY created_at DESC, id DESC LIMIT ?""",
            (user_id, user_id, user_id, self._max_messages * 3),
        ).fetchall()
        candidates = [
            DialogueMessage(str(row[1]), str(row[2]))
            for row in rows
            if str(row[1]) == "assistant" or int(row[0]) not in current_ids
        ]
        current = connection.execute(
            """SELECT m.text FROM conversation_buffer_messages cbm
            JOIN messages m ON m.id=cbm.message_id
            WHERE cbm.buffer_id=? AND m.user_id=? ORDER BY m.created_at, m.id""",
            (buffer_id, user_id),
        ).fetchall()
        candidates = list(
            reversed(candidates[: max(0, self._max_messages - len(current))])
        )
        candidates.extend(
            DialogueMessage("user", str(row[0]))
            for row in current
            if row[0] is not None
        )
        kept: list[DialogueMessage] = []
        chars = 0
        for message in reversed(candidates[-self._max_messages :]):
            if chars + len(message.content) > self._max_characters:
                continue
            kept.append(message)
            chars += len(message.content)
        return DialogueContext(self._instructions, tuple(reversed(kept)))


__all__ = ["ContextBuilder", "DialogueContext", "DialogueMessage"]
