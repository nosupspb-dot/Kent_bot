# Kent

Kent is an **AI French companion**: a persistent French friend and character rather
than a conventional tutor or generic assistant. This repository provides the first
live AI dialogue pipeline. Long-term memory, learning, and Kent's simulated life are
not implemented yet.

## Requirements and installation

- Python 3.12 or newer
- `pip`

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
```

Runtime dependencies are `aiogram` 3.x and the official `openai` Python SDK.
Development dependencies are pytest, pytest-asyncio, Ruff, and mypy.

## Configuration

Configuration is read directly from environment variables; `.env` files are not
loaded by the application.

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_ENV` | `development` | Name of the running environment |
| `LOG_LEVEL` | `INFO` | Standard Python logging level |
| `TELEGRAM_BOT_TOKEN` | none | Required Telegram bot token |
| `KENT_DATABASE_PATH` | `data/kent.db` | SQLite database file |
| `OPENAI_API_KEY` | none | OpenAI secret; AI worker is disabled when absent |
| `OPENAI_MODEL` | `gpt-5-mini` | Responses API model |

Copy `.env.example` for a local template. **Never commit `.env`, tokens, API keys,
or user data.** Export values in the shell before starting:

```bash
export APP_ENV=development
export LOG_LEVEL=INFO
export TELEGRAM_BOT_TOKEN='replace-with-a-private-token'
export OPENAI_API_KEY='replace-with-a-private-key'
export OPENAI_MODEL='gpt-5-mini'
python -m kent
```

The process uses asynchronous Telegram **long polling**, not a webhook. Stop it
with the normal process interrupt; Telegram and OpenAI clients and background
workers are closed during shutdown.

## Telegram and AI behavior

- `/start`, `/help`, and `/status` respond immediately and never call OpenAI.
- Ordinary text is stored and buffered; quick messages produce one AI reply after
  the quiet period.
- Attachments receive a text-only notice and are not downloaded.
- Duplicate Telegram update ids are discarded before dispatch.
- Telegram handlers never call OpenAI directly. A conversation worker claims due
  jobs, calls the Responses API with `store=False`, and atomically puts the reply in
  the durable outbox. A separate worker sends it and records Telegram confirmation.
- The API key is read only from the environment and is never stored or logged.

The database is created and migrated automatically at startup. SQLite uses WAL.
Generation metadata contains model, response id, token usage, status, and safe
exception type only—not prompts, secrets, full exceptions, or internal reasoning.

## Quality checks

All OpenAI and Telegram tests use mocks and require no real network or credentials.

```bash
pytest
ruff format --check .
ruff check .
mypy src
mypy tests
python -m compileall -q src tests
git diff --check
```

# Dialogue persona core

Kent's immutable, versioned facts and prompts are packaged under
`src/kent/resources/` (`kent_canon.yaml`, `persona_core_v1.txt`, and
`dialogue_policy_v1.txt`). Startup validates the canon and sends only its
compact representation. The context builder restores chronological dialogue for
the current user from SQLite, includes only completed buffers and sent replies,
removes the active-buffer duplicate, and favours the newest messages. Configure its
bounds with `CONTEXT_MAX_MESSAGES` (default 12) and `CONTEXT_MAX_CHARACTERS`
(default 6000).

OpenAI Responses use `store=False` and a strict `text.format` JSON Schema. The
result is validated locally; Telegram receives only `reply_text`. One repair is
allowed, followed by a neutral fallback. Safe aggregate request metadata is in
`ai_generations`; prompts, raw responses, API keys, and reasoning are not stored.
Optional cost estimates come from packaged, versioned `openai_pricing.yaml` rates
per million tokens. Models absent from that registry have a NULL estimate.

Long-term memory, Kent's simulated life, initiatives, voice, images, learning, and
web search are intentionally not implemented in this stage.

Local smoke test:

```bash
python -m pip install -e ".[dev]"
pytest
OPENAI_API_KEY=... TELEGRAM_BOT_TOKEN=... python -m kent
```
