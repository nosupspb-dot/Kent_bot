# Kent

Kent is an **AI French companion**: a persistent French friend and character rather
than a conventional tutor or generic assistant. The repository currently provides
the engineering foundation, a minimal Telegram transport, and reliable SQLite
persistence for incoming updates. AI dialogue and memory are **not connected yet**.

## Requirements and installation

- Python 3.12 or newer
- `pip`

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
```

Runtime dependency: `aiogram` 3.x. Development dependencies are pytest,
pytest-asyncio, Ruff, and mypy.

## Configuration

Configuration is read directly from environment variables; `.env` files are not
loaded by the application.

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_ENV` | `development` | Name of the running environment |
| `LOG_LEVEL` | `INFO` | Standard Python logging level |
| `TELEGRAM_BOT_TOKEN` | none | Required Telegram bot token |
| `KENT_DATABASE_PATH` | `data/kent.db` | SQLite database file |

Copy `.env.example` for a local template. **Never commit `.env`, the bot token,
other secrets, or user data.** Export values in the shell before starting:

```bash
export APP_ENV=development
export LOG_LEVEL=INFO
export TELEGRAM_BOT_TOKEN='replace-with-a-private-token'
python -m kent
```

The process uses asynchronous Telegram **long polling**, not a webhook. Stop it
with the normal process interrupt; the bot session is closed during shutdown.

## Telegram behavior

- `/start` — an honest introduction to the unfinished AI-character product.
- `/help` — available commands and the current development stage.
- `/status` — transport, AI dialogue, and memory connection status.
- Non-empty text is stored before it receives a temporary technical acknowledgement.
- Attachments receive a text-only notice and are not downloaded.
- Every Telegram update id is stored and duplicate update ids are not dispatched again.

The database is created and migrated automatically at startup. SQLite uses WAL
mode and stores Telegram users, update ids, and incoming text messages. The
transport does not yet conduct an AI conversation. OpenAI integration, memory,
dialogue is intentionally absent. Incoming text is combined in a durable conversation
buffer, future work is kept in `scheduled_jobs`, and ready responses can remain in
`outbox_messages` until Telegram delivery is confirmed.

## Quality checks

All tests use mocks or controlled objects and require neither internet access nor
a real Telegram token.

```bash
pytest
ruff check .
mypy src
mypy tests
git diff --check
python -c "import kent; import kent.bot"
```
