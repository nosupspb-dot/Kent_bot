# ruff: noqa: E501
"""Typed loaders for Kent life resources."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from importlib.resources import files
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
    weekday_fixed_blocks: tuple[ScheduleBlockRule, ...]
    weekday_evening_start: str
    weekday_evenings: tuple[ActivityChoice, ...]
    weekday_bedtimes: tuple[str, ...]
    weekday_after_bedtime: ActivityChoice
    weekend_fixed_blocks: tuple[ScheduleBlockRule, ...]
    weekend_dynamic_slots: tuple[tuple[str, str], ...]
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
    summary_name: str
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


def _minutes(value: str) -> int:
    h, m = map(int, value.split(":"))
    return h * 60 + m


def _validate_timeline(blocks: tuple[ScheduleBlockRule, ...], name: str) -> None:
    if not blocks or blocks[0].start != "00:00" or blocks[-1].end != "00:00":
        raise LifeConfigurationError(f"{name} must cover full local day")
    previous = "00:00"
    for index, block in enumerate(blocks):
        if block.start != previous:
            raise LifeConfigurationError(f"{name} has a gap or overlap")
        if block.end != "00:00" and _minutes(block.end) <= _minutes(block.start):
            raise LifeConfigurationError(f"{name} block order is invalid")
        previous = block.end
        if index < len(blocks) - 1 and previous == "00:00":
            raise LifeConfigurationError(f"{name} ends before final block")


def _slot(value: Any, name: str) -> tuple[str, str]:
    row = _require_list(value, name)
    if len(row) != 2:
        raise LifeConfigurationError(f"{name} must contain start and end")
    start = _time(row[0], name)
    end = _time(row[1], name)
    if end == "00:00" or _minutes(end) <= _minutes(start):
        raise LifeConfigurationError(f"{name} slot order is invalid")
    return start, end


def load_schedule_rules() -> ScheduleRules:
    data = _require_mapping(
        _load_json_resource("kent_schedule_templates_v1.yaml"), "schedule"
    )
    timezone = str(data.get("timezone") or "")
    try:
        ZoneInfo(timezone)
    except ZoneInfoNotFoundError as exc:
        raise LifeConfigurationError("schedule timezone is invalid") from exc
    special = _require_mapping(data.get("special_dates"), "special_dates")
    for key, template in special.items():
        try:
            date.fromisoformat(str(key))
        except ValueError as exc:
            raise LifeConfigurationError("special date must be ISO date") from exc
        if template not in {"weekday", "weekend", "special"}:
            raise LifeConfigurationError("special date template is invalid")
    evening_slot = _require_mapping(
        data.get("weekday_evening_slot"), "weekday_evening_slot"
    )
    evening_start = _time(evening_slot.get("start"), "weekday_evening_slot.start")
    weekday_fixed = tuple(
        _block(v, "weekday_fixed_blocks")
        for v in _require_list(data.get("weekday_fixed_blocks"), "weekday_fixed_blocks")
    )
    bedtimes = tuple(
        _time(v, "weekday_bedtimes")
        for v in _require_list(data.get("weekday_bedtimes"), "weekday_bedtimes")
    )
    weekday_evenings = tuple(
        _choice(v, "weekday_evenings")
        for v in _require_list(data.get("weekday_evenings"), "weekday_evenings")
    )
    after_bed = _choice(data.get("weekday_after_bedtime"), "weekday_after_bedtime")
    for bedtime in bedtimes:
        _validate_timeline(
            weekday_fixed
            + (ScheduleBlockRule(evening_start, bedtime, weekday_evenings[0]),)
            + (ScheduleBlockRule(bedtime, "00:00", after_bed),),
            "weekday",
        )
    weekend_fixed = tuple(
        _block(v, "weekend_fixed_blocks")
        for v in _require_list(data.get("weekend_fixed_blocks"), "weekend_fixed_blocks")
    )
    dynamic_slots = tuple(
        _slot(v, "weekend_dynamic_slots")
        for v in _require_list(
            data.get("weekend_dynamic_slots"), "weekend_dynamic_slots"
        )
    )
    weekend_days = tuple(
        _choice(v, "weekend_days")
        for v in _require_list(data.get("weekend_days"), "weekend_days")
    )
    dynamic_blocks = tuple(
        ScheduleBlockRule(start, end, weekend_days[0]) for start, end in dynamic_slots
    )
    _validate_timeline(
        tuple(sorted(weekend_fixed + dynamic_blocks, key=lambda b: _minutes(b.start))),
        "weekend",
    )
    return ScheduleRules(
        timezone=timezone,
        weekday_fixed_blocks=weekday_fixed,
        weekday_evening_start=evening_start,
        weekday_evenings=weekday_evenings,
        weekday_bedtimes=bedtimes,
        weekday_after_bedtime=after_bed,
        weekend_fixed_blocks=weekend_fixed,
        weekend_dynamic_slots=dynamic_slots,
        weekend_days=weekend_days,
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
    prod_keys = set(prod)
    if prod_keys != ACTIVITIES:
        raise LifeConfigurationError("production delay activities are incomplete")
    fast_keys = set(fast)
    if fast_keys != AVAILABILITIES:
        raise LifeConfigurationError("fast_test availability rules are incomplete")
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
        summary_name = str(item.get("summary_name") or "").strip()
        if not summary_name:
            raise LifeConfigurationError(
                f"storylines.{key}.summary_name must not be empty"
            )
        steps = tuple(
            str(s).strip()
            for s in _require_list(item.get("steps"), f"storylines.{key}.steps")
        )
        if len(steps) < 2 or not all(steps) or len(set(steps)) != len(steps):
            raise LifeConfigurationError(
                f"storylines.{key}.steps must contain unique non-empty steps"
            )
        storylines[str(key)] = StorylineTemplate(
            _positive_int(item.get("priority"), f"storylines.{key}.priority"),
            summary_name,
            steps,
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
