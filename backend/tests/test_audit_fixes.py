import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import inspect, text

from app.config import Settings
from app.db.models import ApiKey, RequestLog, Tenant, generate_virtual_key
from app.db.session import create_engine, create_session_factory, init_db
from app.main import create_app
from app.pipeline.cache import SemanticCache
from app.pipeline.compressor import compress_messages
from app.pipeline.embedder import EmbeddingEngine
from app.pipeline.guard import (
    AuthContext,
    check_daily_budget,
    reserve_daily_budget,
)
from app.pipeline.redactor import (
    REDACTED_API_KEY,
    REDACTED_PASSWORD,
    REDACTED_PHONE,
    redact_text,
)
from app.pipeline.router import decide_route, is_trivial_prompt
from app.pipeline.upstream import (
    MAX_RESPONSE_BYTES,
    CircuitBreaker,
    CircuitState,
    StreamMetrics,
    UpstreamError,
    _update_metrics_from_sse_line,
    execute_live_json,
    generate_sandbox_reply,
    open_live_stream,
)
from app.routes.proxy import _finalize_and_persist, _redact_json_strings, _redact_messages


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _FakeRedis:
    """In-memory async Redis stub with basic Lua-like budget eval tracking."""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.eval_keys: list[str] = []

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

    async def eval(self, script: str, numkeys: int, *args: Any) -> list[Any]:
        keys = list(args[:numkeys])
        vals = list(args[numkeys:])
        self.eval_keys.extend(keys)
        if "INCRBYFLOAT" in script and "cap" in script:
            if numkeys == 1:
                key = keys[0]
                db_spent, est, cap = float(vals[0]), float(vals[1]), float(vals[2])
                if key not in self.kv and db_spent > 0:
                    self.kv[key] = f"{db_spent:.8f}"
                cur = float(self.kv.get(key, "0"))
                if cur + est > cap + 1e-9:
                    return [0, str(cur)]
                upd = cur + est
                self.kv[key] = f"{upd:.8f}"
                return [1, str(upd)]
            # Support 2-key tenant + key reservation Lua
            t_key, k_key = keys[0], keys[1]
            t_spent, k_spent = float(vals[0]), float(vals[1])
            est = float(vals[2])
            t_cap, k_cap = float(vals[3]), float(vals[4])
            if t_key not in self.kv and t_spent > 0:
                self.kv[t_key] = f"{t_spent:.8f}"
            if k_key not in self.kv and k_spent > 0:
                self.kv[k_key] = f"{k_spent:.8f}"
            t_cur = float(self.kv.get(t_key, "0"))
            k_cur = float(self.kv.get(k_key, "0"))
            if t_cur + est > t_cap + 1e-9 or k_cur + est > k_cap + 1e-9:
                return [0, str(t_cur)]
            self.kv[t_key] = f"{t_cur + est:.8f}"
            self.kv[k_key] = f"{k_cur + est:.8f}"
            return [1, str(t_cur + est)]
        if "INCRBYFLOAT" in script:
            for key in keys:
                if key in self.kv:
                    upd = max(0.0, float(self.kv[key]) + float(vals[0]))
                    self.kv[key] = f"{upd:.8f}"
            return [1, "0"]
        return [1, 1, 0]

    async def aclose(self) -> None:
        return None


@pytest.fixture
async def audit_app(tmp_path: Path) -> AsyncIterator[tuple[Any, httpx.AsyncClient, dict[str, Any]]]:
    db_path = tmp_path / "audit.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    await init_db(engine, sandbox_mode=True)
    session_factory = create_session_factory(engine)
    fake_redis = _FakeRedis()
    embedder = await EmbeddingEngine.create(use_test_fallback=True)
    cache = SemanticCache(redis_client=fake_redis, embedder=embedder)

    app = create_app(
        Settings(
            _env_file=None,
            ENV="test",
            SANDBOX_MODE=True,
            ADMIN_API_KEY="adm_audit_secret",
        )
    )
    app.state.db_engine = engine
    app.state.session_factory = session_factory
    app.state.redis = fake_redis
    app.state.embedder = embedder
    app.state.cache = cache
    app.state.sandbox_stream_delay_s = 0.0

    owner_raw, owner_prefix, owner_hash = generate_virtual_key()
    member_raw, member_prefix, member_hash = generate_virtual_key()
    async with session_factory() as session:
        t = Tenant(name="Audit Tenant", daily_budget_usd=5.0)
        session.add(t)
        await session.flush()
        owner = ApiKey(
            tenant_id=t.id,
            key_prefix=owner_prefix,
            key_hash=owner_hash,
            role="owner",
            daily_budget_usd=5.0,
        )
        member = ApiKey(
            tenant_id=t.id,
            key_prefix=member_prefix,
            key_hash=member_hash,
            role="member",
            daily_budget_usd=0.10,
        )
        session.add_all([owner, member])
        await session.commit()
        await session.refresh(owner)
        await session.refresh(member)

    info = {
        "tenant_id": t.id,
        "owner_key": owner_raw,
        "owner_id": owner.id,
        "member_key": member_raw,
        "member_id": member.id,
        "admin_key": "adm_audit_secret",
        "redis": fake_redis,
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield app, client, info

    http_client = getattr(app.state, "http_client", None)
    if http_client is not None:
        await http_client.aclose()
    await engine.dispose()


# --- 1. RBAC & Atomic Key Rotation (H1, H3) ---


async def test_member_cannot_list_keys_and_cannot_read_owner_traces(
    audit_app: tuple[Any, httpx.AsyncClient, dict[str, Any]],
) -> None:
    _, client, info = audit_app
    owner_hdr = {"Authorization": f"Bearer {info['owner_key']}"}
    member_hdr = {"Authorization": f"Bearer {info['member_key']}"}

    # Member blocked from GET /api/keys.
    assert (await client.get("/api/keys", headers=member_hdr)).status_code == 403
    # Owner, admin, and anonymous sandbox allowed.
    assert (await client.get("/api/keys", headers=owner_hdr)).status_code == 200
    assert (
        await client.get("/api/keys", headers={"Authorization": f"Bearer {info['admin_key']}"})
    ).status_code == 200
    assert (await client.get("/api/keys")).status_code == 200

    # Owner and member each make a request.
    r_owner = await client.post(
        "/v1/chat/completions",
        headers=owner_hdr,
        json={"model": "sandbox-frontier", "messages": [{"role": "user", "content": "OWNER_ONLY"}]},
    )
    r_member = await client.post(
        "/v1/chat/completions",
        headers=member_hdr,
        json={
            "model": "sandbox-frontier",
            "messages": [{"role": "user", "content": "MEMBER_ONLY"}],
        },
    )
    assert r_owner.status_code == 200 and r_member.status_code == 200
    owner_trace = r_owner.headers["X-Bifrost-Trace-Id"]
    member_trace = r_member.headers["X-Bifrost-Trace-Id"]

    # Member must only see its own traces, never owner's.
    m_list = (await client.get("/api/requests", headers=member_hdr)).json()
    m_ids = {item["trace_id"] for item in m_list["items"]}
    assert member_trace in m_ids
    assert owner_trace not in m_ids
    assert (await client.get(f"/api/requests/{owner_trace}", headers=member_hdr)).status_code == 404
    r_own = await client.get(f"/api/requests/{member_trace}", headers=member_hdr)
    assert r_own.status_code == 200

    # Owner sees both.
    o_list = (await client.get("/api/requests", headers=owner_hdr)).json()
    assert {item["trace_id"] for item in o_list["items"]} >= {owner_trace, member_trace}


async def test_concurrent_key_rotation_is_atomic(
    audit_app: tuple[Any, httpx.AsyncClient, dict[str, Any]],
) -> None:
    _, client, info = audit_app
    owner_hdr = {"Authorization": f"Bearer {info['owner_key']}"}
    url = f"/api/keys/{info['owner_id']}/rotate"

    r1, r2 = await asyncio.gather(
        client.post(url, headers=owner_hdr),
        client.post(url, headers=owner_hdr),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 409]


async def test_legacy_request_logs_migrates_key_id(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_req.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "CREATE TABLE request_logs ("
                "trace_id VARCHAR(64) PRIMARY KEY, "
                "tenant_id VARCHAR(64) NOT NULL, "
                "created_at DATETIME NOT NULL, "
                "profile VARCHAR(64) NOT NULL DEFAULT '', "
                "cache_status VARCHAR(32) NOT NULL DEFAULT '', "
                "similarity_score FLOAT, "
                "model_requested VARCHAR(128) NOT NULL DEFAULT '', "
                "model_served VARCHAR(128) NOT NULL DEFAULT '', "
                "escalated BOOLEAN NOT NULL DEFAULT 0, "
                "tokens_in_orig INTEGER NOT NULL DEFAULT 0, "
                "tokens_in_sent INTEGER NOT NULL DEFAULT 0, "
                "tokens_out INTEGER NOT NULL DEFAULT 0, "
                "cost_baseline_usd FLOAT NOT NULL DEFAULT 0.0, "
                "cost_actual_usd FLOAT NOT NULL DEFAULT 0.0, "
                "overhead_ms FLOAT NOT NULL DEFAULT 0.0, "
                "ttft_ms FLOAT NOT NULL DEFAULT 0.0, "
                "total_ms FLOAT NOT NULL DEFAULT 0.0, "
                "redaction_count INTEGER NOT NULL DEFAULT 0, "
                "stage_timings_json TEXT NOT NULL DEFAULT '{}', "
                "diff_payload_json TEXT NOT NULL DEFAULT '{}'"
                ")"
            )
        )
    await init_db(engine, sandbox_mode=True)
    async with engine.connect() as conn:
        cols = await conn.run_sync(
            lambda sc: {c["name"] for c in inspect(sc).get_columns("request_logs")}
        )
    assert "key_id" in cols
    await engine.dispose()


# --- 2. Input Validation, Pricing, Budgets & Upstream Caps ---


@pytest.mark.parametrize(
    "bad_model",
    ["a" * 129, "../gpt-4o", "gpt-4o/../../evil", "gpt 4o", "gpt-4o?foo=bar"],
)
async def test_invalid_model_name_rejected(
    audit_app: tuple[Any, httpx.AsyncClient, dict[str, Any]],
    bad_model: str,
) -> None:
    _, client, info = audit_app
    resp = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {info['owner_key']}"},
        json={"model": bad_model, "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code in {400, 422}


async def test_invalid_profile_and_sampling_param_types_rejected(
    audit_app: tuple[Any, httpx.AsyncClient, dict[str, Any]],
) -> None:
    _, client, info = audit_app
    hdr = {"Authorization": f"Bearer {info['owner_key']}"}
    bad_profile = await client.post(
        "/v1/chat/completions",
        headers={**hdr, "X-Bifrost-Profile": "turbo"},
        json={"model": "sandbox-frontier", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert bad_profile.status_code == 400

    for bad_field in (
        {"temperature": "0.9"},
        {"top_p": True},
        {"n": "2"},
        {"max_tokens": "100"},
        {"max_completion_tokens": -5},
        {"presence_penalty": "bad"},
        {"frequency_penalty": "bad"},
    ):
        resp = await client.post(
            "/v1/chat/completions",
            headers=hdr,
            json={
                "model": "sandbox-frontier",
                "messages": [{"role": "user", "content": "hi"}],
                **bad_field,
            },
        )
        assert resp.status_code == 422, f"Expected 422 for {bad_field}, got {resp.status_code}"


async def test_unregistered_model_pricing_and_rejection(
    audit_app: tuple[Any, httpx.AsyncClient, dict[str, Any]],
) -> None:
    app, client, info = audit_app
    hdr = {"Authorization": f"Bearer {info['owner_key']}"}

    # Without X-Upstream-URL -> HTTP 400.
    denied = await client.post(
        "/v1/chat/completions",
        headers=hdr,
        json={"model": "my-custom-llama", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert denied.status_code == 400

    # With X-Upstream-URL -> allowed through with 0.0 cost instead of fake gpt-4o pricing.
    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                json={
                    "id": "c-custom",
                    "object": "chat.completion",
                    "model": "my-custom-llama",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "ok"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 1000},
                },
            )
        )
    )
    fake_addrinfo = [(2, 1, 6, "", ("93.184.216.34", 443))]
    with patch("asyncio.BaseEventLoop.getaddrinfo", new=AsyncMock(return_value=fake_addrinfo)):
        ok = await client.post(
            "/v1/chat/completions",
            headers={
                **hdr,
                "X-Provider-Key": "sk-custom",
                "X-Upstream-URL": "https://api.example.com/v1",
            },
            json={"model": "my-custom-llama", "messages": [{"role": "user", "content": "hi"}]},
        )
    assert ok.status_code == 200
    trace_id = ok.headers["X-Bifrost-Trace-Id"]
    async with app.state.session_factory() as session:
        log = await session.get(RequestLog, trace_id)
        assert log is not None
        assert log.cost_baseline_usd == 0.0
        assert log.cost_actual_usd == 0.0


async def test_sandbox_mode_skips_budget_reservation_for_virtual_keys(
    audit_app: tuple[Any, httpx.AsyncClient, dict[str, Any]],
) -> None:
    _, client, info = audit_app
    reserve_spy = AsyncMock(return_value=("2027-01-02", 0.5))
    with patch("app.routes.proxy.reserve_daily_budget", new=reserve_spy):
        resp = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {info['member_key']}"},
            json={
                "model": "gpt-4o",
                "messages": [{"role": "user", "content": "Mock sandbox request."}],
            },
        )
    assert resp.status_code == 200
    assert reserve_spy.await_count == 0


async def test_per_key_budget_isolated_from_other_keys_on_same_tenant(
    audit_app: tuple[Any, httpx.AsyncClient, dict[str, Any]],
) -> None:
    app, _, info = audit_app
    redis = info["redis"]
    key_a = AuthContext(
        tenant_id=info["tenant_id"],
        key_id="key-a",
        rpm_limit=60,
        daily_budget_usd=0.10,
        is_sandbox=False,
    )
    key_b = AuthContext(
        tenant_id=info["tenant_id"],
        key_id="key-b",
        rpm_limit=60,
        daily_budget_usd=0.10,
        is_sandbox=False,
    )
    # Seed DB with key-a having spent its full $0.10 while key-b spent $0.00.
    async with app.state.session_factory() as session:
        session.add(
            RequestLog(
                trace_id="trace-key-a-spent",
                tenant_id=info["tenant_id"],
                key_id="key-a",
                cost_actual_usd=0.10,
            )
        )
        await session.commit()
        with pytest.raises(Exception) as exc:
            await check_daily_budget(session, key_a)
        assert getattr(exc.value, "status_code", None) == 429

        # Unused key-b on the same tenant MUST NOT be falsely 429'd!
        db_spent_b, snap_date_b = await check_daily_budget(session, key_b)
        assert db_spent_b == pytest.approx(0.0)
        res_b = await reserve_daily_budget(
            redis,
            key_b,
            0.05,
            db_spent_usd=db_spent_b,
            snapshot_date=snap_date_b,
        )
        assert res_b is not None
        assert any(f"bf:budget:key:key-b:{snap_date_b}" in k for k in redis.eval_keys)


async def test_incomplete_stream_zeroes_savings_and_cost(
    audit_app: tuple[Any, httpx.AsyncClient, dict[str, Any]],
) -> None:
    app, _, info = audit_app
    ctx = {
        "session_factory": app.state.session_factory,
        "cache": None,
        "bypass": True,
        "mode": "live",
        "route_mode": "auto",
        "redis": info["redis"],
        "budget_reservation": None,
        "budget_settled": False,
        "accounting_date": "2027-01-02",
        "upstream_host": "",
        "is_anon_byok": False,
        "trace_id": "trace-incomplete",
        "tenant_id": info["tenant_id"],
        "key_id": info["owner_id"],
        "model_requested": "gpt-4o",
        "cache_status": "MISS",
        "profile": "balanced",
        "similarity_score": None,
        "tokens_in_orig": 500,
        "redaction_count": 0,
        "stage_timings": {},
        "redacted_messages": [],
        "cache_params": {},
        "miss_vector": None,
        "overhead_ms": 1.0,
        "escalated": False,
        "complexity_score": 0.1,
        "diff_payload": {},
    }
    await _finalize_and_persist(
        ctx,
        provider="openai",
        model_served="gpt-4o-mini",
        status_code=200,
        stream_completed=False,
        tokens_in_sent=200,
        tokens_out=50,
        ttft_ms=5.0,
        total_ms=10.0,
        finish_reasons=["stop"],
    )
    async with app.state.session_factory() as session:
        log = await session.get(RequestLog, "trace-incomplete")
        assert log is not None
        assert log.cost_baseline_usd == 0.0
        assert log.cost_actual_usd == 0.0
        assert log.tokens_in_sent == log.tokens_in_orig


async def test_live_stream_forces_include_usage_and_counts_tool_calls() -> None:
    captured_payload: dict[str, Any] = {}

    class _ToolStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield (
                b'data: {"model":"gpt-4o","choices":[{"index":0,"delta":{"tool_calls":'
                b'[{"index":0,"function":{"name":"search_docs","arguments":"{\\"q\\":\\"x\\"}"}}]}}]}\n\n'
            )
            yield b"data: [DONE]\n\n"

    def _handler(req: httpx.Request) -> httpx.Response:
        captured_payload.update(json.loads(req.content))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=_ToolStream(),
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    breaker = CircuitBreaker("openai")
    metrics = StreamMetrics(model_served="gpt-4o")
    try:
        status, stream = await open_live_stream(
            client,
            breaker,
            payload={"model": "gpt-4o", "messages": [{"role": "user", "content": "search"}]},
            api_key="sk-test",
            target_url="https://api.openai.com/v1/chat/completions",
            pinned_ip=None,
            metrics=metrics,
            request_start=0.0,
        )
        assert status == 200
        assert captured_payload.get("stream_options") == {"include_usage": True}
        assert not isinstance(stream, dict)
        async for _ in stream:
            pass
        assert metrics.output_tokens > 0
    finally:
        await client.aclose()


async def test_upstream_response_byte_cap_and_pool_timeout_breaker() -> None:
    big_body = b'{"data":"' + (b"a" * (MAX_RESPONSE_BYTES + 1024)) + b'"}'
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=big_body))
    )
    breaker = CircuitBreaker("openai")
    try:
        with pytest.raises(UpstreamError) as exc:
            await execute_live_json(
                client,
                breaker,
                payload={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
                api_key="sk-test",
                target_url="https://api.openai.com/v1/chat/completions",
                pinned_ip=None,
            )
        assert exc.value.status_code == 502
    finally:
        await client.aclose()

    # PoolTimeout must NOT increment consecutive_failures on shared circuit breaker.
    async def _pool_timeout(*_args: Any, **_kwargs: Any) -> httpx.Response:
        raise httpx.PoolTimeout("pool exhausted")

    pool_client = httpx.AsyncClient()
    pool_client.send = _pool_timeout  # type: ignore[method-assign]
    b_pool = CircuitBreaker("openai", failure_threshold=1)
    try:
        with pytest.raises(UpstreamError) as exc_pool:
            await execute_live_json(
                pool_client,
                b_pool,
                payload={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
                api_key="sk-test",
                target_url="https://api.openai.com/v1/chat/completions",
                pinned_ip=None,
            )
        assert exc_pool.value.status_code == 503
        assert b_pool.state == CircuitState.CLOSED
        assert b_pool.consecutive_failures == 0
    finally:
        await pool_client.aclose()

    # StreamMetrics stops buffering above MAX_RESPONSE_BYTES and marks cacheable=False
    # without setting saw_error or preventing normal stream completion/billing.
    m = StreamMetrics(model_served="gpt-4o")
    huge_chunk = "x" * (MAX_RESPONSE_BYTES + 500)
    _update_metrics_from_sse_line(
        f'data: {json.dumps({"choices": [{"delta": {"content": huge_chunk}}]})}',
        m,
        0.0,
    )
    _update_metrics_from_sse_line("data: [DONE]", m, 0.0)
    assert m.cacheable is False
    assert m.saw_error is False
    assert m.completed is True
    assert m._output_chunks == []


async def test_overflow_stream_skips_cache_but_still_bills_and_settles(
    audit_app: tuple[Any, httpx.AsyncClient, dict[str, Any]],
) -> None:
    app, _, info = audit_app
    fake_cache = AsyncMock()
    reconcile_mock = AsyncMock()
    ctx = {
        "session_factory": app.state.session_factory,
        "cache": fake_cache,
        "bypass": False,
        "mode": "live",
        "route_mode": "auto",
        "redis": info["redis"],
        "budget_reservation": ("2027-01-02", 0.50),
        "budget_settled": False,
        "accounting_date": "2027-01-02",
        "upstream_host": "",
        "is_anon_byok": False,
        "trace_id": "trace-overflow-bill",
        "tenant_id": info["tenant_id"],
        "key_id": info["owner_id"],
        "model_requested": "gpt-4o",
        "cache_status": "MISS",
        "profile": "balanced",
        "similarity_score": None,
        "tokens_in_orig": 500,
        "redaction_count": 0,
        "stage_timings": {},
        "redacted_messages": [{"role": "user", "content": "long output"}],
        "cache_params": {},
        "miss_vector": None,
        "overhead_ms": 1.0,
        "escalated": False,
        "complexity_score": 0.9,
        "diff_payload": {},
    }
    with patch("app.routes.proxy.reconcile_daily_budget", new=reconcile_mock):
        await _finalize_and_persist(
            ctx,
            provider="openai",
            model_served="gpt-4o",
            status_code=200,
            stream_completed=True,
            tokens_in_sent=500,
            tokens_out=2000,
            ttft_ms=10.0,
            total_ms=100.0,
            finish_reasons=["stop"],
            completion={"choices": [{"message": {"content": "huge"}}]},
            cacheable=False,
        )
    assert fake_cache.store.await_count == 0
    assert reconcile_mock.await_count == 1
    assert reconcile_mock.await_args.args[4] > 0.0
    async with app.state.session_factory() as session:
        log = await session.get(RequestLog, "trace-overflow-bill")
        assert log is not None
        assert log.cost_actual_usd > 0.0


# --- 3. Redactor, Router, Compressor & Sandbox Quality ---


def test_redactor_anchors_keys_and_adds_new_patterns() -> None:
    clean_dict, cnt, _ = _redact_json_strings(
        {
            "secretary": "Alice Johnson",
            "password_policy": "min 12 chars",
            "db_password": "realpassword123",
            "pwd": "shortpassword",
            "token": "my_secret_value_1",
        }
    )
    assert clean_dict["secretary"] == "Alice Johnson"
    assert clean_dict["password_policy"] == "min 12 chars"
    assert clean_dict["db_password"] == "[REDACTED_SECRET]"
    assert clean_dict["pwd"] == "[REDACTED_SECRET]"
    assert clean_dict["token"] == "[REDACTED_SECRET]"
    assert cnt == 3

    slack_tok = "xoxb-" + "1234567890-abcdef123456"
    stripe_tok = "sk_live_" + "51H1234567890abcdef"
    sample = (
        f"db_password=supersecret123 slack={slack_tok} stripe={stripe_tok} "
        f"url=https://admin:mysecretpass@api.example.com/v1 "
        f"phone=+91 9876543210 contact me at 9876543211"
    )
    res = redact_text(sample)
    assert "supersecret123" not in res.redacted_text
    assert slack_tok not in res.redacted_text
    assert stripe_tok not in res.redacted_text
    assert "mysecretpass" not in res.redacted_text
    assert "9876543210" not in res.redacted_text
    assert "9876543211" not in res.redacted_text
    assert REDACTED_PASSWORD in res.redacted_text
    assert REDACTED_API_KEY in res.redacted_text
    assert REDACTED_PHONE in res.redacted_text

    # Recursive redaction covers function_call.arguments, message name, input_text.
    msgs, m_cnt, _ = _redact_messages(
        [
            {
                "role": "assistant",
                "name": "alice@example.com",
                "content": [{"type": "input_text", "text": f"token={slack_tok}"}],
                "function_call": {"name": "f", "arguments": '{"pwd": "secretpassword"}'},
            }
        ]
    )
    assert m_cnt >= 3
    assert "alice@example.com" not in msgs[0]["name"]
    assert slack_tok not in msgs[0]["content"][0]["text"]
    assert "secretpassword" not in msgs[0]["function_call"]["arguments"]

    # Depth >= 32 replaces string leaves rather than leaking unredacted secrets.
    deep: Any = "sk_live_deep_secret_value"
    for _ in range(36):
        deep = {"n": deep}
    red_deep, _, _ = _redact_json_strings(deep)
    assert "sk_live_deep_secret_value" not in json.dumps(red_deep)


def test_is_trivial_prompt_narrowed_to_greetings_and_acks() -> None:
    for greeting in ("hi", "hello", "hey!", "thanks", "thank you", "ok", "okay", "good morning"):
        assert is_trivial_prompt([{"role": "user", "content": greeting}]) is True
    for action in ("yes do it", "fix it", "continue", "run tests", "delete it"):
        assert is_trivial_prompt([{"role": "user", "content": action}]) is False


async def test_proxy_passes_token_count_none_to_router(
    audit_app: tuple[Any, httpx.AsyncClient, dict[str, Any]],
) -> None:
    app, client, info = audit_app
    seen_token_counts: list[int | None] = []

    class _SpyRouter:
        is_loaded = True

        def needs_embedding(self, **_kwargs: Any) -> bool:
            return False

        async def route(self, *_args: Any, **kwargs: Any) -> Any:
            seen_token_counts.append(kwargs.get("token_count"))
            return decide_route(
                model_requested=kwargs["model_requested"],
                profile=kwargs.get("profile"),
                complexity_score=0.1,
            )

    app.state.router = _SpyRouter()
    resp = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {info['owner_key']}"},
        json={
            "model": "gpt-4o",
            "messages": [
                {"role": "system", "content": "Long system prompt " * 20},
                {"role": "user", "content": "Summarize HTTP/2."},
            ],
        },
    )
    assert resp.status_code == 200
    assert seen_token_counts == [None]


def test_compressor_developer_role_and_aggressive_only_lossy_ops() -> None:
    dev_msg = "Hello there,   actually basically please note that you MUST obey invariants."
    long_user = ("Actually honestly really very quite basically " * 25) + "explain TLS."
    res_bal = compress_messages(
        [
            {"role": "developer", "content": dev_msg},
            {"role": "user", "content": long_user},
        ],
        profile="balanced",
    )
    # Developer role never mutated.
    assert res_bal.messages[0]["content"] == dev_msg
    # Balanced profile must NOT delete filler words.
    assert "actually" in res_bal.messages[1]["content"].lower()
    assert "honestly" in res_bal.messages[1]["content"].lower()

    # Balanced must NOT dedupe old turns; aggressive does.
    repeated = [
        {"role": "user", "content": "Repeat me please for turn history"},
        {"role": "assistant", "content": "A1"},
        {"role": "user", "content": "Turn 2"},
        {"role": "assistant", "content": "A2"},
        {"role": "user", "content": "Turn 3"},
        {"role": "assistant", "content": "A3"},
        {"role": "user", "content": "Turn 4"},
        {"role": "user", "content": "Repeat me please for turn history"},
    ]
    assert len(compress_messages(repeated, profile="balanced").messages) == len(repeated)
    assert len(compress_messages(repeated, profile="aggressive").messages) < len(repeated)


def test_sandbox_reply_prefixed_and_exact_preset_matching() -> None:
    exact = generate_sandbox_reply(
        [{"role": "user", "content": "What is the capital of Japan?"}], "gpt-4o-mini"
    )
    assert exact.startswith("[Bifrost Sandbox]")
    assert "Tokyo" in exact

    # Loose substring containing "capital of japan" inside a larger prompt must NOT hit preset.
    loose = generate_sandbox_reply(
        [{"role": "user", "content": "Compare the capital of Japan to Seoul in population."}],
        "gpt-4o-mini",
    )
    assert loose.startswith("[Bifrost Sandbox]")
    assert "No external LLM API was called" in loose
