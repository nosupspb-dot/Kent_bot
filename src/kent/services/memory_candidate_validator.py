# ruff: noqa: E501
"""Local privacy gate for model-proposed memory candidates."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from kent.ai.response import ALLOWED_FACT_KINDS, MemoryCandidate

CANDIDATE_TYPES = frozenset({"fact", "shared_topic", "open_loop", "resolve_open_loop"})
SINGLE_FACT_KINDS = frozenset(
    {
        "preferred_name",
        "language_goal",
        "relocation_plan",
        "work",
        "communication_preference",
    }
)


class RejectionReason(StrEnum):
    LOW_CONFIDENCE = "low_confidence"
    LOW_IMPORTANCE = "low_importance"
    INVALID_KIND = "invalid_kind"
    INVALID_SOURCE_QUOTE = "invalid_source_quote"
    SENSITIVE = "sensitive"
    FORBIDDEN = "forbidden"
    DUPLICATE = "duplicate"
    CONFLICT_WITHOUT_TARGET = "conflict_without_target"
    FOREIGN_TARGET = "foreign_target"
    INVALID_TARGET = "invalid_target"
    INVALID_DUE_AT = "invalid_due_at"


@dataclass(frozen=True, slots=True)
class SafeMemoryCandidate:
    candidate_type: str
    fact_kind: str | None
    value: str
    normalized_value: str
    source_message_id: int | None
    source_quote: str
    confidence: float
    importance: float
    target_id: int | None
    due_at: str | None


@dataclass(frozen=True, slots=True)
class ValidationResult:
    accepted: tuple[SafeMemoryCandidate, ...]
    rejected: tuple[RejectionReason, ...]


class MemoryPrivacyPolicy:
    _forbidden_patterns = (
        re.compile(r"\b\d{13,19}\b"),
        re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b", re.I),
        re.compile(r"\+?\d[\d\s().-]{7,}\d"),
        re.compile(
            r"\b(?:address|адрес).{0,80}\d+|\b(?:улица|проспект|street|avenue|road|boulevard).{0,80}\d+|\b\d+\s+(?:downing street|street|avenue|road|boulevard)\b",
            re.I,
        ),
        re.compile(
            r"\b(?:паспорт|passport|снилс|snils|инн|inn|ssn).{0,30}[A-ZА-Я0-9 -]{4,}\b",
            re.I,
        ),
        re.compile(
            r"\b(?:api[_-]?key|token|password|пароль|secret|credential|credentials|ключ|токен|sk-[A-Za-z0-9])\b",
            re.I,
        ),
        re.compile(
            r"\b(?:passport|паспорт|snils|снилс|inn|инн|ssn|iban|swift)\b", re.I
        ),
        re.compile(r"\b\d{2,3}\.\d{3,},\s*\d{2,3}\.\d{3,}\b"),
    )
    _sensitive_words = re.compile(
        r"(мигрень|астма|аллерги|диагноз|болезн|симптом|лекарств|препарат|врач|операци|медицин|суматриптан|migraine|asthma|allergy|diagnosis|disease|medication|prescription|surgery|religion|religious|религи|politic|политич|судим|судеб|criminal|court|долг|доход|зарплат|ипотек|financial|debt|income|интим|intimate)",
        re.I,
    )

    def __init__(self, max_value_length: int) -> None:
        self._max_value_length = max_value_length

    def reject_reason(
        self, candidate: MemoryCandidate, user_buffer: str
    ) -> RejectionReason | None:
        if candidate.privacy_level == "forbidden":
            return RejectionReason.FORBIDDEN
        if candidate.privacy_level == "sensitive":
            return RejectionReason.SENSITIVE
        if (
            len(candidate.value) > self._max_value_length
            or len(candidate.source_quote) > 200
        ):
            return RejectionReason.FORBIDDEN
        haystack = f"{candidate.value}\n{candidate.source_quote}"
        if any(pattern.search(haystack) for pattern in self._forbidden_patterns):
            return RejectionReason.FORBIDDEN
        if self._sensitive_words.search(haystack):
            return RejectionReason.SENSITIVE
        if candidate.source_quote not in user_buffer:
            return RejectionReason.INVALID_SOURCE_QUOTE
        return None

    def reject_derived_text(self, text: str) -> RejectionReason | None:
        if len(text) > self._max_value_length * 8:
            return RejectionReason.FORBIDDEN
        haystack = text
        if any(pattern.search(haystack) for pattern in self._forbidden_patterns):
            return RejectionReason.FORBIDDEN
        if self._sensitive_words.search(haystack):
            return RejectionReason.SENSITIVE
        return None


def normalize_memory_value(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    text = re.sub(r"[^\w\s-]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


class MemoryCandidateValidator:
    def __init__(
        self,
        *,
        min_confidence: float = 0.75,
        min_importance: float = 0.45,
        supersede_min_confidence: float = 0.9,
        max_value_length: int = 240,
        max_candidates: int = 5,
    ) -> None:
        self._min_confidence = min_confidence
        self._min_importance = min_importance
        self._supersede_min_confidence = supersede_min_confidence
        self._max_candidates = max_candidates
        self._privacy = MemoryPrivacyPolicy(max_value_length)

    def validate(
        self,
        connection: sqlite3.Connection,
        *,
        user_id: int,
        buffer_id: int,
        candidates: tuple[MemoryCandidate, ...],
    ) -> ValidationResult:
        current = connection.execute(
            """SELECT m.id, m.text FROM conversation_buffer_messages cbm JOIN messages m ON m.id=cbm.message_id WHERE cbm.buffer_id=? AND m.user_id=? AND m.direction='inbound' ORDER BY m.id""",
            (buffer_id, user_id),
        ).fetchall()
        message_texts = tuple(
            (int(r[0]), str(r[1])) for r in current if r[1] is not None
        )
        buffer_text = "\n".join(text for _, text in message_texts)
        accepted: list[SafeMemoryCandidate] = []
        rejected: list[RejectionReason] = []
        for candidate in candidates[: self._max_candidates]:
            source_message_id = next(
                (mid for mid, text in message_texts if candidate.source_quote in text),
                None,
            )
            reason = self._validate_one(
                connection, user_id, candidate, buffer_text, source_message_id
            )
            if reason is not None:
                rejected.append(reason)
                continue
            source_message_id = next(
                (int(r[0]) for r in current if candidate.source_quote in str(r[1])),
                None,
            )
            accepted.append(
                SafeMemoryCandidate(
                    candidate.candidate_type,
                    candidate.fact_kind,
                    candidate.value.strip(),
                    normalize_memory_value(candidate.value),
                    source_message_id,
                    candidate.source_quote,
                    candidate.confidence,
                    candidate.importance,
                    candidate.target_id,
                    candidate.due_at,
                )
            )
        return ValidationResult(tuple(accepted), tuple(rejected))

    def _validate_one(
        self,
        connection: sqlite3.Connection,
        user_id: int,
        candidate: MemoryCandidate,
        buffer_text: str,
        source_message_id: int | None,
    ) -> RejectionReason | None:
        if candidate.candidate_type not in CANDIDATE_TYPES:
            return RejectionReason.INVALID_KIND
        if (
            candidate.candidate_type == "fact"
            and candidate.fact_kind not in ALLOWED_FACT_KINDS
        ):
            return RejectionReason.INVALID_KIND
        if candidate.candidate_type != "fact" and candidate.fact_kind is not None:
            return RejectionReason.INVALID_KIND
        if candidate.confidence < self._min_confidence:
            return RejectionReason.LOW_CONFIDENCE
        if candidate.importance < self._min_importance:
            return RejectionReason.LOW_IMPORTANCE
        if candidate.due_at is not None and candidate.candidate_type != "open_loop":
            return RejectionReason.INVALID_DUE_AT
        if candidate.due_at is not None:
            try:
                datetime.fromisoformat(candidate.due_at.replace("Z", "+00:00"))
            except ValueError:
                return RejectionReason.INVALID_DUE_AT
        privacy_reason = self._privacy.reject_reason(candidate, buffer_text)
        if privacy_reason is not None:
            return privacy_reason
        if source_message_id is None:
            return RejectionReason.INVALID_SOURCE_QUOTE
        if candidate.candidate_type == "resolve_open_loop":
            if candidate.target_id is None:
                return RejectionReason.INVALID_TARGET
            row = connection.execute(
                "SELECT user_id FROM open_loops WHERE id=? AND status='open'",
                (candidate.target_id,),
            ).fetchone()
            if row is None:
                return RejectionReason.INVALID_TARGET
            return None if int(row[0]) == user_id else RejectionReason.FOREIGN_TARGET
        if (
            candidate.candidate_type in {"shared_topic", "open_loop"}
            and candidate.target_id is not None
        ):
            return RejectionReason.INVALID_TARGET
        if candidate.candidate_type != "fact":
            return None
        normalized = normalize_memory_value(candidate.value)
        if not normalized:
            return RejectionReason.INVALID_KIND
        if candidate.target_id is not None:
            if candidate.fact_kind not in SINGLE_FACT_KINDS:
                return RejectionReason.INVALID_TARGET
            target = connection.execute(
                "SELECT user_id, kind, status FROM user_facts WHERE id=?",
                (candidate.target_id,),
            ).fetchone()
            if target is None:
                return RejectionReason.INVALID_TARGET
            if int(target[0]) != user_id:
                return RejectionReason.FOREIGN_TARGET
            if str(target[2]) != "active" or str(target[1]) != candidate.fact_kind:
                return RejectionReason.INVALID_TARGET
            if candidate.confidence < self._supersede_min_confidence:
                return RejectionReason.LOW_CONFIDENCE
        dup = connection.execute(
            "SELECT id FROM user_facts WHERE user_id=? AND kind=? AND normalized_value=? AND status='active'",
            (user_id, candidate.fact_kind, normalized),
        ).fetchone()
        if dup is not None:
            return None
        if candidate.fact_kind in SINGLE_FACT_KINDS:
            existing = connection.execute(
                "SELECT id FROM user_facts WHERE user_id=? AND kind=? AND status='active' LIMIT 1",
                (user_id, candidate.fact_kind),
            ).fetchone()
            if existing is not None:
                if candidate.target_id is None:
                    return RejectionReason.CONFLICT_WITHOUT_TARGET
                target = connection.execute(
                    "SELECT user_id, kind, status FROM user_facts WHERE id=?",
                    (candidate.target_id,),
                ).fetchone()
                if (
                    target is None
                    or str(target[2]) != "active"
                    or str(target[1]) != candidate.fact_kind
                ):
                    return RejectionReason.INVALID_TARGET
                if int(target[0]) != user_id:
                    return RejectionReason.FOREIGN_TARGET
                if candidate.confidence < self._supersede_min_confidence:
                    return RejectionReason.LOW_CONFIDENCE
        return None
