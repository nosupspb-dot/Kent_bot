"""Durable voice-generation decisions and persistence."""

import sqlite3

from kent.repositories import OutboxRepository


def wants_voice(
    delivery_mode: str,
    *,
    enabled: bool,
    mode: str,
    text: str,
    limit: int,
    user_text: str = "",
) -> bool:
    """Apply local availability, test override, and hard length safeguards."""
    if not enabled or mode == "off" or len(text) > limit:
        return False
    if mode != "always" and _explicitly_requests_text(user_text):
        return False
    return mode == "always" or delivery_mode == "voice"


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


__all__ = ["enqueue_voice_generation", "wants_voice"]
