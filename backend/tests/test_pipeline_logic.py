import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import numpy as np
import pytest

from app.config import Settings
from app.db.models import ApiKey, RequestLog, Tenant, generate_virtual_key
from app.main import create_app
from app.pipeline.cache import PROFILE_SIMILARITY_THRESHOLDS, SemanticCache
from app.pipeline.compressor import compress_messages
from app.pipeline.embedder import EMBEDDING_DIM, EmbeddingEngine
from app.pipeline.redactor import (
    REDACTED_API_KEY,
    REDACTED_EMAIL,
    redact_text,
)
from app.pipeline.router import (
    DEFAULT_ROUTER_MODEL_PATH,
    ComplexityRouter,
    decide_route,
    extract_structural_features,
    is_trivial_prompt,
)
from app.pipeline.upstream import (
    StreamMetrics,
    _update_metrics_from_sse_line,
    generate_sandbox_reply,
)

HALTING_PROMPT = (
    "Prove rigorously that the halting problem is undecidable using diagonalization, "
    "then design a bounded static-analysis approximation for a distributed task scheduler "
    "and analyze its false-positive trade-offs."
)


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
async def real_pipeline_app(tmp_path: Path) -> AsyncIterator[tuple[Any, _FakeRedis]]:
    """App fixture using the real ONNX router and configured embedder."""
    cfg = Settings(
        _env_file=None,
        ENV="test",
        DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / 'logic.db'}",
        REDIS_URL="redis://localhost:6379/0",
        SANDBOX_MODE=True,
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        fake_redis = _FakeRedis()
        app.state.redis = fake_redis
        use_fallback = os.getenv("BIFROST_TEST_EMBEDDER") == "1"
        app.state.embedder = await EmbeddingEngine.create(use_test_fallback=use_fallback)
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
        app.state.router = await ComplexityRouter.create(DEFAULT_ROUTER_MODEL_PATH)
        app.state.sandbox_stream_delay_s = 0.0
        raw_key, key_prefix, key_hash = generate_virtual_key()
        async with app.state.session_factory() as session:
            tenant = Tenant(name="Logic Test Tenant", daily_budget_usd=10.0)
            session.add(tenant)
            await session.flush()
            session.add(ApiKey(tenant_id=tenant.id, key_prefix=key_prefix, key_hash=key_hash))
            await session.commit()
        app.state.test_auth_headers = {"Authorization": f"Bearer {raw_key}"}
        yield app, fake_redis


async def test_halting_proof_never_matches_hi_standalone_or_turn_2(
    real_pipeline_app: tuple[Any, _FakeRedis],
) -> None:
    app, _ = real_pipeline_app
    hdrs = app.state.test_auth_headers
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        r1 = await client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": HALTING_PROMPT}]},
        )
        assert r1.status_code == 200
        assert r1.headers["X-Bifrost-Cache"] == "MISS"
        halting_reply = r1.json()["choices"][0]["message"]["content"]
        assert "diagonalization" in halting_reply.lower()

        # Standalone short greeting must NEVER hit L2 semantic cache.
        r_hi = await client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r_hi.status_code == 200
        assert r_hi.headers["X-Bifrost-Cache"] == "MISS"
        assert r_hi.headers["X-Bifrost-Model-Served"] == "gpt-4o-mini"
        hi_reply = r_hi.json()["choices"][0]["message"]["content"]
        assert "diagonalization" not in hi_reply.lower()
        assert "[Bifrost Sandbox] [gpt-4o-mini" in hi_reply

        # Turn 2 "hi" following the Halting Problem proof must NEVER hit L2 cache.
        r_turn2 = await client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={
                "model": "gpt-4o",
                "messages": [
                    {"role": "user", "content": HALTING_PROMPT},
                    {"role": "assistant", "content": halting_reply},
                    {"role": "user", "content": "hi"},
                ],
            },
        )
        assert r_turn2.status_code == 200
        assert r_turn2.headers["X-Bifrost-Cache"] == "MISS"
        assert r_turn2.headers["X-Bifrost-Model-Served"] == "gpt-4o-mini"
        turn2_reply = r_turn2.json()["choices"][0]["message"]["content"]
        assert "diagonalization" not in turn2_reply.lower()
        assert "[Bifrost Sandbox] [gpt-4o-mini" in turn2_reply


async def test_unrelated_prompts_no_false_l2_collision_and_strict_thresholds(
    real_pipeline_app: tuple[Any, _FakeRedis],
) -> None:
    # BGE-small cosine floor requires strict thresholds across all profiles.
    for profile, threshold in PROFILE_SIMILARITY_THRESHOLDS.items():
        assert threshold >= 0.90, f"Profile {profile} threshold too loose: {threshold}"

    app, _ = real_pipeline_app
    hdrs = app.state.test_auth_headers
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        r1 = await client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={
                "model": "gpt-4o",
                "messages": [{"role": "user", "content": "What is the capital of Japan?"}],
            },
        )
        assert r1.status_code == 200
        assert r1.headers["X-Bifrost-Cache"] == "MISS"

        r2 = await client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={
                "model": "gpt-4o",
                "messages": [{"role": "user", "content": "What is the capital of France?"}],
            },
        )
        assert r2.status_code == 200
        assert r2.headers["X-Bifrost-Cache"] == "MISS"

        r3 = await client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={
                "model": "gpt-4o",
                "messages": [
                    {
                        "role": "user",
                        "content": "Compare TCP and UDP for a real-time multiplayer game.",
                    }
                ],
            },
        )
        assert r3.status_code == 200
        assert r3.headers["X-Bifrost-Cache"] == "MISS"

        # Very short prompts (<15 chars or <3 words) never enter L2 even if repeated via paraphrase.
        r_short = await client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "ok thanks"}]},
        )
        assert r_short.headers["X-Bifrost-Cache"] == "MISS"
        assert app.state.cache.get_stats()["entries_in_memory"] == 3


async def test_multi_turn_complex_then_thanks_routes_fast_and_skips_l2(
    real_pipeline_app: tuple[Any, _FakeRedis],
) -> None:
    app, _ = real_pipeline_app
    # Prior complex turn must not bleed into structural features of turn 2 "thanks".
    multi_turn = [
        {
            "role": "user",
            "content": (
                f"{HALTING_PROMPT}\n"
                "```python\ndef solve(x):\n    return x\n```"
            ),
        },
        {"role": "assistant", "content": "Proof outline using diagonalization..."},
        {"role": "user", "content": "thanks"},
    ]
    feats = extract_structural_features(multi_turn)
    assert feats[1] == 0.0  # has_code_block comes from latest user turn only
    assert feats[4] == 0.0  # reasoning_keyword_density comes from latest user turn only
    assert feats[5] == pytest.approx(0.3)  # turn depth still reflects 3 non-system messages
    assert is_trivial_prompt(multi_turn) is True
    assert is_trivial_prompt([{"role": "user", "content": "prove P=NP"}]) is False
    assert is_trivial_prompt([{"role": "user", "content": "debug deadlock"}]) is False

    hdrs = app.state.test_auth_headers
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        r1 = await client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={"model": "gpt-4o", "messages": multi_turn},
        )
        assert r1.status_code == 200
        assert r1.headers["X-Bifrost-Cache"] == "MISS"
        assert r1.headers["X-Bifrost-Model-Served"] == "gpt-4o-mini"

        # Exact multi-turn repeat STILL hits L1 exact match.
        r2 = await client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={"model": "gpt-4o", "messages": multi_turn},
        )
        assert r2.status_code == 200
        assert r2.headers["X-Bifrost-Cache"] == "L1_EXACT"

        # Slightly rephrased multi-turn MUST miss L2 (L2 disabled for multi-turn).
        multi_turn_para = [*multi_turn[:-1], {"role": "user", "content": "thank you very much!"}]
        r3 = await client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={"model": "gpt-4o", "messages": multi_turn_para},
        )
        assert r3.status_code == 200
        assert r3.headers["X-Bifrost-Cache"] == "MISS"

        # Explicit Pin Route still overrides trivial-prompt fast path.
        r_pin = await client.post(
            "/v1/chat/completions",
            headers={**hdrs, "X-Bifrost-Route": "pinned"},
            json={"model": "gpt-4o", "messages": multi_turn},
        )
        assert r_pin.status_code == 200
        assert r_pin.headers["X-Bifrost-Model-Served"] == "gpt-4o"


def test_compressor_preserves_fenced_python_json_unclosed_fence_and_system_aggressive() -> None:
    py_block = (
        "```python\n"
        "def compute(items):\n"
        "    # in order to keep indentation exact\n"
        "    result = {   'a': 1,  'b': 2   }\n"
        "    return   result\n"
        "```"
    )
    json_block = (
        "```json\n"
        "{\n"
        '  "note":   "in order to keep   whitespace",\n'
        '  "items": [1,  2,  3]\n'
        "}\n"
        "```"
    )
    sys_prompt = (
        "Please note that you must strictly follow invariants and "
        "essentially never drop constraints.   Just respond clearly."
    )
    user_prompt = (
        "Hello there, I hope you are doing well! In order to review this code:\n\n\n"
        f"{py_block}\n\n"
        f"{json_block}\n\n"
        "Thank you in advance for your help!"
    )

    res = compress_messages(
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        profile="aggressive",
    )
    assert res.messages[0]["content"] == sys_prompt
    out_user = res.messages[1]["content"]
    assert py_block in out_user
    assert json_block in out_user

    # Unclosed fenced code block must also be preserved byte-identically.
    unclosed = (
        "Hello there, in order to debug this truncated snippet:\n"
        "```python\n"
        "def broken(x):\n"
        "    # in order to keep   exact spacing\n"
        "    return   x"
    )
    res_unclosed = compress_messages([{"role": "user", "content": unclosed}], profile="balanced")
    assert "```python\ndef broken(x):\n    # in order to keep   exact spacing\n    return   x" in (
        res_unclosed.messages[0]["content"]
    )

    # Short prompt / zero-gain prompt passes through untouched.
    short = "Hello, how are you?"
    res_short = compress_messages([{"role": "user", "content": short}], profile="aggressive")
    assert res_short.messages[0]["content"] == short
    assert res_short.tokens_saved == 0


async def test_pii_redacted_before_cache_write_and_trace_persistence(
    real_pipeline_app: tuple[Any, _FakeRedis],
) -> None:
    app, fake_redis = real_pipeline_app
    fake_key = "sk-" + "proj-1234567890abcdefghijklmnop"
    fake_email = "alice.secret@example.com"
    prompt = (
        f"Debug why our webhook failed for {fake_email} using key {fake_key} "
        "during staging checkout."
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.post(
            "/v1/chat/completions",
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": prompt}]},
        )
        assert resp.status_code == 200
        assert int(resp.headers["X-Bifrost-Redactions"]) == 2
        trace_id = resp.headers["X-Bifrost-Trace-Id"]

    # Ensure raw secrets are absent from every Redis cache entry.
    for val in fake_redis.kv.values():
        assert fake_key not in val
        assert fake_email not in val

    # Ensure raw secrets are absent from Postgres trace payload.
    async with app.state.session_factory() as session:
        log = await session.get(RequestLog, trace_id)
        assert log is not None
        assert log.redaction_count == 2
        assert fake_key not in (log.diff_payload_json or "")
        assert fake_email not in (log.diff_payload_json or "")
        assert REDACTED_API_KEY in (log.diff_payload_json or "")
        assert REDACTED_EMAIL in (log.diff_payload_json or "")


def test_redactor_avoids_false_positives_on_code_versions_and_uuids() -> None:
    benign = (
        "Release v1.2.3 (commit 4f9a3b2c1d0e8f7a6b5c4d3e2f1a0b9c8d7e6f5a) "
        "request_id=550e8400-e29b-41d4-a716-446655440000 "
        "class Http2ConnectionPoolManagerFactoryV2 "
        "const api_key = get_openai_api_key_from_env "
        "path=/usr/local/lib/python3.12/site-packages/fastapi/routing.py"
    )
    res = redact_text(benign)
    assert res.count == 0
    assert res.redacted_text == benign

    # Still catches GitHub fine-grained PATs.
    fg_pat = "github_pat_" + ("a" * 24)
    assert redact_text(f"token={fg_pat}").redacted_text == f"token={REDACTED_API_KEY}"


async def test_router_and_cache_fail_safe_on_nan_and_exceptions() -> None:
    # NaN / Inf complexity score must fall back to router_unavailable, NOT snap to 1.0.
    nan_decision = decide_route(
        model_requested="gpt-4o",
        profile="balanced",
        complexity_score=float("nan"),
    )
    assert nan_decision.complexity_score is None
    assert nan_decision.reason == "router_unavailable"

    # Non-finite embedding or failing ONNX session returns None safely.
    bad_session = type(
        "_BadSession",
        (),
        {
            "get_inputs": lambda _self: [type("_In", (), {"name": "features"})()],
            "run": lambda _self, *_args: (_ for _ in ()).throw(RuntimeError("onnx crash")),
        },
    )()
    bad_router = ComplexityRouter(session=bad_session)
    valid_vec = np.ones(EMBEDDING_DIM, dtype=np.float32)
    valid_vec /= np.linalg.norm(valid_vec)
    res = await bad_router.route(
        valid_vec,
        [{"role": "user", "content": "Explain distributed consensus trade-offs in detail."}],
        model_requested="gpt-4o",
    )
    assert res.complexity_score is None
    assert res.reason == "router_unavailable"

    nan_vec = np.full(EMBEDDING_DIM, np.nan, dtype=np.float32)
    assert bad_router.score_sync(
        nan_vec,
        [{"role": "user", "content": "Explain distributed consensus trade-offs in detail."}],
    ) is None

    # Failing embedder during cache lookup must fail open as MISS.
    broken_embedder = AsyncMock()
    broken_embedder.embed = AsyncMock(side_effect=RuntimeError("fastembed failed"))
    cache = SemanticCache(redis_client=None, embedder=broken_embedder)
    # Seed one valid entry so lookup actually invokes embedder.
    await cache.store(
        tenant_id="t1",
        model_requested="gpt-4o",
        profile="balanced",
        messages=[{"role": "user", "content": "Explain PostgreSQL vacuum MVCC wraparound."}],
        completion={
            "id": "c1",
            "model": "gpt-4o",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}}],
        },
        model_served="gpt-4o",
        tokens_out=1,
        vector=valid_vec,
    )
    miss = await cache.lookup(
        tenant_id="t1",
        model_requested="gpt-4o",
        profile="balanced",
        messages=[{"role": "user", "content": "How does PostgreSQL vacuum work?"}],
    )
    assert miss.status == "MISS"


async def test_bad_or_error_responses_never_cached() -> None:
    redis = _FakeRedis()
    cache = SemanticCache(redis_client=redis, embedder=None)
    msgs = [{"role": "user", "content": "Explain consistent hashing rings in detail."}]

    # 200 JSON containing an error object must not be cached.
    await cache.store(
        tenant_id="t1",
        model_requested="gpt-4o",
        profile="balanced",
        messages=msgs,
        completion={
            "error": {"message": "upstream overloaded"},
            "choices": [{"message": {"role": "assistant", "content": "partial"}}],
        },
        model_served="gpt-4o",
        tokens_out=1,
    )
    # finish_reason == content_filter / error must not be cached.
    await cache.store(
        tenant_id="t1",
        model_requested="gpt-4o",
        profile="balanced",
        messages=msgs,
        completion={
            "choices": [
                {
                    "message": {"role": "assistant", "content": "blocked"},
                    "finish_reason": "content_filter",
                }
            ],
        },
        model_served="gpt-4o",
        tokens_out=1,
        finish_reasons=["content_filter"],
    )
    assert redis.kv == {}

    # SSE stream emitting {"error": ...} followed by [DONE] must stay completed=False.
    m = StreamMetrics(model_served="gpt-4o")
    _update_metrics_from_sse_line(
        f'data: {json.dumps({"error": {"message": "stream broke"}})}', m, 0.0
    )
    _update_metrics_from_sse_line("data: [DONE]", m, 0.0)
    assert m.saw_error is True
    assert m.completed is False


def test_sandbox_responder_no_false_redaction_or_unrelated_canned_reply() -> None:
    # Unrelated question mentioning "halting problem" without asking for a proof.
    reply_halting = generate_sandbox_reply(
        [{"role": "user", "content": "Is the halting problem mentioned in chapter 3?"}],
        "gpt-4o-mini",
    )
    assert "diagonalization" not in reply_halting.lower()
    assert "[Bifrost Sandbox] [gpt-4o-mini" in reply_halting

    # Webhook question without actual redactions must not falsely claim secrets were redacted.
    reply_webhook = generate_sandbox_reply(
        [{"role": "user", "content": "My webhook failed with HTTP 500 on staging."}],
        "gpt-4o",
    )
    assert "redacted" not in reply_webhook.lower()
    assert "checklist" in reply_webhook.lower()

    # Greeting acknowledges the actual prompt instead of returning an unrelated fixture.
    reply_hi = generate_sandbox_reply([{"role": "user", "content": "hi"}], "gpt-4o-mini")
    assert '"hi"' in reply_hi
    assert "[Bifrost Sandbox] [gpt-4o-mini" in reply_hi
