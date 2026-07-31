"""User-facing technical messages for the Telegram skeleton."""

START_MESSAGE = (
    "Привет! Я Кент — AI-персонаж для дружеской практики французского. "
    "Сейчас продукт ещё разрабатывается, а разговорный AI-модуль пока не подключён."
)

HELP_MESSAGE = """Доступные команды:
/start — знакомство
/help — эта справка
/status — технический статус

Полноценный разговорный модуль появится на следующем этапе."""

STATUS_MESSAGE = """Kent Telegram transport is running.
AI dialogue: not connected.
Memory: not connected."""

TEXT_MESSAGE = "Сообщение получено. Разговорный модуль Кента ещё подключается."

UNSUPPORTED_MESSAGE = "Текущая версия работает только с текстовыми сообщениями."

ERROR_MESSAGE = "Не удалось обработать сообщение. Попробуйте ещё раз позже."
