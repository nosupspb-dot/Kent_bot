"""Versioned pricing registry; unknown models intentionally have no estimate."""

import json
from decimal import Decimal
from pathlib import Path

DEFAULT_PRICING_PATH = (
    Path(__file__).resolve().parents[3] / "config/openai_pricing.yaml"
)


def estimate_cost(
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    path: Path = DEFAULT_PRICING_PATH,
) -> str | None:
    raw = json.loads(path.read_text(encoding="utf-8"))
    prices = raw.get("models", {}).get(model) if isinstance(raw, dict) else None
    if not isinstance(prices, dict) or input_tokens is None or output_tokens is None:
        return None
    total = (
        Decimal(input_tokens) * Decimal(str(prices["input_per_million"]))
        + Decimal(output_tokens) * Decimal(str(prices["output_per_million"]))
    ) / Decimal(1_000_000)
    return format(total, "f")


__all__ = ["estimate_cost"]
