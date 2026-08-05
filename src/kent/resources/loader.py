"""Access versioned dialogue prompt resources from source or installed wheels."""

from importlib.resources import files


def load_prompts() -> tuple[str, str]:
    resources = files("kent.resources")
    return (
        resources.joinpath("persona_core_v1.txt").read_text("utf-8"),
        resources.joinpath("dialogue_policy_v1.txt").read_text("utf-8"),
    )


__all__ = ["load_prompts"]


def load_life_resources() -> tuple[str, str, str, str]:
    resources = files("kent.resources")
    return (
        resources.joinpath("kent_schedule_templates_v1.yaml").read_text("utf-8"),
        resources.joinpath("kent_delay_rules_v1.yaml").read_text("utf-8"),
        resources.joinpath("kent_storyline_templates_v1.yaml").read_text("utf-8"),
        resources.joinpath("kent_life_policy_v1.txt").read_text("utf-8"),
    )
