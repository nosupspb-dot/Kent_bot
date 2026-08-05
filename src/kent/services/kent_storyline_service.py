# ruff: noqa: E501
"""Deterministic global storyline engine."""

import hashlib
from datetime import UTC, datetime, timedelta

from kent.ai.versions import STORYLINE_RULES_VERSION
from kent.db import Database

STORYLINES = {
    "bicycle_noise": [
        "Кент заметил странный звук велосипеда во время короткой поездки.",
        "Кент попробовал самостоятельно отрегулировать велосипед в гараже.",
        "Кент понял, что проблема с велосипедом сложнее обычной настройки.",
        "Кент показал велосипед специалисту.",
        "Кент получил результат ремонта велосипеда и теперь проверяет его осторожнее.",
    ],
    "bicycle_repair": [
        "Кент запланировал мелкий ремонт велосипеда.",
        "Кент забрал велосипед после настройки.",
    ],
    "garage_difficult_case": [
        "В сервисе у Кента был непростой случай с машиной.",
        "Кент спокойно разобрался с трудным случаем в гараже.",
    ],
    "camille_visit": [
        "Камиль собиралась заглянуть к Кенту.",
        "Кент выпил кофе с Камиль и немного отдохнул.",
    ],
    "helping_parents": [
        "Кент помог родителям с бытовым делом.",
        "Кент вернулся домой после помощи родителям.",
    ],
    "amateur_tennis_match": [
        "Кент договорился о любительском теннисном матче.",
        "Кент сыграл любительский матч без драматичных результатов.",
    ],
    "restaurant_discovery": [
        "Кент заметил небольшой ресторан, куда хочет зайти.",
        "Кент попробовал новое место и запомнил его атмосферу.",
    ],
    "household_problem": [
        "Дома у Кента возникла мелкая бытовая проблема.",
        "Кент решил бытовую проблему без лишней драмы.",
    ],
    "weekend_cycling_plan": [
        "Кент прикинул спокойный велосипедный маршрут на выходные.",
        "Кент проехал часть маршрута и остался доволен прогулкой.",
    ],
}


class KentStorylineService:
    def __init__(self, database: Database, active_limit: int = 2) -> None:
        self._database = database
        self._limit = active_limit

    def maintain(self, now: datetime | None = None) -> None:
        current = (now or datetime.now(UTC)).astimezone(UTC)
        with self._database.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            active = int(
                c.execute(
                    "SELECT COUNT(*) FROM kent_storylines WHERE status='active'"
                ).fetchone()[0]
            )
            today = current.date().isoformat()
            started_today = int(
                c.execute(
                    "SELECT COUNT(*) FROM kent_storylines WHERE started_at>=?",
                    (today + "T00:00:00+00:00",),
                ).fetchone()[0]
            )
            if active < self._limit and started_today == 0:
                names = sorted(STORYLINES)
                name = names[
                    int(hashlib.sha256(today.encode()).hexdigest()[:4], 16) % len(names)
                ]
                recent = c.execute(
                    "SELECT completed_at FROM kent_storylines WHERE storyline_type=? AND status='completed' ORDER BY completed_at DESC LIMIT 1",
                    (name,),
                ).fetchone()
                if recent is None or datetime.fromisoformat(
                    str(recent[0])
                ) < current - timedelta(days=14):
                    seed = hashlib.sha256(
                        f"story:{STORYLINE_RULES_VERSION}:{name}:{today}".encode()
                    ).hexdigest()
                    c.execute(
                        "INSERT OR IGNORE INTO kent_storylines(storyline_type,status,current_step,deterministic_seed,priority,started_at,next_event_due_at,created_at,updated_at) VALUES (?,'active',0,?,1,?,?,?,?)",
                        (
                            name,
                            seed,
                            current.isoformat(),
                            current.isoformat(),
                            current.isoformat(),
                            current.isoformat(),
                        ),
                    )
            rows = c.execute(
                "SELECT id,storyline_type,current_step,next_event_due_at FROM kent_storylines WHERE status='active' AND next_event_due_at<=? ORDER BY priority DESC,id",
                (current.isoformat(),),
            ).fetchall()
            for sid, typ, step, _ in rows:
                steps = STORYLINES[str(typ)]
                idx = int(step)
                if idx < len(steps):
                    key = f"{typ}:{sid}:{idx}"
                    c.execute(
                        "INSERT OR IGNORE INTO kent_events(storyline_id,event_type,event_key,occurred_at,disclose_after,event_text,importance,created_at) VALUES (?,?,?,?,?,?,?,?)",
                        (
                            sid,
                            typ,
                            key,
                            current.isoformat(),
                            current.isoformat(),
                            steps[idx],
                            2,
                            current.isoformat(),
                        ),
                    )
                    nxt = idx + 1
                    if nxt >= len(steps):
                        c.execute(
                            "UPDATE kent_storylines SET status='completed',current_step=?,completed_at=?,canonical_summary=?,updated_at=? WHERE id=?",
                            (
                                nxt,
                                current.isoformat(),
                                steps[-1],
                                current.isoformat(),
                                sid,
                            ),
                        )
                    else:
                        c.execute(
                            "UPDATE kent_storylines SET current_step=?, next_event_due_at=?, updated_at=? WHERE id=?",
                            (
                                nxt,
                                (current + timedelta(hours=6)).isoformat(),
                                current.isoformat(),
                                sid,
                            ),
                        )
