"""Access versioned dialogue prompt resources from source or installed wheels."""

from importlib.resources import files


def load_prompts() -> tuple[str, str]:
    resources = files("kent.resources")
    return (
        resources.joinpath("persona_core_v1.txt").read_text("utf-8"),
        resources.joinpath("dialogue_policy_v1.txt").read_text("utf-8"),
    )


__all__ = ["load_prompts"]
