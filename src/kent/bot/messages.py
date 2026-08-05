# ruff: noqa: E501
"""User-facing technical messages for the Telegram skeleton."""

START_MESSAGE = (
    "Привет! Я Кент — AI-персонаж для дружеской практики французского. "
    "Сейчас продукт ещё разрабатывается, а разговорный AI-модуль пока не подключён."
)

HELP_MESSAGE = """Доступные команды:
/start — знакомство
/help — эта справка
/status — технический статус
/kent — что сейчас делает Кент
/kent today — укрупнённый план дня Кента
/memory — показать память
/privacy — настройки приватности
/forget F12 — удалить элемент памяти

Полноценный разговорный модуль появится на следующем этапе."""


def status_message(
    *,
    ai_configured: bool,
    model: str,
    canon_version: str = "1",
    prompt_version: str = "1",
    schema_version: str = "1",
    memory_policy_version: str = "1",
    runtime_mode: str = "fast_test",
    life_policy_version: str = "1",
    schedule_rules_version: str = "1",
    delay_rules_version: str = "1",
    storyline_rules_version: str = "1",
    kent_activity: str = "unknown",
) -> str:
    """Build a safe status report which never contains credentials."""
    ai = f"подключён (модель: {model})" if ai_configured else "не настроен"
    return f"""Telegram: работает.
SQLite: работает.
AI: {ai}.
Runtime mode: {runtime_mode}.
Версии: канон {canon_version}, промпт {prompt_version}, схема {schema_version}, memory policy {memory_policy_version}, life policy {life_policy_version}, schedule rules {schedule_rules_version}, delay rules {delay_rules_version}, storyline rules {storyline_rules_version}.
Текущее занятие Кента: {kent_activity}.
Долговременная память доступна; инициативы и Learning Engine ещё не реализованы."""


STATUS_MESSAGE = status_message(ai_configured=False, model="gpt-5-mini")

UNSUPPORTED_MESSAGE = "Текущая версия работает только с текстовыми сообщениями."

ERROR_MESSAGE = "Не удалось обработать сообщение. Попробуйте ещё раз позже."
