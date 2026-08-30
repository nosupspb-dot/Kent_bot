# ruff: noqa: E501
# ruff: noqa: E501
"""Transactional persistence around Telegram update handling."""

import json
import sqlite3
from datetime import UTC, datetime

from aiogram.types import Message, Update

from kent.db import Database
from kent.repositories import (
    ConversationBufferRepository,
    MemoryRepository,
    MessageRepository,
    TelegramUpdateRepository,
    UserRepository,
)
from kent.services.kent_schedule_service import KentScheduleService
from kent.services.kent_state_service import KentStateService
from kent.services.life_presentation import (
    activity_ru,
    availability_ru,
    location_ru,
    mood_ru,
)
from kent.services.queue_service import ConversationBufferService


class IncomingMessageService:
    """Persist update lifecycle and messages in short transactions."""

    def __init__(
        self,
        database: Database,
        users: UserRepository,
        updates: TelegramUpdateRepository,
        messages: MessageRepository,
        buffers: ConversationBufferRepository,
        buffer_service: ConversationBufferService | None = None,
        kent_state_service: KentStateService | None = None,
        kent_schedule_service: KentScheduleService | None = None,
        *,
        stt_enabled: bool = False,
        stt_model: str = "gpt-transcribe",
        stt_max_duration_seconds: int = 300,
    ) -> None:
        self._database = database
        self._users = users
        self._updates = updates
        self._messages = messages
        self._buffers = buffers
        self._buffer_service = buffer_service or ConversationBufferService(
            database, buffers
        )
        self._memory = MemoryRepository()
        self._kent_state_service = kent_state_service
        self._kent_schedule_service = kent_schedule_service
        self.stt_enabled = stt_enabled
        self._stt_model = stt_model
        self._stt_max_duration_seconds = stt_max_duration_seconds

    def register(self, update: Update) -> bool:
        """Persist an update and inbound text; return false for a duplicate id."""
        now = datetime.now(UTC).isoformat()
        message = update.message
        telegram_user = message.from_user if message is not None else None
        telegram_user_id = telegram_user.id if telegram_user is not None else None

        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if not self._updates.claim(
                connection,
                update_id=update.update_id,
                telegram_user_id=telegram_user_id,
                received_at=now,
            ):
                return False

            if telegram_user is not None:
                user_id = self._users.upsert(
                    connection,
                    telegram_user_id=telegram_user.id,
                    telegram_chat_id=message.chat.id
                    if message is not None
                    else telegram_user.id,
                    username=telegram_user.username,
                    first_name=telegram_user.first_name,
                    last_name=telegram_user.last_name,
                    language_code=telegram_user.language_code,
                    updated_at=now,
                )
                if message is not None and message.text is not None:
                    self.ingest_inbound_message(
                        connection, user_id=user_id, telegram_update_id=update.update_id,
                        telegram_message_id=message.message_id, message_type="text",
                        text=message.text, message_at=message.date.astimezone(UTC),
                    )
                elif message is not None and message.voice is not None and self.stt_enabled:
                    if message.voice.duration > self._stt_max_duration_seconds:
                        return True
                    cursor = connection.execute(
                        """INSERT INTO voice_transcriptions(user_id,telegram_update_id,
                        telegram_message_id,telegram_file_id,telegram_file_unique_id,
                        duration_seconds,model,created_at,updated_at)
                        VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(telegram_update_id) DO NOTHING""",
                        (user_id, update.update_id, message.message_id,
                         message.voice.file_id, message.voice.file_unique_id,
                         message.voice.duration, self._stt_model, now, now),
                    )
                    if cursor.lastrowid is not None:
                        voice_id = cursor.lastrowid
                        connection.execute(
                            """INSERT INTO scheduled_jobs(user_id,job_type,due_at,
                            payload_json,idempotency_key,created_at,updated_at)
                            VALUES (?,'voice_transcription',?,?,?, ?,?)
                            ON CONFLICT(idempotency_key) DO NOTHING""",
                            (user_id, now, json.dumps({"voice_transcription_id": voice_id}),
                             f"voice-transcription:{update.update_id}", now, now),
                        )
        return True

    def ingest_inbound_message(
        self, connection: sqlite3.Connection, *, user_id: int,
        telegram_update_id: int, telegram_message_id: int,
        message_type: str, text: str, message_at: datetime,
    ) -> int:
        """Use one transaction-local ingestion path for text and transcripts."""
        message_id = self._messages.add(
            connection, user_id=user_id, telegram_update_id=telegram_update_id,
            direction="inbound", message_type=message_type, text=text,
            telegram_message_id=telegram_message_id,
            created_at=message_at.astimezone(UTC).isoformat(),
        )
        current = datetime.now(UTC)
        stamp = current.isoformat()
        connection.execute("""INSERT INTO initiative_user_state(user_id,ignored_streak,last_user_message_at,updated_at)
            VALUES (?,0,?,?) ON CONFLICT(user_id) DO UPDATE SET ignored_streak=0,suppress_until=NULL,last_user_message_at=excluded.last_user_message_at,updated_at=excluded.updated_at""", (user_id,stamp,stamp))
        connection.execute("UPDATE initiatives SET replied_at=?,updated_at=? WHERE user_id=? AND status='sent' AND replied_at IS NULL AND sent_at<?", (stamp,stamp,user_id,stamp))
        if not text.lstrip().startswith("/"):
            self._buffer_service.append_in_connection(
                connection, user_id=user_id, message_id=message_id,
                message_text=text, message_at=message_at, now=current,
            )
        return message_id

    def kent_text(self) -> str:
        if self._kent_state_service is None:
            return "Жизнь Кента пока не настроена."
        state = self._kent_state_service.state_at()
        return f"Сейчас Кент {activity_ru(state.activity)} {location_ru(state.location)}. Он {mood_ru(state.mood)} и {availability_ru(state.availability)}."

    def kent_today_text(self) -> str:
        if self._kent_schedule_service is None:
            return "План дня Кента пока не настроен."
        from datetime import UTC, datetime

        local_date = datetime.now(UTC).astimezone(self._kent_schedule_service.tz).date()
        return self._kent_schedule_service.day_summary(local_date)

    def status_text(self, **kwargs: object) -> str:
        try:
            activity = (
                activity_ru(self._kent_state_service.state_at().activity)
                if self._kent_state_service
                else "неизвестно"
            )
        except Exception:
            activity = "неизвестно"
        from kent.bot.messages import status_message

        return status_message(
            ai_configured=bool(kwargs.get("ai_configured", False)),
            model=str(kwargs.get("model", "gpt-5-mini")),
            canon_version=str(kwargs.get("canon_version", "1")),
            prompt_version=str(kwargs.get("prompt_version", "1")),
            schema_version=str(kwargs.get("schema_version", "1")),
            memory_policy_version=str(kwargs.get("memory_policy_version", "1")),
            runtime_mode=str(kwargs.get("runtime_mode", "fast_test")),
            life_policy_version=str(kwargs.get("life_policy_version", "1")),
            schedule_rules_version=str(kwargs.get("schedule_rules_version", "1")),
            delay_rules_version=str(kwargs.get("delay_rules_version", "1")),
            storyline_rules_version=str(kwargs.get("storyline_rules_version", "1")),
            kent_activity=activity,
            stt_enabled=bool(kwargs.get("stt_enabled", False)),
            stt_model=str(kwargs.get("stt_model", "gpt-transcribe")),
        )

    def memory_text(self, telegram_user_id: int) -> str:
        now = datetime.now(UTC).isoformat()
        with self._database.connect() as connection:
            user_id = self._internal_user_id(connection, telegram_user_id)
            if user_id is None:
                return "Память пока пуста."
            enabled = self._memory.enabled(connection, user_id, now)
            facts = connection.execute(
                "SELECT id, kind, value, updated_at FROM user_facts WHERE user_id=? AND status='active' ORDER BY kind, id",
                (user_id,),
            ).fetchall()
            topics = connection.execute(
                "SELECT id, topic, updated_at FROM relationship_topics WHERE user_id=? AND status='active' ORDER BY id",
                (user_id,),
            ).fetchall()
            loops = connection.execute(
                "SELECT id, value, updated_at FROM open_loops WHERE user_id=? AND status='open' ORDER BY id",
                (user_id,),
            ).fetchall()
            rel = connection.execute(
                "SELECT stage, updated_at FROM relationship_states WHERE user_id=?",
                (user_id,),
            ).fetchone()
        lines = [
            f"Память: {'включена' if enabled else 'выключена'}.",
            f"Отношения: {str(rel[0]) if rel else 'new'}.",
        ]
        if not facts and not topics and not loops:
            lines.append("Сохранённой производной памяти пока нет.")
        for fid, kind, value, _ in facts:
            lines.append(f"F{fid}: {kind} — {value}")
        for tid, topic, _ in topics:
            lines.append(f"T{tid}: тема — {topic}")
        for lid, value, _ in loops:
            lines.append(f"L{lid}: незавершено — {value}")
        if rel and rel[1]:
            lines.append(f"Последнее обновление: {rel[1]}")
        return "\n".join(lines)

    def memory_why_text(self, telegram_user_id: int, code: str) -> str:
        parsed = self._parse_code(code)
        if parsed is None or parsed[0] != "F":
            return "Пока объяснение доступно для фактов вида F12."
        with self._database.connect() as connection:
            user_id = self._internal_user_id(connection, telegram_user_id)
            if user_id is None:
                return "Не нашёл такой факт в твоей памяти."
            row = connection.execute(
                "SELECT kind, value, created_at, last_confirmed_at FROM user_facts WHERE id=? AND user_id=? AND status='active'",
                (parsed[1], user_id),
            ).fetchone()
            if row is None:
                return "Не нашёл такой факт в твоей памяти."
            ev = connection.execute(
                "SELECT source_quote FROM user_fact_evidence WHERE user_fact_id=? ORDER BY id DESC LIMIT 1",
                (parsed[1],),
            ).fetchone()
            why = connection.execute(
                "SELECT selection_reason FROM generation_memory_context WHERE user_fact_id=? ORDER BY created_at DESC LIMIT 1",
                (parsed[1],),
            ).fetchone()
        lines = [
            f"F{parsed[1]}: {row[0]}",
            f"Значение: {row[1]}",
            f"Сохранено: {row[2]}",
            f"Последнее подтверждение: {row[3]}",
        ]
        if ev:
            lines.append(f"Источник: “{ev[0]}”")
        if why:
            lines.append(f"Последняя причина включения: {why[0]}")
        return "\n".join(lines)

    def forget_text(self, telegram_user_id: int, arg: str) -> str:
        now = datetime.now(UTC).isoformat()
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            user_id = self._internal_user_id(connection, telegram_user_id)
            if user_id is None:
                return "У меня нет производной памяти для удаления."
            if arg.strip().casefold() == "all":
                self._memory.forget_all(connection, user_id, now)
                return "Удалил производную память Кента о тебе. Техническая история messages в этом этапе не удаляется."
            parsed = self._parse_code(arg.strip())
            if parsed is None:
                return "Укажи элемент вроде /forget F12, /forget T7, /forget L4 или /forget all."
            deleted = self._memory.forget_one(
                connection, user_id, parsed[0], parsed[1], now
            )
            return (
                "Удалил этот элемент памяти."
                if deleted
                else "Не нашёл такой элемент в твоей памяти."
            )

    def privacy_text(self, telegram_user_id: int) -> str:
        now = datetime.now(UTC).isoformat()
        with self._database.connect() as connection:
            user_id = self._internal_user_id(connection, telegram_user_id)
            enabled = (
                False
                if user_id is None
                else self._memory.enabled(connection, user_id, now)
            )
        return (
            f"Память сейчас: {'включена' if enabled else 'выключена'}.\n"
            "Кент может сохранять обычные важные сведения: имя, цели французского, планы переезда, работу, семью, интересы, предпочтения, важные планы и стиль общения.\n"
            "Автоматически не сохраняются секреты, контакты, адреса, документы, медицинские, интимные, религиозные, политические, юридические и финансовые данные.\n"
            "Команды: /memory, /memory why F12, /forget F12, /forget all, /privacy on, /privacy off."
        )

    def set_privacy_text(self, telegram_user_id: int, enabled: bool) -> str:
        now = datetime.now(UTC).isoformat()
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            user_id = self._internal_user_id(connection, telegram_user_id)
            if user_id is None:
                return "Сначала напиши /start, чтобы я знал, к какому пользователю привязать настройки."
            self._memory.set_enabled(connection, user_id, enabled, now)
        return (
            "Память включена."
            if enabled
            else "Память выключена: новые факты не сохраняются и существующая память не передаётся модели. Старые данные остаются до /forget all."
        )

    @staticmethod
    def _parse_code(code: str) -> tuple[str, int] | None:
        code = code.strip().upper()
        if len(code) < 2 or code[0] not in "FTL" or not code[1:].isdigit():
            return None
        return code[0], int(code[1:])

    @staticmethod
    def _internal_user_id(
        connection: sqlite3.Connection, telegram_user_id: int
    ) -> int | None:
        row = connection.execute(
            "SELECT id FROM users WHERE telegram_user_id=?", (telegram_user_id,)
        ).fetchone()
        return None if row is None else int(row[0])

    def complete(self, update: Update, response: Message | None) -> None:
        """Persist an optional outbound response and mark handling successful."""
        now = datetime.now(UTC).isoformat()
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if response is not None and response.text is not None:
                user_id = self._user_id(connection, update.update_id)
                if user_id is not None:
                    self._messages.add(
                        connection,
                        user_id=user_id,
                        telegram_update_id=update.update_id,
                        direction="outbound",
                        message_type="text",
                        text=response.text,
                        telegram_message_id=response.message_id,
                        created_at=response.date.astimezone(UTC).isoformat(),
                    )
            self._updates.mark_processed(
                connection, update_id=update.update_id, processed_at=now
            )

    def fail(self, update_id: int, exception: Exception) -> None:
        """Mark handling failed while retaining only the exception class name."""
        with self._database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._updates.mark_failed(
                connection,
                update_id=update_id,
                processed_at=datetime.now(UTC).isoformat(),
                error_type=type(exception).__name__,
            )

    @staticmethod
    def _user_id(connection: sqlite3.Connection, update_id: int) -> int | None:
        row = connection.execute(
            """SELECT users.id FROM users
            JOIN telegram_updates
              ON telegram_updates.telegram_user_id = users.telegram_user_id
            WHERE telegram_updates.update_id = ?""",
            (update_id,),
        ).fetchone()
        return None if row is None else int(row[0])
