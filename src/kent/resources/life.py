# ruff: noqa: E501
"""Typed loaders for Kent life resources."""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

ACTIVITIES = frozenset(
    {
        "sleeping",
        "morning_routine",
        "commuting",
        "working",
        "lunch",
        "free",
        "family",
        "friends",
        "cycling",
        "tennis",
        "chores",
        "watching_event",
        "relaxing",
    }
)
LOCATIONS = frozenset(
    {
        "home",
        "garage",
        "road",
        "café",
        "family_home",
        "friend_home",
        "tennis_court",
        "cycling_route",
        "restaurant",
    }
)
AVAILABILITIES = frozenset({"unavailable", "limited", "normal", "available"})
MOODS = frozenset({"calm", "focused", "tired", "good", "irritated", "relaxed"})


class LifeConfigurationError(ValueError):
    """Raised when a packaged life resource is malformed."""


@dataclass(frozen=True, slots=True)
class ActivityChoice:
    activity: str
    location: str
    availability: str
    mood: str
    energy: int


@dataclass(frozen=True, slots=True)
class ScheduleBlockRule:
    start: str
    end: str
    choice: ActivityChoice


@dataclass(frozen=True, slots=True)
class ScheduleRules:
    timezone: str
    weekday_blocks: tuple[ScheduleBlockRule, ...]
    weekday_evenings: tuple[ActivityChoice, ...]
    weekday_bedtimes: tuple[str, ...]
    weekend_blocks: tuple[ScheduleBlockRule, ...]
    weekend_days: tuple[ActivityChoice, ...]
    special_dates: dict[str, str]


@dataclass(frozen=True, slots=True)
class DelayRule:
    base: int
    jitter_min: int
    jitter_max: int


@dataclass(frozen=True, slots=True)
class DelayRules:
    max_delay_seconds: int
    production: dict[str, DelayRule]
    fast_test: dict[str, DelayRule]


@dataclass(frozen=True, slots=True)
class StorylineTemplate:
    priority: int
    steps: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class StorylineRules:
    cooldown_days: int
    step_hours: int
    storylines: dict[str, StorylineTemplate]


def _load_json_resource(name: str) -> Any:
    try:
        return json.loads(files("kent.resources").joinpath(name).read_text("utf-8"))
    except Exception as exc:
        raise LifeConfigurationError(f"Malformed life resource: {name}") from exc


def _require_mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        raise LifeConfigurationError(f"{name} must be a non-empty mapping")
    return value


def _require_list(value: Any, name: str) -> list[Any]:
    if not isinstance(value, list) or not value:
        raise LifeConfigurationError(f"{name} must be a non-empty list")
    return value


def _time(value: Any, name: str) -> str:
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        raise LifeConfigurationError(f"{name} must be HH:MM")
    h, m = value.split(":")
    if not (h.isdigit() and m.isdigit() and 0 <= int(h) <= 23 and 0 <= int(m) <= 59):
        raise LifeConfigurationError(f"{name} must be HH:MM")
    return value


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise LifeConfigurationError(f"{name} must be a positive integer")
    return int(value)


def _choice(values: Any, name: str) -> ActivityChoice:
    row = _require_list(values, name)
    if len(row) != 5:
        raise LifeConfigurationError(f"{name} must contain five fields")
    activity, location, availability, mood, energy = row
    if activity not in ACTIVITIES:
        raise LifeConfigurationError(f"{name} has unknown activity")
    if location not in LOCATIONS:
        raise LifeConfigurationError(f"{name} has unknown location")
    if availability not in AVAILABILITIES:
        raise LifeConfigurationError(f"{name} has unknown availability")
    if mood not in MOODS:
        raise LifeConfigurationError(f"{name} has unknown mood")
    if (
        isinstance(energy, bool)
        or not isinstance(energy, int)
        or not 0 <= energy <= 100
    ):
        raise LifeConfigurationError(f"{name} energy must be 0..100")
    return ActivityChoice(
        str(activity), str(location), str(availability), str(mood), energy
    )


def _block(values: Any, name: str) -> ScheduleBlockRule:
    row = _require_list(values, name)
    if len(row) != 7:
        raise LifeConfigurationError(f"{name} must contain seven fields")
    return ScheduleBlockRule(
        _time(row[0], name),
        _time(row[1], name),
        _choice([row[2], row[3], row[4], row[6], row[5]], name),
    )


def load_schedule_rules() -> ScheduleRules:
    data = _require_mapping(
        _load_json_resource("kent_schedule_templates_v1.yaml"), "schedule"
    )
    special = _require_mapping(data.get("special_dates"), "special_dates")
    return ScheduleRules(
        timezone=str(data.get("timezone") or "Europe/Paris"),
        weekday_blocks=tuple(
            _block(v, "weekday_blocks")
            for v in _require_list(data.get("weekday_blocks"), "weekday_blocks")
        ),
        weekday_evenings=tuple(
            _choice(v, "weekday_evenings")
            for v in _require_list(data.get("weekday_evenings"), "weekday_evenings")
        ),
        weekday_bedtimes=tuple(
            _time(v, "weekday_bedtimes")
            for v in _require_list(data.get("weekday_bedtimes"), "weekday_bedtimes")
        ),
        weekend_blocks=tuple(
            _block(v, "weekend_blocks")
            for v in _require_list(data.get("weekend_blocks"), "weekend_blocks")
        ),
        weekend_days=tuple(
            _choice(v, "weekend_days")
            for v in _require_list(data.get("weekend_days"), "weekend_days")
        ),
        special_dates={str(k): str(v) for k, v in special.items()},
    )


def _delay_rule(value: Any, name: str) -> DelayRule:
    data = _require_mapping(value, name)
    base = (
        _positive_int(data.get("base", 0) + 1, name) - 1
        if data.get("base") == 0
        else _positive_int(data.get("base"), name)
    )
    jitter_min = (
        _positive_int(data.get("jitter_min", 0) + 1, name) - 1
        if data.get("jitter_min") == 0
        else _positive_int(data.get("jitter_min"), name)
    )
    jitter_max = (
        _positive_int(data.get("jitter_max", 0) + 1, name) - 1
        if data.get("jitter_max") == 0
        else _positive_int(data.get("jitter_max"), name)
    )
    if jitter_max < jitter_min:
        raise LifeConfigurationError(f"{name} jitter_max must be >= jitter_min")
    return DelayRule(base, jitter_min, jitter_max)


def load_delay_rules() -> DelayRules:
    data = _require_mapping(_load_json_resource("kent_delay_rules_v1.yaml"), "delay")
    prod = _require_mapping(data.get("production"), "production")
    fast = _require_mapping(data.get("fast_test"), "fast_test")
    return DelayRules(
        max_delay_seconds=_positive_int(
            data.get("max_delay_seconds"), "max_delay_seconds"
        ),
        production={str(k): _delay_rule(v, f"production.{k}") for k, v in prod.items()},
        fast_test={str(k): _delay_rule(v, f"fast_test.{k}") for k, v in fast.items()},
    )


def load_storyline_rules() -> StorylineRules:
    data = _require_mapping(
        _load_json_resource("kent_storyline_templates_v1.yaml"), "storyline"
    )
    raw = _require_mapping(data.get("storylines"), "storylines")
    storylines: dict[str, StorylineTemplate] = {}
    for key, value in raw.items():
        item = _require_mapping(value, f"storylines.{key}")
        steps = tuple(
            str(s).strip()
            for s in _require_list(item.get("steps"), f"storylines.{key}.steps")
        )
        if not all(steps):
            raise LifeConfigurationError(f"storylines.{key}.steps must not be empty")
        storylines[str(key)] = StorylineTemplate(
            _positive_int(item.get("priority"), f"storylines.{key}.priority"), steps
        )
    return StorylineRules(
        _positive_int(data.get("cooldown_days"), "cooldown_days"),
        _positive_int(data.get("step_hours"), "step_hours"),
        storylines,
    )


def load_life_policy() -> str:
    text = (
        files("kent.resources")
        .joinpath("kent_life_policy_v1.txt")
        .read_text("utf-8")
        .strip()
    )
    if not text:
        raise LifeConfigurationError("kent_life_policy_v1.txt must not be empty")
    return text


__all__ = [
    "ActivityChoice",
    "DelayRule",
    "DelayRules",
    "LifeConfigurationError",
    "ScheduleBlockRule",
    "ScheduleRules",
    "StorylineRules",
    "StorylineTemplate",
    "load_delay_rules",
    "load_life_policy",
    "load_schedule_rules",
    "load_storyline_rules",
]
