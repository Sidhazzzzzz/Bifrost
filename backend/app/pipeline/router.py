import asyncio
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from app.pipeline.embedder import EMBEDDING_DIM
from app.pipeline.pricing import (
    PRICING_REGISTRY,
    get_model_pricing,
    infer_provider,
    match_registered_model,
)

FEATURE_VERSION = "v1"
STRUCTURAL_FEATURE_NAMES: tuple[str, ...] = (
    "norm_token_count",
    "has_code_block",
    "norm_question_count",
    "norm_constraint_count",
    "reasoning_keyword_density",
    "norm_turn_depth",
)
TOTAL_FEATURE_DIM = EMBEDDING_DIM + len(STRUCTURAL_FEATURE_NAMES)

DEFAULT_ROUTER_MODEL_PATH = Path(__file__).resolve().parent.parent / "ml" / "router.onnx"
DEFAULT_THRESHOLD = 0.50
ESCALATION_MARGIN = 0.08
DEFAULT_INTRA_OP_THREADS = 2

PROFILE_THRESHOLDS: dict[str, float] = {
    "eco": 0.72,
    "balanced": 0.50,
    "quality": 0.25,
    "aggressive": 0.80,
}

# Build (provider, tier) -> model mapping directly from PRICING_REGISTRY.
_PROVIDER_TIER_MODELS: dict[tuple[str, str], str] = {}
for _spec in PRICING_REGISTRY.values():
    _PROVIDER_TIER_MODELS.setdefault((_spec.provider, _spec.tier), _spec.model)

_WORD_RE = re.compile(r"[a-zA-Z0-9_]+")
_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```|```")
_CODE_HINT_RE = re.compile(
    r"\b(?:def\s+\w+\(|class\s+\w+[:(]|function\s+\w*\(|const\s+\w+\s*=|"
    r"SELECT\s+.+\s+FROM|Traceback\s+\(most recent call last\)|"
    r"import\s+[a-zA-Z_][\w.]*)\b"
)
_CONSTRAINT_RE = re.compile(
    r"\b(?:must|without|ensure|constraint|constraints|at least|at most|exactly|"
    r"strictly|edge case|edge cases|step[- ]by[- ]step|requirements?|invariants?|"
    r"trade[- ]?offs?|big[- ]?o|do not|cannot|never|only)\b",
    re.IGNORECASE,
)
_REASONING_KEYWORDS = frozenset(
    {
        "prove",
        "proof",
        "derive",
        "derivation",
        "theorem",
        "lemma",
        "induction",
        "complexity",
        "asymptotic",
        "amortized",
        "optimize",
        "optimization",
        "algorithm",
        "architecture",
        "distributed",
        "consensus",
        "sharding",
        "replication",
        "failover",
        "deadlock",
        "race",
        "concurrency",
        "memory",
        "leak",
        "vulnerability",
        "exploit",
        "threat",
        "audit",
        "security",
        "encryption",
        "cryptographic",
        "ssrf",
        "sqli",
        "xss",
        "debug",
        "diagnose",
        "regression",
        "compare",
        "evaluate",
        "analyze",
        "analyse",
        "design",
        "scalability",
        "latency",
        "throughput",
        "probability",
        "combinatorics",
        "integral",
        "derivative",
        "eigenvalue",
        "matrix",
        "differential",
        "recurrence",
        "dynamic",
        "graph",
        "shortest",
        "np",
        "reduction",
        "bottleneck",
        "idempotency",
        "consistency",
        "raft",
        "paxos",
        "quorum",
        "backpressure",
    }
)

logger = structlog.get_logger("bifrost.router")


@dataclass(frozen=True)
class RoutingDecision:
    tier: str  # "fast" | "frontier"
    model_served: str
    complexity_score: float | None
    escalated: bool
    reason: str


def get_profile_threshold(profile: str | None) -> float:
    key = (profile or "balanced").strip().lower()
    return PROFILE_THRESHOLDS.get(key, DEFAULT_THRESHOLD)


def _message_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        ]
        return "\n".join(p for p in parts if isinstance(p, str))
    return ""


TRIVIAL_PROMPT_MAX_CHARS = 24
TRIVIAL_PROMPT_MAX_WORDS = 3


def latest_user_text(messages: Sequence[dict[str, Any]]) -> str:
    """Return the latest user message text (falling back to last non-system message)."""
    for message in reversed(messages):
        if message.get("role") == "user":
            return _message_text(message).strip()
    for message in reversed(messages):
        if message.get("role") != "system":
            return _message_text(message).strip()
    return ""


def latest_user_query_text(messages: Sequence[dict[str, Any]]) -> str:
    """Format only the latest user turn to match train_router.py single-turn input."""
    text = latest_user_text(messages)
    return f"user: {text}" if text else ""


_TRIVIAL_PHRASES = frozenset(
    {
        "hi",
        "hii",
        "hiii",
        "hello",
        "hey",
        "heya",
        "yo",
        "sup",
        "thanks",
        "thank you",
        "thank u",
        "thx",
        "ty",
        "cheers",
        "ok",
        "okay",
        "k",
        "kk",
        "got it",
        "understood",
        "noted",
        "cool",
        "great",
        "nice",
        "awesome",
        "bye",
        "goodbye",
        "see ya",
        "see you",
        "later",
        "good morning",
        "good afternoon",
        "good evening",
        "good night",
    }
)


def is_trivial_prompt(messages: Sequence[dict[str, Any]] | None) -> bool:
    """Return True strictly for greetings and simple acknowledgments."""
    if not messages:
        return False
    text = latest_user_text(messages)
    if not text or len(text) > TRIVIAL_PROMPT_MAX_CHARS:
        return False
    normalized = " ".join(_WORD_RE.findall(text.lower()))
    return normalized in _TRIVIAL_PHRASES


def _clamp_prob(value: Any) -> float | None:
    """Convert raw probability to [0.0, 1.0], returning None for NaN/Inf/invalid values."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return max(0.0, min(1.0, num))


def _approx_token_count(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def extract_structural_features(
    messages: Sequence[dict[str, Any]],
    *,
    token_count: int | None = None,
) -> tuple[float, float, float, float, float, float]:
    """Return 6 normalized structural features matching train_router.py.

    Content features reflect the latest user turn so prior complex turns do not
    permanently lock follow-ups like 'thanks' or 'ok' onto the frontier tier.
    """
    non_system = [m for m in messages if m.get("role") != "system"]
    active_text = latest_user_text(messages)

    if token_count is None:
        from app.pipeline.pricing import count_messages_tokens

        try:
            active_msg = [{"role": "user", "content": active_text}] if active_text else []
            total_tokens = count_messages_tokens(active_msg) if active_msg else 0
        except Exception:
            total_tokens = _approx_token_count(active_text)
    else:
        total_tokens = max(0, token_count)

    norm_token_count = min(1.0, total_tokens / 1000.0)
    has_code_block = (
        1.0
        if (_FENCED_CODE_RE.search(active_text) or len(_CODE_HINT_RE.findall(active_text)) >= 2)
        else 0.0
    )
    norm_question_count = min(1.0, active_text.count("?") / 5.0)
    norm_constraint_count = min(1.0, len(_CONSTRAINT_RE.findall(active_text)) / 6.0)

    words = _WORD_RE.findall(active_text.lower())
    reasoning_hits = sum(1 for w in words if w in _REASONING_KEYWORDS)
    reasoning_density = (
        min(1.0, (reasoning_hits / len(words)) * 10.0) if words else 0.0
    )
    norm_turn_depth = min(1.0, len(non_system) / 10.0)

    return (
        float(norm_token_count),
        float(has_code_block),
        float(norm_question_count),
        float(norm_constraint_count),
        float(reasoning_density),
        float(norm_turn_depth),
    )


def build_feature_vector(
    embedding_vec: Any,
    messages: Sequence[dict[str, Any]],
    *,
    token_count: int | None = None,
) -> Any:
    """Concatenate 384-d normalized embedding and 6 structural features into float32[390]."""
    import numpy as np

    emb = np.asarray(embedding_vec, dtype=np.float32).reshape(-1)
    if emb.shape[0] != EMBEDDING_DIM:
        raise ValueError(f"Expected embedding dim {EMBEDDING_DIM}, got {emb.shape[0]}")
    struct = np.asarray(
        extract_structural_features(messages, token_count=token_count),
        dtype=np.float32,
    )
    return np.concatenate([emb, struct], axis=0).astype(np.float32, copy=False)


def resolve_tier_model(model_requested: str, tier: str) -> str:
    """Map a registered model (including dated prefixes) to its provider tier counterpart."""
    matched = match_registered_model(model_requested)
    if matched is None:
        return model_requested
    provider = infer_provider(matched.model)
    return _PROVIDER_TIER_MODELS.get((provider, tier), model_requested)


def decide_route(
    *,
    model_requested: str,
    profile: str | None,
    complexity_score: float | None,
    tools: Any = None,
    route_mode: str | None = None,
    messages: Sequence[dict[str, Any]] | None = None,
) -> RoutingDecision:
    """Pure routing policy applying pinned override, tools guard, and confidence band."""
    pinned = (route_mode or "").strip().lower() == "pinned"
    matched = match_registered_model(model_requested)
    pricing = get_model_pricing(model_requested)
    is_registered_fast = matched is not None and matched.tier == "fast"
    score = _clamp_prob(complexity_score) if complexity_score is not None else None

    if pinned:
        return RoutingDecision(
            tier=pricing.tier,
            model_served=model_requested,
            complexity_score=score,
            escalated=False,
            reason="route_pinned",
        )

    if tools:
        frontier_model = resolve_tier_model(model_requested, "frontier")
        return RoutingDecision(
            tier="frontier",
            model_served=frontier_model,
            complexity_score=score,
            escalated=True,
            reason="tools_present",
        )

    if is_registered_fast:
        return RoutingDecision(
            tier="fast",
            model_served=model_requested,
            complexity_score=score,
            escalated=False,
            reason="fast_model_requested",
        )

    if is_trivial_prompt(messages):
        return RoutingDecision(
            tier="fast",
            model_served=resolve_tier_model(model_requested, "fast"),
            complexity_score=score,
            escalated=False,
            reason="trivial_prompt",
        )

    if score is None:
        return RoutingDecision(
            tier="frontier",
            model_served=model_requested,
            complexity_score=None,
            escalated=False,
            reason="router_unavailable",
        )

    threshold = get_profile_threshold(profile)

    if score >= threshold:
        return RoutingDecision(
            tier="frontier",
            model_served=model_requested,
            complexity_score=score,
            escalated=False,
            reason="above_threshold",
        )

    if (threshold - ESCALATION_MARGIN) <= score < threshold:
        return RoutingDecision(
            tier="frontier",
            model_served=model_requested,
            complexity_score=score,
            escalated=True,
            reason="low_confidence_escalation",
        )

    return RoutingDecision(
        tier="fast",
        model_served=resolve_tier_model(model_requested, "fast"),
        complexity_score=score,
        escalated=False,
        reason="below_threshold",
    )


def _load_onnx_session(model_path: Path, threads: int) -> Any:
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, threads)
    opts.inter_op_num_threads = 1
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(
        str(model_path),
        sess_options=opts,
        providers=["CPUExecutionProvider"],
    )


def _extract_positive_prob(outputs: Sequence[Any]) -> float | None:
    if len(outputs) >= 2:
        probs = outputs[1]
        if isinstance(probs, list) and probs and isinstance(probs[0], dict):
            return _clamp_prob(probs[0].get(1, probs[0].get("1", 0.0)))
        row = probs[0]
        if len(row) >= 2:
            return _clamp_prob(row[1])
        return _clamp_prob(row[0])
    return _clamp_prob(outputs[0][0])


class ComplexityRouter:
    """Singleton ONNX complexity router running CPU inference via asyncio.to_thread."""

    def __init__(
        self,
        session: Any | None = None,
        *,
        model_path: Path = DEFAULT_ROUTER_MODEL_PATH,
    ) -> None:
        self._session = session
        self._model_path = Path(model_path)
        self._input_name = session.get_inputs()[0].name if session is not None else "features"

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    @classmethod
    async def create(
        cls,
        model_path: Path | str = DEFAULT_ROUTER_MODEL_PATH,
        *,
        threads: int = DEFAULT_INTRA_OP_THREADS,
    ) -> "ComplexityRouter":
        path = Path(model_path)
        if not path.is_file():
            logger.warning("router_model_missing", path=str(path))
            return cls(session=None, model_path=path)
        session = await asyncio.to_thread(_load_onnx_session, path, threads)
        logger.info("router_loaded", path=str(path), feature_version=FEATURE_VERSION)
        return cls(session=session, model_path=path)

    def needs_embedding(
        self,
        *,
        model_requested: str,
        tools: Any = None,
        route_mode: str | None = None,
        messages: Sequence[dict[str, Any]] | None = None,
    ) -> bool:
        if self._session is None:
            return False
        if (route_mode or "").strip().lower() == "pinned":
            return False
        if tools:
            return False
        matched = match_registered_model(model_requested)
        if matched is not None and matched.tier == "fast":
            return False
        if is_trivial_prompt(messages):
            return False
        return True

    def score_sync(
        self,
        embedding_vec: Any,
        messages: Sequence[dict[str, Any]],
        *,
        token_count: int | None = None,
    ) -> float | None:
        if self._session is None or embedding_vec is None:
            return None
        import numpy as np

        try:
            emb = np.asarray(embedding_vec, dtype=np.float32).reshape(-1)
            if emb.shape[0] != EMBEDDING_DIM or not bool(np.isfinite(emb).all()):
                logger.warning("router_invalid_embedding", shape=emb.shape)
                return None
            features = build_feature_vector(
                emb, messages, token_count=token_count
            ).reshape(1, TOTAL_FEATURE_DIM)
            if not bool(np.isfinite(features).all()):
                logger.warning("router_non_finite_features")
                return None
            features = np.ascontiguousarray(features, dtype=np.float32)
            outputs = self._session.run(None, {self._input_name: features})
            return _extract_positive_prob(outputs)
        except Exception as exc:
            logger.warning("router_inference_failed", error=str(exc))
            return None

    async def route(
        self,
        embedding_vec: Any,
        messages: Sequence[dict[str, Any]],
        *,
        model_requested: str,
        profile: str | None = "balanced",
        tools: Any = None,
        route_mode: str | None = None,
        token_count: int | None = None,
    ) -> RoutingDecision:
        score: float | None = None
        if self.needs_embedding(
            model_requested=model_requested,
            tools=tools,
            route_mode=route_mode,
            messages=messages,
        ):
            try:
                score = await asyncio.to_thread(
                    self.score_sync,
                    embedding_vec,
                    messages,
                    token_count=token_count,
                )
            except Exception as exc:
                logger.warning("router_dispatch_failed", error=str(exc))
                score = None
        return decide_route(
            model_requested=model_requested,
            profile=profile,
            complexity_score=score,
            tools=tools,
            route_mode=route_mode,
            messages=messages,
        )
