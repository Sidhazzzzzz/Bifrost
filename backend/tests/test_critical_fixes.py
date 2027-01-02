import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import numpy as np
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.db.models import ApiKey, Tenant, generate_virtual_key
from app.db.session import create_engine, create_session_factory, init_db
from app.main import create_app
from app.pipeline.cache import (
    DEFAULT_SIMILARITY_THRESHOLD,
    PROFILE_SIMILARITY_THRESHOLDS,
    SemanticCache,
)
from app.pipeline.compressor import compress_messages
from app.pipeline.embedder import EmbeddingEngine
from app.pipeline.guard import validate_upstream_url
from app.pipeline.upstream import (
    CircuitBreaker,
    CircuitBreakerRegistry,
    CircuitState,
    StreamMetrics,
    execute_live_json,
    open_live_stream,
)


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.zsets: dict[str, dict[str, float]] = {}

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
        zset = self.zsets.setdefault(key, {})
        zset.update(mapping)
        return len(mapping)

    async def zrevrange(self, key: str, start: int, end: int) -> list[str]:
        items = sorted(self.zsets.get(key, {}).items(), key=lambda kv: kv[1], reverse=True)
        members = [m for m, _ in items]
        return members[start:] if end == -1 else members[start : end + 1]

    async def zremrangebyrank(self, key: str, start: int, stop: int) -> int:
        return 0

    async def expire(self, key: str, _ttl: int) -> bool:
        return True

    async def eval(self, *_args: Any, **_kwargs: Any) -> list[int]:
        return [1, 1, 0]

    async def aclose(self) -> None:
        return None


@pytest.fixture
async def crit_app(tmp_path: Path) -> AsyncIterator[tuple[Any, httpx.AsyncClient, str]]:
    db_path = tmp_path / "crit.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    await init_db(engine, sandbox_mode=True)
    session_factory = create_session_factory(engine)
    fake_redis = _FakeRedis()
    embedder = await EmbeddingEngine.create(use_test_fallback=True)
    cache = SemanticCache(redis_client=fake_redis, embedder=embedder)

    app = create_app(Settings(_env_file=None, ENV="test", SANDBOX_MODE=True))
    app.state.db_engine = engine
    app.state.session_factory = session_factory
    app.state.redis = fake_redis
    app.state.embedder = embedder
    app.state.cache = cache
    app.state.sandbox_stream_delay_s = 0.0

    raw_key, key_prefix, key_hash = generate_virtual_key()
    async with session_factory() as session:
        tenant = Tenant(name="Auth Tenant", daily_budget_usd=10.0)
        session.add(tenant)
        await session.flush()
        session.add(ApiKey(tenant_id=tenant.id, key_prefix=key_prefix, key_hash=key_hash))
        await session.commit()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield app, client, raw_key

    http_client = getattr(app.state, "http_client", None)
    if http_client is not None:
        await http_client.aclose()
    await engine.dispose()


def test_l2_semantic_cache_disabled_by_default() -> None:
    assert DEFAULT_SIMILARITY_THRESHOLD > 1.0
    for profile, threshold in PROFILE_SIMILARITY_THRESHOLDS.items():
        assert threshold > 1.0, f"Expected L2 disabled (>1.0) for profile {profile}"


async def test_l2_antonym_prompts_never_collide_by_default(
    crit_app: tuple[Any, httpx.AsyncClient, str],
) -> None:
    app, _, _ = crit_app
    # Force an identical vector from embedder to simulate high bi-encoder cosine similarity.
    same_vec = np.ones(384, dtype=np.float32)
    same_vec /= np.linalg.norm(same_vec)
    fake_embedder = AsyncMock()
    fake_embedder.embed = AsyncMock(return_value=same_vec)
    cache = SemanticCache(redis_client=_FakeRedis(), embedder=fake_embedder)

    await cache.store(
        tenant_id="t1",
        model_requested="gpt-4o",
        profile="balanced",
        messages=[{"role": "user", "content": "How do I enable two-factor authentication?"}],
        completion={
            "id": "c1",
            "model": "gpt-4o",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "Enable steps"}}],
        },
        model_served="gpt-4o",
        tokens_out=2,
    )
    res = await cache.lookup(
        tenant_id="t1",
        model_requested="gpt-4o",
        profile="balanced",
        messages=[{"role": "user", "content": "How do I disable two-factor authentication?"}],
    )
    assert res.status == "MISS"
    assert app.state.cache is not None


async def test_anonymous_sandbox_bypasses_cache_while_auth_tenant_uses_l1(
    crit_app: tuple[Any, httpx.AsyncClient, str],
) -> None:
    _, client, auth_key = crit_app
    payload = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "Explain HTTP/2 multiplexing clearly."}],
    }

    # Anonymous sandbox traffic must NEVER read from or write to cache.
    anon_1 = await client.post("/v1/chat/completions", json=payload)
    anon_2 = await client.post("/v1/chat/completions", json=payload)
    assert anon_1.status_code == 200
    assert anon_2.status_code == 200
    assert anon_1.headers["X-Bifrost-Cache"] == "BYPASS"
    assert anon_2.headers["X-Bifrost-Cache"] == "BYPASS"

    # Authenticated tenant keeps L1 exact cache active.
    hdrs = {"Authorization": f"Bearer {auth_key}"}
    auth_1 = await client.post("/v1/chat/completions", headers=hdrs, json=payload)
    auth_2 = await client.post("/v1/chat/completions", headers=hdrs, json=payload)
    assert auth_1.headers["X-Bifrost-Cache"] == "MISS"
    assert auth_2.headers["X-Bifrost-Cache"] == "L1_EXACT"


def test_compressor_100kb_inline_code_spans_under_100ms() -> None:
    prompt = ("`x` " * 25_000).strip()
    assert len(prompt) >= 99_000
    t0 = time.perf_counter()
    res = compress_messages([{"role": "user", "content": prompt}], profile="balanced")
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 100.0, f"Compression took {elapsed_ms:.1f}ms (expected < 100ms)"
    assert res.messages[0]["content"] == prompt


async def test_proxy_offloads_token_count_and_compression_to_thread(
    crit_app: tuple[Any, httpx.AsyncClient, str],
) -> None:
    _, client, auth_key = crit_app
    to_thread_calls: list[str] = []
    real_to_thread = asyncio.to_thread

    async def _spy_to_thread(func: Any, *args: Any, **kwargs: Any) -> Any:
        to_thread_calls.append(getattr(func, "__name__", repr(func)))
        return await real_to_thread(func, *args, **kwargs)

    with patch("app.routes.proxy.asyncio.to_thread", side_effect=_spy_to_thread):
        resp = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {auth_key}"},
            json={
                "model": "sandbox-frontier",
                "messages": [{"role": "user", "content": "Short test message for offloading."}],
            },
        )
    assert resp.status_code == 200
    assert "count_messages_tokens" in to_thread_calls
    assert "compress_messages" in to_thread_calls


async def test_upstream_unexpected_base_exception_releases_half_open_probe() -> None:
    clock = _FakeClock()
    payload = {"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]}
    target_url = "https://api.openai.com/v1/chat/completions"

    async def _unicode_send(*_args: object, **_kwargs: object) -> httpx.Response:
        raise UnicodeEncodeError("ascii", "k\u2603", 1, 2, "ordinal not in range(128)")

    fake_client = httpx.AsyncClient()
    fake_client.send = _unicode_send  # type: ignore[method-assign]
    try:
        b1 = CircuitBreaker("openai", failure_threshold=1, cooldown_seconds=10.0, clock=clock)
        await b1.record_failure()
        clock.advance(10.0)
        assert await b1.before_request() is True
        assert b1.state == CircuitState.HALF_OPEN
        with pytest.raises(UnicodeEncodeError):
            await execute_live_json(
                fake_client, b1, payload=payload, api_key="k", target_url=target_url, pinned_ip=None
            )
        assert b1.state == CircuitState.OPEN
        assert b1._probe_in_flight is False

        b2 = CircuitBreaker("openai", failure_threshold=1, cooldown_seconds=10.0, clock=clock)
        await b2.record_failure()
        clock.advance(10.0)
        assert await b2.before_request() is True
        assert b2.state == CircuitState.HALF_OPEN
        with pytest.raises(UnicodeEncodeError):
            await open_live_stream(
                fake_client,
                b2,
                payload=payload,
                api_key="k",
                target_url=target_url,
                pinned_ip=None,
                metrics=StreamMetrics(model_served="gpt-4o"),
                request_start=0.0,
            )
        assert b2.state == CircuitState.OPEN
        assert b2._probe_in_flight is False
    finally:
        await fake_client.aclose()


async def test_non_ascii_provider_key_returns_400_without_sticking_breaker(
    crit_app: tuple[Any, httpx.AsyncClient, str],
) -> None:
    app, client, auth_key = crit_app
    clock = _FakeClock()
    registry = CircuitBreakerRegistry(failure_threshold=1, cooldown_seconds=10.0, clock=clock)
    app.state.circuit_breakers = registry
    breaker = registry.get("openai")
    await breaker.record_failure()
    clock.advance(10.0)
    assert breaker.state == CircuitState.OPEN

    # Force a raw non-ASCII header value directly via raw byte headers.
    resp = await client.post(
        "/v1/chat/completions",
        headers=[
            (b"authorization", f"Bearer {auth_key}".encode("ascii")),
            (b"x-provider-key", b"sk-bad-\xe9key"),
        ],
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 400
    assert breaker.state == CircuitState.OPEN
    assert breaker._probe_in_flight is False


def test_cors_origins_forbids_wildcard() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENV="test", CORS_ORIGINS=["*"])

    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENV="test", CORS_ORIGINS="https://app.example.com, *")


async def test_production_disables_docs_and_sets_hsts() -> None:
    app = create_app(
        Settings(
            _env_file=None,
            ENV="production",
            CORS_ORIGINS=["https://app.example.com"],
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        for doc_path in ("/docs", "/redoc", "/openapi.json"):
            resp = await client.get(doc_path)
            assert resp.status_code == 404, f"Expected 404 for {doc_path} in production"

        live = await client.get("/health/live")
        assert live.status_code == 200
        assert (
            live.headers.get("strict-transport-security")
            == "max-age=31536000; includeSubDomains"
        )


async def test_workspaces_locked_down_when_sandbox_disabled(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        ENV="production",
        DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / 'ws_lock.db'}",
        REDIS_URL="redis://localhost:6379/0",
        SANDBOX_MODE=False,
        ADMIN_API_KEY="adm_workspace_secret",
        CORS_ORIGINS=["https://app.example.com"],
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        app.state.redis = _FakeRedis()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            no_auth = await client.post("/api/workspaces", json={"name": "Anon"})
            assert no_auth.status_code == 403

            wrong_auth = await client.post(
                "/api/workspaces",
                json={"name": "Wrong"},
                headers={"Authorization": "Bearer wrong_key"},
            )
            assert wrong_auth.status_code == 403

            ok = await client.post(
                "/api/workspaces",
                json={"name": "Admin Created"},
                headers={"Authorization": "Bearer adm_workspace_secret"},
            )
            assert ok.status_code == 201


async def test_upstream_url_rejects_userinfo_and_proxy_uses_hostname(
    crit_app: tuple[Any, httpx.AsyncClient, str],
) -> None:
    fake_addrinfo = [(2, 1, 6, "", ("93.184.216.34", 443))]
    with patch("asyncio.BaseEventLoop.getaddrinfo", new=AsyncMock(return_value=fake_addrinfo)):
        with pytest.raises(ValueError, match="credentials"):
            await validate_upstream_url("https://user:pass@api.example.com/v1")

        with pytest.raises(ValueError, match="credentials"):
            await validate_upstream_url("https://token@api.example.com/v1")

        _, client, auth_key = crit_app
        resp = await client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {auth_key}",
                "X-Provider-Key": "sk-test-key",
                "X-Upstream-URL": "https://user:pass@api.example.com/v1",
            },
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
    assert resp.status_code == 400
    assert "credentials" in resp.json()["detail"].lower()
