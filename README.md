# Kent

Kent is an **AI French companion**: a persistent French friend and character rather
than a conventional tutor or generic assistant. This repository provides the first
live AI dialogue pipeline. Long-term memory, learning, and Kent's simulated life are
not implemented yet.

## Быстрый запуск на Windows

В `cmd` из корня репозитория выполните установку:

```bat
scripts\setup_local.cmd
```

Затем в том же окне `cmd` задайте секреты только через переменные окружения и
запустите Кента:

```bat
set "TELEGRAM_BOT_TOKEN=ТВОЙ_ТЕЛЕГРАМ_ТОКЕН"
set "OPENAI_API_KEY=ТВОЙ_OPENAI_API_КЛЮЧ"
set "OPENAI_MODEL=gpt-5-mini"
set "KENT_RUNTIME_MODE=fast_test"

scripts\run_local.cmd
```

Для остановки нажмите `Ctrl+C`. Бот работает, пока открыто это окно `cmd`.
Никогда не отправляйте токены в чат и не добавляйте их в GitHub. Режим
`fast_test` предназначен для первой проверки и отвечает с задержкой в несколько
секунд; `production` во время первого тестирования пока не включайте.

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

## Durable user memory and privacy

Kent now has a first durable, SQLite-backed memory layer for ordinary long-term
conversation context. It can remember only allowlisted, useful categories such as
preferred name, French goals, relocation plans, work, family, interests,
preferences, important plans, and communication preferences. Shared topics, open
loops, short dialogue summaries, and a deterministic relationship stage are stored
separately from the raw message history.

Kent does **not** automatically save sensitive or forbidden information: secrets,
passwords, API keys, tokens, payment cards, bank details, identity documents,
precise home addresses, coordinates, phone numbers, email addresses, medical,
intimate, religious, political, legal, criminal, or financial details. The model
may only propose memory candidates in its normal Structured Output response; local
privacy validation makes the final decision and rejected sensitive text is not
stored.

Memory is durable but conservative. The conversation worker creates only a
`pending` memory batch after a valid AI reply and outbox row exist. Facts, topics,
open loops, summaries, and relationship progression are committed by a separate
memory worker only after the related outbox message has status `sent`. If Telegram
delivery fails, the batch is discarded; if the process restarts after send but
before commit, the pending batch is recovered and committed idempotently.

The context builder selects memory deterministically without embeddings, vector
databases, web search, or extra OpenAI calls. Preferred names can be included
stably; other facts require keyword overlap, importance, recency, confirmations,
open loops, or shared topic relevance. Selected memory is compact and treated as
untrusted context, not as system instructions, so Kent should not mechanically list
the saved profile.

Telegram memory commands work without `OPENAI_API_KEY` and do not call OpenAI:

- `/memory` shows memory status, active facts, shared topics, open loops, and the
  relationship stage.
- `/memory why F12` explains one fact with its category, value, dates, source quote,
  and latest context-selection reason if available.
- `/forget F12`, `/forget T7`, or `/forget L4` deletes one current-user memory item.
- `/forget all` deletes derivative memory for the current user and resets the
  relationship state to `new`. It does not delete the user record, Telegram update
  deduplication, raw `messages`, `ai_generations`, or technical journals in this
  stage.
- `/privacy` explains what can and cannot be remembered.
- `/privacy off` stops new memory creation, selection, summaries, open loops, and
  relationship progression while keeping existing data until `/forget all`.
- `/privacy on` re-enables memory use and creation.

Kent's own life/schedule, initiative messages, Learning Engine, spaced repetition,
voice, photos, web search, PostgreSQL, embeddings, and vector database are still
not implemented in this stage.

Additional memory and summary environment settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `MEMORY_MIN_CONFIDENCE` | `0.75` | Minimum model confidence before local memory acceptance |
| `MEMORY_MIN_IMPORTANCE` | `0.45` | Minimum importance before local memory acceptance |
| `MEMORY_MAX_VALUE_LENGTH` | `240` | Maximum stored candidate value length |
| `MEMORY_MAX_CANDIDATES` | `5` | Maximum candidates considered from one response |
| `MEMORY_FACT_LIMIT` | `6` | Maximum facts selected for context |
| `MEMORY_LOOP_LIMIT` | `3` | Maximum open loops selected for context |
| `MEMORY_TOPIC_LIMIT` | `3` | Maximum shared topics selected for context |
| `MEMORY_SUMMARY_LIMIT` | `2` | Maximum recent summaries selected for context |
| `MEMORY_CONTEXT_CHAR_LIMIT` | `1800` | Character budget for selected memory context |
| `SUMMARY_TRIGGER_UNSUMMARIZED_MESSAGES` | `8` | Unsummarized sent-message threshold |
| `SUMMARY_TRIGGER_UNSUMMARIZED_CHARACTERS` | `2500` | Unsummarized character threshold |
| `SUMMARY_MAX_CHARACTERS` | `800` | Maximum accepted summary delta length |
| `SUMMARY_CONTEXT_LIMIT` | `2` | Summary selection limit |

## Kent simulated life engine

Kent now has one global simulated life shared by every user. The life is modeled by deterministic Python code and SQLite state, not by a separate OpenAI planning call. It remains an honest AI-character simulation: Kent may talk about modeled activities or events, but must not claim proof of physical existence, exact geolocation, photos, documents, calls, real weather, or real Formula 1 / tennis results.

### Timezone and daily plans

Kent's production timezone is `Europe/Paris` and the code uses `zoneinfo.ZoneInfo`, so daylight-saving transitions are handled by the standard library rather than by fixed UTC offsets. A daily plan is created for the French local day from versioned packaged schedule resources. The plan is deterministic for the same local date and rules version, is stored in SQLite, and covers the whole local day with non-overlapping blocks.

### Current state

The current state is derived from the active schedule block, local time, and deterministic modifiers. It contains activity, broad location, availability, mood, and energy. The durable `kent_states` row is only a recoverable snapshot; if it is missing or stale, services rebuild state from the daily plan.

### Runtime modes and delays

`KENT_RUNTIME_MODE` controls life delays:

```bat
set "KENT_RUNTIME_MODE=fast_test"
```

`fast_test` keeps relative behavior but uses seconds, so local smoke tests are fast. `no_delay` removes life delay while keeping a short conversation buffer quiet period for quick-message merging. `production` uses realistic delays; if Kent is sleeping, a reply may be scheduled for after wake-up plus deterministic jitter:

```bat
set "KENT_RUNTIME_MODE=production"
```

Quick consecutive messages are still merged into one pending conversation buffer and one scheduled job. Later messages in that buffer never shorten the due time; they can only extend it to the quiet period if needed.

### Storylines and disclosures

Storylines are long-running deterministic threads such as bicycle repair, family help, or a garage case. They advance offline without OpenAI, create controlled life events from local templates, and never use user facts. At most two life events are offered to the response context. An event is marked disclosed to a particular user only after its outbox message is confirmed `sent`; failed outbox delivery returns the event to available.

### Commands

`/kent` shows Kent's current broad activity, location, mood, and availability without OpenAI and without artificial delay. `/kent today` shows an approximate plan for the current French day. `/status` includes safe runtime and life resource versions.

### Fast smoke test

Run:

```bash
python -m pip install -e ".[dev]"
pytest tests/test_kent_life.py
```

Learning Engine, images, real weather, and real sports schedules are intentionally not implemented in this stage.

### Outbound voice fast test

Voice uses the existing OpenAI key and sends an OPUS asset with Telegram's native
voice bubble. With `TELEGRAM_BOT_TOKEN` and `OPENAI_API_KEY` already exported, run:

```bash
KENT_TTS_ENABLED=true KENT_VOICE_MODE=always KENT_TTS_MODEL=gpt-4o-mini-tts KENT_TTS_VOICE=cedar KENT_TTS_FORMAT=opus python -m kent
```

Send a short ordinary message. After confirming the voice bubble, stop the process
and restart with `KENT_VOICE_MODE=auto`. Offline commands remain text-only.

### Inbound voice (STT)

Voice Input v1 is opt-in and only transcribes Telegram OGG/OPUS voice messages. It
does not translate or analyze pronunciation, accent, intonation, emotion, or audio
quality. The transcript enters the same durable conversation pipeline as text, and
the temporary audio file is deleted after transcription or terminal failure.

```bash
KENT_STT_ENABLED=true KENT_STT_MODEL=gpt-transcribe \
KENT_STT_DIRECTORY=data/incoming_voice KENT_STT_MAX_DURATION_SECONDS=300 python -m kent
```

`OPENAI_API_KEY` must be configured. The default is `KENT_STT_ENABLED=false`.

### Initiative Engine (Stage 6)

Initiatives are planned locally without an OpenAI call and persist in `scheduled_jobs`
and `initiatives`. `USER_TIMEZONE` controls the pilot user's sending window (default:
`Europe/Moscow`); production slots are deterministic and limited to 09:00–21:30,
two per day and six per rolling seven days, with a deterministic quiet day. A generic
check-in is limited to one per seven days. An unanswered message suppresses another
for 36 hours; two or more consecutive ignored messages suppress for 72 hours, and
three disable generic check-ins until the user writes again.

For a local demonstration set `KENT_RUNTIME_MODE=fast_test`, start the bot normally,
and leave it idle. The planner keeps production limits and idempotency but makes the
first eligible slot due in 1–3 minutes. Conversation and initiative workers claim only
their own `job_type`.
