"""Durable voice-generation decisions and persistence."""

import sqlite3
from datetime import datetime, timedelta

from kent.repositories import OutboxRepository


def wants_voice(
    delivery_mode: str,
    *,
    enabled: bool,
    mode: str,
    text: str,
    limit: int,
    user_text: str = "",
    connection: sqlite3.Connection | None = None,
    user_id: int | None = None,
    source_type: str = "conversation",
    now: str | None = None,
) -> bool:
    """Apply local availability, test override, and hard length safeguards."""
    if not enabled or mode == "off" or len(text) > limit:
        return False
    if mode != "always" and _explicitly_requests_text(user_text):
        return False
    if mode == "always":
        return True
    if delivery_mode != "voice":
        return False
    if strong_voice_reason(user_text):
        return True
    if connection is None or user_id is None or now is None:
        return False
    return _spontaneous_voice_allowed(
        connection, user_id=user_id, source_type=source_type, now=now
    )


def _explicitly_requests_text(text: str) -> bool:
    normalized = " ".join(text.casefold().replace("ё", "е").split())
    return any(
        phrase in normalized
        for phrase in (
            "ответь текстом",
            "ответь письменно",
            "напиши текстом",
            "напиши сообщением",
            "без голосового",
            "не голосом",
            "no voice",
            "reply in text",
            "text only",
        )
    )


def strong_voice_reason(text: str) -> bool:
    normalized = " ".join(text.casefold().replace("ё", "е").split())
    return ("скажи" in normalized and "голос" in normalized) or any(
        phrase in normalized
        for phrase in (
            "как произносится",
            "как произнести",
            "как звучит",
            "произнеси",
            "скажи голосом",
            "голосовым сообщением",
            "послушать француз",
            "потренируем произношение",
            "pronunciation",
            "how do you pronounce",
            "say it aloud",
        )
    )


def _spontaneous_voice_allowed(
    connection: sqlite3.Connection, *, user_id: int, source_type: str, now: str
) -> bool:
    current = datetime.fromisoformat(now)
    row = connection.execute(
        """SELECT MAX(created_at) FROM voice_rarity_events
        WHERE user_id=? AND source_type=?""",
        (user_id, source_type),
    ).fetchone()
    last = datetime.fromisoformat(str(row[0])) if row and row[0] else None
    minimum_interval = timedelta(days=7 if source_type == "initiative" else 1)
    if last is not None and current - last < minimum_interval:
        return False
    if source_type == "initiative":
        return True
    delivered = connection.execute(
        """SELECT COUNT(*) FROM outbox_messages
        WHERE user_id=? AND status='sent'
          AND idempotency_key NOT LIKE 'voice-disclosure:%'
          AND (? IS NULL OR sent_at > ?)""",
        (
            user_id,
            None if last is None else last.isoformat(),
            None if last is None else last.isoformat(),
        ),
    ).fetchone()
    return int(delivered[0]) >= 15


def record_spontaneous_voice(
    connection: sqlite3.Connection,
    *,
    user_id: int,
    source_type: str,
    source_id: int,
    now: str,
) -> None:
    connection.execute(
        """INSERT INTO voice_rarity_events(user_id,source_type,source_id,created_at)
        VALUES(?,?,?,?) ON CONFLICT(source_type,source_id) DO NOTHING""",
        (user_id, source_type, source_id, now),
    )


def enqueue_voice_generation(
    connection: sqlite3.Connection,
    *,
    user_id: int,
    source_type: str,
    source_id: int,
    transcript: str,
    model: str,
    voice: str,
    audio_format: str,
    now: str,
) -> int:
    connection.execute(
        """INSERT INTO voice_generations(user_id,source_type,source_id,transcript,
        model,voice,format,input_text_length,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source_type,source_id) DO NOTHING""",
        (
            user_id,
            source_type,
            source_id,
            transcript,
            model,
            voice,
            audio_format,
            len(transcript),
            now,
            now,
        ),
    )
    row = connection.execute(
        "SELECT id FROM voice_generations WHERE source_type=? AND source_id=?",
        (source_type, source_id),
    ).fetchone()
    if row is None:
        raise RuntimeError("voice generation enqueue failed")
    voice_id = int(row[0])
    outbox_id = OutboxRepository().enqueue(
        connection,
        user_id=user_id,
        text=transcript,
        idempotency_key=f"voice-outbox:{voice_id}",
        now=now,
        delivery_type="voice",
        asset_path="pending",
    )
    connection.execute(
        "UPDATE voice_generations SET outbox_message_id=? WHERE id=?",
        (outbox_id, voice_id),
    )
    connection.execute(
        """INSERT INTO scheduled_jobs(user_id,job_type,due_at,payload_json,
        idempotency_key,created_at,updated_at) VALUES(?,'voice_synthesis',?, ?,?,?,?)
        ON CONFLICT(idempotency_key) DO NOTHING""",
        (
            user_id,
            now,
            f'{{"voice_generation_id":{voice_id}}}',
            f"voice-synthesis:{voice_id}",
            now,
            now,
        ),
    )
    return voice_id


__all__ = [
    "enqueue_voice_generation",
    "record_spontaneous_voice",
    "strong_voice_reason",
    "wants_voice",
]
