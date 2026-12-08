"""List prices of the models the site can call, in USD per million tokens (input, output), and what a call cost.

Groq: console.groq.com/docs/models (on-demand, checked 8 Dec 2026). Anthropic: platform.claude.com/docs/en/about-claude/
pricing (Haiku 5.5 for prompts up to 100k tokens; ours are a few thousand). On Groq's free tier nothing is billed: the
same calls are priced at list price so "cost per trip" means what the traffic would cost on a paid plan.
"""

from __future__ import annotations

from typing import Any

PRICES: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-120b": (0.33, 0.71),
    "openai/gpt-oss-20b": (0.17, 0.36),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
}


def provider_of(model: str | None) -> str | None:
    if not model:
        return None
    return "anthropic" if model.startswith("claude") else "groq"


def usd_of(call: dict[str, Any]) -> float:
    """List-price USD of one logged call (0 for a model without a published price, e.g. a preview model)."""
    price = PRICES.get(call.get("model") or "")
    if not price:
        return 0.0
    return ((call.get("input_tokens") or 0) * price[0] + (call.get("output_tokens") or 0) * price[1]) / 1_000_000
