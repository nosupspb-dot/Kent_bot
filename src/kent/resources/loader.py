"""Access versioned prompt and policy resources from source or installed wheels."""

from importlib.resources import files

from kent.resources.life import (
    load_delay_rules,
    load_life_policy,
    load_schedule_rules,
    load_storyline_rules,
)


def load_prompts() -> tuple[str, str]:
    resources = files("kent.resources")
    return (
        resources.joinpath("persona_core_v1.txt").read_text("utf-8"),
        resources.joinpath("dialogue_policy_v2.txt").read_text("utf-8"),
    )


def load_life_resources() -> tuple[str, str, str, str]:
    resources = files("kent.resources")
    return (
        resources.joinpath("kent_schedule_templates_v1.yaml").read_text("utf-8"),
        resources.joinpath("kent_delay_rules_v1.yaml").read_text("utf-8"),
        resources.joinpath("kent_storyline_templates_v1.yaml").read_text("utf-8"),
        resources.joinpath("kent_life_policy_v1.txt").read_text("utf-8"),
    )


def load_initiative_policy() -> str:
    return (
        files("kent.resources").joinpath("initiative_policy_v1.txt").read_text("utf-8")
    )


def load_voice_policy() -> str:
    return (
        files("kent.resources").joinpath("kent_voice_policy_v1.txt").read_text("utf-8")
    )


__all__ = [
    "load_delay_rules",
    "load_life_policy",
    "load_life_resources",
    "load_initiative_policy",
    "load_prompts",
    "load_voice_policy",
    "load_schedule_rules",
    "load_storyline_rules",
]
