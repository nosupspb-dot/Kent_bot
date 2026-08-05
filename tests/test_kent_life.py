# ruff: noqa: E501
"""Offline coverage for Kent's deterministic life engine."""

import asyncio
import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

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


def user(c: sqlite3.Connection) -> int:
    now = datetime(2026, 8, 5, tzinfo=UTC).isoformat()
    cur = c.execute(
        "INSERT INTO users(telegram_user_id,telegram_chat_id,first_name,created_at,updated_at) VALUES (1,1,'Jean',?,?)",
        (now, now),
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


def valid(event_ids: list[int] | None = None) -> str:
    return json.dumps(
        {
            "reply_text": "Oui Formula 1 !",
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
    work = state.state_at(datetime(2026, 8, 5, 8, 30, tzinfo=ZoneInfo("Europe/Paris")))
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
