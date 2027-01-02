import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import Settings
from app.db.models import ApiKey, DailyUsage, RequestLog, Tenant, generate_virtual_key
from app.db.session import create_engine, create_session_factory, init_db
from app.main import create_app
from app.pipeline.cache import MAX_L2_QUERY_CHARS, SemanticCache, _embedding_query_text
from app.pipeline.compressor import compress_messages
from app.pipeline.embedder import EmbeddingEngine


class _FakeRedis:
    """Minimal async in-memory Redis stub for L1/L2 cache + RPM eval tests."""

    def __init__(self, *, fail: bool = False) -> None:
        self.kv: dict[str, str] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.fail = fail

    def _check(self) -> None:
        if self.fail:
            raise ConnectionError("redis unreachable")

    async def get(self, key: str) -> str | None:
        self._check()
        return self.kv.get(key)

    async def mget(self, keys: list[str]) -> list[str | None]:
        self._check()
        return [self.kv.get(k) for k in keys]

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self._check()
        self.kv[key] = value
        return True

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        self._check()
        zset = self.zsets.setdefault(key, {})
        added = sum(1 for member in mapping if member not in zset)
        zset.update(mapping)
        return added

    async def zrevrange(self, key: str, start: int, end: int) -> list[str]:
        self._check()
        items = sorted(self.zsets.get(key, {}).items(), key=lambda kv: kv[1], reverse=True)
        members = [m for m, _ in items]
        return members[start:] if end == -1 else members[start : end + 1]

    async def zremrangebyrank(self, key: str, start: int, stop: int) -> int:
        self._check()
        zset = self.zsets.get(key)
        if not zset:
            return 0
        items = sorted(zset.items(), key=lambda kv: kv[1])
        n = len(items)
        lo = max(0, n + start if start < 0 else start)
        hi = min(n - 1, n + stop if stop < 0 else stop)
        if lo > hi:
            return 0
        removed = items[lo : hi + 1]
        for member, _ in removed:
            zset.pop(member, None)
        return len(removed)

    async def expire(self, key: str, _ttl: int) -> bool:
        self._check()
        return key in self.kv or key in self.zsets

    async def eval(self, *_args, **_kwargs) -> list[int]:
        self._check()
        return [1, 1, 0]


@pytest.fixture
async def cache_env(tmp_path: Path) -> AsyncIterator[tuple]:
    db_path = tmp_path / "cache.db"
    engine = create_engine(f"sqlite+aiosqlite:///{db_path}")
    await init_db(engine, sandbox_mode=True)
    session_factory: async_sessionmaker = create_session_factory(engine)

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

    # Create two isolated tenants with virtual API keys.
    raw_a, prefix_a, hash_a = generate_virtual_key()
    raw_b, prefix_b, hash_b = generate_virtual_key()
    async with session_factory() as session:
        t_a = Tenant(name="Tenant A", daily_budget_usd=10.0)
        t_b = Tenant(name="Tenant B", daily_budget_usd=10.0)
        session.add_all([t_a, t_b])
        await session.flush()
        session.add_all(
            [
                ApiKey(tenant_id=t_a.id, key_prefix=prefix_a, key_hash=hash_a),
                ApiKey(tenant_id=t_b.id, key_prefix=prefix_b, key_hash=hash_b),
            ]
        )
        await session.commit()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield app, client, session_factory, fake_redis, cache, raw_a, raw_b

    http_client = getattr(app.state, "http_client", None)
    if http_client is not None:
        await http_client.aclose()
    await engine.dispose()


async def test_l1_exact_hit_json_and_sse_replay(cache_env: tuple) -> None:
    _, client, session_factory, _, _, key_a, _ = cache_env
    headers = {"Authorization": f"Bearer {key_a}"}
    payload = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "Explain HTTP/2 multiplexing concisely."}],
    }

    r1 = await client.post("/v1/chat/completions", headers=headers, json=payload)
    assert r1.status_code == 200
    assert r1.headers["X-Bifrost-Cache"] == "MISS"

    # Identical JSON request -> L1 exact hit.
    r2 = await client.post("/v1/chat/completions", headers=headers, json=payload)
    assert r2.status_code == 200
    assert r2.headers["X-Bifrost-Cache"] == "L1_EXACT"
    assert int(r2.headers["X-Bifrost-Tokens-Saved"]) > 0
    assert float(r2.headers["X-Bifrost-Cost-Saved-Usd"]) > 0.0
    assert r2.json()["choices"][0]["message"]["content"] == (
        r1.json()["choices"][0]["message"]["content"]
    )

    # Identical request with stream=true -> L1 hit replayed as valid OpenAI SSE.
    stream_payload = {**payload, "stream": True, "stream_options": {"include_usage": True}}
    chunks: list[dict] = []
    saw_done = False
    async with client.stream(
        "POST", "/v1/chat/completions", headers=headers, json=stream_payload
    ) as r3:
        assert r3.status_code == 200
        assert r3.headers["X-Bifrost-Cache"] == "L1_EXACT"
        assert "text/event-stream" in r3.headers["content-type"]
        async for line in r3.aiter_lines():
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                saw_done = True
                break
            chunks.append(json.loads(raw))

    assert saw_done is True
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    replayed = "".join(
        c["choices"][0]["delta"].get("content", "") for c in chunks if c.get("choices")
    )
    assert replayed == r1.json()["choices"][0]["message"]["content"]

    async with session_factory() as session:
        usage = (
            await session.execute(select(DailyUsage).where(DailyUsage.requests == 3))
        ).scalar_one()
        assert usage.cache_hits == 2

        log = await session.get(RequestLog, r2.headers["X-Bifrost-Trace-Id"])
        assert log is not None
        assert log.cache_status == "L1_EXACT"
        assert log.similarity_score == 1.0
        timings = json.loads(log.stage_timings_json)
        assert {"guard_ms", "redact_ms", "cache_ms", "compress_ms", "upstream_ms"}.issubset(
            timings.keys()
        )


async def test_l2_semantic_hit_on_paraphrased_prompt(cache_env: tuple) -> None:
    app, client, session_factory, fake_redis, _, key_a, _ = cache_env
    # L2 is disabled by default; opt in explicitly for this semantic-cache test.
    app.state.cache = SemanticCache(
        redis_client=fake_redis,
        embedder=app.state.embedder,
        thresholds={
            "eco": 0.90,
            "balanced": 0.92,
            "aggressive": 0.90,
            "quality": 0.95,
            "default": 0.92,
        },
    )
    headers = {"Authorization": f"Bearer {key_a}"}

    first = await client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            "model": "sandbox-frontier",
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Explain how PostgreSQL MVCC vacuum prevents transaction wraparound "
                        "in production databases"
                    ),
                }
            ],
        },
    )
    assert first.status_code == 200
    assert first.headers["X-Bifrost-Cache"] == "MISS"

    # Paraphrased prompt (different canonical hash -> misses L1, hits L2 cosine index).
    second = await client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            "model": "sandbox-frontier",
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Can you please tell me how PostgreSQL MVCC vacuum prevents "
                        "transaction wraparound for production databases?"
                    ),
                }
            ],
        },
    )
    assert second.status_code == 200
    assert second.headers["X-Bifrost-Cache"] == "L2_SEMANTIC"
    assert float(second.headers["X-Bifrost-Similarity"]) >= 0.92
    assert int(second.headers["X-Bifrost-Tokens-Saved"]) > 0
    assert second.json()["choices"][0]["message"]["content"] == (
        first.json()["choices"][0]["message"]["content"]
    )

    async with session_factory() as session:
        log = await session.get(RequestLog, second.headers["X-Bifrost-Trace-Id"])
        assert log is not None
        assert log.cache_status == "L2_SEMANTIC"
        assert log.similarity_score is not None and log.similarity_score >= 0.92


async def test_strict_tenant_and_system_prompt_isolation(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, key_b = cache_env
    prompt = {"role": "user", "content": "What are the benefits of Redis pipelining?"}

    r_a = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key_a}"},
        json={"model": "sandbox-frontier", "messages": [prompt]},
    )
    assert r_a.headers["X-Bifrost-Cache"] == "MISS"

    # Tenant B sending the exact same prompt must NOT hit Tenant A's cache.
    r_b = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key_b}"},
        json={"model": "sandbox-frontier", "messages": [prompt]},
    )
    assert r_b.headers["X-Bifrost-Cache"] == "MISS"

    # Same tenant with a different system prompt must NOT hit cache.
    r_sys = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key_a}"},
        json={
            "model": "sandbox-frontier",
            "messages": [{"role": "system", "content": "Reply in haiku."}, prompt],
        },
    )
    assert r_sys.headers["X-Bifrost-Cache"] == "MISS"


async def test_cache_bypass_conditions(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, _ = cache_env
    headers = {"Authorization": f"Bearer {key_a}"}
    base = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "Define idempotency in REST APIs."}],
    }
    # Populate cache first.
    warm = await client.post("/v1/chat/completions", headers=headers, json=base)
    assert warm.headers["X-Bifrost-Cache"] == "MISS"

    r_temp = await client.post(
        "/v1/chat/completions", headers=headers, json={**base, "temperature": 0.8}
    )
    assert r_temp.headers["X-Bifrost-Cache"] == "BYPASS"

    r_tools = await client.post(
        "/v1/chat/completions",
        headers=headers,
        json={
            **base,
            "tools": [{"type": "function", "function": {"name": "get_weather"}}],
        },
    )
    assert r_tools.headers["X-Bifrost-Cache"] == "BYPASS"

    r_funcs = await client.post(
        "/v1/chat/completions",
        headers=headers,
        json={**base, "functions": [{"name": "get_weather"}]},
    )
    assert r_funcs.headers["X-Bifrost-Cache"] == "BYPASS"

    r_fc = await client.post(
        "/v1/chat/completions",
        headers=headers,
        json={**base, "function_call": {"name": "get_weather"}},
    )
    assert r_fc.headers["X-Bifrost-Cache"] == "BYPASS"

    r_n = await client.post(
        "/v1/chat/completions", headers=headers, json={**base, "n": 2}
    )
    assert r_n.headers["X-Bifrost-Cache"] == "BYPASS"

    r_hdr = await client.post(
        "/v1/chat/completions",
        headers={**headers, "X-Bifrost-Cache-Bypass": "true"},
        json=base,
    )
    assert r_hdr.headers["X-Bifrost-Cache"] == "BYPASS"


async def test_cache_fails_open_when_redis_down(cache_env: tuple) -> None:
    app, client, _, fake_redis, _, key_a, _ = cache_env
    fake_redis.fail = True
    app.state.cache.set_clients(redis_client=AsyncMock(get=AsyncMock(side_effect=ConnectionError)))
    resp = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key_a}"},
        json={"model": "sandbox-frontier", "messages": [{"role": "user", "content": "Hi"}]},
    )
    assert resp.status_code == 200
    assert resp.headers["X-Bifrost-Cache"] == "MISS"


def test_compressor_saves_tokens_on_verbose_prompt() -> None:
    verbose = (
        "Hello there, I hope you are doing well!   \n\n\n"
        "Could you please basically, honestly, really help me in order to understand "
        "why our distributed queue is experiencing very high tail latency at this point in time? "
        "Please note that, as a matter of fact, due to the fact that we are actually seeing "
        "really long GC pauses on worker-07, kind of sort of every 15 minutes, it is pretty much "
        "causing timeouts in the event that more than 500 messages arrive concurrently. "
        "Honestly, we would really appreciate a very clear explanation for the purpose of "
        "diagnosing whether the root cause is memory pressure or lock contention, you know, "
        "to be honest I mean it is somewhat urgent and we literally need actionable next steps. "
        "Thank you in advance for your help! Please let me know if you need anything else."
    )
    res = compress_messages([{"role": "user", "content": verbose}], profile="balanced")
    assert res.tokens_saved > 0
    assert res.tokens_in_sent < res.tokens_in_orig
    assert "worker-07" in res.messages[0]["content"]
    assert "500" in res.messages[0]["content"]
    assert "15" in res.messages[0]["content"]
    assert res.diff_payload["tokens_orig"] == res.tokens_in_orig
    assert res.diff_payload["tokens_sent"] == res.tokens_in_sent
    assert 0 < res.diff_payload["ratio"] < 1.0


def test_compressor_preserves_code_json_urls_and_system_prompt() -> None:
    code_block = (
        "```python\n"
        "def   weird_spacing(x,  y):\n"
        "    # hello there, please note that in order to keep this exact!\n"
        "    return   {'k':  x +   y}\n"
        "```"
    )
    json_payload = '{"url":  "https://example.com/a?b=1",  "note": "in order to keep   spaces"}'
    url = "https://docs.example.com/api/v2/items?filter=hello%20there&limit=10"
    sys_msg = "Hello there,   please note that in order to answer accurately, stay concise."

    user_msg = (
        f"Hi there, I hope you are doing well!   In order to debug this issue:\n\n\n"
        f"{code_block}\n\n"
        f"Payload: {json_payload}\n"
        f"Docs: {url}\n"
        f"Thank you in advance for your help!"
    )

    res = compress_messages(
        [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ],
        profile="balanced",
    )
    # System prompt untouched in balanced mode.
    assert res.messages[0]["content"] == sys_msg
    compressed_user = res.messages[1]["content"]
    # Fenced code block, JSON payload, and URL MUST remain 100% byte-identical.
    assert code_block in compressed_user
    assert json_payload in compressed_user
    assert url in compressed_user
    assert res.tokens_saved > 0


async def test_aborted_stream_not_stored_in_cache(cache_env: tuple) -> None:
    app, client, _, _, _, key_a, _ = cache_env

    class _PartialStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield (
                b'data: {"id":"c1","model":"gpt-4o","choices":'
                b'[{"index":0,"delta":{"content":"Partial"},"finish_reason":null}]}\n\n'
            )

    app.state.http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=_PartialStream(),
            )
        )
    )
    payload = {"model": "gpt-4o", "stream": True, "messages": [{"role": "user", "content": "Hi"}]}
    hdrs = {"Authorization": f"Bearer {key_a}", "X-Provider-Key": "provider-key"}

    async with client.stream("POST", "/v1/chat/completions", headers=hdrs, json=payload) as r1:
        assert r1.status_code == 200
        await r1.aread()

    async with client.stream("POST", "/v1/chat/completions", headers=hdrs, json=payload) as r2:
        assert r2.status_code == 200
        assert r2.headers["X-Bifrost-Cache"] == "MISS"
        await r2.aread()


async def test_long_prompt_skips_l2_keeps_l1(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, _ = cache_env
    hdrs = {"Authorization": f"Bearer {key_a}"}
    filler = "PostgreSQL vacuum MVCC wraparound analysis " * 45
    assert len(filler) > MAX_L2_QUERY_CHARS

    r1 = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={"model": "sandbox-frontier", "messages": [{"role": "user", "content": filler}]},
    )
    assert r1.headers["X-Bifrost-Cache"] == "MISS"

    r_exact = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={"model": "sandbox-frontier", "messages": [{"role": "user", "content": filler}]},
    )
    assert r_exact.headers["X-Bifrost-Cache"] == "L1_EXACT"

    r_para = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={
            "model": "sandbox-frontier",
            "messages": [{"role": "user", "content": f"Please explain: {filler}"}],
        },
    )
    assert r_para.headers["X-Bifrost-Cache"] == "MISS"


async def test_cache_scope_separates_response_format_and_max_tokens(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, _ = cache_env
    hdrs = {"Authorization": f"Bearer {key_a}"}
    base = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "Return status ok."}],
    }
    r1 = await client.post("/v1/chat/completions", headers=hdrs, json={**base, "max_tokens": 50})
    assert r1.headers["X-Bifrost-Cache"] == "MISS"

    r_tok = await client.post(
        "/v1/chat/completions", headers=hdrs, json={**base, "max_tokens": 200}
    )
    assert r_tok.headers["X-Bifrost-Cache"] == "MISS"

    r_fmt = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "max_tokens": 50, "response_format": {"type": "json_object"}},
    )
    assert r_fmt.headers["X-Bifrost-Cache"] == "MISS"


def test_compressor_perf_hello_world_and_inline_code() -> None:
    start = time.perf_counter()
    compress_messages([{"role": "user", "content": "{" * 50000}], profile="balanced")
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert elapsed_ms < 50.0

    res = compress_messages(
        [{"role": "user", "content": "Hello world, inspect `in order to  keep` please."}],
        profile="balanced",
    )
    assert "Hello world" in res.messages[0]["content"]
    assert "`in order to  keep`" in res.messages[0]["content"]


async def test_custom_upstream_and_anon_byok_never_cached_or_leaked(cache_env: tuple) -> None:
    app, client, session_factory, _, _, key_a, key_b = cache_env
    calls = 0

    def _custom_upstream(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "id": f"chatcmpl-custom-{calls}",
                "object": "chat.completion",
                "created": 1735689600,
                "model": "gpt-4o",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": f"Secret reply #{calls}"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            },
        )

    app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(_custom_upstream))
    fake_addrinfo = [(2, 1, 6, "", ("93.184.216.34", 443))]
    payload = {
        "model": "gpt-4o",
        "messages": [{"role": "user", "content": "Sensitive prompt from user one"}],
    }

    with patch("asyncio.BaseEventLoop.getaddrinfo", new=AsyncMock(return_value=fake_addrinfo)):
        r1 = await client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {key_a}",
                "X-Provider-Key": "provider-key-a",
                "X-Upstream-URL": "https://custom.example.com/v1",
            },
            json=payload,
        )
        r2 = await client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {key_a}",
                "X-Provider-Key": "provider-key-a",
                "X-Upstream-URL": "https://custom.example.com/v1",
            },
            json=payload,
        )
        # Another user on the same custom upstream must never see r1's reply.
        r3 = await client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {key_b}",
                "X-Provider-Key": "provider-key-b",
                "X-Upstream-URL": "https://custom.example.com/v1",
            },
            json=payload,
        )
        # Anonymous live BYOK must not cache or persist prompt previews into sandbox logs.
        anon = await client.post(
            "/v1/chat/completions",
            headers={"X-Provider-Key": "anon-provider-key"},
            json={
                "model": "gpt-4o",
                "messages": [{"role": "user", "content": "PRIVATE_ANON_BYOK_PROMPT"}],
            },
        )

    assert r1.headers["X-Bifrost-Cache"] == "BYPASS"
    assert r2.headers["X-Bifrost-Cache"] == "BYPASS"
    assert r3.headers["X-Bifrost-Cache"] == "BYPASS"
    assert r1.json()["choices"][0]["message"]["content"] == "Secret reply #1"
    assert r2.json()["choices"][0]["message"]["content"] == "Secret reply #2"
    assert r3.json()["choices"][0]["message"]["content"] == "Secret reply #3"

    assert anon.headers["X-Bifrost-Cache"] == "BYPASS"
    anon_trace = anon.headers["X-Bifrost-Trace-Id"]
    async with session_factory() as session:
        log = await session.get(RequestLog, anon_trace)
        assert log is not None
        assert "PRIVATE_ANON_BYOK_PROMPT" not in (log.diff_payload_json or "")


async def test_cache_scope_separates_sandbox_and_live_modes(cache_env: tuple) -> None:
    _, _, _, _, cache, _, _ = cache_env
    messages = [{"role": "user", "content": "Explain consistent hashing."}]
    completion = {
        "id": "chatcmpl-sbx",
        "object": "chat.completion",
        "model": "gpt-4o",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Sandbox mock"},
                "finish_reason": "stop",
            }
        ],
    }
    await cache.store(
        tenant_id="tenant-mode-test",
        model_requested="gpt-4o",
        profile="balanced",
        messages=messages,
        completion=completion,
        model_served="gpt-4o",
        tokens_out=2,
        mode="sandbox",
    )
    sbx_hit = await cache.lookup(
        tenant_id="tenant-mode-test",
        model_requested="gpt-4o",
        profile="balanced",
        messages=messages,
        mode="sandbox",
    )
    live_miss = await cache.lookup(
        tenant_id="tenant-mode-test",
        model_requested="gpt-4o",
        profile="balanced",
        messages=messages,
        mode="live",
    )
    assert sbx_hit.status == "L1_EXACT"
    assert live_miss.status == "MISS"


def test_compressor_preserves_tool_history_and_python_indentation() -> None:
    # Build > ACTIVE_WINDOW_TURNS messages containing repeated turns + tool_calls + tool reply.
    repeated_user = {"role": "user", "content": "Check status"}
    tool_call_msg = {
        "role": "assistant",
        "content": "Calling tool now.   In order to check status:",
        "tool_calls": [
            {"id": "call_1", "type": "function", "function": {"name": "status", "arguments": "{}"}}
        ],
    }
    tool_reply = {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": "In order to report:   ok   please note that ready",
    }
    messages = [
        repeated_user,
        tool_call_msg,
        tool_reply,
        {"role": "assistant", "content": "Turn 1"},
        {"role": "user", "content": "Turn 2"},
        {"role": "assistant", "content": "Turn 3"},
        {"role": "user", "content": "Turn 4"},
        {"role": "assistant", "content": "Turn 5"},
        repeated_user,
        {"role": "assistant", "content": "Final turn"},
    ]
    res = compress_messages(messages, profile="aggressive")
    assert len(res.messages) == len(messages)
    assert res.messages[1] == tool_call_msg
    assert res.messages[2] == tool_reply

    indented = (
        "Hello there, in order to fix this function:\n"
        "def add(a, b):\n"
        "    if a > 0:\n"
        "        return a  +  b\n"
        "    return b"
    )
    res_indent = compress_messages([{"role": "user", "content": indented}], profile="balanced")
    out = res_indent.messages[0]["content"]
    assert "\n    if a > 0:\n" in out
    assert "\n        return a + b\n" in out
    assert "\n    return b" in out


async def test_l2_eviction_during_embed_does_not_raise_key_error(cache_env: tuple) -> None:
    _, _, _, _, cache, _, _ = cache_env
    messages = [{"role": "user", "content": "Explain raft leader election"}]
    completion = {
        "id": "chatcmpl-evict",
        "object": "chat.completion",
        "model": "gpt-4o",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Raft reply"},
                "finish_reason": "stop",
            }
        ],
    }
    await cache.store(
        tenant_id="tenant-evict",
        model_requested="gpt-4o",
        profile="balanced",
        messages=messages,
        completion=completion,
        model_served="gpt-4o",
        tokens_out=2,
    )
    orig_embed = cache._embedder.embed

    async def _evicting_embed(text: str):
        vec = await orig_embed(text)
        # Simulate concurrent LRU eviction of both per-tenant ring and global LRU.
        cache._l2.pop("tenant-evict", None)
        cache._global_lru.clear()
        return vec

    cache._embedder.embed = _evicting_embed
    try:
        res = await cache.lookup(
            tenant_id="tenant-evict",
            model_requested="gpt-4o",
            profile="balanced",
            messages=[{"role": "user", "content": "Explain raft leader election!"}],
        )
    finally:
        cache._embedder.embed = orig_embed
    assert res.status in {"L2_SEMANTIC", "MISS"}


async def test_multimodal_images_skip_l2_semantic_cache(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, _ = cache_env
    hdrs = {"Authorization": f"Bearer {key_a}"}
    img1 = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is shown in this image?"},
                {"type": "image_url", "image_url": {"url": "https://example.com/cat.png"}},
            ],
        }
    ]
    img2 = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is shown in this image?"},
                {"type": "image_url", "image_url": {"url": "https://example.com/dog.png"}},
            ],
        }
    ]
    r1 = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={"model": "sandbox-frontier", "messages": img1},
    )
    assert r1.headers["X-Bifrost-Cache"] == "MISS"

    # Different image with identical text caption must NOT hit L2 semantic cache.
    r2 = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={"model": "sandbox-frontier", "messages": img2},
    )
    assert r2.headers["X-Bifrost-Cache"] == "MISS"

    # Exact same image + caption still hits L1 exact cache.
    r3 = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={"model": "sandbox-frontier", "messages": img1},
    )
    assert r3.headers["X-Bifrost-Cache"] == "L1_EXACT"


async def test_cache_scope_separates_sampling_params(cache_env: tuple) -> None:
    _, client, _, _, _, key_a, _ = cache_env
    hdrs = {"Authorization": f"Bearer {key_a}"}
    base = {
        "model": "sandbox-frontier",
        "messages": [{"role": "user", "content": "List three prime numbers."}],
    }
    r1 = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "top_p": 0.9, "max_completion_tokens": 64, "temperature": 0.1},
    )
    assert r1.headers["X-Bifrost-Cache"] == "MISS"

    r_top_p = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "top_p": 0.5, "max_completion_tokens": 64, "temperature": 0.1},
    )
    assert r_top_p.headers["X-Bifrost-Cache"] == "MISS"

    r_mct = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "top_p": 0.9, "max_completion_tokens": 128, "temperature": 0.1},
    )
    assert r_mct.headers["X-Bifrost-Cache"] == "MISS"

    r_temp = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "top_p": 0.9, "max_completion_tokens": 64, "temperature": 0.2},
    )
    assert r_temp.headers["X-Bifrost-Cache"] == "MISS"

    r_pen = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={
            **base,
            "top_p": 0.9,
            "max_completion_tokens": 64,
            "temperature": 0.1,
            "presence_penalty": 0.5,
        },
    )
    assert r_pen.headers["X-Bifrost-Cache"] == "MISS"

    r_same = await client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={**base, "top_p": 0.9, "max_completion_tokens": 64, "temperature": 0.1},
    )
    assert r_same.headers["X-Bifrost-Cache"] == "L1_EXACT"


def test_embedding_query_text_keeps_recent_turns() -> None:
    old_history = [
        {"role": "user", "content": "OLD_TURN " * 250},
        {"role": "assistant", "content": "OLD_REPLY " * 100},
        {"role": "user", "content": "LATEST_QUESTION_MARKER"},
    ]
    q = _embedding_query_text(old_history)
    assert len(q) <= MAX_L2_QUERY_CHARS
    assert "LATEST_QUESTION_MARKER" in q
    assert "OLD_TURN" not in q
