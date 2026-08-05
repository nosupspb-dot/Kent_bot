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
) -> str:
    """Build a safe status report which never contains credentials."""
    ai = f"подключён (модель: {model})" if ai_configured else "не настроен"
    return f"""Telegram: работает.
SQLite: работает.
AI: {ai}.
Версии: канон {canon_version}, промпт {prompt_version}, схема {schema_version}, memory policy {memory_policy_version}.
Долговременная память доступна; обучение и жизнь Кента пока не реализованы полностью."""


STATUS_MESSAGE = status_message(ai_configured=False, model="gpt-5-mini")

UNSUPPORTED_MESSAGE = "Текущая версия работает только с текстовыми сообщениями."

ERROR_MESSAGE = "Не удалось обработать сообщение. Попробуйте ещё раз позже."
