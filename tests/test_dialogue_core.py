"""Offline regression coverage for Kent's immutable dialogue contract."""

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import cast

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
from kent.resources.loader import load_prompts


def response(**updates: object) -> str:
    value: dict[str, object] = {
        "reply_text": "Привет! Salut — это «привет».",
        "delivery_mode": "text",
        "reply_language": "mixed",
        "correction": None,
        "used_memory_ids": [],
        "used_life_event_ids": [],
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
    persona, policy = load_prompts()
    assert "AI-персонаж" in persona and "физической жизнью" in persona
    assert "максимум одну" in policy and "преимущественно по-русски" in policy
    assert (
        CANON_VERSION,
        PERSONA_PROMPT_VERSION,
        DIALOGUE_POLICY_VERSION,
        RESPONSE_SCHEMA_VERSION,
    ) == ("1", "1", "2", "4")


def test_missing_canon_field_fails_safely(tmp_path: Path) -> None:
    path = tmp_path / "canon.yaml"
    path.write_text('{"version":"1"}', encoding="utf-8")
    with pytest.raises(CanonConfigurationError, match="missing required field"):
        load_canon(path)


def full_canon() -> dict[str, object]:
    return cast(
        dict[str, object],
        json.loads(
            Path("src/kent/resources/kent_canon.yaml").read_text(encoding="utf-8")
        ),
    )


@pytest.mark.parametrize(
    ("section", "value"),
    [("identity", []), ("family", "bad"), ("dialogue", 1)],
)
def test_malformed_canon_sections_are_safe_errors(
    tmp_path: Path, section: str, value: object
) -> None:
    canon = full_canon()
    canon[section] = value
    path = tmp_path / "malformed.yaml"
    path.write_text(json.dumps(canon), encoding="utf-8")
    with pytest.raises(CanonConfigurationError) as caught:
        load_canon(path)
    assert "secret" not in str(caught.value)


def test_malformed_sister_and_strict_bool_int_fields(tmp_path: Path) -> None:
    mutations = [
        ("sister", []),
        ("age", True),
        ("age", 0),
        ("correction_limit", True),
        ("correction_limit", 2),
        ("assistant_style_forbidden", "true"),
    ]
    for field, value in mutations:
        canon = full_canon()
        if field == "sister":
            family = cast(dict[str, object], canon["family"])
            family["sister"] = value
        elif field == "age":
            identity = cast(dict[str, object], canon["identity"])
            identity[field] = value
        else:
            dialogue = cast(dict[str, object], canon["dialogue"])
            dialogue[field] = value
        path = tmp_path / f"{field}-{type(value).__name__}.yaml"
        path.write_text(json.dumps(canon), encoding="utf-8")
        with pytest.raises(CanonConfigurationError):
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


def test_response_format_schema_is_openai_structured_output_compatible() -> None:
    unsupported = {"minLength", "maxLength", "uniqueItems"}

    def check_schema(value: object) -> None:
        if isinstance(value, dict):
            assert unsupported.isdisjoint(value)
            if value.get("type") == "array":
                assert "items" in value
            for child in value.values():
                check_schema(child)
        elif isinstance(value, list):
            for child in value:
                check_schema(child)

    check_schema(RESPONSE_FORMAT["schema"])


@pytest.mark.parametrize(
    ("updates", "selected_fact_ids", "selected_life_event_ids"),
    [
        ({"reply_text": "x" * (MAX_REPLY_LENGTH + 1)}, None, None),
        ({"used_memory_ids": [1, 1]}, {1}, None),
        ({"used_life_event_ids": [1, 1]}, None, {1}),
        ({"used_memory_ids": list(range(1, 8))}, set(range(1, 8)), None),
        ({"used_life_event_ids": [1, 2, 3]}, None, {1, 2, 3}),
        ({"memory_candidates": [{}] * 6}, None, None),
    ],
)
def test_local_validator_retains_constraints_omitted_from_api_schema(
    updates: dict[str, object],
    selected_fact_ids: set[int] | None,
    selected_life_event_ids: set[int] | None,
) -> None:
    with pytest.raises(ResponseValidationError):
        validate_response(
            response(**updates),
            selected_fact_ids=selected_fact_ids,
            selected_life_event_ids=selected_life_event_ids,
        )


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


def test_wheel_contains_and_loads_runtime_resources(tmp_path: Path) -> None:
    pytest.importorskip("setuptools.build_meta")
    wheel_dir = tmp_path / "wheel"
    wheel_dir.mkdir()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            ".",
            "--no-deps",
            "--no-build-isolation",
            "--wheel-dir",
            str(wheel_dir),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    wheel = next(wheel_dir.glob("kent-*.whl"))
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    expected = {
        "kent/resources/kent_canon.yaml",
        "kent/resources/openai_pricing.yaml",
        "kent/resources/persona_core_v1.txt",
        "kent/resources/dialogue_policy_v1.txt",
    }
    assert expected <= names
    target = tmp_path / "installed"
    subprocess.run(
        [sys.executable, "-m", "pip", "install", str(wheel), "--target", str(target)],
        check=True,
        capture_output=True,
        text=True,
    )
    script = (
        f"import sys; sys.path.insert(0, {str(target)!r}); "
        "from kent.ai.canon import load_canon; "
        "from kent.ai.pricing import estimate_cost; "
        "from kent.resources.loader import load_prompts; "
        "assert load_canon().name == 'Kent'; assert all(load_prompts()); "
        "assert estimate_cost('unknown', 1, 1) is None"
    )
    subprocess.run(
        [sys.executable, "-I", "-c", script],
        cwd=tmp_path,
        env=os.environ,
        check=True,
        capture_output=True,
        text=True,
    )
