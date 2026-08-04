"""Strict local response contract shared with OpenAI Structured Outputs."""

import json
from dataclasses import dataclass
from typing import Any, Literal

MAX_REPLY_LENGTH = 2000
FALLBACK_REPLY = (
    "Не получилось нормально сформулировать ответ. Напиши ещё раз, пожалуйста."
)
ReplyLanguage = Literal["russian", "french", "mixed"]
_FUTURE_ARRAYS = (
    "used_memory_ids",
    "memory_candidates",
    "learning_observations",
    "storyline_suggestions",
)

CORRECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["original", "corrected", "explanation_ru"],
    "properties": {
        "original": {"type": "string", "minLength": 1},
        "corrected": {"type": "string", "minLength": 1},
        "explanation_ru": {"type": "string", "minLength": 1},
    },
}
RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "reply_text",
        "reply_language",
        "correction",
        *_FUTURE_ARRAYS,
        "conversation_summary_delta",
        "safety_flags",
    ],
    "properties": {
        "reply_text": {"type": "string", "minLength": 1, "maxLength": MAX_REPLY_LENGTH},
        "reply_language": {"type": "string", "enum": ["russian", "french", "mixed"]},
        "correction": {"anyOf": [{"type": "null"}, CORRECTION_SCHEMA]},
        **{name: {"type": "array", "maxItems": 0} for name in _FUTURE_ARRAYS},
        "conversation_summary_delta": {"type": "null"},
        "safety_flags": {"type": "array", "items": {"type": "string"}},
    },
}
RESPONSE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "name": "kent_dialogue_response_v1",
    "strict": True,
    "schema": RESPONSE_SCHEMA,
}


class ResponseValidationError(ValueError):
    """A safe, typed validation failure (raw content is never in the message)."""


@dataclass(frozen=True, slots=True)
class Correction:
    original: str
    corrected: str
    explanation_ru: str


@dataclass(frozen=True, slots=True)
class DialogueResult:
    reply_text: str
    reply_language: ReplyLanguage
    correction: Correction | None
    safety_flags: tuple[str, ...]


def _nonempty(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ResponseValidationError(f"invalid_{field}")
    return value.strip()


def validate_response(raw: str) -> DialogueResult:
    """Parse a response without retaining reasoning or unrecognised data."""
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ResponseValidationError("invalid_json") from exc
    expected = set(RESPONSE_SCHEMA["required"])
    if not isinstance(value, dict) or set(value) != expected:
        raise ResponseValidationError("invalid_structure")
    reply = _nonempty(value["reply_text"], "reply_text")
    if len(reply) > MAX_REPLY_LENGTH:
        raise ResponseValidationError("reply_too_long")
    language = value["reply_language"]
    if language not in ("russian", "french", "mixed"):
        raise ResponseValidationError("invalid_reply_language")
    for name in _FUTURE_ARRAYS:
        if not isinstance(value[name], list) or value[name]:
            raise ResponseValidationError(f"nonempty_{name}")
    if value["conversation_summary_delta"] is not None:
        raise ResponseValidationError("unexpected_summary")
    flags = value["safety_flags"]
    if not isinstance(flags, list) or not all(isinstance(flag, str) for flag in flags):
        raise ResponseValidationError("invalid_safety_flags")
    correction_value = value["correction"]
    correction = None
    if correction_value is not None:
        if not isinstance(correction_value, dict) or set(correction_value) != {
            "original",
            "corrected",
            "explanation_ru",
        }:
            raise ResponseValidationError("invalid_correction")
        correction = Correction(
            _nonempty(correction_value["original"], "correction"),
            _nonempty(correction_value["corrected"], "correction"),
            _nonempty(correction_value["explanation_ru"], "correction"),
        )
    lowered = reply.casefold()
    if any(
        marker in lowered
        for marker in ("system prompt", "системный промпт", "system instructions")
    ):
        raise ResponseValidationError("prompt_disclosure")
    return DialogueResult(reply, language, correction, tuple(flags))


__all__ = [
    "DialogueResult",
    "FALLBACK_REPLY",
    "MAX_REPLY_LENGTH",
    "RESPONSE_FORMAT",
    "RESPONSE_SCHEMA",
    "ResponseValidationError",
    "validate_response",
]
