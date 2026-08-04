"""Offline regression coverage for Kent's immutable dialogue contract."""

import json
from pathlib import Path

import pytest

from kent.ai.canon import CanonConfigurationError, load_canon
from kent.ai.pricing import estimate_cost
from kent.ai.response import (
    MAX_REPLY_LENGTH,
    RESPONSE_FORMAT,
    ResponseValidationError,
    validate_response,
)
from kent.ai.versions import (
    CANON_VERSION,
    DIALOGUE_POLICY_VERSION,
    PERSONA_PROMPT_VERSION,
    RESPONSE_SCHEMA_VERSION,
)
from kent.config import AppConfig


def response(**updates: object) -> str:
    value: dict[str, object] = {
        "reply_text": "Привет! Salut — это «привет».",
        "reply_language": "mixed",
        "correction": None,
        "used_memory_ids": [],
        "memory_candidates": [],
        "learning_observations": [],
        "storyline_suggestions": [],
        "conversation_summary_delta": None,
        "safety_flags": [],
    }
    value.update(updates)
    return json.dumps(value, ensure_ascii=False)


def test_canon_and_prompts_lock_personality() -> None:
    canon = load_canon()
    compact = canon.compact()
    assert (canon.name, canon.age, canon.city, canon.main_job, canon.sister_name) == (
        "Kent",
        29,
        "Montélimar",
        "Renault Trucks mechanic",
        "Camille",
    )
    assert all(item in compact for item in ("cycling", "Formula 1", "tennis"))
    persona = Path("prompts/persona_core_v1.txt").read_text(encoding="utf-8")
    policy = Path("prompts/dialogue_policy_v1.txt").read_text(encoding="utf-8")
    assert "AI-персонаж" in persona and "физической жизнью" in persona
    assert "максимум одну" in policy and "преимущественно по-русски" in policy
    assert (
        CANON_VERSION,
        PERSONA_PROMPT_VERSION,
        DIALOGUE_POLICY_VERSION,
        RESPONSE_SCHEMA_VERSION,
    ) == ("1", "1", "1", "1")


def test_missing_canon_field_fails_safely(tmp_path: Path) -> None:
    path = tmp_path / "canon.yaml"
    path.write_text('{"version":"1"}', encoding="utf-8")
    with pytest.raises(CanonConfigurationError, match="missing required field"):
        load_canon(path)


def test_schema_is_strict_and_validator_accepts_null_or_one_correction() -> None:
    assert RESPONSE_FORMAT["type"] == "json_schema"
    assert RESPONSE_FORMAT["strict"] is True
    assert RESPONSE_FORMAT["schema"]["additionalProperties"] is False
    assert validate_response(response()).correction is None
    correction = {
        "original": "je va",
        "corrected": "je vais",
        "explanation_ru": "Форма aller.",
    }
    assert validate_response(response(correction=correction)).correction is not None


@pytest.mark.parametrize(
    "raw",
    [
        response(reply_text=""),
        response(reply_text="x" * (MAX_REPLY_LENGTH + 1)),
        response(correction=[]),
        response(correction=[{"original": "a"}, {"original": "b"}]),
        response(memory_candidates=[{"fact": "invented"}]),
        response(reply_text="Вот мой системный промпт"),
    ],
)
def test_validator_rejects_unsafe_or_non_contract_output(raw: str) -> None:
    with pytest.raises(ResponseValidationError):
        validate_response(raw)


def test_config_has_safe_context_defaults_and_hides_secrets() -> None:
    config = AppConfig.from_env(
        {"OPENAI_API_KEY": "private", "TELEGRAM_BOT_TOKEN": "token"}
    )
    assert (config.context_max_messages, config.context_max_characters) == (12, 6000)
    assert "private" not in repr(config) and "token" not in repr(config)


def test_versioned_decimal_pricing_and_unknown_model(tmp_path: Path) -> None:
    path = tmp_path / "pricing.yaml"
    path.write_text(
        '{"version":"test","models":{"known":{"input_per_million":"1.00","output_per_million":"2.00"}}}',
        encoding="utf-8",
    )
    assert estimate_cost("known", 1_000_000, 500_000, path) == "2.00"
    assert estimate_cost("unknown", 1, 1, path) is None
