# ruff: noqa: E501
"""Stage 6 cadence, durability, isolation, and policy regression tests."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from kent.db import Database
from kent.repositories import ScheduledJobRepository
from kent.services import ScheduledJobService
from kent.services.initiative_engine import InitiativeCandidate, InitiativeEngine
from kent.workers.initiative_planner_worker import InitiativePlannerWorker
from kent.workers.initiative_worker import _has_recent_inbound


def setup(tmp_path: Path) -> tuple[Database, int]:
    database = Database(str(tmp_path / "kent.db"))
    database.initialize()
    now = datetime(2026, 8, 19, 8, tzinfo=UTC).isoformat()
    with database.connect() as connection:
        user = connection.execute(
            "INSERT INTO users(telegram_user_id,first_name,created_at,updated_at) VALUES (1,'N',?,?)",
            (now, now),
        ).lastrowid
    assert user is not None
    return database, int(user)


def sent(connection: sqlite3.Connection, user: int, when: datetime, key: str, reason: str = "life_event", replied: bool = True) -> None:
    connection.execute(
        """INSERT INTO initiatives(user_id,reason_type,planned_at,status,sent_at,replied_at,idempotency_key,created_at,updated_at)
        VALUES (?,?,?,'sent',?,?,?,?,?)""",
        (user, reason, when.isoformat(), when.isoformat(), when.isoformat() if replied else None, key, when.isoformat(), when.isoformat()),
    )


def ignored(connection: sqlite3.Connection, user: int, when: datetime, key: str, reason: str = "life_event") -> None:
    connection.execute(
        """INSERT INTO initiatives(user_id,reason_type,planned_at,status,sent_at,replied_at,ignored_at,idempotency_key,created_at,updated_at)
        VALUES (?,?,?,'ignored',?,NULL,?,?,?,?)""",
        (user, reason, when.isoformat(), when.isoformat(), when.isoformat(), key, when.isoformat(), when.isoformat()),
    )


def test_job_types_are_claimed_separately(tmp_path: Path) -> None:
    database, user = setup(tmp_path)
    now = datetime(2026, 8, 19, 12, tzinfo=UTC)
    with database.connect() as connection:
        for kind in ("conversation", "initiative"):
            connection.execute("INSERT INTO scheduled_jobs(user_id,job_type,due_at,payload_json,idempotency_key,created_at,updated_at) VALUES (?,?,?,'{}',?,?,?)", (user,kind,now.isoformat(),kind,now.isoformat(),now.isoformat()))
    jobs = ScheduledJobService(database, ScheduledJobRepository())
    assert jobs.claim_due(now, job_type="initiative") is not None
    with database.connect() as connection:
        assert connection.execute("SELECT status FROM scheduled_jobs WHERE job_type='conversation'").fetchone()[0] == "pending"


def test_planner_restart_and_idempotency_do_not_duplicate(tmp_path: Path) -> None:
    database, _ = setup(tmp_path)
    now = datetime(2026, 8, 19, 8, tzinfo=UTC)
    worker = InitiativePlannerWorker(database, InitiativeEngine("Europe/Moscow", "fast_test"))
    worker.process_once(now)
    worker.process_once(now)
    with database.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM initiatives").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM scheduled_jobs WHERE job_type='initiative'").fetchone()[0] == 1


def test_daily_weekly_and_generic_limits(tmp_path: Path) -> None:
    database, user = setup(tmp_path)
    engine = InitiativeEngine("UTC")
    now = datetime(2026, 8, 19, 15, tzinfo=UTC)
    with database.connect() as connection:
        sent(connection, user, now - timedelta(hours=5), "a")
        sent(connection, user, now - timedelta(hours=3), "b")
        assert not engine.allowed(connection, user, now, InitiativeCandidate("life_event", 1, "x"))
        connection.execute("DELETE FROM initiatives")
        for number in range(6):
            sent(connection, user, now - timedelta(days=number, hours=6), str(number))
        assert not engine.allowed(connection, user, now, InitiativeCandidate("life_event", 1, "x"))
        connection.execute("DELETE FROM initiatives")
        sent(connection, user, now - timedelta(days=2), "check", "check_in")
        assert not engine.allowed(connection, user, now, InitiativeCandidate("check_in", None, "x"))


def test_quiet_day_exists_every_week() -> None:
    engine = InitiativeEngine("UTC")
    monday = datetime(2026, 8, 17, tzinfo=UTC).date()
    assert sum(engine.is_quiet_day(7, monday + timedelta(days=i)) for i in range(7)) == 1


def test_ignored_suppression_and_user_reset(tmp_path: Path) -> None:
    database, user = setup(tmp_path)
    engine = InitiativeEngine("UTC", "fast_test")
    now = datetime(2026, 8, 19, 15, tzinfo=UTC)
    with database.connect() as connection:
        sent(connection, user, now - timedelta(hours=25), "ignored", replied=False)
        engine.plan_user(connection, user, now)
        state = connection.execute("SELECT ignored_streak,suppress_until FROM initiative_user_state WHERE user_id=?", (user,)).fetchone()
        assert state is not None and state[0] == 1 and state[1] is not None
        engine.reconcile_user_activity(connection, user, now + timedelta(minutes=1))
        reset = connection.execute("SELECT ignored_streak,suppress_until FROM initiative_user_state WHERE user_id=?", (user,)).fetchone()
        assert reset is not None and tuple(reset) == (0, None)


def test_ignored_blocks_only_during_suppression_then_allows_again(tmp_path: Path) -> None:
    database, user = setup(tmp_path)
    engine = InitiativeEngine("UTC", "fast_test")
    now = datetime(2026, 8, 19, 15, tzinfo=UTC)
    candidate = InitiativeCandidate("life_event", 1, "x")
    with database.connect() as connection:
        sent(connection, user, now - timedelta(hours=25), "unanswered", replied=False)
        engine.plan_user(connection, user, now)
        row = connection.execute("SELECT status,ignored_at FROM initiatives WHERE idempotency_key='unanswered'").fetchone()
        state = connection.execute("SELECT suppress_until FROM initiative_user_state WHERE user_id=?", (user,)).fetchone()
        assert row is not None and tuple(row)[0] == "ignored" and row[1] is not None
        assert state is not None and state[0] is not None
        assert not engine.allowed(connection, user, now + timedelta(hours=1), candidate)
        after_suppression = datetime.fromisoformat(str(state[0])) + timedelta(seconds=1)
        assert engine.allowed(connection, user, after_suppression, candidate)


def test_ignored_with_null_reply_does_not_permanently_block_allowed(tmp_path: Path) -> None:
    database, user = setup(tmp_path)
    engine = InitiativeEngine("UTC", "fast_test")
    now = datetime(2026, 8, 19, 15, tzinfo=UTC)
    with database.connect() as connection:
        ignored(connection, user, now - timedelta(days=2), "old-ignored")
        assert engine.allowed(connection, user, now, InitiativeCandidate("life_event", 1, "x"))


def test_user_message_after_ignored_resets_state_and_allows_future_initiative(tmp_path: Path) -> None:
    database, user = setup(tmp_path)
    engine = InitiativeEngine("UTC", "fast_test")
    now = datetime(2026, 8, 19, 15, tzinfo=UTC)
    with database.connect() as connection:
        ignored(connection, user, now - timedelta(days=2), "ignored-before-return")
        connection.execute(
            "INSERT INTO initiative_user_state(user_id,ignored_streak,suppress_until,updated_at) VALUES (?,?,?,?)",
            (user, 2, (now + timedelta(hours=72)).isoformat(), now.isoformat()),
        )
        engine.reconcile_user_activity(connection, user, now)
        state = connection.execute("SELECT ignored_streak,suppress_until FROM initiative_user_state WHERE user_id=?", (user,)).fetchone()
        assert state is not None and tuple(state) == (0, None)
        assert engine.allowed(connection, user, now, InitiativeCandidate("life_event", 1, "x"))


def test_fresh_unanswered_sent_initiative_still_blocks_new_one(tmp_path: Path) -> None:
    database, user = setup(tmp_path)
    engine = InitiativeEngine("UTC", "fast_test")
    now = datetime(2026, 8, 19, 15, tzinfo=UTC)
    with database.connect() as connection:
        sent(connection, user, now - timedelta(hours=1), "fresh-unanswered", replied=False)
        assert not engine.allowed(connection, user, now, InitiativeCandidate("life_event", 1, "x"))


def test_night_is_blocked_in_production() -> None:
    engine = InitiativeEngine("UTC")
    # A tiny fake is sufficient because the time gate returns before SQL access.
    assert not engine.allowed(None, 1, datetime(2026, 8, 19, 2, tzinfo=UTC), InitiativeCandidate("life_event", 1, "x"))  # type: ignore[arg-type]


def test_dialogue_policy_forbids_unsolicited_spelling_correction() -> None:
    policy = (Path(__file__).parents[1] / "src/kent/resources/dialogue_policy_v2.txt").read_text()
    assert "Никогда сам не указывай на орфографические ошибки" in policy
    assert "только по прямой просьбе пользователя" in policy


def test_production_cancels_initiative_after_inbound_one_hour_ago() -> None:
    now = datetime(2026, 8, 19, 15, tzinfo=UTC)

    assert _has_recent_inbound(
        (now - timedelta(hours=1)).isoformat(), now, "production"
    )


def test_fast_test_allows_initiative_after_inbound_two_minutes_ago() -> None:
    now = datetime(2026, 8, 19, 15, tzinfo=UTC)

    assert not _has_recent_inbound(
        (now - timedelta(minutes=2)).isoformat(), now, "fast_test"
    )


def test_fast_test_cancels_initiative_after_inbound_thirty_seconds_ago() -> None:
    now = datetime(2026, 8, 19, 15, tzinfo=UTC)

    assert _has_recent_inbound(
        (now - timedelta(seconds=30)).isoformat(), now, "fast_test"
    )
