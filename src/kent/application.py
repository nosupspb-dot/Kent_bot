"""Application bootstrap for the Telegram transport."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from kent.ai import OpenAIClient, load_canon
from kent.ai.versions import (
    CANON_VERSION,
    DELAY_RULES_VERSION,
    INITIATIVE_POLICY_VERSION,
    LIFE_POLICY_VERSION,
    MEMORY_POLICY_VERSION,
    PERSONA_PROMPT_VERSION,
    RESPONSE_SCHEMA_VERSION,
    SCHEDULE_RULES_VERSION,
    STORYLINE_RULES_VERSION,
    VOICE_POLICY_VERSION,
)
from kent.bot.adapter import create_telegram, run_polling
from kent.config import AppConfig
from kent.db import Database
from kent.repositories import (
    ConversationBufferRepository,
    MessageRepository,
    TelegramUpdateRepository,
    UserRepository,
)
from kent.resources.loader import (
    load_initiative_policy,
    load_prompts,
    load_voice_policy,
)
from kent.services import ConversationBufferService, IncomingMessageService
from kent.services.context_builder import ContextBuilder
from kent.services.initiative_engine import InitiativeEngine
from kent.services.kent_schedule_service import KentScheduleService
from kent.services.kent_state_service import KentStateService
from kent.services.kent_storyline_service import KentStorylineService
from kent.services.life_context_selector import LifeContextSelector
from kent.services.memory_candidate_validator import MemoryCandidateValidator
from kent.services.memory_selector import MemorySelector
from kent.services.response_delay_planner import ResponseDelayPlanner
from kent.services.stt import OpenAISTTProvider
from kent.services.tts import OpenAITTSProvider
from kent.services.urgency_classifier import UrgencyClassifier
from kent.workers import (
    AiogramTelegramFileProvider,
    ConversationWorker,
    InitiativePlannerWorker,
    InitiativeWorker,
    LifeDisclosureWorker,
    LifeMaintenanceWorker,
    MemoryCommitWorker,
    OutboxWorker,
    VoiceSynthesisWorker,
    VoiceTranscriptionWorker,
)

_LOGGER = logging.getLogger(__name__)


async def _supervise_worker(
    name: str, worker_coro_factory: Callable[[], Awaitable[None]]
) -> None:
    backoff = 1.0
    while True:
        try:
            await worker_coro_factory()
            _LOGGER.error(
                "worker exited unexpectedly (worker=%s, error_type=Completed)", name
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _LOGGER.error(
                "worker failed (worker=%s, error_type=%s)", name, type(exc).__name__
            )
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 30.0)


async def run_async(config: AppConfig) -> None:
    """Build and run the Telegram application."""
    _LOGGER.info("Telegram application starting")
    token = config.require_telegram_bot_token()
    database = Database(config.kent_database_path)
    database.initialize()
    canon = load_canon()
    persona, policy = load_prompts()
    initiative_policy = load_initiative_policy()
    voice_policy = load_voice_policy()
    if config.kent_tts_enabled and config.kent_voice_mode != "off":
        policy += (
            "\n\n"
            + voice_policy
            + "\nReturn delivery_mode=voice only for short, natural audio or "
            "pronunciation; otherwise text."
        )
        initiative_policy += "\n\nVoice initiatives must be rare. " + voice_policy
    initiative_engine = InitiativeEngine(config.user_timezone, config.kent_runtime_mode)
    memory_selector = MemorySelector(
        fact_limit=config.memory_fact_limit,
        loop_limit=config.memory_loop_limit,
        topic_limit=config.memory_topic_limit,
        summary_limit=config.memory_summary_limit,
        char_limit=config.memory_context_char_limit,
    )
    schedule_service = KentScheduleService(database, config.kent_timezone)
    state_service = KentStateService(database, schedule_service)
    storyline_service = KentStorylineService(
        database, config.life_active_storyline_limit, timezone=config.kent_timezone
    )
    if config.kent_database_path != ":memory:":
        schedule_service.ensure_today_and_tomorrow(
            days_ahead=config.life_plan_days_ahead
        )
    urgency_classifier = UrgencyClassifier()
    delay_planner = ResponseDelayPlanner(
        database, state_service, schedule_service, config.kent_runtime_mode
    )
    buffer_service = ConversationBufferService(
        database,
        ConversationBufferRepository(),
        quiet_period=timedelta(seconds=config.buffer_quiet_seconds),
        delay_planner=delay_planner,
        urgency_classifier=urgency_classifier,
    )
    memory_validator = MemoryCandidateValidator(
        min_confidence=config.memory_min_confidence,
        min_importance=config.memory_min_importance,
        max_value_length=config.memory_max_value_length,
        max_candidates=config.memory_max_candidates,
    )
    context_builder = ContextBuilder(
        canon,
        persona,
        policy,
        max_messages=config.context_max_messages,
        max_characters=config.context_max_characters,
        memory_selector=memory_selector,
        summary_trigger_messages=config.summary_trigger_unsummarized_messages,
        summary_trigger_characters=config.summary_trigger_unsummarized_characters,
        summary_context_limit=config.summary_context_limit,
        kent_state_service=state_service,
        life_context_selector=LifeContextSelector(
            limit=config.life_event_context_limit,
            max_age_hours=config.life_event_max_age_hours,
            char_limit=config.life_context_char_limit,
        ),
    )
    service = IncomingMessageService(
        database,
        UserRepository(),
        TelegramUpdateRepository(),
        MessageRepository(),
        ConversationBufferRepository(),
        buffer_service,
        state_service,
        schedule_service,
        stt_enabled=config.kent_stt_enabled,
        stt_model=config.kent_stt_model,
        stt_max_duration_seconds=config.kent_stt_max_duration_seconds,
    )
    bot, dispatcher = create_telegram(
        token,
        service,
        status_text={
            "ai_configured": config.openai_api_key is not None,
            "model": config.openai_model,
            "canon_version": CANON_VERSION,
            "prompt_version": PERSONA_PROMPT_VERSION,
            "schema_version": RESPONSE_SCHEMA_VERSION,
            "memory_policy_version": MEMORY_POLICY_VERSION,
            "runtime_mode": config.kent_runtime_mode,
            "life_policy_version": LIFE_POLICY_VERSION,
            "schedule_rules_version": SCHEDULE_RULES_VERSION,
            "delay_rules_version": DELAY_RULES_VERSION,
            "storyline_rules_version": STORYLINE_RULES_VERSION,
            "initiative_policy_version": INITIATIVE_POLICY_VERSION,
            "voice_policy_version": VOICE_POLICY_VERSION,
            "stt_enabled": config.kent_stt_enabled,
            "stt_model": config.kent_stt_model,
        },
    )
    ai_client: OpenAIClient | None = None
    tts_provider: OpenAITTSProvider | None = None
    stt_provider: OpenAISTTProvider | None = None
    tasks: list[asyncio.Task[None]] = []
    try:
        if config.openai_api_key is not None:
            ai_client = OpenAIClient(
                config.require_openai_api_key(), config.openai_model
            )
            tasks.append(
                asyncio.create_task(
                    _supervise_worker(
                        "conversation-worker",
                        lambda: ConversationWorker(
                            database,
                            ai_client,
                            config.openai_model,
                            context_builder=context_builder,
                            memory_validator=memory_validator,
                            summary_max_characters=config.summary_max_characters,
                            tts_enabled=config.kent_tts_enabled,
                            voice_mode=config.kent_voice_mode,
                            voice_max_characters=config.kent_voice_max_characters,
                            tts_model=config.kent_tts_model,
                            tts_voice=config.kent_tts_voice,
                            tts_format=config.kent_tts_format,
                        ).run(),
                    ),
                    name="conversation-worker",
                )
            )
            tasks.append(
                asyncio.create_task(
                    _supervise_worker(
                        "initiative-worker",
                        lambda: InitiativeWorker(
                            database,
                            ai_client,
                            initiative_engine,
                            initiative_policy,
                            canon.compact(),
                            tts_enabled=config.kent_tts_enabled,
                            voice_mode=config.kent_voice_mode,
                            voice_max_characters=config.kent_voice_max_characters,
                            tts_model=config.kent_tts_model,
                            tts_voice=config.kent_tts_voice,
                            tts_format=config.kent_tts_format,
                        ).run(),
                    ),
                    name="initiative-worker",
                )
            )
            if config.kent_tts_enabled and config.kent_voice_mode != "off":
                tts_provider = OpenAITTSProvider(
                    config.require_openai_api_key(),
                    config.kent_tts_model,
                    config.kent_tts_voice,
                    config.kent_tts_format,
                    voice_policy,
                )
                tasks.append(
                    asyncio.create_task(
                        _supervise_worker(
                            "voice-synthesis-worker",
                            lambda: VoiceSynthesisWorker(
                                database, tts_provider, config.kent_voice_directory
                            ).run(),
                        ),
                        name="voice-synthesis-worker",
                    )
                )
            if config.kent_stt_enabled:
                stt_provider = OpenAISTTProvider(
                    config.require_openai_api_key(), config.kent_stt_model
                )
                tasks.append(
                    asyncio.create_task(
                        _supervise_worker(
                            "voice-transcription-worker",
                            lambda: VoiceTranscriptionWorker(
                                database, stt_provider,
                                AiogramTelegramFileProvider(bot), service,
                                config.kent_stt_directory,
                            ).run(),
                        ),
                        name="voice-transcription-worker",
                    )
                )
        tasks.append(
            asyncio.create_task(
                _supervise_worker(
                    "initiative-planner-worker",
                    lambda: InitiativePlannerWorker(
                        database,
                        initiative_engine,
                        interval_seconds=config.initiative_planner_interval_seconds,
                    ).run(),
                ),
                name="initiative-planner-worker",
            )
        )
        tasks.append(
            asyncio.create_task(
                _supervise_worker(
                    "life-maintenance-worker",
                    lambda: LifeMaintenanceWorker(
                        schedule_service,
                        state_service,
                        storyline_service,
                        interval_seconds=config.life_maintenance_interval_seconds,
                        days_ahead=config.life_plan_days_ahead,
                    ).run(),
                ),
                name="life-maintenance-worker",
            )
        )
        tasks.append(
            asyncio.create_task(
                _supervise_worker(
                    "life-disclosure-worker",
                    lambda: LifeDisclosureWorker(database).run(),
                ),
                name="life-disclosure-worker",
            )
        )
        tasks.append(
            asyncio.create_task(
                _supervise_worker(
                    "outbox-worker", lambda: OutboxWorker(database, bot).run()
                ),
                name="outbox-worker",
            )
        )
        tasks.append(
            asyncio.create_task(
                _supervise_worker(
                    "memory-commit-worker", lambda: MemoryCommitWorker(database).run()
                ),
                name="memory-commit-worker",
            )
        )
        await run_polling(bot, dispatcher)
    finally:
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if ai_client is not None:
            await ai_client.close()
        if tts_provider is not None:
            await tts_provider.close()
        if stt_provider is not None:
            await stt_provider.close()


def run(config: AppConfig) -> None:
    """Run the asynchronous application from a synchronous entry point."""
    asyncio.run(run_async(config))


__all__ = ["run", "run_async"]
