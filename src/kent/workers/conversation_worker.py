# ruff: noqa: E501
"""Consume due conversation jobs and generate durable validated replies."""

import asyncio
import json
import logging
import sqlite3
from datetime import UTC, datetime
from time import monotonic

from kent.ai import AIResponse, OpenAIClient
from kent.ai.response import FALLBACK_REPLY, ResponseValidationError, validate_response
from kent.db import Database
from kent.repositories import (
    AIGenerationRepository,
    MemoryRepository,
    OutboxRepository,
    ScheduledJobRepository,
)
from kent.services import ScheduledJobService
from kent.services.context_builder import ContextBuilder
from kent.services.memory_candidate_validator import (
    MemoryCandidateValidator,
    MemoryPrivacyPolicy,
)
from kent.services.voice import (
    enqueue_voice_generation,
    record_spontaneous_voice,
    strong_voice_reason,
    wants_voice,
)

_LOGGER = logging.getLogger(__name__)


class InvalidJobPayloadError(ValueError):
    pass


class MissingTelegramChatError(RuntimeError):
    pass


class ConversationWorker:
    def __init__(
        self,
        database: Database,
        ai_client: OpenAIClient,
        model: str,
        *,
        context_builder: ContextBuilder,
        memory_validator: MemoryCandidateValidator | None = None,
        summary_max_characters: int = 800,
        poll_interval: float = 0.5,
        tts_enabled: bool = False,
        voice_mode: str = "off",
        voice_max_characters: int = 600,
        tts_model: str = "gpt-4o-mini-tts",
        tts_voice: str = "cedar",
        tts_format: str = "opus",
    ) -> None:
        self._database = database
        self._ai_client = ai_client
        self._model = model
        self._context_builder = context_builder
        self._poll_interval = poll_interval
        self._jobs = ScheduledJobService(database, ScheduledJobRepository())
        self._generations = AIGenerationRepository()
        self._outbox = OutboxRepository()
        self._memory = MemoryRepository()
        self._memory_validator = memory_validator or MemoryCandidateValidator()
        self._summary_max_characters = summary_max_characters
        self._summary_privacy = MemoryPrivacyPolicy(summary_max_characters)
        self._tts_enabled, self._voice_mode = tts_enabled, voice_mode
        self._voice_max_characters = voice_max_characters
        self._tts_model, self._tts_voice, self._tts_format = (
            tts_model,
            tts_voice,
            tts_format,
        )

    async def process_once(self, now: datetime | None = None) -> bool:
        current = datetime.now(UTC) if now is None else now.astimezone(UTC)
        job = self._jobs.claim_due(current, job_type="conversation")
        if job is None:
            return False
        failure_stage = "pre_llm"
        validated_reply_ready = False
        try:
            buffer_id = self._buffer_id(job.payload)
            with self._database.connect() as connection:
                row = connection.execute(
                    "SELECT telegram_chat_id FROM users WHERE id=?", (job.user_id,)
                ).fetchone()
                if row is None or row[0] is None:
                    raise MissingTelegramChatError("delivery address unavailable")
                context = self._context_builder.build(
                    connection, user_id=job.user_id, buffer_id=buffer_id
                )
                if not context.messages:
                    raise InvalidJobPayloadError("conversation buffer is empty")
                self._generations.start(
                    connection,
                    job_id=job.id,
                    model=self._model,
                    now=current.isoformat(),
                )
                self._generations.set_memory_context(
                    connection,
                    job_id=job.id,
                    memory_enabled=context.memory_enabled,
                    selected_memory_count=context.selected_memory_count,
                )
                self._generations.set_life_context(
                    connection,
                    job_id=job.id,
                    kent_activity=context.kent_activity,
                    kent_location=context.kent_location,
                    kent_availability=context.kent_availability,
                    selected_life_event_count=len(context.selected_life_events),
                )

            started = monotonic()
            response = await self._ai_client.generate(context)
            failure_stage = "post_llm"
            repair_attempted = False
            fallback_used = False
            validation_error: str | None = None
            try:
                result = validate_response(
                    response.text,
                    selected_fact_ids=context.selected_fact_ids,
                    selected_life_event_ids=context.selected_life_event_ids,
                    summary_requested=context.summary_requested,
                )
                reply = result.reply_text
            except ResponseValidationError as error:
                repair_attempted = True
                validation_error = str(error)
                repaired = await self._ai_client.repair(context, response.text)
                response = AIResponse(
                    repaired.text,
                    repaired.response_id,
                    (response.input_tokens or 0) + (repaired.input_tokens or 0),
                    (response.output_tokens or 0) + (repaired.output_tokens or 0),
                )
                try:
                    result = validate_response(
                        repaired.text,
                        selected_fact_ids=context.selected_fact_ids,
                        selected_life_event_ids=context.selected_life_event_ids,
                        summary_requested=context.summary_requested,
                    )
                    reply = result.reply_text
                except ResponseValidationError:
                    fallback_used = True
                    reply = FALLBACK_REPLY
            validated_reply_ready = True
            failure_stage = "persistence"
            latency_ms = round((monotonic() - started) * 1000)
            completed_at = datetime.now(UTC).isoformat()
            with self._database.connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                self._generations.complete(
                    connection,
                    job_id=job.id,
                    response=response,
                    now=completed_at,
                    latency_ms=latency_ms,
                    repair_attempted=repair_attempted,
                    fallback_used=fallback_used,
                    validation_error_type=validation_error,
                    model_reported_used_memory_count=0
                    if fallback_used
                    else len(result.used_memory_ids),
                )
                generation_id = self._generations.generation_id(
                    connection, job_id=job.id
                )
                if context.memory_enabled:
                    self._generations.record_memory_context(
                        connection,
                        generation_id=generation_id,
                        user_id=job.user_id,
                        facts=context.selected_facts,
                        loops=context.selected_loops,
                        topics=context.selected_topics,
                        now=completed_at,
                    )
                    if not fallback_used:
                        self._generations.mark_used_memory(
                            connection,
                            generation_id=generation_id,
                            used_fact_ids=result.used_memory_ids,
                        )
                self._generations.record_life_context(
                    connection,
                    generation_id=generation_id,
                    events=context.selected_life_events,
                    now=completed_at,
                )
                if not fallback_used:
                    self._generations.mark_used_life(
                        connection,
                        generation_id=generation_id,
                        used_event_ids=result.used_life_event_ids,
                    )
                latest_user_text = next(
                    (
                        message.content
                        for message in reversed(context.messages)
                        if message.role == "user"
                    ),
                    "",
                )
                voice = not fallback_used and wants_voice(
                    result.delivery_mode,
                    enabled=self._tts_enabled,
                    mode=self._voice_mode,
                    text=reply,
                    limit=self._voice_max_characters,
                    user_text=latest_user_text,
                    connection=connection,
                    user_id=job.user_id,
                    source_type="conversation",
                    now=completed_at,
                )
                if voice:
                    if self._voice_mode != "always" and not strong_voice_reason(
                        latest_user_text
                    ):
                        record_spontaneous_voice(
                            connection,
                            user_id=job.user_id,
                            source_type="conversation",
                            source_id=job.id,
                            now=completed_at,
                        )
                    voice_id = enqueue_voice_generation(
                        connection,
                        user_id=job.user_id,
                        source_type="conversation",
                        source_id=job.id,
                        transcript=reply,
                        model=self._tts_model,
                        voice=self._tts_voice,
                        audio_format=self._tts_format,
                        now=completed_at,
                    )
                    outbox_id = int(
                        connection.execute(
                            "SELECT outbox_message_id FROM voice_generations WHERE id=?",
                            (voice_id,),
                        ).fetchone()[0]
                    )
                    disclosure = connection.execute(
                        "SELECT disclosure_sent FROM voice_user_state WHERE user_id=?",
                        (job.user_id,),
                    ).fetchone()
                    if disclosure is None or not disclosure[0]:
                        self._outbox.enqueue(
                            connection,
                            user_id=job.user_id,
                            text="Голос Кента синтезирован ИИ.",
                            idempotency_key=f"voice-disclosure:{job.user_id}",
                            now=completed_at,
                        )
                        connection.execute(
                            "INSERT INTO voice_user_state(user_id,disclosure_sent,updated_at) VALUES(?,1,?) ON CONFLICT(user_id) DO UPDATE SET disclosure_sent=1,updated_at=excluded.updated_at",
                            (job.user_id, completed_at),
                        )
                else:
                    outbox_id = self._outbox.enqueue(
                        connection,
                        user_id=job.user_id,
                        text=reply,
                        idempotency_key=f"ai-job:{job.id}",
                        now=completed_at,
                    )
                if not fallback_used:
                    self._generations.reserve_disclosures(
                        connection,
                        generation_id=generation_id,
                        user_id=job.user_id,
                        outbox_message_id=outbox_id,
                        used_event_ids=result.used_life_event_ids,
                        now=completed_at,
                    )
                summary = None if fallback_used else result.conversation_summary_delta
                if summary is not None and (
                    len(summary) > self._summary_max_characters
                    or self._summary_privacy.reject_derived_text(summary) is not None
                ):
                    summary = None
                batch_id = self._memory.create_batch(
                    connection,
                    user_id=job.user_id,
                    ai_generation_id=generation_id,
                    outbox_message_id=outbox_id,
                    summary_text=summary,
                    summary_range=context.summary_message_range if summary else None,
                    now=completed_at,
                )
                if context.memory_enabled and not fallback_used:
                    validated = self._memory_validator.validate(
                        connection,
                        user_id=job.user_id,
                        buffer_id=buffer_id,
                        candidates=result.memory_candidates,
                    )
                    for item in validated.accepted:
                        self._memory.add_item(
                            connection,
                            batch_id=batch_id,
                            candidate_type=item.candidate_type,
                            fact_kind=item.fact_kind,
                            value=item.value,
                            normalized_value=item.normalized_value,
                            source_message_id=item.source_message_id,
                            source_quote=item.source_quote,
                            confidence=item.confidence,
                            importance=item.importance,
                            target_id=item.target_id,
                            due_at=item.due_at,
                            now=completed_at,
                        )
                ScheduledJobRepository().finish(
                    connection, job_id=job.id, now=completed_at
                )
            return True
        except asyncio.CancelledError:
            raise
        except Exception as exception:
            error_type = type(exception).__name__
            failed_at = datetime.now(UTC).isoformat()
            if validated_reply_ready:
                with self._database.connect() as connection:
                    connection.execute("BEGIN IMMEDIATE")
                    self._generations.fail(
                        connection, job_id=job.id, error_type=error_type, now=failed_at
                    )
                    ScheduledJobRepository().fail_terminal(
                        connection,
                        job_id=job.id,
                        error_type=error_type,
                        now=failed_at,
                    )
            else:
                with self._database.connect() as connection:
                    self._generations.fail(
                        connection, job_id=job.id, error_type=error_type, now=failed_at
                    )
                self._jobs.fail(job.id, exception)
            _LOGGER.warning(
                "conversation job failed (worker=conversation, job_id=%s, stage=%s, error_type=%s, sqlite_errorname=%s, constraint_category=%s)",
                job.id,
                failure_stage,
                error_type,
                getattr(exception, "sqlite_errorname", None),
                "integrity" if isinstance(exception, sqlite3.IntegrityError) else None,
            )
            return True

    async def run(self) -> None:
        while True:
            processed = await self.process_once()
            if not processed:
                await asyncio.sleep(self._poll_interval)

    @staticmethod
    def _buffer_id(payload: str) -> int:
        try:
            value = json.loads(payload)["buffer_id"]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise InvalidJobPayloadError("invalid conversation job payload") from exc
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise InvalidJobPayloadError("invalid conversation buffer id")
        return int(value)
