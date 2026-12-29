from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import tiktoken

MODELS_CREATED_TS = 1735689600


@dataclass(frozen=True)
class ModelPricing:
    model: str
    provider: str
    tier: str
    input_per_1m: float
    output_per_1m: float
    encoding: str


# USD per 1M input/output tokens.
PRICING_REGISTRY: dict[str, ModelPricing] = {
    "gpt-4o": ModelPricing("gpt-4o", "openai", "frontier", 2.50, 10.00, "o200k_base"),
    "gpt-4o-mini": ModelPricing("gpt-4o-mini", "openai", "fast", 0.15, 0.60, "o200k_base"),
    "claude-sonnet-5-6": ModelPricing(
        "claude-sonnet-5-6", "anthropic", "frontier", 2.00, 10.00, "cl100k_base"
    ),
    "claude-haiku-5-5": ModelPricing(
        "claude-haiku-5-5", "anthropic", "fast", 0.10, 0.50, "cl100k_base"
    ),
    "gemini-2.5-pro": ModelPricing(
        "gemini-2.5-pro", "google", "frontier", 1.25, 10.00, "cl100k_base"
    ),
    "gemini-2.5-flash": ModelPricing(
        "gemini-2.5-flash", "google", "fast", 0.30, 2.50, "cl100k_base"
    ),
    "sandbox-frontier": ModelPricing(
        "sandbox-frontier", "sandbox", "frontier", 2.50, 10.00, "o200k_base"
    ),
    "sandbox-fast": ModelPricing("sandbox-fast", "sandbox", "fast", 0.15, 0.60, "o200k_base"),
}

PROVIDER_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai",
}

DEFAULT_PRICING = PRICING_REGISTRY["gpt-4o"]


# Sorted longest-first so dated/versioned IDs (e.g. gpt-4o-mini-2024-07-18) match gpt-4o-mini.
_SORTED_REGISTRY_KEYS: tuple[str, ...] = tuple(
    sorted(PRICING_REGISTRY.keys(), key=len, reverse=True)
)


def match_registered_model(model: str) -> ModelPricing | None:
    if model in PRICING_REGISTRY:
        return PRICING_REGISTRY[model]
    lower = model.lower()
    for key in _SORTED_REGISTRY_KEYS:
        if lower == key or lower.startswith(f"{key}-") or lower.startswith(f"{key}@"):
            return PRICING_REGISTRY[key]
    return None


def infer_provider(model: str) -> str:
    pricing = match_registered_model(model)
    if pricing is not None:
        return pricing.provider
    lower = model.lower()
    if lower.startswith("claude"):
        return "anthropic"
    if lower.startswith("gemini"):
        return "google"
    if lower.startswith("sandbox"):
        return "sandbox"
    return "openai"


# Historical models retained strictly for classifying/pricing legacy RequestLog traces.
_LEGACY_PRICING: dict[str, ModelPricing] = {
    "claude-3-5-sonnet": ModelPricing(
        "claude-3-5-sonnet", "anthropic", "frontier", 3.00, 15.00, "cl100k_base"
    ),
    "claude-3-5-haiku": ModelPricing(
        "claude-3-5-haiku", "anthropic", "fast", 0.80, 4.00, "cl100k_base"
    ),
}
_SORTED_LEGACY_KEYS: tuple[str, ...] = tuple(
    sorted(_LEGACY_PRICING.keys(), key=len, reverse=True)
)


def get_model_pricing(model: str) -> ModelPricing:
    matched = match_registered_model(model)
    if matched is not None:
        return matched
    lower = model.lower()
    for key in _SORTED_LEGACY_KEYS:
        if lower == key or lower.startswith(f"{key}-") or lower.startswith(f"{key}@"):
            return _LEGACY_PRICING[key]
    provider = infer_provider(model)
    return ModelPricing(
        model=model,
        provider=provider,
        tier="frontier",
        input_per_1m=DEFAULT_PRICING.input_per_1m,
        output_per_1m=DEFAULT_PRICING.output_per_1m,
        encoding="cl100k_base",
    )


@lru_cache(maxsize=4)
def _load_encoding(name: str) -> tiktoken.Encoding | None:
    for candidate in (name, "o200k_base", "cl100k_base"):
        try:
            return tiktoken.get_encoding(candidate)
        except Exception:
            continue
    return None


def count_tokens(text: str, model: str | None = None) -> int:
    if not text:
        return 0
    enc_name = get_model_pricing(model).encoding if model else "o200k_base"
    encoder = _load_encoding(enc_name)
    if encoder is not None:
        return len(encoder.encode(text, disallowed_special=()))
    # Offline fallback when tiktoken BPE files cannot be downloaded.
    return max(1, len(text) // 4)


def count_messages_tokens(messages: Sequence[dict[str, Any]], model: str | None = None) -> int:
    total = 2
    for message in messages:
        total += 4
        role = message.get("role")
        if isinstance(role, str):
            total += count_tokens(role, model)
        content = message.get("content")
        if isinstance(content, str):
            total += count_tokens(content, model)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    text_val = part.get("text")
                    if isinstance(text_val, str):
                        total += count_tokens(text_val, model)
    return total


def calculate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pricing = get_model_pricing(model)
    return (
        (max(0, input_tokens) / 1_000_000) * pricing.input_per_1m
        + (max(0, output_tokens) / 1_000_000) * pricing.output_per_1m
    )


def calculate_costs(
    baseline_model: str,
    served_model: str,
    tokens_in_orig: int,
    tokens_in_sent: int,
    tokens_out: int,
) -> tuple[float, float]:
    """Return (cost_baseline_usd, cost_actual_usd)."""
    baseline = calculate_cost(baseline_model, tokens_in_orig, tokens_out)
    actual = calculate_cost(served_model, tokens_in_sent, tokens_out)
    return round(baseline, 8), round(actual, 8)


def list_models() -> list[dict[str, Any]]:
    return [
        {
            "id": spec.model,
            "object": "model",
            "created": MODELS_CREATED_TS,
            "owned_by": spec.provider,
        }
        for spec in PRICING_REGISTRY.values()
    ]
