import json
import os
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from httpx import ASGITransport
from sqlalchemy import select

from app.config import Settings
from app.db.models import RequestLog
from app.main import create_app
from app.pipeline.cache import SemanticCache
from app.pipeline.embedder import EMBEDDING_DIM, EmbeddingEngine
from app.pipeline.pricing import calculate_costs
from app.pipeline.router import (
    DEFAULT_ROUTER_MODEL_PATH,
    ESCALATION_MARGIN,
    PROFILE_THRESHOLDS,
    TOTAL_FEATURE_DIM,
    ComplexityRouter,
    build_feature_vector,
    decide_route,
    extract_structural_features,
    resolve_tier_model,
)

SIMPLE_PROMPT = [{"role": "user", "content": "What is the capital of France?"}]
COMPLEX_PROMPT = [
    {
        "role": "user",
        "content": (
            "Design a multi-region distributed rate limiter handling 2M req/s with "
            "Raft consensus and prove the consistency trade-offs under network partitions.\n"
            "```python\nasync def check(key):\n    return await redis.eval(SCRIPT, 1, key)\n```"
        ),
    }
]


class _FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def mget(self, keys: list[str]) -> list[str | None]:
        return [self.kv.get(k) for k in keys]

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.kv[key] = value
        return True

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        return len(mapping)

    async def zremrangebyrank(self, key: str, start: int, end: int) -> int:
        return 0

    async def zrevrange(self, key: str, start: int, end: int) -> list[str]:
        return []

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    async def eval(self, *args: Any, **kwargs: Any) -> int:
        return 1

    async def aclose(self) -> None:
        return None


class _StubRouter:
    def __init__(self, score: float) -> None:
        self._score = score
        self.is_loaded = True

    def needs_embedding(
        self,
        *,
        model_requested: str,
        tools: Any = None,
        route_mode: str | None = None,
        messages: Any = None,
    ) -> bool:
        return not tools and (route_mode or "").lower() != "pinned"

    async def route(
        self,
        embedding_vec: Any,
        messages: Any,
        *,
        model_requested: str,
        profile: str | None = "balanced",
        tools: Any = None,
        route_mode: str | None = None,
        token_count: int | None = None,
    ) -> Any:
        return decide_route(
            model_requested=model_requested,
            profile=profile,
            complexity_score=self._score,
            tools=tools,
            route_mode=route_mode,
        )


def test_structural_features_and_vector_bounds() -> None:
    feats = extract_structural_features(COMPLEX_PROMPT)
    assert len(feats) == 6
    assert all(0.0 <= v <= 1.0 for v in feats)
    assert feats[1] == 1.0  # has_code_block
    assert feats[4] > 0.0  # reasoning_keyword_density

    simple_feats = extract_structural_features(SIMPLE_PROMPT)
    assert simple_feats[1] == 0.0
    assert simple_feats[4] == 0.0

    emb = np.ones(EMBEDDING_DIM, dtype=np.float32)
    vec = build_feature_vector(emb, COMPLEX_PROMPT)
    assert vec.shape == (TOTAL_FEATURE_DIM,)
    assert vec.dtype == np.float32


def test_model_tier_mapping() -> None:
    assert resolve_tier_model("gpt-4o", "fast") == "gpt-4o-mini"
    assert resolve_tier_model("gpt-4o-2024-11-20", "fast") == "gpt-4o-mini"
    assert resolve_tier_model("claude-sonnet-5-6", "fast") == "claude-haiku-5-5"
    assert resolve_tier_model("gemini-2.5-pro", "fast") == "gemini-2.5-flash"
    assert resolve_tier_model("sandbox-frontier", "fast") == "sandbox-fast"
    assert resolve_tier_model("custom-local-model", "fast") == "custom-local-model"

    dated_fast = decide_route(
        model_requested="gpt-4o-mini-2024-07-18",
        profile="quality",
        complexity_score=0.95,
    )
    assert dated_fast.tier == "fast"
    assert dated_fast.model_served == "gpt-4o-mini-2024-07-18"
    assert dated_fast.reason == "fast_model_requested"


def test_profile_thresholds_and_escalation_band() -> None:
    # Mid score 0.45: eco (0.72) -> fast; quality (0.25) -> frontier.
    eco = decide_route(
        model_requested="gpt-4o",
        profile="eco",
        complexity_score=0.45,
    )
    assert eco.tier == "fast"
    assert eco.model_served == "gpt-4o-mini"
    assert eco.escalated is False

    quality = decide_route(
        model_requested="gpt-4o",
        profile="quality",
        complexity_score=0.45,
    )
    assert quality.tier == "frontier"
    assert quality.model_served == "gpt-4o"
    assert quality.escalated is False

    # Uncertain band for balanced (0.42 <= score < 0.50) escalates to frontier.
    borderline = decide_route(
        model_requested="gpt-4o",
        profile="balanced",
        complexity_score=PROFILE_THRESHOLDS["balanced"] - (ESCALATION_MARGIN / 2),
    )
    assert borderline.tier == "frontier"
    assert borderline.model_served == "gpt-4o"
    assert borderline.escalated is True
    assert borderline.reason == "low_confidence_escalation"


def test_pinned_and_tools_and_fast_model_overrides() -> None:
    pinned = decide_route(
        model_requested="gpt-4o",
        profile="aggressive",
        complexity_score=0.05,
        route_mode="pinned",
    )
    assert pinned.model_served == "gpt-4o"
    assert pinned.escalated is False
    assert pinned.reason == "route_pinned"

    with_tools = decide_route(
        model_requested="gpt-4o",
        profile="eco",
        complexity_score=0.05,
        tools=[{"type": "function", "function": {"name": "search"}}],
    )
    assert with_tools.tier == "frontier"
    assert with_tools.model_served == "gpt-4o"
    assert with_tools.escalated is True
    assert with_tools.reason == "tools_present"

    fast_direct = decide_route(
        model_requested="gpt-4o-mini",
        profile="quality",
        complexity_score=0.95,
    )
    assert fast_direct.tier == "fast"
    assert fast_direct.model_served == "gpt-4o-mini"
    assert fast_direct.escalated is False
    assert fast_direct.reason == "fast_model_requested"


def test_simple_routing_reduces_cost() -> None:
    cost_base, cost_actual = calculate_costs("gpt-4o", "gpt-4o-mini", 100, 100, 200)
    assert cost_actual < cost_base


@pytest.mark.asyncio
async def test_onnx_router_loads_and_runs_under_10ms() -> None:
    assert DEFAULT_ROUTER_MODEL_PATH.is_file(), (
        f"Missing {DEFAULT_ROUTER_MODEL_PATH}; run `python ml/train_router.py` first."
    )
    router = await ComplexityRouter.create(DEFAULT_ROUTER_MODEL_PATH)
    assert router.is_loaded

    embedder = await EmbeddingEngine.create(use_test_fallback=False)
    simple_vec = await embedder.embed("user: What is the capital of France?")
    complex_vec = await embedder.embed(f"user: {COMPLEX_PROMPT[0]['content']}")

    # Warm-up inference call.
    await router.route(simple_vec, SIMPLE_PROMPT, model_requested="gpt-4o", profile="balanced")

    t0 = time.perf_counter()
    simple_decision = await router.route(
        simple_vec, SIMPLE_PROMPT, model_requested="gpt-4o", profile="balanced"
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 10.0, f"Router inference too slow: {elapsed_ms:.2f}ms"
    assert simple_decision.tier == "fast"
    assert simple_decision.model_served == "gpt-4o-mini"

    complex_decision = await router.route(
        complex_vec, COMPLEX_PROMPT, model_requested="gpt-4o", profile="balanced"
    )
    assert complex_decision.tier == "frontier"
    assert complex_decision.model_served == "gpt-4o"


@pytest.fixture
async def router_app(tmp_path: Path) -> AsyncIterator[Any]:
    os.environ["BIFROST_TEST_EMBEDDER"] = "1"
    cfg = Settings(
        ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / 'router_test.db'}",
        REDIS_URL="redis://localhost:6379/0",
        SANDBOX_MODE=True,
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        fake_redis = _FakeRedis()
        app.state.redis = fake_redis
        app.state.embedder = await EmbeddingEngine.create(use_test_fallback=True)
        app.state.cache = SemanticCache(redis_client=fake_redis, embedder=app.state.embedder)
        app.state.sandbox_stream_delay_s = 0.0
        yield app


@pytest.mark.asyncio
async def test_proxy_wires_router_headers_and_telemetry(router_app: Any) -> None:
    transport = ASGITransport(app=router_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Low score routes gpt-4o -> gpt-4o-mini with positive cost savings.
        router_app.state.router = _StubRouter(score=0.12)
        r1 = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": SIMPLE_PROMPT},
            headers={"X-Bifrost-Cache-Bypass": "true"},
        )
        assert r1.status_code == 200
        assert r1.headers["X-Bifrost-Model-Served"] == "gpt-4o-mini"
        assert r1.headers["X-Bifrost-Complexity-Score"] == "0.1200"
        assert r1.headers["X-Bifrost-Escalated"] == "false"
        assert float(r1.headers["X-Bifrost-Cost-Saved-Usd"]) > 0.0

        # Pinned route header prevents downgrade.
        r2 = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": SIMPLE_PROMPT},
            headers={"X-Bifrost-Cache-Bypass": "true", "X-Bifrost-Route": "pinned"},
        )
        assert r2.status_code == 200
        assert r2.headers["X-Bifrost-Model-Served"] == "gpt-4o"
        assert r2.headers["X-Bifrost-Escalated"] == "false"

        # Tools force escalation even with low complexity score.
        r3 = await client.post(
            "/v1/chat/completions",
            json={
                "model": "gpt-4o",
                "messages": SIMPLE_PROMPT,
                "tools": [{"type": "function", "function": {"name": "lookup"}}],
            },
        )
        assert r3.status_code == 200
        assert r3.headers["X-Bifrost-Model-Served"] == "gpt-4o"
        assert r3.headers["X-Bifrost-Escalated"] == "true"

        # Legacy functions field also bypasses cache and escalates to frontier.
        r4 = await client.post(
            "/v1/chat/completions",
            json={
                "model": "gpt-4o",
                "messages": SIMPLE_PROMPT,
                "functions": [{"name": "lookup", "parameters": {"type": "object"}}],
            },
        )
        assert r4.status_code == 200
        assert r4.headers["X-Bifrost-Cache"] == "BYPASS"
        assert r4.headers["X-Bifrost-Model-Served"] == "gpt-4o"
        assert r4.headers["X-Bifrost-Escalated"] == "true"

    # Confirm telemetry persisted route_ms, model_served, escalated, and cost savings.
    async with router_app.state.session_factory() as session:
        rows = (await session.execute(select(RequestLog))).scalars().all()
        by_trace = {row.trace_id: row for row in rows}

        log1 = by_trace[r1.headers["X-Bifrost-Trace-Id"]]
        assert log1.model_requested == "gpt-4o"
        assert log1.model_served == "gpt-4o-mini"
        assert log1.escalated is False
        assert log1.cost_actual_usd < log1.cost_baseline_usd
        assert "route_ms" in json.loads(log1.stage_timings_json)

        log3 = by_trace[r3.headers["X-Bifrost-Trace-Id"]]
        assert log3.escalated is True
        assert log3.model_served == "gpt-4o"
