# Kent

Kent is an **AI French companion**: a persistent French friend and character rather
than a conventional tutor or generic assistant. In the product canon he is a
29-year-old Renault Trucks mechanic from Montélimar. Language practice is intended
to happen naturally inside everyday conversation.

## Current status

This repository currently contains only the Stage 1 engineering foundation: an
installable Python package, typed environment configuration, standard logging, a
finite application entry point, and offline tests. It does **not** yet integrate
Telegram, OpenAI or other AI APIs, databases, schedulers, engines, or proactive
messages.

## Requirements

- Python 3.12 or newer
- `pip`

## Set up a development environment

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
```

The editable installation includes pytest, Ruff, and mypy. The application has no
runtime dependencies outside the Python standard library.

## Configuration

Configuration is read directly from environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_ENV` | `development` | Name of the running environment |
| `LOG_LEVEL` | `INFO` | Standard Python logging level |

`.env.example` is a safe template, not an automatically loaded configuration file.
Export its values in your shell, or use local tooling to load a private `.env` file.
Never commit `.env`, tokens, secrets, or user data.

For example:

```bash
export APP_ENV=development
export LOG_LEVEL=INFO
```

## Run

```bash
python -m kent
```

The command loads configuration, configures logging, writes one startup message,
and exits normally without contacting external services.

## Quality checks

```bash
pytest
ruff check .
mypy src
```

All tests are local and must run without internet access.
