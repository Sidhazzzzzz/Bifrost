import asyncio
import json
import socket
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import openai
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import Settings
from app.db.models import ApiKey, DailyUsage, RequestLog, Tenant, generate_virtual_key
from app.db.session import SANDBOX_TENANT_ID, create_engine, create_session_factory, init_db
from app.main import create_app
from app.pipeline.pricing import (
    PRICING_REGISTRY,
    calculate_costs,
    count_tokens,
    get_model_pricing,
    list_models,
)
from app.pipeline.telemetry import (
    TelemetryRecord,
    build_genai_attributes,
    persist_request_telemetry,
)
from app.pipeline.upstream import (
    CircuitBreaker,
    CircuitBreakerRegistry,
    CircuitOpenError,
    CircuitState,
    StreamMetrics,
    _pin_url_to_ip,
    execute_live_json,
    normalize_chat_completions_url,
    open_live_stream,
)

EXPECTED_BIFROST_HEADERS = {
    "x-bifrost-trace-id",
    "x-bifrost-mode",
    "x-bifrost-cache",
    "x-bifrost-model-served",
    "x-bifrost-tokens-saved",
    "x-bifrost-cost-saved-usd",
    "x-bifrost-overhead-ms",
    "x-bifrost-redactions",
}


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
async def proxy_env(tmp_path: Path) -> AsyncIterator[tuple]:
    db_path = tmp_path / "proxy.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    await init_db(engine, sandbox_mode=True)
    session_factory: async_sessionmaker = create_session_factory(engine)

    app = create_app(Settings(_env_file=None, ENV="test", SANDBOX_MODE=True))
    app.state.db_engine = engine
    app.state.session_factory = session_factory
    redis_mock = AsyncMock()
    redis_mock.eval.return_value = [1, 1, 0]
    app.state.redis = redis_mock
    # Keep sandbox streaming tests fast without changing production default (15ms).
    app.state.sandbox_stream_delay_s = 0.0

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield app, client, session_factory

    http_client = getattr(app.state, "http_client", None)
    if http_client is not None:
        await http_client.aclose()
    await engine.dispose()


def test_pricing_registry_and_costs() -> None:
    expected = {
        "gpt-4o",
        "gpt-4o-mini",
        "claude-sonnet-5-6",
        "claude-haiku-5-5",
        "gemini-2.5-pro",
        "gemini-2.5-flash",
        "sandbox-frontier",
        "sandbox-fast",
    }
    assert expected.issubset(PRICING_REGISTRY.keys())
    assert count_tokens("Hello Bifrost v2!", "gpt-4o") > 0

    baseline, actual = calculate_costs("gpt-4o", "gpt-4o-mini", 1_000_000, 1_000_000, 100_000)
    assert baseline == pytest.approx(3.50)
    assert actual == pytest.approx(0.21)

    # Dated/versioned model IDs resolve via longest prefix, not default gpt-4o.
    mini_dated = get_model_pricing("gpt-4o-mini-2024-07-18")
    assert mini_dated.model == "gpt-4o-mini"
    assert mini_dated.tier == "fast"
    assert mini_dated.input_per_1m == pytest.approx(0.15)
    assert mini_dated.output_per_1m == pytest.approx(0.60)

    frontier_dated = get_model_pricing("gpt-4o-2024-11-20")
    assert frontier_dated.model == "gpt-4o"
    assert frontier_dated.tier == "frontier"

    sonnet = get_model_pricing("claude-sonnet-5-6")
    haiku = get_model_pricing("claude-haiku-5-5")
    assert (sonnet.input_per_1m, sonnet.output_per_1m) == (2.00, 10.00)
    assert (haiku.input_per_1m, haiku.output_per_1m) == (0.10, 0.50)


def test_pin_url_to_ip_preserves_host_and_port() -> None:
    pinned, host, sni = _pin_url_to_ip(
        "https://api.example.com/v1/chat/completions", "93.184.216.34"
    )
    assert pinned == "https://93.184.216.34/v1/chat/completions"
    assert host == "api.example.com"
    assert sni == "api.example.com"

    pinned_v6, host_v6, sni_v6 = _pin_url_to_ip(
        "http://api.example.com:8080/v1/chat/completions", "2606:2800:220:1:248:1893:25c8:1946"
    )
    assert pinned_v6 == "http://[2606:2800:220:1:248:1893:25c8:1946]:8080/v1/chat/completions"
    assert host_v6 == "api.example.com:8080"
    assert sni_v6 == "api.example.com"


def test_genai_semantic_attributes() -> None:
    attrs = build_genai_attributes(
        TelemetryRecord(
            trace_id="abc",
            tenant_id="sandbox",
            provider="openai",
            model_requested="gpt-4o",
            model_served="gpt-4o",
            tokens_in_sent=42,
            tokens_out=18,
            finish_reasons=["stop"],
        )
    )
    assert attrs == {
        "gen_ai.system": "openai",
        "gen_ai.request.model": "gpt-4o",
        "gen_ai.response.model": "gpt-4o",
        "gen_ai.usage.input_tokens": 42,
        "gen_ai.usage.output_tokens": 18,
        "gen_ai.response.finish_reasons": ["stop"],
    }


async def test_list_models(proxy_env: tuple) -> None:
    _, client, _ = proxy_env
    resp = await client.get("/v1/models")
    assert resp.status_code == 200
    body = resp.json()
    assert body["object"] == "list"
    ids = {m["id"] for m in body["data"]}
    assert {"gpt-4o", "gpt-4o-mini", "sandbox-frontier", "sandbox-fast"}.issubset(ids)


async def test_sandbox_non_streaming_and_telemetry_persistence(proxy_env: tuple) -> None:
    _, client, session_factory = proxy_env
    payload = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "Summarize HTTP/2 multiplexing."}],
    }
    resp = await client.post("/v1/chat/completions", json=payload)
    assert resp.status_code == 200
    assert EXPECTED_BIFROST_HEADERS.issubset({k.lower() for k in resp.headers.keys()})
    assert resp.headers["X-Bifrost-Mode"] == "sandbox"
    assert resp.headers["X-Bifrost-Cache"] == "BYPASS"
    assert resp.headers["X-Bifrost-Model-Served"] == "sandbox-frontier"
    assert resp.headers["X-Bifrost-Tokens-Saved"] == "0"
    assert resp.headers["X-Bifrost-Redactions"] == "0"

    data = resp.json()
    assert data["object"] == "chat.completion"
    assert data["model"] == "sandbox-frontier"
    assert data["choices"][0]["message"]["role"] == "assistant"
    assert data["choices"][0]["finish_reason"] == "stop"
    assert data["usage"]["total_tokens"] == (
        data["usage"]["prompt_tokens"] + data["usage"]["completion_tokens"]
    )

    trace_id = resp.headers["X-Bifrost-Trace-Id"]
    async with session_factory() as session:
        log = await session.get(RequestLog, trace_id)
        assert log is not None
        assert log.tenant_id == SANDBOX_TENANT_ID
        assert log.model_requested == "sandbox-frontier"
        assert log.model_served == "sandbox-frontier"
        assert log.cache_status == "BYPASS"
        assert log.tokens_out == data["usage"]["completion_tokens"]

        usage = (await session.execute(select(DailyUsage))).scalar_one()
        assert usage.tenant_id == SANDBOX_TENANT_ID
        assert usage.requests == 1
        assert usage.cost_spent_usd > 0


async def test_sandbox_streaming_sse_and_daily_usage_increment(proxy_env: tuple) -> None:
    _, client, session_factory = proxy_env
    # First non-streaming call to verify atomic DailyUsage increment.
    r1 = await client.post(
        "/v1/chat/completions",
        json={"model": "sandbox-fast", "messages": [{"role": "user", "content": "Hello"}]},
    )
    assert r1.status_code == 200

    chunks: list[dict] = []
    saw_done = False
    async with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "model": "sandbox-fast",
            "stream": True,
            "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": "Stream a short response"}],
        },
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        assert EXPECTED_BIFROST_HEADERS.issubset({k.lower() for k in resp.headers.keys()})
        assert resp.headers["X-Bifrost-Mode"] == "sandbox"
        assert resp.headers["X-Bifrost-Model-Served"] == "sandbox-fast"

        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                saw_done = True
                break
            chunks.append(json.loads(raw))

    assert saw_done is True
    assert len(chunks) >= 3
    assert chunks[0]["object"] == "chat.completion.chunk"
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    text_out = "".join(
        c["choices"][0]["delta"].get("content", "") for c in chunks if c.get("choices")
    )
    assert "[Bifrost Sandbox] [sandbox-fast" in text_out
    assert any(c.get("usage") for c in chunks)

    async with session_factory() as session:
        logs = (await session.execute(select(RequestLog))).scalars().all()
        assert len(logs) == 2
        usage = (await session.execute(select(DailyUsage))).scalar_one()
        assert usage.requests == 2


async def test_openai_sdk_compatibility(proxy_env: tuple) -> None:
    app, _, _ = proxy_env
    sdk_http = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    )
    sdk_client = openai.AsyncOpenAI(
        api_key="bf_sandbox",
        base_url="http://test/v1",
        http_client=sdk_http,
    )
    try:
        completion = await sdk_client.chat.completions.create(
            model="sandbox-frontier",
            messages=[{"role": "user", "content": "Ping via OpenAI SDK"}],
        )
        assert completion.model == "sandbox-frontier"
        assert completion.choices[0].message.content

        stream = await sdk_client.chat.completions.create(
            model="sandbox-fast",
            messages=[{"role": "user", "content": "Stream via OpenAI SDK"}],
            stream=True,
        )
        pieces = []
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                pieces.append(chunk.choices[0].delta.content)
        assert "sandbox-fast" in "".join(pieces)
    finally:
        await sdk_client.close()


async def test_live_byok_redacts_pii_before_upstream_and_pins_ip(proxy_env: tuple) -> None:
    app, client, _ = proxy_env
    captured: dict = {}

    def _mock_upstream(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["extensions"] = dict(request.extensions)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-live-1",
                "object": "chat.completion",
                "created": 1735689600,
                "model": "gpt-4o",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Done."},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 20, "completion_tokens": 2, "total_tokens": 22},
            },
        )

    app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(_mock_upstream))
    fake_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    secret_email = "alice@example.com"
    secret_key = "sk-proj-1234567890abcdefghijklmnop"

    with patch("asyncio.BaseEventLoop.getaddrinfo", new=AsyncMock(return_value=fake_addrinfo)):
        resp = await client.post(
            "/v1/chat/completions",
            headers={
                "X-Provider-Key": "provider-secret-key",
                "X-Upstream-URL": "https://api.example.com/v1",
            },
            json={
                "model": "gpt-4o",
                "messages": [
                    {"role": "user", "content": f"Email {secret_email} key {secret_key}"}
                ],
            },
        )

    assert resp.status_code == 200
    assert resp.headers["X-Bifrost-Mode"] == "live"
    assert resp.headers["X-Bifrost-Redactions"] == "2"

    sent_content = captured["body"]["messages"][0]["content"]
    assert secret_email not in sent_content
    assert secret_key not in sent_content
    assert "[REDACTED_EMAIL]" in sent_content
    assert "[REDACTED_API_KEY]" in sent_content

    assert captured["url"] == "https://93.184.216.34/v1/chat/completions"
    assert captured["headers"]["host"] == "api.example.com"
    assert captured["extensions"]["sni_hostname"] == "api.example.com"
    assert captured["headers"]["authorization"] == "Bearer provider-secret-key"
    assert "x-provider-key" not in captured["headers"]


async def test_live_byok_ssrf_rejected(proxy_env: tuple) -> None:
    app, client, _ = proxy_env
    called = False

    def _never_called(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(_never_called))
    for bad_url in ("http://169.254.169.254/latest/meta-data/", "http://127.0.0.1:8080/v1"):
        resp = await client.post(
            "/v1/chat/completions",
            headers={"X-Provider-Key": "provider-key", "X-Upstream-URL": bad_url},
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert resp.status_code == 400
    assert called is False


async def test_circuit_breaker_opens_falls_back_and_recovers(proxy_env: tuple) -> None:
    clock = _FakeClock()
    registry = CircuitBreakerRegistry(
        failure_threshold=5,
        cooldown_seconds=30.0,
        clock=clock,
    )
    breaker = registry.get("openai")

    for _ in range(4):
        assert await breaker.before_request() is True
        await breaker.record_failure()
        assert breaker.state == CircuitState.CLOSED

    assert await breaker.before_request() is True
    await breaker.record_failure()
    assert breaker.state == CircuitState.OPEN

    with pytest.raises(CircuitOpenError):
        await registry.acquire_target("openai", "gpt-4o")

    # Fallback target succeeds while primary is open.
    fb_provider, fb_model, fb_breaker = await registry.acquire_target(
        "openai", "gpt-4o", extra_fallbacks=[("anthropic", "claude-haiku-5-5")]
    )
    assert (fb_provider, fb_model) == ("anthropic", "claude-haiku-5-5")
    await fb_breaker.record_success()

    # Cooldown elapses -> HALF_OPEN -> success closes breaker.
    clock.advance(30.0)
    assert await breaker.before_request() is True
    assert breaker.state == CircuitState.HALF_OPEN
    await breaker.record_success()
    assert breaker.state == CircuitState.CLOSED

    # Verify HTTP 503 via proxy route after 5 consecutive upstream 500s.
    app, client, _ = proxy_env
    app.state.circuit_breakers = CircuitBreakerRegistry(
        failure_threshold=5, cooldown_seconds=30.0, clock=clock
    )
    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, text="boom"))
    )
    for _ in range(5):
        r = await client.post(
            "/v1/chat/completions",
            headers={"X-Provider-Key": "provider-key"},
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r.status_code == 500

    open_resp = await client.post(
        "/v1/chat/completions",
        headers={"X-Provider-Key": "provider-key"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert open_resp.status_code == 503
    assert "Retry-After" in open_resp.headers


def test_normalize_url_preserves_query_and_fragment() -> None:
    url = normalize_chat_completions_url(
        "https://api.example.com/v1/chat/completions?api-version=2025-01-01#frag"
    )
    assert url == "https://api.example.com/v1/chat/completions?api-version=2025-01-01#frag"
    base_url = normalize_chat_completions_url("https://api.example.com/v1?key=abc#top")
    assert base_url == "https://api.example.com/v1/chat/completions?key=abc#top"


async def test_invalid_upstream_url_in_half_open_keeps_breaker_open(proxy_env: tuple) -> None:
    app, client, _ = proxy_env
    clock = _FakeClock()
    registry = CircuitBreakerRegistry(failure_threshold=1, cooldown_seconds=10.0, clock=clock)
    app.state.circuit_breakers = registry
    breaker = registry.get("openai")
    await breaker.record_failure()
    assert breaker.state == CircuitState.OPEN

    clock.advance(10.0)
    resp = await client.post(
        "/v1/chat/completions",
        headers={
            "X-Provider-Key": "provider-key",
            "X-Upstream-URL": "http://127.0.0.1:8080/v1",
        },
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 400
    assert breaker.state == CircuitState.OPEN
    assert breaker._probe_in_flight is False


async def test_live_4xx_does_not_persist_spend(proxy_env: tuple) -> None:
    app, client, session_factory = proxy_env
    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                400,
                json={
                    "error": {"message": "bad request"},
                    "usage": {"prompt_tokens": 500, "completion_tokens": 100},
                },
            )
        )
    )
    resp = await client.post(
        "/v1/chat/completions",
        headers={"X-Provider-Key": "provider-key"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 400
    async with session_factory() as session:
        usage = (await session.execute(select(DailyUsage))).scalar_one()
        assert usage.cost_spent_usd == 0.0


async def test_streaming_cache_miss_reports_cost_saved_header(proxy_env: tuple) -> None:
    app, client, _ = proxy_env

    class _FastStubRouter:
        is_loaded = True

        def needs_embedding(self, **_kwargs: object) -> bool:
            return False

        async def route(self, *_args: object, **_kwargs: object) -> object:
            from app.pipeline.router import RoutingDecision

            return RoutingDecision(
                tier="fast",
                model_served="gpt-4o-mini",
                complexity_score=0.1,
                escalated=False,
                reason="below_threshold",
            )

    app.state.router = _FastStubRouter()
    app.state.sandbox_stream_delay_s = 0.0

    async with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "model": "gpt-4o",
            "stream": True,
            "messages": [{"role": "user", "content": "What is the capital of France?"}],
        },
    ) as resp:
        assert resp.status_code == 200
        assert resp.headers["X-Bifrost-Cache"] == "BYPASS"
        assert resp.headers["X-Bifrost-Model-Served"] == "gpt-4o-mini"
        assert float(resp.headers["X-Bifrost-Cost-Saved-Usd"]) > 0.0
        body = await resp.aread()
        assert b"data: [DONE]" in body


async def test_custom_upstream_failures_do_not_open_global_breaker(proxy_env: tuple) -> None:
    app, client, _ = proxy_env
    clock = _FakeClock()
    registry = CircuitBreakerRegistry(failure_threshold=5, cooldown_seconds=30.0, clock=clock)
    app.state.circuit_breakers = registry
    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, text="custom boom"))
    )
    fake_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    with patch("asyncio.BaseEventLoop.getaddrinfo", new=AsyncMock(return_value=fake_addrinfo)):
        for _ in range(5):
            r = await client.post(
                "/v1/chat/completions",
                headers={
                    "X-Provider-Key": "provider-key",
                    "X-Upstream-URL": "https://flaky-custom.example.com/v1",
                },
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert r.status_code == 500

        # Next request to that same custom host hits its own open breaker (503).
        custom_open = await client.post(
            "/v1/chat/completions",
            headers={
                "X-Provider-Key": "provider-key",
                "X-Upstream-URL": "https://flaky-custom.example.com/v1",
            },
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert custom_open.status_code == 503

    global_openai = registry.get("openai")
    assert global_openai.state == CircuitState.CLOSED
    assert global_openai.consecutive_failures == 0
    # Shared provider snapshot must not expose custom upstream hosts.
    assert "openai:flaky-custom.example.com" not in registry.snapshot()


async def test_cancelled_error_pre_header_releases_half_open_probe() -> None:
    clock = _FakeClock()
    payload = {"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]}
    target_url = "https://api.openai.com/v1/chat/completions"

    async def _cancel_send(*_args: object, **_kwargs: object) -> httpx.Response:
        raise asyncio.CancelledError

    fake_client = httpx.AsyncClient()
    fake_client.send = _cancel_send  # type: ignore[method-assign]
    try:
        # Case 1: execute_live_json
        b1 = CircuitBreaker("openai", failure_threshold=1, cooldown_seconds=10.0, clock=clock)
        await b1.record_failure()
        clock.advance(10.0)
        assert await b1.before_request() is True
        assert b1.state == CircuitState.HALF_OPEN
        with pytest.raises(asyncio.CancelledError):
            await execute_live_json(
                fake_client, b1, payload=payload, api_key="k", target_url=target_url, pinned_ip=None
            )
        assert b1.state == CircuitState.OPEN
        assert b1._probe_in_flight is False

        # Case 2: open_live_stream
        b2 = CircuitBreaker("openai", failure_threshold=1, cooldown_seconds=10.0, clock=clock)
        await b2.record_failure()
        clock.advance(10.0)
        assert await b2.before_request() is True
        assert b2.state == CircuitState.HALF_OPEN
        metrics = StreamMetrics(model_served="gpt-4o")
        with pytest.raises(asyncio.CancelledError):
            await open_live_stream(
                fake_client,
                b2,
                payload=payload,
                api_key="k",
                target_url=target_url,
                pinned_ip=None,
                metrics=metrics,
                request_start=0.0,
            )
        assert b2.state == CircuitState.OPEN
        assert b2._probe_in_flight is False
    finally:
        await fake_client.aclose()


def test_legacy_anthropic_models_classify_via_get_model_pricing_only() -> None:
    listed_ids = {m["id"] for m in list_models()}
    for legacy_id in ("claude-3-5-haiku", "claude-3-5-sonnet"):
        assert legacy_id not in PRICING_REGISTRY
        assert legacy_id not in listed_ids

    assert get_model_pricing("claude-3-5-haiku").tier == "fast"
    assert get_model_pricing("claude-3-5-haiku-20241022").tier == "fast"
    assert get_model_pricing("claude-3-5-sonnet").tier == "frontier"


async def test_reserve_budget_429_and_cancel_release_half_open_probe(proxy_env: tuple) -> None:
    app, client, session_factory = proxy_env
    async with session_factory() as session:
        tenant = Tenant(name="Probe Co", daily_budget_usd=5.0)
        session.add(tenant)
        await session.flush()
        raw_key, key_prefix, key_hash = generate_virtual_key()
        session.add(
            ApiKey(
                tenant_id=tenant.id,
                key_prefix=key_prefix,
                key_hash=key_hash,
                daily_budget_usd=5.0,
            )
        )
        await session.commit()

    clock = _FakeClock()
    registry = CircuitBreakerRegistry(failure_threshold=1, cooldown_seconds=10.0, clock=clock)
    app.state.circuit_breakers = registry
    breaker = registry.get("openai")
    await breaker.record_failure()
    clock.advance(10.0)

    from fastapi import HTTPException

    with patch(
        "app.routes.proxy.reserve_daily_budget",
        new=AsyncMock(side_effect=HTTPException(status_code=429, detail="budget exceeded")),
    ):
        resp = await client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {raw_key}",
                "X-Provider-Key": "provider-key",
            },
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
    assert resp.status_code == 429
    assert breaker.state == CircuitState.OPEN
    assert breaker._probe_in_flight is False

    # Also verify CancelledError releases the HALF_OPEN probe synchronously.
    with patch(
        "app.routes.proxy.reserve_daily_budget",
        new=AsyncMock(side_effect=asyncio.CancelledError()),
    ):
        with pytest.raises(asyncio.CancelledError):
            await client.post(
                "/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {raw_key}",
                    "X-Provider-Key": "provider-key",
                },
                json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
            )
    assert breaker.state == CircuitState.OPEN
    assert breaker._probe_in_flight is False


async def test_live_stream_read_error_settles_reservation_once() -> None:
    from app.routes.proxy import _stream_bg, _wrap_live_stream

    reconcile_mock = AsyncMock()
    ctx = {
        "redis": object(),
        "tenant_id": "t-stream",
        "budget_reservation": ("2026-12-28", 1.50),
        "budget_settled": False,
        "accounting_date": "2026-12-28",
        "model_requested": "gpt-4o",
        "tokens_in_orig": 10,
        "overhead_ms": 1.0,
        "stage_timings": {},
        "session_factory": None,
        "cache": None,
        "bypass": True,
        "is_anon_byok": False,
        "upstream_host": "",
        "trace_id": "trace-stream-err",
        "cache_status": "BYPASS",
        "profile": "balanced",
        "similarity_score": None,
        "redaction_count": 0,
        "diff_payload": {},
        "redacted_messages": [],
        "cache_params": {},
        "miss_vector": None,
    }
    metrics = StreamMetrics(model_served="gpt-4o", input_tokens=10)

    async def _failing_stream() -> AsyncIterator[bytes]:
        yield b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
        raise httpx.ReadError("boom")

    with patch("app.routes.proxy.reconcile_daily_budget", new=reconcile_mock):
        wrapped = _wrap_live_stream(_failing_stream(), ctx, status_code=200, metrics=metrics)
        with pytest.raises(httpx.ReadError):
            async for _ in wrapped:
                pass
        assert reconcile_mock.await_count == 1
        from app.pipeline.pricing import calculate_cost

        expected_input_cost = calculate_cost("gpt-4o", 10, 0)
        assert reconcile_mock.await_args.args == (
            ctx["redis"], "t-stream", "2026-12-28", 1.50, expected_input_cost
        )

        # Calling background task afterward must NOT double-settle.
        bg = _stream_bg(
            ctx,
            req_start=0.0,
            upstream_start=0.0,
            provider="openai",
            status_code=200,
            metrics=metrics,
        )
        await bg()
        assert reconcile_mock.await_count == 1

    # Zero input tokens on mid-stream abort keeps the full reservation (no refund to 0.0).
    reconcile_zero = AsyncMock()
    ctx_zero = {**ctx, "budget_reservation": ("2026-12-28", 1.50), "budget_settled": False}
    metrics_zero = StreamMetrics(model_served="gpt-4o", input_tokens=0)
    with patch("app.routes.proxy.reconcile_daily_budget", new=reconcile_zero):
        wrapped_zero = _wrap_live_stream(
            _failing_stream(), ctx_zero, status_code=200, metrics=metrics_zero
        )
        with pytest.raises(httpx.ReadError):
            async for _ in wrapped_zero:
                pass
        assert reconcile_zero.await_count == 1
        assert reconcile_zero.await_args.args == (
            ctx_zero["redis"], "t-stream", "2026-12-28", 1.50, 1.50
        )


async def test_telemetry_uses_accounting_date(proxy_env: tuple) -> None:
    _, _, session_factory = proxy_env
    await persist_request_telemetry(
        session_factory,
        TelemetryRecord(
            trace_id="trace-acct-date",
            tenant_id=SANDBOX_TENANT_ID,
            provider="sandbox",
            model_requested="sandbox-fast",
            model_served="sandbox-fast",
            tokens_in_orig=10,
            tokens_in_sent=10,
            tokens_out=5,
            cost_baseline_usd=0.01,
            cost_actual_usd=0.005,
            accounting_date="2026-01-15",
        ),
    )
    async with session_factory() as session:
        usage = await session.get(DailyUsage, (SANDBOX_TENANT_ID, "2026-01-15"))
        assert usage is not None
        assert usage.requests == 1
        assert usage.cost_spent_usd == pytest.approx(0.005)


async def test_live_byok_anthropic_without_upstream_url_rejected_400(proxy_env: tuple) -> None:
    app, client, _ = proxy_env
    resp = await client.post(
        "/v1/chat/completions",
        headers={"X-Provider-Key": "sk-ant-test-key"},
        json={
            "model": "claude-sonnet-5-6",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert resp.status_code == 400
    assert (
        resp.json()["detail"]
        == "Native Anthropic /v1/messages is not yet supported in Live BYOK; "
        "provide an OpenAI-compatible X-Upstream-URL (e.g. OpenRouter)."
    )


async def test_live_stream_disconnect_settles_reservation(proxy_env: tuple) -> None:
    app, client, session_factory = proxy_env
    raw_key, key_prefix, key_hash = generate_virtual_key()
    async with session_factory() as session:
        session.add(Tenant(id="ws-live-stream", name="WS Live Stream"))
        await session.flush()
        session.add(
            ApiKey(
                tenant_id="ws-live-stream",
                key_prefix=key_prefix,
                key_hash=key_hash,
                rpm_limit=60,
                daily_budget_usd=5.0,
            )
        )
        await session.commit()

    class _AbortedLiveStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
            raise httpx.ReadError("simulated disconnect")

    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=_AbortedLiveStream(),
            )
        )
    )

    reconcile_mock = AsyncMock()
    with (
        patch(
            "app.routes.proxy.reserve_daily_budget",
            new=AsyncMock(return_value=("2026-12-29", 0.25)),
        ),
        patch("app.routes.proxy.reconcile_daily_budget", new=reconcile_mock),
    ):
        with pytest.raises(httpx.ReadError):
            async with client.stream(
                "POST",
                "/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {raw_key}",
                    "X-Provider-Key": "sk-live-test-key",
                },
                json={
                    "model": "gpt-4o",
                    "messages": [{"role": "user", "content": "Explain TCP briefly."}],
                    "stream": True,
                },
            ) as resp:
                assert resp.status_code == 200
                async for _ in resp.aiter_bytes():
                    pass
    assert reconcile_mock.await_count == 1
    assert reconcile_mock.await_args.args[1:4] == ("ws-live-stream", "2026-12-29", 0.25)
    assert 0.0 < reconcile_mock.await_args.args[4] < 0.25
