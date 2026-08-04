"""Versioned pricing registry loaded from installed package resources."""

import json
from decimal import Decimal
from importlib.resources import files
from pathlib import Path


def estimate_cost(
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    path: Path | None = None,
) -> str | None:
    text = (
        path.read_text(encoding="utf-8")
        if path is not None
        else files("kent.resources").joinpath("openai_pricing.yaml").read_text("utf-8")
    )
    raw = json.loads(text)
    prices = raw.get("models", {}).get(model) if isinstance(raw, dict) else None
    if not isinstance(prices, dict) or input_tokens is None or output_tokens is None:
        return None
    total = (
        Decimal(input_tokens) * Decimal(str(prices["input_per_million"]))
        + Decimal(output_tokens) * Decimal(str(prices["output_per_million"]))
    ) / Decimal(1_000_000)
    return format(total, "f")


__all__ = ["estimate_cost"]
