"""Validated, immutable Kent canon loaded from packaged resources."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

from kent.ai.versions import CANON_VERSION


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
        interests = ", ".join(self.interests)
        return (
            f"Canon v{self.version}: {self.name}, {self.age}, {self.city}, "
            f"{self.country}; job: {self.main_job}; side job: {self.side_job}; "
            f"younger sister: {self.sister_name}; interests: {interests}."
        )


def _mapping(value: object, path: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise CanonConfigurationError(f"Kent canon section must be a mapping: {path}")
    return value


def _required(mapping: Mapping[str, Any], key: str, path: str) -> Any:
    value = mapping.get(key)
    if value is None or value == "":
        raise CanonConfigurationError(
            f"Kent canon missing required field: {path}.{key}"
        )
    return value


def _string(mapping: Mapping[str, Any], key: str, path: str) -> str:
    value = _required(mapping, key, path)
    if not isinstance(value, str) or not value.strip():
        raise CanonConfigurationError(
            f"Kent canon field must be a string: {path}.{key}"
        )
    return value


def load_canon(path: Path | None = None) -> KentCanon:
    """Load canon from a test path or the installed package, with safe errors."""
    try:
        text = (
            path.read_text(encoding="utf-8")
            if path is not None
            else files("kent.resources").joinpath("kent_canon.yaml").read_text("utf-8")
        )
        root = _mapping(json.loads(text), "canon")
        identity = _mapping(_required(root, "identity", "canon"), "identity")
        family = _mapping(_required(root, "family", "canon"), "family")
        sister = _mapping(_required(family, "sister", "family"), "family.sister")
        dialogue = _mapping(_required(root, "dialogue", "canon"), "dialogue")
        age = _required(identity, "age", "identity")
        correction_limit = _required(dialogue, "correction_limit", "dialogue")
        forbidden = _required(dialogue, "assistant_style_forbidden", "dialogue")
        interests = _required(root, "interests", "canon")
        if isinstance(age, bool) or not isinstance(age, int) or age <= 0:
            raise CanonConfigurationError("Kent canon age must be a positive integer")
        if (
            isinstance(correction_limit, bool)
            or not isinstance(correction_limit, int)
            or correction_limit != 1
        ):
            raise CanonConfigurationError("Kent canon correction_limit must equal 1")
        if not isinstance(forbidden, bool):
            raise CanonConfigurationError(
                "Kent canon assistant_style_forbidden must be boolean"
            )
        if (
            not isinstance(interests, list)
            or not interests
            or not all(isinstance(item, str) and item.strip() for item in interests)
        ):
            raise CanonConfigurationError(
                "Kent canon interests must be non-empty strings"
            )
        version = _string(root, "version", "canon")
        if version != CANON_VERSION:
            raise CanonConfigurationError("Kent canon version does not match runtime")
        return KentCanon(
            version=version,
            name=_string(identity, "name", "identity"),
            age=age,
            city=_string(identity, "city", "identity"),
            country=_string(identity, "country", "identity"),
            main_job=_string(identity, "main_job", "identity"),
            side_job=_string(identity, "side_job", "identity"),
            sister_name=_string(sister, "name", "family.sister"),
            sister_relation=_string(sister, "relation", "family.sister"),
            interests=tuple(interests),
            default_length=_string(dialogue, "default_length", "dialogue"),
            correction_limit=correction_limit,
            primary_language=_string(
                dialogue, "primary_language_for_beginner", "dialogue"
            ),
            assistant_style_forbidden=forbidden,
        )
    except CanonConfigurationError:
        raise
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise CanonConfigurationError(
            f"Cannot load Kent canon: {type(exc).__name__}"
        ) from exc


__all__ = ["CanonConfigurationError", "KentCanon", "load_canon"]
