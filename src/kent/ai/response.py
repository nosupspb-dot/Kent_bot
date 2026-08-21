"""Strict local response contract shared with OpenAI Structured Outputs."""

import json
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

MAX_REPLY_LENGTH = 2000
MAX_SUMMARY_LENGTH = 800
MAX_MEMORY_CANDIDATES = 5
FALLBACK_REPLY = (
    "Не получилось нормально сформулировать ответ. Напиши ещё раз, пожалуйста."
)
ReplyLanguage = Literal["russian", "french", "mixed"]
DeliveryMode = Literal["text", "voice"]
CandidateType = Literal["fact", "shared_topic", "open_loop", "resolve_open_loop"]
PrivacyLevel = Literal["ordinary", "sensitive", "forbidden"]
ALLOWED_FACT_KINDS = frozenset(
    {
        "preferred_name",
        "language_goal",
        "relocation_plan",
        "work",
        "family",
        "interest",
        "preference",
        "important_plan",
        "communication_preference",
    }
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
MEMORY_CANDIDATE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "candidate_type",
        "fact_kind",
        "value",
        "source_quote",
        "confidence",
        "importance",
        "privacy_level",
        "target_id",
        "due_at",
    ],
    "properties": {
        "candidate_type": {
            "type": "string",
            "enum": ["fact", "shared_topic", "open_loop", "resolve_open_loop"],
        },
        "fact_kind": {
            "anyOf": [
                {"type": "null"},
                {"type": "string", "enum": sorted(ALLOWED_FACT_KINDS)},
            ]
        },
        "value": {"type": "string", "minLength": 1, "maxLength": 240},
        "source_quote": {"type": "string", "minLength": 1, "maxLength": 200},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "importance": {"type": "number", "minimum": 0, "maximum": 1},
        "privacy_level": {
            "type": "string",
            "enum": ["ordinary", "sensitive", "forbidden"],
        },
        "target_id": {"anyOf": [{"type": "null"}, {"type": "integer", "minimum": 1}]},
        "due_at": {"anyOf": [{"type": "null"}, {"type": "string"}]},
    },
}
RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "reply_text",
        "delivery_mode",
        "reply_language",
        "correction",
        "used_memory_ids",
        "used_life_event_ids",
        "memory_candidates",
        "learning_observations",
        "storyline_suggestions",
        "conversation_summary_delta",
        "safety_flags",
    ],
    "properties": {
        "reply_text": {"type": "string", "minLength": 1, "maxLength": MAX_REPLY_LENGTH},
        "delivery_mode": {"type": "string", "enum": ["text", "voice"]},
        "reply_language": {"type": "string", "enum": ["russian", "french", "mixed"]},
        "correction": {"anyOf": [{"type": "null"}, CORRECTION_SCHEMA]},
        "used_memory_ids": {
            "type": "array",
            "items": {"type": "integer", "minimum": 1},
            "maxItems": 6,
            "uniqueItems": True,
        },
        "used_life_event_ids": {
            "type": "array",
            "items": {"type": "integer", "minimum": 1},
            "maxItems": 2,
            "uniqueItems": True,
        },
        "memory_candidates": {
            "type": "array",
            "items": MEMORY_CANDIDATE_SCHEMA,
            "maxItems": MAX_MEMORY_CANDIDATES,
        },
        "learning_observations": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": 0,
        },
        "storyline_suggestions": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": 0,
        },
        "conversation_summary_delta": {
            "anyOf": [
                {"type": "null"},
                {"type": "string", "minLength": 1, "maxLength": MAX_SUMMARY_LENGTH},
            ]
        },
        "safety_flags": {"type": "array", "items": {"type": "string"}},
    },
}


def _make_openai_response_schema() -> dict[str, Any]:
    """Return the local contract without unsupported Structured Output keywords."""
    schema = deepcopy(RESPONSE_SCHEMA)

    def remove_unsupported_keywords(value: object) -> None:
        if isinstance(value, dict):
            for keyword in ("minLength", "maxLength", "uniqueItems"):
                value.pop(keyword, None)
            for child in value.values():
                remove_unsupported_keywords(child)
        elif isinstance(value, list):
            for child in value:
                remove_unsupported_keywords(child)

    remove_unsupported_keywords(schema)
    return schema


OPENAI_RESPONSE_SCHEMA = _make_openai_response_schema()
RESPONSE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "name": "kent_dialogue_response_v4",
    "strict": True,
    "schema": OPENAI_RESPONSE_SCHEMA,
}


class ResponseValidationError(ValueError):
    """A safe, typed validation failure (raw content is never in the message)."""


@dataclass(frozen=True, slots=True)
class Correction:
    original: str
    corrected: str
    explanation_ru: str


@dataclass(frozen=True, slots=True)
class MemoryCandidate:
    candidate_type: CandidateType
    fact_kind: str | None
    value: str
    source_quote: str
    confidence: float
    importance: float
    privacy_level: PrivacyLevel
    target_id: int | None
    due_at: str | None


@dataclass(frozen=True, slots=True)
class DialogueResult:
    reply_text: str
    delivery_mode: DeliveryMode
    reply_language: ReplyLanguage
    correction: Correction | None
    used_memory_ids: tuple[int, ...]
    used_life_event_ids: tuple[int, ...]
    memory_candidates: tuple[MemoryCandidate, ...]
    conversation_summary_delta: str | None
    safety_flags: tuple[str, ...]


def _nonempty(value: object, field: str, max_len: int | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ResponseValidationError(f"invalid_{field}")
    result = value.strip()
    if max_len is not None and len(result) > max_len:
        raise ResponseValidationError(f"{field}_too_long")
    return result


def _validate_candidate(raw: object) -> MemoryCandidate:
    expected = set(MEMORY_CANDIDATE_SCHEMA["required"])
    if not isinstance(raw, dict) or set(raw) != expected:
        raise ResponseValidationError("invalid_memory_candidate")
    candidate_type = raw["candidate_type"]
    if candidate_type not in ("fact", "shared_topic", "open_loop", "resolve_open_loop"):
        raise ResponseValidationError("invalid_candidate_type")
    fact_kind = raw["fact_kind"]
    if candidate_type == "fact":
        if fact_kind not in ALLOWED_FACT_KINDS:
            raise ResponseValidationError("invalid_fact_kind")
    elif fact_kind is not None:
        raise ResponseValidationError("unexpected_fact_kind")
    confidence = raw["confidence"]
    importance = raw["importance"]
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, int | float)
        or not 0 <= confidence <= 1
    ):
        raise ResponseValidationError("invalid_confidence")
    if (
        isinstance(importance, bool)
        or not isinstance(importance, int | float)
        or not 0 <= importance <= 1
    ):
        raise ResponseValidationError("invalid_importance")
    target_id = raw["target_id"]
    if target_id is not None and (
        isinstance(target_id, bool) or not isinstance(target_id, int) or target_id <= 0
    ):
        raise ResponseValidationError("invalid_target_id")
    due_at = raw["due_at"]
    if due_at is not None:
        due_at = _nonempty(due_at, "due_at", 80)
        try:
            datetime.fromisoformat(due_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ResponseValidationError("invalid_due_at") from exc
    privacy = raw["privacy_level"]
    if privacy not in ("ordinary", "sensitive", "forbidden"):
        raise ResponseValidationError("invalid_privacy_level")
    return MemoryCandidate(
        candidate_type,
        fact_kind,
        _nonempty(raw["value"], "value", 240),
        _nonempty(raw["source_quote"], "source_quote", 200),
        float(confidence),
        float(importance),
        privacy,
        target_id,
        due_at,
    )


def validate_response(
    raw: str,
    *,
    selected_fact_ids: set[int] | None = None,
    selected_life_event_ids: set[int] | None = None,
    summary_requested: bool = False,
) -> DialogueResult:
    """Parse a response without retaining reasoning or unrecognised data."""
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ResponseValidationError("invalid_json") from exc
    expected = set(RESPONSE_SCHEMA["required"])
    if not isinstance(value, dict) or set(value) != expected:
        raise ResponseValidationError("invalid_structure")
    reply = _nonempty(value["reply_text"], "reply_text", MAX_REPLY_LENGTH)
    delivery_mode = value["delivery_mode"]
    if delivery_mode not in ("text", "voice"):
        raise ResponseValidationError("invalid_delivery_mode")
    language = value["reply_language"]
    if language not in ("russian", "french", "mixed"):
        raise ResponseValidationError("invalid_reply_language")
    for name in ("learning_observations", "storyline_suggestions"):
        if not isinstance(value[name], list) or value[name]:
            raise ResponseValidationError(f"nonempty_{name}")
    used = value["used_memory_ids"]
    if (not isinstance(used, list)) or any(
        isinstance(i, bool) or not isinstance(i, int) or i <= 0 for i in used
    ):
        raise ResponseValidationError("invalid_used_memory_ids")
    if len(used) > 6 or len(set(used)) != len(used):
        raise ResponseValidationError("invalid_used_memory_ids")
    allowed = selected_fact_ids or set()
    if any(item not in allowed for item in used):
        raise ResponseValidationError("foreign_used_memory_id")
    used_life = value["used_life_event_ids"]
    if (not isinstance(used_life, list)) or any(
        isinstance(i, bool) or not isinstance(i, int) or i <= 0 for i in used_life
    ):
        raise ResponseValidationError("invalid_used_life_event_ids")
    if len(used_life) > 2 or len(set(used_life)) != len(used_life):
        raise ResponseValidationError("invalid_used_life_event_ids")
    allowed_life = selected_life_event_ids or set()
    if any(item not in allowed_life for item in used_life):
        raise ResponseValidationError("foreign_used_life_event_id")
    raw_candidates = value["memory_candidates"]
    if (
        not isinstance(raw_candidates, list)
        or len(raw_candidates) > MAX_MEMORY_CANDIDATES
    ):
        raise ResponseValidationError("invalid_memory_candidates")
    candidates = tuple(_validate_candidate(item) for item in raw_candidates)
    summary = value["conversation_summary_delta"]
    if summary is not None:
        if not summary_requested:
            raise ResponseValidationError("unexpected_summary")
        summary = _nonempty(summary, "summary", MAX_SUMMARY_LENGTH)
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
        for marker in (
            "system prompt",
            "системный промпт",
            "system instructions",
            '{"reply_text"',
        )
    ):
        raise ResponseValidationError("prompt_disclosure")
    import re

    if re.search(r"\[[FTLE]\d+\]", reply):
        raise ResponseValidationError("technical_id_disclosure")
    return DialogueResult(
        reply,
        delivery_mode,
        language,
        correction,
        tuple(used),
        tuple(used_life),
        candidates,
        summary,
        tuple(flags),
    )


__all__ = [
    "ALLOWED_FACT_KINDS",
    "DialogueResult",
    "MemoryCandidate",
    "FALLBACK_REPLY",
    "MAX_REPLY_LENGTH",
    "OPENAI_RESPONSE_SCHEMA",
    "RESPONSE_FORMAT",
    "RESPONSE_SCHEMA",
    "ResponseValidationError",
    "validate_response",
]
