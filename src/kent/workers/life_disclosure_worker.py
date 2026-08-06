# ruff: noqa: E501
"""Confirm life event disclosures only after outbox delivery."""

import asyncio
from datetime import UTC, datetime

from kent.db import Database


class LifeDisclosureWorker:
    def __init__(self, database: Database, *, poll_interval: float = 1.0) -> None:
        self._database = database
        self._poll = poll_interval

    async def process_once(self, now: datetime | None = None) -> bool:
        current = (now or datetime.now(UTC)).isoformat()
        changed = False
        with self._database.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            sent = c.execute(
                """SELECT d.id FROM event_disclosures d JOIN outbox_messages o ON o.id=d.outbox_message_id WHERE d.status='reserved' AND o.status='sent' LIMIT 100"""
            ).fetchall()
            for (did,) in sent:
                c.execute(
                    "UPDATE event_disclosures SET status='disclosed', disclosed_at=?, updated_at=? WHERE id=? AND status='reserved'",
                    (current, current, did),
                )
                changed = True
            failed = c.execute(
                """SELECT d.id FROM event_disclosures d JOIN outbox_messages o ON o.id=d.outbox_message_id WHERE d.status='reserved' AND o.status='failed' LIMIT 100"""
            ).fetchall()
            for (did,) in failed:
                c.execute(
                    "UPDATE event_disclosures SET status='available', ai_generation_id=NULL, outbox_message_id=NULL, updated_at=? WHERE id=? AND status='reserved'",
                    (current, did),
                )
                changed = True
        return changed

    async def run(self) -> None:
        while True:
            if not await self.process_once():
                await asyncio.sleep(self._poll)
