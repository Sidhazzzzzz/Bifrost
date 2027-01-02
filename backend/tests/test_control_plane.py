import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport

from app.config import Settings
from app.db.models import ApiKey, RequestLog, Tenant, generate_virtual_key
from app.main import create_app
from app.pipeline.cache import SemanticCache
from app.pipeline.embedder import EmbeddingEngine
from app.pipeline.router import decide_route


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
        bucket = self.zsets.setdefault(key, {})
        bucket.update(mapping)
        return len(mapping)

    async def zremrangebyrank(self, key: str, start: int, end: int) -> int:
        return 0

    async def zrevrange(self, key: str, start: int, end: int) -> list[str]:
        bucket = self.zsets.get(key, {})
        ordered = sorted(bucket.items(), key=lambda kv: kv[1], reverse=True)
        return [k for k, _ in ordered[start : end + 1]]

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    async def eval(self, *args: Any, **kwargs: Any) -> int:
        return 1

    async def aclose(self) -> None:
        return None


class _StubRouter:
    def __init__(self, score: float = 0.1) -> None:
        self.score = score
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
            complexity_score=self.score,
            tools=tools,
            route_mode=route_mode,
        )


@pytest.fixture
async def cp_app(tmp_path: Path) -> AsyncIterator[Any]:
    os.environ["BIFROST_TEST_EMBEDDER"] = "1"
    cfg = Settings(
        ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / 'cp_test.db'}",
        REDIS_URL="redis://localhost:6379/0",
        SANDBOX_MODE=True,
        ADMIN_API_KEY="adm_secret_test_key",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        fake_redis = _FakeRedis()
        app.state.redis = fake_redis
        app.state.embedder = await EmbeddingEngine.create(use_test_fallback=True)
        app.state.cache = SemanticCache(redis_client=fake_redis, embedder=app.state.embedder)
        app.state.router = _StubRouter(score=0.1)
        app.state.sandbox_stream_delay_s = 0.0
        yield app


@pytest.mark.asyncio
async def test_overview_timeseries_and_trace_inspector(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Mint an authenticated virtual key scoped to sandbox so L1 cache is active.
        key_resp = await client.post(
            "/api/keys",
            json={"rpm_limit": 60, "daily_budget_usd": 5.0},
            headers={"Authorization": "Bearer adm_secret_test_key"},
        )
        assert key_resp.status_code == 201
        auth_hdr = {"Authorization": f"Bearer {key_resp.json()['api_key']}"}

        # 1) Cache miss + fast route + verbose prompt for compression.
        verbose = (
            "Hello there, please can you kindly basically actually help explain simply "
            "what photosynthesis is in plants and why chlorophyll appears green?"
        )
        r1 = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": verbose}]},
            headers={**auth_hdr, "X-Bifrost-Profile": "balanced"},
        )
        assert r1.status_code == 200
        assert r1.headers["X-Bifrost-Model-Served"] == "gpt-4o-mini"

        # 2) Exact L1 cache hit.
        r2 = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": verbose}]},
            headers={**auth_hdr, "X-Bifrost-Profile": "balanced"},
        )
        assert r2.status_code == 200
        assert r2.headers["X-Bifrost-Cache"] == "L1_EXACT"

        # 3) Complex frontier route (high complexity score).
        cp_app.state.router.score = 0.92
        r3 = await client.post(
            "/v1/chat/completions",
            json={
                "model": "gpt-4o",
                "messages": [{"role": "user", "content": "Prove Dijkstra correctness."}],
            },
            headers={
                **auth_hdr,
                "X-Bifrost-Profile": "quality",
                "X-Bifrost-Cache-Bypass": "true",
            },
        )
        assert r3.status_code == 200
        assert r3.headers["X-Bifrost-Model-Served"] == "gpt-4o"

        overview = (await client.get("/api/metrics/overview?days=7")).json()
        assert overview["total_requests"] == 3
        assert overview["cache_hits_l1"] == 1
        assert overview["cache_hits_l2"] == 0
        assert overview["cache_hit_rate"] == pytest.approx(1 / 3, abs=1e-3)
        assert overview["tokens_saved"] > 0
        assert overview["cost_saved_usd"] > 0.0
        assert overview["routing_breakdown"]["fast"] == 1
        assert overview["routing_breakdown"]["frontier"] == 1
        assert overview["routing_breakdown"]["cached"] == 1

        ts = (await client.get("/api/metrics/timeseries?days=14")).json()
        assert len(ts["series"]) == 14
        assert sum(pt["requests"] for pt in ts["series"]) == 3
        assert sum(pt["cache_hits"] for pt in ts["series"]) == 1

        # Pagination + filters.
        page = (await client.get("/api/requests?limit=2&offset=0")).json()
        assert page["total"] == 3
        assert len(page["items"]) == 2
        assert isinstance(page["items"][0]["stage_timings"], dict)
        # H1: anonymous sandbox reads omit diff_payload prompt previews.
        assert page["items"][0]["diff_payload"] == {}

        filtered = (await client.get("/api/requests?cache_status=L1_EXACT")).json()
        assert filtered["total"] == 1
        assert filtered["items"][0]["trace_id"] == r2.headers["X-Bifrost-Trace-Id"]

        detail = await client.get(f"/api/requests/{r1.headers['X-Bifrost-Trace-Id']}")
        assert detail.status_code == 200
        assert detail.json()["model_served"] == "gpt-4o-mini"
        assert detail.json()["diff_payload"] == {}

        # Admin caller still sees diff_payload prompt previews on sandbox traces.
        adm_detail = await client.get(
            f"/api/requests/{r1.headers['X-Bifrost-Trace-Id']}",
            headers={"Authorization": "Bearer adm_secret_test_key"},
        )
        assert adm_detail.status_code == 200
        assert "original_preview" in adm_detail.json()["diff_payload"]


@pytest.mark.asyncio
async def test_tenant_isolation_and_admin_header(cp_app: Any) -> None:
    raw_b, prefix_b, hash_b = generate_virtual_key()
    async with cp_app.state.session_factory() as session:
        session.add(Tenant(id="tenant-b", name="Tenant B"))
        await session.flush()
        session.add(
            ApiKey(
                tenant_id="tenant-b",
                key_prefix=prefix_b,
                key_hash=hash_b,
                rpm_limit=60,
                daily_budget_usd=5.0,
            )
        )
        await session.commit()

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Sandbox creates a trace.
        r_a = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Hi A"}]},
        )
        trace_a = r_a.headers["X-Bifrost-Trace-Id"]

        # Tenant B cannot read Tenant A/sandbox trace.
        denied = await client.get(
            f"/api/requests/{trace_a}",
            headers={"Authorization": f"Bearer {raw_b}"},
        )
        assert denied.status_code == 404

        # Admin key with X-Tenant-Id can inspect both scopes cleanly.
        adm_b = await client.get(
            f"/api/requests/{trace_a}",
            headers={
                "Authorization": "Bearer adm_secret_test_key",
                "X-Tenant-Id": "tenant-b",
            },
        )
        assert adm_b.status_code == 404

        adm_sb = await client.get(
            f"/api/requests/{trace_a}",
            headers={
                "Authorization": "Bearer adm_secret_test_key",
                "X-Tenant-Id": "sandbox",
            },
        )
        assert adm_sb.status_code == 200


@pytest.mark.asyncio
async def test_virtual_key_lifecycle_and_system_status(cp_app: Any) -> None:
    admin_hdr = {"Authorization": "Bearer adm_secret_test_key"}
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # H1: anonymous sandbox callers cannot mint or revoke keys.
        anon_create = await client.post(
            "/api/keys", json={"rpm_limit": 30, "daily_budget_usd": 2.0}
        )
        assert anon_create.status_code == 403
        anon_del = await client.delete("/api/keys/some-key-id")
        assert anon_del.status_code == 403

        bad = await client.post(
            "/api/keys",
            json={"rpm_limit": 0, "daily_budget_usd": 5.0},
            headers=admin_hdr,
        )
        assert bad.status_code == 422

        created = await client.post(
            "/api/keys",
            json={"rpm_limit": 120, "daily_budget_usd": 25.0},
            headers=admin_hdr,
        )
        assert created.status_code == 201
        body = created.json()
        raw_key = body["api_key"]
        key_id = body["id"]
        assert raw_key.startswith("bf_live_")
        assert "key_hash" not in body

        # Key authenticates proxy call.
        proxy_ok = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Key check"}]},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert proxy_ok.status_code == 200

        # List never leaks raw key or key_hash.
        listed = (await client.get("/api/keys")).json()
        assert len(listed) == 1
        assert "api_key" not in listed[0]
        assert "key_hash" not in listed[0]
        assert listed[0]["id"] == key_id
        assert listed[0]["revoked_at"] is None

        # Revoke key (admin) -> subsequent proxy call fails with 401.
        revoked = await client.delete(f"/api/keys/{key_id}", headers=admin_hdr)
        assert revoked.status_code == 200
        assert revoked.json()["revoked_at"] is not None

        proxy_denied = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "After revoke"}]},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert proxy_denied.status_code == 401

        # Trigger a circuit breaker failure so snapshot contains real provider data.
        breaker = cp_app.state.circuit_breakers.get("openai")
        await breaker.record_failure()

        status = (await client.get("/api/system/status")).json()
        assert status["sandbox_mode"] is True
        assert status["embedder_mode"] == "test_fallback"
        assert status["router_ready"] is True
        assert "cache_entries_in_memory" in status
        assert status["circuit_breakers"]["openai"]["state"] == "closed"
        assert status["circuit_breakers"]["openai"]["consecutive_failures"] == 1
        assert status["circuit_breakers"]["openai"]["seconds_until_retry"] == 0


@pytest.mark.asyncio
async def test_key_limit_escalation_blocked_for_non_admin(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ws = (await client.post("/api/workspaces", json={"name": "Capped WS"})).json()
        ws_hdr = {"Authorization": f"Bearer {ws['api_key']}"}

        # Exceeding caller RPM (60) or tenant daily budget (5.0) must be rejected with 403.
        over_rpm = await client.post(
            "/api/keys",
            json={"rpm_limit": 200, "daily_budget_usd": 5.0},
            headers=ws_hdr,
        )
        assert over_rpm.status_code == 403

        over_budget = await client.post(
            "/api/keys",
            json={"rpm_limit": 60, "daily_budget_usd": 50.0},
            headers=ws_hdr,
        )
        assert over_budget.status_code == 403

        within = await client.post(
            "/api/keys",
            json={"rpm_limit": 30, "daily_budget_usd": 2.5},
            headers=ws_hdr,
        )
        assert within.status_code == 201


@pytest.mark.asyncio
async def test_sandbox_false_requires_auth(tmp_path: Path) -> None:
    os.environ["BIFROST_TEST_EMBEDDER"] = "1"
    cfg = Settings(
        ENV="prod",
        DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / 'prod_test.db'}",
        REDIS_URL="redis://localhost:6379/0",
        SANDBOX_MODE=False,
        ADMIN_API_KEY="adm_prod_secret",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        app.state.redis = _FakeRedis()
        app.state.embedder = await EmbeddingEngine.create(use_test_fallback=True)
        app.state.cache = SemanticCache(
            redis_client=app.state.redis, embedder=app.state.embedder
        )
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            for path in (
                "/api/metrics/overview",
                "/api/metrics/timeseries",
                "/api/requests",
                "/api/keys",
                "/api/system/status",
            ):
                resp = await client.get(path)
                assert resp.status_code == 401, f"Expected 401 for {path}, got {resp.status_code}"

            # Admin key succeeds.
            ok = await client.get(
                "/api/system/status",
                headers={"Authorization": "Bearer adm_prod_secret"},
            )
            assert ok.status_code == 200


@pytest.mark.asyncio
async def test_workspace_creation_isolation_and_redacted_logs(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ws_a = await client.post("/api/workspaces", json={"name": "  Alpha Team  "})
        assert ws_a.status_code == 201
        a = ws_a.json()
        assert a["name"] == "Alpha Team"
        assert a["tenant_id"].startswith("ws_")
        assert a["api_key"].startswith("bf_live_")
        assert a["api_key"].startswith(a["key_prefix"])

        ws_b = await client.post("/api/workspaces", json={"name": "Beta Team"})
        assert ws_b.status_code == 201
        b = ws_b.json()
        assert b["tenant_id"] != a["tenant_id"]

        bad_ws = await client.post("/api/workspaces", json={"name": "   "})
        assert bad_ws.status_code == 422

        hdr_a = {"Authorization": f"Bearer {a['api_key']}"}
        hdr_b = {"Authorization": f"Bearer {b['api_key']}"}

        # Workspace A sends a prompt containing PII and a secret.
        secret_email = "private-alice@example.com"
        secret_key = "sk-proj-999988887777666655554444"
        r_a = await client.post(
            "/v1/chat/completions",
            json={
                "model": "gpt-4o",
                "messages": [
                    {
                        "role": "user",
                        "content": f"Contact {secret_email} with key {secret_key} please.",
                    }
                ],
            },
            headers=hdr_a,
        )
        assert r_a.status_code == 200
        trace_a = r_a.headers["X-Bifrost-Trace-Id"]

        # Workspace A sees its own data.
        assert (await client.get("/api/metrics/overview", headers=hdr_a)).json()[
            "total_requests"
        ] == 1
        assert (await client.get(f"/api/requests/{trace_a}", headers=hdr_a)).status_code == 200
        keys_a = (await client.get("/api/keys", headers=hdr_a)).json()
        assert len(keys_a) == 1
        assert "api_key" not in keys_a[0]
        assert "key_hash" not in keys_a[0]

        # Sandbox and Workspace B are 100% isolated from Workspace A.
        assert (await client.get("/api/metrics/overview")).json()["total_requests"] == 0
        assert (await client.get(f"/api/requests/{trace_a}")).status_code == 404
        assert (await client.get("/api/metrics/overview", headers=hdr_b)).json()[
            "total_requests"
        ] == 0
        assert (await client.get("/api/requests", headers=hdr_b)).json()["total"] == 0
        assert (await client.get(f"/api/requests/{trace_a}", headers=hdr_b)).status_code == 404
        assert (
            await client.delete(f"/api/keys/{keys_a[0]['id']}", headers=hdr_b)
        ).status_code == 404

        # Admin key can still audit Workspace A.
        adm_a = await client.get(
            f"/api/requests/{trace_a}",
            headers={"Authorization": "Bearer adm_secret_test_key", "X-Tenant-Id": a["tenant_id"]},
        )
        assert adm_a.status_code == 200

        # RequestLog diff payload contains ONLY redacted text, never raw PII or secrets.
        async with cp_app.state.session_factory() as session:
            log = await session.get(RequestLog, trace_a)
            assert log is not None
            raw_json = log.diff_payload_json or ""
            assert secret_email not in raw_json
            assert secret_key not in raw_json


@pytest.mark.asyncio
async def test_workspace_creation_ip_rate_limited(cp_app: Any) -> None:
    calls = 0

    async def _rate_limited_eval(*args: Any, **kwargs: Any) -> list[int]:
        nonlocal calls
        calls += 1
        if calls > 5:
            return [0, 5, 42]
        return [1, calls, 0]

    cp_app.state.redis.eval = _rate_limited_eval

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for i in range(5):
            r = await client.post("/api/workspaces", json={"name": f"WS {i}"})
            assert r.status_code == 201
        blocked = await client.post("/api/workspaces", json={"name": "WS 6"})
        assert blocked.status_code == 429
        assert blocked.headers["Retry-After"] == "42"


@pytest.mark.asyncio
async def test_workspace_creation_uses_cf_connecting_ip(cp_app: Any) -> None:
    seen_keys: list[str] = []

    async def _capture_eval(_script: str, _numkeys: int, key: str, *args: Any) -> list[int]:
        seen_keys.append(key)
        return [1, 1, 0]

    cp_app.state.redis.eval = _capture_eval
    spoofed_headers = {
        "CF-Connecting-IP": "203.0.113.10",
        "True-Client-IP": "198.51.100.20",
        "X-Forwarded-For": "192.0.2.30, 10.0.0.1",
    }

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Default TRUST_CF_HEADERS=False ignores CF-Connecting-IP / True-Client-IP.
        assert cp_app.state.settings.TRUST_CF_HEADERS is False
        r_untrusted = await client.post(
            "/api/workspaces",
            json={"name": "Untrusted CF Workspace"},
            headers=spoofed_headers,
        )
        assert r_untrusted.status_code == 201

        cp_app.state.settings.TRUST_CF_HEADERS = True
        r_trusted = await client.post(
            "/api/workspaces",
            json={"name": "CF IP Workspace"},
            headers=spoofed_headers,
        )
        assert r_trusted.status_code == 201
    assert len(seen_keys) == 2
    assert "10.0.0.1" in seen_keys[0]
    assert "203.0.113.10" not in seen_keys[0]
    assert "203.0.113.10" in seen_keys[1]
    assert "198.51.100.20" not in seen_keys[1]
    assert "192.0.2.30" not in seen_keys[1]


@pytest.mark.asyncio
async def test_workspace_creation_uses_rightmost_xff_hop(cp_app: Any) -> None:
    seen_keys: list[str] = []

    async def _capture_eval(_script: str, _numkeys: int, key: str, *args: Any) -> list[int]:
        seen_keys.append(key)
        return [1, 1, 0]

    cp_app.state.redis.eval = _capture_eval

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/api/workspaces",
            json={"name": "XFF Workspace"},
            headers={"X-Forwarded-For": "192.0.2.99, 198.51.100.44"},
        )
        assert r.status_code == 201
    assert len(seen_keys) == 1
    assert "198.51.100.44" in seen_keys[0]
    assert "192.0.2.99" not in seen_keys[0]


@pytest.mark.asyncio
async def test_request_log_composite_index_and_sql_overview_p95(cp_app: Any) -> None:
    index_map = {
        idx.name: [col.name for col in idx.columns] for idx in RequestLog.__table__.indexes
    }
    assert index_map.get("ix_request_logs_tenant_created") == ["tenant_id", "created_at"]

    # Seed 20 rows directly with known overheads (1.0 .. 20.0), mixed cache/routing/escalations.
    async with cp_app.state.session_factory() as session:
        for i in range(1, 21):
            cache_status = "L1_EXACT" if i == 1 else ("L2_SEMANTIC" if i == 2 else "MISS")
            escalated = i == 3
            model_served = "gpt-4o-mini" if i % 2 == 0 and i > 2 else "gpt-4o"
            session.add(
                RequestLog(
                    trace_id=f"trace-{i:03d}",
                    tenant_id="sandbox",
                    profile="balanced",
                    cache_status=cache_status,
                    model_requested="gpt-4o",
                    model_served=model_served,
                    escalated=escalated,
                    tokens_in_orig=100,
                    tokens_in_sent=0 if i <= 2 else 80,
                    tokens_out=20,
                    cost_baseline_usd=0.01,
                    cost_actual_usd=0.0 if i <= 2 else 0.005,
                    overhead_ms=float(i),
                    ttft_ms=float(i * 2),
                    total_ms=float(i * 3),
                    redaction_count=1 if i == 4 else 0,
                    diff_payload_json='{"huge":"payload"}',
                )
            )
        await session.commit()

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ov = (await client.get("/api/metrics/overview?days=7")).json()
        assert ov["total_requests"] == 20
        assert ov["cache_hits_l1"] == 1
        assert ov["cache_hits_l2"] == 1
        assert ov["cache_hit_rate"] == pytest.approx(0.1, abs=1e-4)
        assert ov["tokens_orig"] == 2000
        assert ov["tokens_sent"] == 1440
        assert ov["tokens_saved"] == 560
        assert ov["cost_saved_usd"] == pytest.approx(0.11, abs=1e-6)
        assert ov["avg_overhead_ms"] == pytest.approx(10.5, abs=1e-2)
        # ceil(0.95 * 20) - 1 = 18 -> 19th item (1-based) = 19.0
        assert ov["p95_overhead_ms"] == pytest.approx(19.0, abs=1e-2)
        assert ov["avg_ttft_ms"] == pytest.approx(21.0, abs=1e-2)
        assert ov["total_redactions"] == 1
        assert ov["routing_breakdown"] == {
            "cached": 2,
            "escalated": 1,
            "fast": 9,
            "frontier": 8,
        }


@pytest.mark.asyncio
async def test_requests_server_side_search(cp_app: Any) -> None:
    async with cp_app.state.session_factory() as session:
        session.add_all(
            [
                RequestLog(
                    trace_id="alpha-trace-1",
                    tenant_id="sandbox",
                    profile="balanced",
                    cache_status="L1_EXACT",
                    model_requested="gpt-4o",
                    model_served="gpt-4o",
                    tokens_in_orig=10,
                    tokens_in_sent=0,
                ),
                RequestLog(
                    trace_id="beta-trace-2",
                    tenant_id="sandbox",
                    profile="eco",
                    cache_status="MISS",
                    model_requested="claude-sonnet-5-6",
                    model_served="claude-haiku-5-5",
                    tokens_in_orig=20,
                    tokens_in_sent=15,
                ),
                RequestLog(
                    trace_id="gamma_trace_3",
                    tenant_id="sandbox",
                    profile="quality",
                    cache_status="L2_SEMANTIC",
                    model_requested="gemini-2.5-pro",
                    model_served="gemini-2.5-flash",
                    tokens_in_orig=30,
                    tokens_in_sent=0,
                ),
            ]
        )
        await session.commit()

    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Matches trace_id case-insensitively.
        r_id = (await client.get("/api/requests?q=BETA")).json()
        assert r_id["total"] == 1
        assert r_id["items"][0]["trace_id"] == "beta-trace-2"

        # Matches model_requested.
        r_req = (await client.get("/api/requests?q=SONNET")).json()
        assert r_req["total"] == 1
        assert r_req["items"][0]["trace_id"] == "beta-trace-2"

        # Matches model_served.
        r_srv = (await client.get("/api/requests?q=2.5-flash")).json()
        assert r_srv["total"] == 1
        assert r_srv["items"][0]["trace_id"] == "gamma_trace_3"

        # Matches cache_status.
        r_cache = (await client.get("/api/requests?q=l1_exact")).json()
        assert r_cache["total"] == 1
        assert r_cache["items"][0]["trace_id"] == "alpha-trace-1"

        # Escapes LIKE wildcards literally ('%' should match nothing, '_' matches literal '_').
        r_pct = (await client.get("/api/requests?q=%25")).json()
        assert r_pct["total"] == 0
        r_under = (await client.get("/api/requests?q=gamma_trace")).json()
        assert r_under["total"] == 1
        assert r_under["items"][0]["trace_id"] == "gamma_trace_3"

        # Bounds query length at 120 chars.
        too_long = await client.get(f"/api/requests?q={'a' * 121}")
        assert too_long.status_code == 422


@pytest.mark.asyncio
async def test_key_roles_owner_vs_member_and_last_owner_protection(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ws = (await client.post("/api/workspaces", json={"name": "RBAC WS"})).json()
        owner_hdr = {"Authorization": f"Bearer {ws['api_key']}"}
        admin_hdr = {
            "Authorization": "Bearer adm_secret_test_key",
            "X-Tenant-Id": ws["tenant_id"],
        }

        keys_initial = (await client.get("/api/keys", headers=owner_hdr)).json()
        assert len(keys_initial) == 1
        owner_key_id = keys_initial[0]["id"]
        assert keys_initial[0]["role"] == "owner"

        # Owner cannot revoke the last active owner key (nor can admin).
        last_owner_self = await client.delete(f"/api/keys/{owner_key_id}", headers=owner_hdr)
        assert last_owner_self.status_code == 400
        last_owner_admin = await client.delete(f"/api/keys/{owner_key_id}", headers=admin_hdr)
        assert last_owner_admin.status_code == 400

        # Owner mints a child key -> defaults to role="member".
        child = await client.post(
            "/api/keys",
            json={"rpm_limit": 30, "daily_budget_usd": 2.0},
            headers=owner_hdr,
        )
        assert child.status_code == 201
        child_data = child.json()
        assert child_data["role"] == "member"
        member_hdr = {"Authorization": f"Bearer {child_data['api_key']}"}

        # Member cannot mint new keys or revoke the owner key.
        assert (
            await client.post(
                "/api/keys",
                json={"rpm_limit": 10, "daily_budget_usd": 1.0},
                headers=member_hdr,
            )
        ).status_code == 403
        assert (
            await client.delete(f"/api/keys/{owner_key_id}", headers=member_hdr)
        ).status_code == 403

        # Owner can revoke the member key.
        revoked = await client.delete(f"/api/keys/{child_data['id']}", headers=owner_hdr)
        assert revoked.status_code == 200
        assert revoked.json()["revoked_at"] is not None


@pytest.mark.asyncio
async def test_owner_and_admin_can_rotate_sole_owner_key(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ws = (await client.post("/api/workspaces", json={"name": "Rotate WS"})).json()
        owner_key_1 = ws["api_key"]
        owner_hdr_1 = {"Authorization": f"Bearer {owner_key_1}"}
        admin_hdr = {
            "Authorization": "Bearer adm_secret_test_key",
            "X-Tenant-Id": ws["tenant_id"],
        }

        initial = (await client.get("/api/keys", headers=owner_hdr_1)).json()
        assert len(initial) == 1
        owner_id_1 = initial[0]["id"]
        assert initial[0]["role"] == "owner"

        # Anonymous sandbox caller cannot rotate keys.
        assert (await client.post(f"/api/keys/{owner_id_1}/rotate")).status_code == 403

        # Member key cannot rotate keys.
        child = (
            await client.post(
                "/api/keys",
                json={"rpm_limit": 20, "daily_budget_usd": 1.5},
                headers=owner_hdr_1,
            )
        ).json()
        member_hdr = {"Authorization": f"Bearer {child['api_key']}"}
        assert (
            await client.post(f"/api/keys/{owner_id_1}/rotate", headers=member_hdr)
        ).status_code == 403

        # Owner rotates the sole owner key atomically.
        rot_1 = await client.post(f"/api/keys/{owner_id_1}/rotate", headers=owner_hdr_1)
        assert rot_1.status_code == 200
        rot_1_body = rot_1.json()
        owner_key_2 = rot_1_body["api_key"]
        owner_id_2 = rot_1_body["id"]
        owner_hdr_2 = {"Authorization": f"Bearer {owner_key_2}"}
        assert owner_key_2.startswith("bf_live_")
        assert owner_key_2 != owner_key_1
        assert rot_1_body["role"] == "owner"
        assert rot_1_body["rotated_from_id"] == owner_id_1
        assert rot_1_body["rpm_limit"] == initial[0]["rpm_limit"]
        assert rot_1_body["daily_budget_usd"] == initial[0]["daily_budget_usd"]

        # Old key immediately returns 401; re-rotating a revoked key returns 400.
        assert (await client.get("/api/keys", headers=owner_hdr_1)).status_code == 401
        assert (
            await client.post(f"/api/keys/{owner_id_1}/rotate", headers=owner_hdr_2)
        ).status_code == 400

        # New owner key works and can manage keys (mint another member key).
        new_child = await client.post(
            "/api/keys",
            json={"rpm_limit": 15, "daily_budget_usd": 1.0},
            headers=owner_hdr_2,
        )
        assert new_child.status_code == 201

        # Admin can also rotate the sole owner key.
        rot_2 = await client.post(f"/api/keys/{owner_id_2}/rotate", headers=admin_hdr)
        assert rot_2.status_code == 200
        rot_2_body = rot_2.json()
        owner_hdr_3 = {"Authorization": f"Bearer {rot_2_body['api_key']}"}
        assert rot_2_body["role"] == "owner"
        assert rot_2_body["rotated_from_id"] == owner_id_2
        assert (await client.get("/api/keys", headers=owner_hdr_2)).status_code == 401
        assert (await client.get("/api/keys", headers=owner_hdr_3)).status_code == 200


@pytest.mark.asyncio
async def test_non_ascii_bearer_token_returns_401(cp_app: Any) -> None:
    transport = ASGITransport(app=cp_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(
            "/api/system/status",
            headers={"Authorization": "Bearer caf\u00e9".encode()},
        )
        assert resp.status_code == 401
