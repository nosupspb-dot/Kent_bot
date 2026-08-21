# ruff: noqa: E501,E402
"""Offline coverage for Kent's deterministic life engine."""

import asyncio
import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from kent.ai import load_canon
from kent.ai.response import ResponseValidationError, validate_response
from kent.db import Database
from kent.repositories import (
    OutboxRepository,
)
from kent.services.kent_schedule_service import KentScheduleService
from kent.services.kent_state_service import KentStateService
from kent.services.kent_storyline_service import KentStorylineService
from kent.services.life_context_selector import LifeContextSelector
from kent.services.response_delay_planner import ResponseDelayPlanner
from kent.services.urgency_classifier import UrgencyClassifier
from kent.workers.life_disclosure_worker import LifeDisclosureWorker


def db(tmp_path: Path) -> Database:
    database = Database(str(tmp_path / "kent.db"))
    database.initialize()
    return database


def user(c: sqlite3.Connection, tid: int = 1) -> int:
    now = datetime(2026, 8, 5, tzinfo=UTC).isoformat()
    cur = c.execute(
        "INSERT INTO users(telegram_user_id,telegram_chat_id,first_name,created_at,updated_at) VALUES (?,?,'Jean',?,?)",
        (tid, tid, now, now),
    )
    return int(cur.lastrowid or 0)


def msg(c: sqlite3.Connection, uid: int, text: str, n: int = 1) -> int:
    now = datetime(2026, 8, 5, tzinfo=UTC).isoformat()
    c.execute(
        "INSERT INTO telegram_updates(update_id,telegram_user_id,received_at,status) VALUES (?,?,?,'processed')",
        (n, uid, now),
    )
    cur = c.execute(
        "INSERT INTO messages(user_id,telegram_update_id,direction,message_type,text,created_at) VALUES (?,?,'inbound','text',?,?)",
        (uid, n, text, now),
    )
    return int(cur.lastrowid or 0)


def _generation(c: sqlite3.Connection, uid: int, n: int) -> int:
    from kent.repositories import AIGenerationRepository

    now = datetime(2026, 8, 5, tzinfo=UTC).isoformat()
    job = c.execute(
        "INSERT INTO scheduled_jobs(user_id,job_type,due_at,payload_json,idempotency_key,created_at,updated_at) VALUES (?,'conversation',?,'{}',?,?,?)",
        (uid, now, f"gen-{n}", now, now),
    ).lastrowid
    assert job is not None
    AIGenerationRepository().start(c, job_id=int(job), model="m", now=now)
    return AIGenerationRepository().generation_id(c, job_id=int(job))


def valid(event_ids: list[int] | None = None) -> str:
    return json.dumps(
        {
            "reply_text": "Oui Formula 1 !",
            "delivery_mode": "text",
            "reply_language": "mixed",
            "correction": None,
            "used_memory_ids": [],
            "used_life_event_ids": event_ids or [],
            "memory_candidates": [],
            "learning_observations": [],
            "storyline_suggestions": [],
            "conversation_summary_delta": None,
            "safety_flags": [],
        }
    )


def test_schedule_deterministic_dst_and_coverage(tmp_path: Path) -> None:
    database = db(tmp_path)
    s = KentScheduleService(database)
    assert ZoneInfo("Europe/Paris")
    for d in [
        date(2026, 3, 29),
        date(2026, 10, 25),
        date(2026, 8, 5),
        date(2026, 8, 8),
        date(2026, 12, 25),
    ]:
        assert s.ensure_plan(d) == s.ensure_plan(d)
        with database.connect() as c:
            rows = c.execute(
                "SELECT start_at,end_at FROM kent_schedule_blocks b JOIN kent_daily_plans p ON p.id=b.daily_plan_id WHERE p.local_date=? ORDER BY start_at",
                (d.isoformat(),),
            ).fetchall()
            assert (
                rows[0][0]
                == datetime.combine(d, datetime.min.time(), s.tz)
                .astimezone(UTC)
                .isoformat()
            )
            assert (
                rows[-1][1]
                == datetime.combine(d + timedelta(days=1), datetime.min.time(), s.tz)
                .astimezone(UTC)
                .isoformat()
            )
            assert all(rows[i][1] <= rows[i + 1][0] for i in range(len(rows) - 1))


def test_state_and_delay_modes_are_deterministic(tmp_path: Path) -> None:
    database = db(tmp_path)
    sched = KentScheduleService(database)
    state = KentStateService(database, sched)
    work = state.state_at(datetime(2026, 8, 5, 10, 30, tzinfo=ZoneInfo("Europe/Paris")))
    lunch = state.state_at(
        datetime(2026, 8, 5, 12, 30, tzinfo=ZoneInfo("Europe/Paris"))
    )
    sleep = state.state_at(datetime(2026, 8, 5, 2, tzinfo=ZoneInfo("Europe/Paris")))
    assert (work.activity, lunch.activity, sleep.activity) == (
        "working",
        "lunch",
        "sleeping",
    )
    assert all(0 <= x.energy_level <= 100 for x in [work, lunch, sleep])
    with database.connect() as c:
        uid = user(c)
        job = c.execute(
            "INSERT INTO scheduled_jobs(user_id,job_type,due_at,payload_json,idempotency_key,created_at,updated_at) VALUES (?,'conversation',?,'{}','j1',?,?)",
            (
                uid,
                datetime(2026, 8, 5, tzinfo=UTC).isoformat(),
                datetime(2026, 8, 5, tzinfo=UTC).isoformat(),
                datetime(2026, 8, 5, tzinfo=UTC).isoformat(),
            ),
        ).lastrowid
        assert job is not None
    planner = ResponseDelayPlanner(database, state, sched, "fast_test")
    d1 = planner.plan(
        scheduled_job_id=job,
        user_id=uid,
        requested_at=datetime(2026, 8, 5, 6, 30, tzinfo=UTC),
        idempotency_key="j1",
    )
    d2 = ResponseDelayPlanner(database, state, sched, "fast_test").plan(
        scheduled_job_id=job,
        user_id=uid,
        requested_at=datetime(2026, 8, 5, 6, 30, tzinfo=UTC),
        idempotency_key="j1",
    )
    assert d1 == d2 and d1.base_delay_seconds <= 12
    with database.connect() as c:
        job2 = c.execute(
            "INSERT INTO scheduled_jobs(user_id,job_type,due_at,payload_json,idempotency_key,created_at,updated_at) VALUES (?,'conversation',?,'{}','j2',?,?)",
            (
                uid,
                datetime(2026, 8, 5, tzinfo=UTC).isoformat(),
                datetime(2026, 8, 5, tzinfo=UTC).isoformat(),
                datetime(2026, 8, 5, tzinfo=UTC).isoformat(),
            ),
        ).lastrowid
        assert job2 is not None
        job2_id = int(job2)
    assert (
        ResponseDelayPlanner(database, state, sched, "no_delay")
        .plan(
            scheduled_job_id=job2_id,
            user_id=uid,
            requested_at=datetime(2026, 8, 5, 6, 30, tzinfo=UTC),
            idempotency_key="none",
        )
        .base_delay_seconds
        == 0
    )


def test_urgency_classifier_conservative() -> None:
    u = UrgencyClassifier()
    assert u.is_urgent_safety("пожар в доме")
    assert not u.is_urgent_safety("срочно помоги с французским")


def test_storyline_context_validation_and_disclosure(tmp_path: Path) -> None:
    database = db(tmp_path)
    now = datetime(2026, 8, 5, tzinfo=UTC)
    KentStorylineService(database).maintain(now)
    KentStorylineService(database).maintain(now)
    with database.connect() as c:
        uid = user(c)
        event_id = int(c.execute("SELECT id FROM kent_events LIMIT 1").fetchone()[0])
        ctx = LifeContextSelector().select(
            c, user_id=uid, current_text="что у Кента", now=now
        )
        assert len(ctx.events) <= 2 and event_id in {e.id for e in ctx.events}
        validate_response(valid([event_id]), selected_life_event_ids={event_id})
        with pytest.raises(ResponseValidationError):
            validate_response(
                valid([event_id + 999]), selected_life_event_ids={event_id}
            )
        with pytest.raises(ResponseValidationError):
            validate_response(
                valid([event_id, event_id]), selected_life_event_ids={event_id}
            )
        with pytest.raises(ResponseValidationError):
            validate_response(
                valid().replace("Oui Formula 1 !", "[E12]"),
                selected_life_event_ids={event_id},
            )
        validate_response(valid(), selected_life_event_ids={event_id})
        out = OutboxRepository().enqueue(
            c, user_id=uid, text="x", idempotency_key="o", now=now.isoformat()
        )
        c.execute(
            "INSERT INTO event_disclosures(kent_event_id,user_id,outbox_message_id,status,updated_at,created_at) VALUES (?,?,?,'reserved',?,?)",
            (event_id, uid, out, now.isoformat(), now.isoformat()),
        )
    assert not asyncio.run(LifeDisclosureWorker(database).process_once(now))
    with database.connect() as c:
        c.execute("UPDATE outbox_messages SET status='sent' WHERE id=?", (out,))
    assert asyncio.run(LifeDisclosureWorker(database).process_once(now))
    with database.connect() as c:
        assert (
            c.execute("SELECT status FROM event_disclosures").fetchone()[0]
            == "disclosed"
        )
        assert (
            LifeContextSelector()
            .select(c, user_id=uid, current_text="kent", now=now)
            .events
            == ()
        )


from aiogram.types import Chat, Message, Update, User

from kent.application import _supervise_worker
from kent.bot.messages import HELP_MESSAGE, START_MESSAGE
from kent.repositories import (
    ConversationBufferRepository,
    MessageRepository,
    TelegramUpdateRepository,
    UserRepository,
)
from kent.resources.life import (
    ActivityChoice,
    DelayRule,
    DelayRules,
    LifeConfigurationError,
    ScheduleBlockRule,
    ScheduleRules,
    StorylineRules,
    StorylineTemplate,
    load_delay_rules,
    load_schedule_rules,
    load_storyline_rules,
)
from kent.services.context_builder import ContextBuilder
from kent.services.incoming_message_service import IncomingMessageService
from kent.services.queue_service import ConversationBufferService


def _update(update_id: int, message_id: int, text: str, when: datetime) -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=message_id,
            date=when,
            chat=Chat(id=42, type="private"),
            from_user=User(id=42, is_bot=False, first_name="Jean"),
            text=text,
        ),
    )


def _wired_service(
    database: Database, mode: str = "fast_test", quiet: int = 2
) -> IncomingMessageService:
    sched = KentScheduleService(database)
    state = KentStateService(database, sched)
    planner = ResponseDelayPlanner(database, state, sched, mode)
    buffers = ConversationBufferRepository()
    return IncomingMessageService(
        database,
        UserRepository(),
        TelegramUpdateRepository(),
        MessageRepository(),
        buffers,
        ConversationBufferService(
            database,
            buffers,
            quiet_period=timedelta(seconds=quiet),
            delay_planner=planner,
            urgency_classifier=UrgencyClassifier(),
        ),
        state,
        sched,
    )


def test_incoming_message_full_path_creates_delay_decision_and_uses_modes(
    tmp_path: Path,
) -> None:
    when = datetime(2026, 8, 5, 10, 30, tzinfo=ZoneInfo("Europe/Paris"))
    for mode in ("production", "fast_test", "no_delay"):
        database = db(tmp_path / mode)
        assert _wired_service(database, mode, quiet=5).register(
            _update(1, 1, "Salut", when)
        )
        with database.connect() as c:
            row = c.execute(
                "SELECT sj.due_at, d.runtime_mode, d.base_delay_seconds, d.jitter_seconds, d.bypass_reason FROM scheduled_jobs sj JOIN response_delay_decisions d ON d.scheduled_job_id=sj.id"
            ).fetchone()
        due = datetime.fromisoformat(row[0])
        assert row[1] == mode
        assert due >= when.astimezone(UTC) + timedelta(seconds=5)
        if mode == "production":
            assert row[2] >= 180
        if mode == "fast_test":
            assert 0 < row[2] <= 7
        if mode == "no_delay":
            assert tuple(row[2:5]) == (0, 0, "no_delay_mode")


def test_incoming_second_duplicate_processing_and_command_behaviour(
    tmp_path: Path,
) -> None:
    database = db(tmp_path)
    service = _wired_service(database, "fast_test", quiet=9)
    now = datetime(2026, 8, 5, 12, tzinfo=UTC)
    assert service.register(_update(10, 10, "срочно но не опасно", now))
    assert service.register(_update(11, 11, "ещё", now + timedelta(seconds=1)))
    assert not service.register(
        _update(11, 11, "duplicate", now + timedelta(seconds=1))
    )
    with database.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM scheduled_jobs").fetchone()[0] == 1
        assert (
            c.execute("SELECT COUNT(*) FROM response_delay_decisions").fetchone()[0]
            == 1
        )
        first = c.execute(
            "SELECT jitter_seconds, bypass_reason FROM response_delay_decisions"
        ).fetchone()
        due = datetime.fromisoformat(
            c.execute("SELECT due_at FROM scheduled_jobs").fetchone()[0]
        )
        c.execute("UPDATE scheduled_jobs SET status='processing'")
    assert first[1] == "none"
    assert due >= now + timedelta(seconds=10)
    assert service.register(_update(12, 12, "пожар в доме", now + timedelta(seconds=2)))
    assert service.register(_update(13, 13, "/kent", now + timedelta(seconds=3)))
    with database.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM scheduled_jobs").fetchone()[0] == 2
        assert (
            c.execute("SELECT COUNT(*) FROM response_delay_decisions").fetchone()[0]
            == 2
        )
        assert (
            c.execute(
                "SELECT bypass_reason FROM response_delay_decisions ORDER BY id DESC LIMIT 1"
            ).fetchone()[0]
            == "urgent_safety"
        )


def test_yaml_rules_affect_schedule_delay_and_storyline(tmp_path: Path) -> None:
    schedule_rules = ScheduleRules(
        "Europe/Paris",
        (
            ScheduleBlockRule(
                "00:00",
                "12:00",
                ActivityChoice("sleeping", "home", "unavailable", "calm", 10),
            ),
            ScheduleBlockRule(
                "12:00",
                "18:15",
                ActivityChoice("free", "home", "available", "good", 90),
            ),
        ),
        "18:15",
        (ActivityChoice("tennis", "tennis_court", "limited", "good", 77),),
        ("23:00",),
        ActivityChoice("sleeping", "home", "unavailable", "calm", 10),
        (
            ScheduleBlockRule(
                "00:00",
                "10:00",
                ActivityChoice("sleeping", "home", "unavailable", "calm", 10),
            ),
            ScheduleBlockRule(
                "10:00",
                "12:00",
                ActivityChoice("free", "home", "available", "good", 90),
            ),
            ScheduleBlockRule(
                "12:00",
                "13:00",
                ActivityChoice("lunch", "restaurant", "available", "good", 80),
            ),
            ScheduleBlockRule(
                "18:00",
                "23:00",
                ActivityChoice("relaxing", "home", "available", "relaxed", 50),
            ),
            ScheduleBlockRule(
                "23:00",
                "00:00",
                ActivityChoice("sleeping", "home", "unavailable", "calm", 10),
            ),
        ),
        (("10:00", "12:30"), ("14:00", "18:00")),
        (ActivityChoice("cycling", "cycling_route", "limited", "good", 77),),
        {},
    )
    database = db(tmp_path)
    sched = KentScheduleService(database, rules=schedule_rules)
    sched.ensure_plan(date(2026, 8, 6))
    with database.connect() as c:
        assert (
            c.execute(
                "SELECT activity FROM kent_schedule_blocks WHERE block_key='b03'"
            ).fetchone()[0]
            == "tennis"
        )
    delay_rules = DelayRules(
        1000,
        {
            "morning_routine": DelayRule(1, 0, 0),
            "free": DelayRule(123, 0, 0),
            "sleeping": DelayRule(0, 0, 0),
        },
        {"available": DelayRule(6, 0, 0)},
    )
    state = KentStateService(database, sched)
    with database.connect() as c:
        uid = user(c)
        job = c.execute(
            "INSERT INTO scheduled_jobs(user_id,job_type,due_at,payload_json,idempotency_key,created_at,updated_at) VALUES (?,'conversation',?,'{}','yaml',?,?)",
            (
                uid,
                datetime(2026, 8, 5, tzinfo=UTC).isoformat(),
                datetime(2026, 8, 5, tzinfo=UTC).isoformat(),
                datetime(2026, 8, 5, tzinfo=UTC).isoformat(),
            ),
        ).lastrowid
        assert job is not None
    assert (
        ResponseDelayPlanner(database, state, sched, "fast_test", delay_rules)
        .plan(
            scheduled_job_id=job,
            user_id=uid,
            requested_at=datetime(2026, 8, 5, 13, tzinfo=UTC),
            idempotency_key="yaml",
        )
        .base_delay_seconds
        == 6
    )
    story_rules = StorylineRules(
        3,
        9,
        {
            "bicycle_noise": StorylineTemplate(
                9, "история с тестом", ("step one", "step two")
            )
        },
    )
    KentStorylineService(database, rules=story_rules).maintain(
        datetime(2026, 8, 5, tzinfo=UTC)
    )
    with database.connect() as c:
        assert (
            c.execute("SELECT next_event_due_at FROM kent_storylines").fetchone()[0]
            == (datetime(2026, 8, 5, tzinfo=UTC) + timedelta(hours=9)).isoformat()
        )
    assert (
        load_schedule_rules().weekday_evenings
        and load_delay_rules().production
        and load_storyline_rules().storylines
    )


def test_reserved_event_association_and_other_user_visibility(tmp_path: Path) -> None:
    database = db(tmp_path)
    now = datetime(2026, 8, 5, tzinfo=UTC)
    KentStorylineService(database).maintain(now)
    KentStorylineService(database).maintain(now)
    with database.connect() as c:
        uid1 = user(c, 1)
        uid2 = user(c, 2)
        event_id = int(c.execute("SELECT id FROM kent_events LIMIT 1").fetchone()[0])
        gen1 = _generation(c, uid1, 701)
        out1 = OutboxRepository().enqueue(
            c, user_id=uid1, text="x", idempotency_key="life1", now=now.isoformat()
        )
        from kent.repositories import AIGenerationRepository

        AIGenerationRepository().reserve_disclosures(
            c,
            generation_id=gen1,
            user_id=uid1,
            outbox_message_id=out1,
            used_event_ids=(event_id,),
            now=now.isoformat(),
        )
        gen2 = _generation(c, uid1, 702)
        out2 = OutboxRepository().enqueue(
            c, user_id=uid1, text="y", idempotency_key="life2", now=now.isoformat()
        )
        AIGenerationRepository().reserve_disclosures(
            c,
            generation_id=gen2,
            user_id=uid1,
            outbox_message_id=out2,
            used_event_ids=(event_id,),
            now=now.isoformat(),
        )
        row = c.execute(
            "SELECT ai_generation_id,outbox_message_id,status FROM event_disclosures WHERE user_id=?",
            (uid1,),
        ).fetchone()
        assert tuple(row) == (gen1, out1, "reserved")
        assert (
            LifeContextSelector()
            .select(c, user_id=uid1, current_text="kent", now=now)
            .events
            == ()
        )
        assert (
            LifeContextSelector()
            .select(c, user_id=uid2, current_text="kent", now=now)
            .events
        )
        c.execute("UPDATE outbox_messages SET status='sent' WHERE id=?", (out1,))
    assert asyncio.run(LifeDisclosureWorker(database).process_once(now))
    with database.connect() as c:
        assert (
            LifeContextSelector()
            .select(c, user_id=uid1, current_text="kent", now=now)
            .events
            == ()
        )


def test_worker_supervision_restarts_with_backoff(monkeypatch: Any) -> None:
    calls: dict[str, Any] = {"n": 0, "sleep": []}

    async def failing() -> None:
        calls["n"] += 1
        if calls["n"] == 3:
            raise asyncio.CancelledError
        raise RuntimeError("boom")

    async def fake_sleep(seconds: float) -> None:
        calls["sleep"].append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_supervise_worker("x", failing))
    assert calls["sleep"] == [1.0, 2.0]


def test_second_message_syncs_decision_due_at_without_changing_jitter(
    tmp_path: Path,
) -> None:
    database = db(tmp_path)
    service = _wired_service(database, "no_delay", quiet=20)
    now = datetime(2026, 8, 5, 12, tzinfo=UTC)
    assert service.register(_update(31, 31, "Salut", now))
    with database.connect() as c:
        before = c.execute(
            "SELECT due_at, base_delay_seconds, jitter_seconds, requested_at, state_activity FROM response_delay_decisions"
        ).fetchone()
    assert service.register(_update(32, 32, "encore", now + timedelta(seconds=10)))
    with database.connect() as c:
        job_due = c.execute("SELECT due_at FROM scheduled_jobs").fetchone()[0]
        after = c.execute(
            "SELECT due_at, base_delay_seconds, jitter_seconds, requested_at, state_activity FROM response_delay_decisions"
        ).fetchone()
    assert job_due == after[0]
    assert datetime.fromisoformat(after[0]) >= now + timedelta(seconds=30)
    assert after[1:] == before[1:]
    reopened = Database(str(tmp_path / "kent.db"))
    reopened.initialize()
    with reopened.connect() as c:
        assert (
            c.execute("SELECT due_at FROM response_delay_decisions").fetchone()[0]
            == after[0]
        )


def test_storyline_uses_configured_timezone_day_boundary(tmp_path: Path) -> None:
    database = db(tmp_path)
    rules = StorylineRules(
        1,
        1,
        {"bicycle_noise": StorylineTemplate(1, "история с велосипедом", ("a", "b"))},
    )
    svc = KentStorylineService(database, timezone="Asia/Tokyo", rules=rules)
    svc.maintain(datetime(2026, 8, 5, 14, 30, tzinfo=UTC))  # 23:30 local
    svc.maintain(datetime(2026, 8, 5, 14, 45, tzinfo=UTC))  # same local day
    with database.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM kent_storylines").fetchone()[0] == 1
        c.execute(
            "UPDATE kent_storylines SET status='completed', completed_at=?",
            ((datetime(2026, 8, 4, tzinfo=UTC)).isoformat(),),
        )
    svc.maintain(datetime(2026, 8, 5, 15, 30, tzinfo=UTC))  # next local day
    with database.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM kent_storylines").fetchone()[0] == 2


def test_kent_commands_and_dynamic_status_are_human_readable(tmp_path: Path) -> None:
    database = db(tmp_path)
    sched = KentScheduleService(database)
    state = KentStateService(database, sched)
    service = IncomingMessageService(
        database,
        UserRepository(),
        TelegramUpdateRepository(),
        MessageRepository(),
        ConversationBufferRepository(),
        None,
        state,
        sched,
    )
    kent = service.kent_text()
    today = service.kent_today_text()
    assert not any(
        token in kent + today
        for token in ("working", "garage", "focused", "limited", "morning_routine")
    )
    status = service.status_text(ai_configured=False, model="m")
    assert "Текущее занятие Кента:" in status and "unknown" not in status
    assert "AI-модуль пока не подключён" not in START_MESSAGE
    assert "разговорный модуль появится" not in HELP_MESSAGE


def test_life_block_exact_budget_and_rendered_ids(tmp_path: Path) -> None:
    database = db(tmp_path)
    sched = KentScheduleService(database)
    state = KentStateService(database, sched)
    selector = LifeContextSelector(limit=2, char_limit=180, max_age_hours=100000)
    now = datetime(2026, 8, 5, tzinfo=UTC).isoformat()
    with database.connect() as c:
        uid = user(c, 55)
        msg_id = msg(c, uid, "кент?", 550)
        job = c.execute(
            "INSERT INTO scheduled_jobs(user_id,job_type,due_at,payload_json,idempotency_key,created_at,updated_at) VALUES (?,'conversation',?,'{}','ctx',?,?)",
            (uid, now, now, now),
        ).lastrowid
        assert job is not None
        buf = c.execute(
            "INSERT INTO conversation_buffers(user_id,first_message_at,last_message_at,scheduled_job_id,created_at,updated_at) VALUES (?,?,?,?,?,?)",
            (uid, now, now, job, now, now),
        ).lastrowid
        assert buf is not None
        c.execute(
            "INSERT INTO conversation_buffer_messages(buffer_id,message_id) VALUES (?,?)",
            (buf, msg_id),
        )
        c.execute(
            "INSERT INTO kent_events(event_type,event_key,occurred_at,disclose_after,event_text,importance,created_at) VALUES ('x','big',?,?,?,?,?)",
            (now, now, "x" * 500, 9, now),
        )
        c.execute(
            "INSERT INTO kent_events(event_type,event_key,occurred_at,disclose_after,event_text,importance,created_at) VALUES ('x','small',?,?,?,?,?)",
            (now, now, "короткое событие", 8, now),
        )
        ctx = ContextBuilder(
            load_canon(),
            "persona",
            "policy",
            kent_state_service=state,
            life_context_selector=selector,
        ).build(c, user_id=uid, buffer_id=buf)
    life_tail = ctx.instructions.split("Trusted Kent life state:", 1)[1]
    assert (
        len("Trusted Kent life state:" + life_tail.split("\nRelationship stage:", 1)[0])
        <= 180
    )
    assert ctx.selected_life_event_ids == {2}


def test_malformed_resource_validation_cases() -> None:
    from kent.resources.life import _delay_rule, _validate_timeline

    with pytest.raises(LifeConfigurationError):
        _delay_rule({"base": 1, "jitter_min": 5, "jitter_max": 4}, "bad")
    bad = (
        ScheduleBlockRule(
            "00:00",
            "01:00",
            ActivityChoice("working", "garage", "limited", "focused", 1),
        ),
        ScheduleBlockRule(
            "02:00",
            "00:00",
            ActivityChoice("sleeping", "home", "unavailable", "calm", 1),
        ),
    )
    with pytest.raises(LifeConfigurationError):
        _validate_timeline(bad, "bad")
    from kent.resources.life import _choice

    with pytest.raises(LifeConfigurationError):
        _choice(["unknown", "home", "available", "good", 1], "bad")
