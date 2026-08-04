"""Validated, immutable Kent canon loaded at application startup."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kent.ai.versions import CANON_VERSION

DEFAULT_CANON_PATH = Path(__file__).resolve().parents[3] / "config/kent_canon.yaml"


class CanonConfigurationError(ValueError):
    """Raised when the checked-in canon is incomplete or malformed."""


@dataclass(frozen=True, slots=True)
class KentCanon:
    version: str
    name: str
    age: int
    city: str
    country: str
    main_job: str
    side_job: str
    sister_name: str
    sister_relation: str
    interests: tuple[str, ...]
    default_length: str
    correction_limit: int
    primary_language: str
    assistant_style_forbidden: bool

    def compact(self) -> str:
        """Return only stable facts needed by the dialogue model."""
        interests = ", ".join(self.interests)
        return (
            f"Canon v{self.version}: {self.name}, {self.age}, {self.city}, "
            f"{self.country}; job: {self.main_job}; side job: {self.side_job}; "
            f"younger sister: {self.sister_name}; interests: {interests}."
        )


def _required(mapping: dict[str, Any], key: str, path: str) -> Any:
    value = mapping.get(key)
    if value is None or value == "":
        raise CanonConfigurationError(
            f"Kent canon missing required field: {path}.{key}"
        )
    return value


def load_canon(path: Path = DEFAULT_CANON_PATH) -> KentCanon:
    """Load and validate a canon file once during bootstrap."""
    try:
        # JSON is a strict YAML 1.2 subset, keeping this file dependency-free.
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise CanonConfigurationError("Kent canon root must be a mapping")
        identity = _required(raw, "identity", "canon")
        family = _required(raw, "family", "canon")
        dialogue = _required(raw, "dialogue", "canon")
        sister = _required(family, "sister", "family")
        interests = _required(raw, "interests", "canon")
        if not all(
            isinstance(value, dict) for value in (identity, family, dialogue, sister)
        ):
            raise CanonConfigurationError("Kent canon sections must be mappings")
        if (
            not isinstance(interests, list)
            or not interests
            or not all(isinstance(item, str) and item for item in interests)
        ):
            raise CanonConfigurationError(
                "Kent canon interests must be non-empty strings"
            )
        version = str(_required(raw, "version", "canon"))
        if version != CANON_VERSION:
            raise CanonConfigurationError(
                f"Kent canon version {version!r} does not match {CANON_VERSION!r}"
            )
        canon = KentCanon(
            version=version,
            name=str(_required(identity, "name", "identity")),
            age=int(_required(identity, "age", "identity")),
            city=str(_required(identity, "city", "identity")),
            country=str(_required(identity, "country", "identity")),
            main_job=str(_required(identity, "main_job", "identity")),
            side_job=str(_required(identity, "side_job", "identity")),
            sister_name=str(_required(sister, "name", "family.sister")),
            sister_relation=str(_required(sister, "relation", "family.sister")),
            interests=tuple(interests),
            default_length=str(_required(dialogue, "default_length", "dialogue")),
            correction_limit=int(_required(dialogue, "correction_limit", "dialogue")),
            primary_language=str(
                _required(dialogue, "primary_language_for_beginner", "dialogue")
            ),
            assistant_style_forbidden=bool(
                _required(dialogue, "assistant_style_forbidden", "dialogue")
            ),
        )
        if canon.age <= 0 or canon.correction_limit != 1:
            raise CanonConfigurationError("Kent canon age/correction limit is invalid")
        return canon
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
        if isinstance(exc, CanonConfigurationError):
            raise
        raise CanonConfigurationError(
            f"Cannot load Kent canon: {type(exc).__name__}"
        ) from exc


__all__ = ["CanonConfigurationError", "DEFAULT_CANON_PATH", "KentCanon", "load_canon"]
