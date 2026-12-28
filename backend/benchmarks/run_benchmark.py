"""Reproducible 100-request end-to-end benchmark for Bifrost v2.

Usage:
    python benchmarks/run_benchmark.py --local
    python benchmarks/run_benchmark.py --url http://localhost:8000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

RESULTS_PATH = Path(__file__).resolve().parent / "results.json"


class _FakeRedis:
    """Minimal async Redis fake for --local in-process benchmark runs."""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.zsets: dict[str, list[tuple[str, float]]] = {}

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
        bucket = dict(self.zsets.get(key, []))
        bucket.update(mapping)
        self.zsets[key] = sorted(bucket.items(), key=lambda item: item[1])
        return len(mapping)

    async def zremrangebyrank(self, key: str, start: int, end: int) -> int:
        items = self.zsets.get(key, [])
        n = len(items)
        s = n + start if start < 0 else start
        e = n + end if end < 0 else end
        if s < 0:
            s = 0
        if e >= n:
            e = n - 1
        if s > e or not items:
            return 0
        removed = e - s + 1
        self.zsets[key] = items[:s] + items[e + 1 :]
        return removed

    async def zrevrange(self, key: str, start: int, end: int) -> list[str]:
        items = list(reversed(self.zsets.get(key, [])))
        stop = None if end == -1 else end + 1
        return [k for k, _ in items[start:stop]]

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    async def eval(self, *args: Any, **kwargs: Any) -> int:
        return 1

    async def aclose(self) -> None:
        return None


@dataclass(frozen=True)
class WorkloadItem:
    bucket: str
    content: str
    expected_redactions: int = 0


def build_workload() -> list[WorkloadItem]:
    """Build a deterministic 100-request mixed gateway workload."""
    simple_qa = [
        "What is the capital of France?",
        "What is the chemical symbol for gold?",
        "Convert 5 kilometers to miles rounded to two decimals.",
        "What does HTTP status code 429 mean?",
        "Who wrote Pride and Prejudice?",
        "How do I reverse a Python list without mutating it?",
        "What is the freezing point of water in Celsius?",
        "List three synonyms for reliable.",
        "Spell out the acronym CORS.",
        "What SQL keyword removes duplicate rows?",
        "How do I format a float to two decimals in a Python f-string?",
        "Translate to Spanish: 'Good morning, how are you?'",
        "Summarize in one line: Team sync moved from 10am to 2pm Thursday.",
        "Classify sentiment (positive/neutral/negative): 'The dashboard feels snappy!'",
        "What git command renames a local branch?",
        "What is the boiling point of water in Fahrenheit?",
        "Convert this cron expression to plain English: '0 9 * * 1-5'.",
        "Explain the difference between 401 and 403 in one sentence.",
    ]

    complex_prompts = [
        "Design a multi-region active-active payment ledger with idempotency keys, "
        "strong auditability, and failover under split-brain partitions.",
        "Derive step-by-step the expected number of coin tosses to see two consecutive "
        "heads using a Markov chain and verify edge cases.",
        "Write a formal proof of Dijkstra's algorithm correctness with non-negative "
        "weights and show a counterexample with negative edges.",
        "Perform a security threat model for SSRF bypasses via DNS rebinding, "
        "IPv6-mapped IPv4, and CGNAT 100.64.0.0/10 ranges.",
        "Diagnose this deadlock and provide a safe fix with regression invariants:\n"
        "```python\nasync def fetch(lock, cache, k):\n"
        "    async with lock:\n"
        "        if k not in cache:\n"
        "            cache[k] = await fetch(lock, cache, 'parent')\n"
        "    return cache[k]\n```",
        "Architect a globally distributed sliding-window rate limiter handling "
        "2M req/s under Redis cluster partitions with graceful degradation.",
        "Prove amortized O(1) cost of dynamic array doubling using the potential "
        "method and compare growth factor 1.5 vs 2.0.",
        "Evaluate how JWT algorithm confusion (RS256 to HS256) lets attackers forge "
        "tokens and design layered verification controls.",
        "Compare LSM-tree write amplification vs B-tree page splits for a 1M writes/s "
        "observability trace ingestion service.",
        "Derive the closed-form solution for T(n) = 2T(n/2) + n log n by induction.",
        "Analyze why checking balance and updating in two READ COMMITTED queries "
        "allows double-spend lost updates and compare three SQL fixes.",
        "Design a multi-tenant semantic cache isolating tenant embeddings while "
        "staying strictly under 512 MB RAM using bounded LRU eviction.",
        "Diagnose why HTTP/2 :authority conflicts with a Host header during TLS SNI "
        "IP pinning and describe the safe HTTP/1.1 transport workaround.",
        "Prove the max-flow min-cut theorem using residual graphs and augmenting paths.",
        "Explain Raft majority quorum safety invariants and how randomized election "
        "timeouts resolve split votes during network partitions.",
        "Evaluate how prompt injection in retrieved documents exfiltrates secrets "
        "via Markdown image URLs and propose defense-in-depth mitigations.",
    ]

    verbose_specs = [
        ("reverse proxy", "how Nginx buffers slow mobile clients and terminates TLS"),
        ("database indexing", "when a Postgres B-tree index outperforms a GIN index"),
        ("connection pooling", "why PgBouncer prevents Postgres backend exhaustion"),
        ("circuit breakers", "how half-open probes stop cascading 503 retry storms"),
        ("sliding window rate limiting", "why Redis Lua scripts keep RPM caps atomic"),
        ("zero-downtime migrations", "splitting NOT NULL adds into expand and contract steps"),
        ("TLS certificate pinning", "why custom IP pinning breaks HTTP/2 :authority"),
        ("JWT revocation", "trading stateless verification for short TTLs and denylists"),
        ("SSE streaming", "flushing token deltas cleanly with X-Accel-Buffering off"),
        ("vector search", "choosing HNSW ef_search for 384-dim cosine recall under 20ms"),
        ("Kubernetes probes", "separating /health/live from /health/ready during cold starts"),
        ("observability traces", "correlating span timings across cache, router, and upstream"),
        ("object storage lifecycle", "tiering cold audit logs from SSD Postgres to R2"),
        ("prompt injection defense", "isolating untrusted retrieved snippets from tool schemas"),
        ("memory budgets", "keeping single-worker Python ML services below 512 MB RSS"),
        ("API versioning", "rolling out breaking JSON schemas safely without dropping callers"),
    ]
    verbose_items = [
        WorkloadItem(
            bucket="verbose_compression",
            content=(
                "Hey there, I really hope you are having a wonderful day! "
                "I was just wondering if you could possibly please take a quick moment "
                f"to kindly explain {topic} — specifically {detail} — if you don't mind "
                "at all. Basically, I just want a very clear, straightforward summary. "
                "Please keep it simple and easy to understand for me.   \n\n   "
                "I truly appreciate your time and help! Thank you so much in advance, "
                "thanks again!"
                + ("  Please make sure your answer is concise and practical." * 3)
            ),
        )
        for topic, detail in verbose_specs
    ]

    # 20 exact repeats (12 simple + 8 complex) to exercise L1 exact cache.
    l1_repeats = [
        WorkloadItem(bucket="l1_exact", content=text)
        for text in (simple_qa[:12] + complex_prompts[:8])
    ]

    # 18 close paraphrases of simple QA prompts to exercise L2 semantic cache.
    l2_paraphrases = [
        "Tell me the capital city of France?",
        "What is gold's chemical symbol?",
        "Convert 5 km to miles rounded to 2 decimals.",
        "What does HTTP 429 status code mean?",
        "Who is the author of Pride and Prejudice?",
        "How can I reverse a list in Python without modifying it?",
        "What temperature does water freeze at in Celsius?",
        "Give me 3 synonyms for the word reliable.",
        "What does the acronym CORS stand for?",
        "Which SQL keyword removes duplicate rows?",
        "How do I format a float to 2 decimal places using Python f-strings?",
        "Translate 'Good morning, how are you?' into Spanish.",
        "Summarize in one sentence: Team sync moved from 10am to 2pm on Thursday.",
        "Classify the sentiment (positive/neutral/negative): 'The dashboard feels snappy!'",
        "Which git command lets me rename a local branch?",
        "At what temperature in Fahrenheit does water boil?",
        "Explain this cron expression in plain English: '0 9 * * 1-5'.",
        "Explain the difference between HTTP 401 and 403 in one sentence.",
    ]

    # 12 PII/secret prompts (1 synthetic secret or PII entity per prompt = 12 injected).
    # Synthetic, invalid placeholder credentials constructed dynamically at runtime.
    openai_tok = "sk-" + "proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
    anthropic_tok = "sk-" + "ant-" + "api03-" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4"
    gemini_tok = "AIza" + "SyA1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q"
    groq_tok = "gsk_" + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdEFGH"
    aws_tok = "AKIA" + "IOSFODNN7EXAMPLE"
    jwt_tok = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IlRlc3QifQ."
        "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    )
    pii_items = [
        WorkloadItem("pii_redaction", f"Check why key {openai_tok} returned 401.", 1),
        WorkloadItem("pii_redaction", f"Is this token valid: {anthropic_tok} ?", 1),
        WorkloadItem("pii_redaction", f"Rotate credential {gemini_tok} in staging.", 1),
        WorkloadItem("pii_redaction", f"Audit leak containing {groq_tok} immediately.", 1),
        WorkloadItem("pii_redaction", f"Found {aws_tok} committed in config file.", 1),
        WorkloadItem("pii_redaction", f"Decode header of JWT {jwt_tok}.", 1),
        WorkloadItem("pii_redaction", "Send invoice copy to alice.smith@example.org.", 1),
        WorkloadItem("pii_redaction", "Notify ops lead at bob.jones@acme.test today.", 1),
        WorkloadItem("pii_redaction", "Call customer support at +1-415-555-0192.", 1),
        WorkloadItem("pii_redaction", "Verify callback number (212) 555-0147.", 1),
        WorkloadItem("pii_redaction", "Mask test card 4532015112830366 before logging.", 1),
        WorkloadItem("pii_redaction", "Do not store card 4111-1111-1111-1111 in cache.", 1),
    ]

    workload = (
        [WorkloadItem("simple_qa", text) for text in simple_qa]
        + [WorkloadItem("complex", text) for text in complex_prompts]
        + verbose_items
        + l1_repeats
        + [WorkloadItem("l2_paraphrase", text) for text in l2_paraphrases]
        + pii_items
    )
    assert len(workload) == 100, f"Expected 100 workload items, got {len(workload)}"
    return workload


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    return round(float(np.percentile(np.asarray(values, dtype=np.float64), pct)), 2)


async def _run_requests(
    client: httpx.AsyncClient,
    workload: list[WorkloadItem],
    *,
    profile: str,
    model: str,
    api_key: str | None = None,
) -> tuple[list[dict[str, Any]], int, int]:
    headers = {"X-Bifrost-Profile": profile}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    records: list[dict[str, Any]] = []
    pii_injected = 0
    pii_detected = 0

    for item in workload:
        t0 = time.perf_counter()
        resp = await client.post(
            "/v1/chat/completions",
            json={
                "model": model,
                "messages": [{"role": "user", "content": item.content}],
                "stream": False,
            },
            headers=headers,
        )
        wall_ms = (time.perf_counter() - t0) * 1000
        if resp.status_code != 200:
            raise RuntimeError(
                f"Benchmark request failed ({item.bucket}): "
                f"status={resp.status_code} body={resp.text[:300]}"
            )
        rh = resp.headers
        redactions = int(rh.get("X-Bifrost-Redactions", "0"))
        if item.expected_redactions > 0:
            pii_injected += item.expected_redactions
            pii_detected += min(item.expected_redactions, redactions)

        records.append(
            {
                "bucket": item.bucket,
                "trace_id": rh.get("X-Bifrost-Trace-Id", ""),
                "cache_status": rh.get("X-Bifrost-Cache", "MISS"),
                "model_served": rh.get("X-Bifrost-Model-Served", model),
                "escalated": rh.get("X-Bifrost-Escalated", "false").lower() == "true",
                "tokens_saved": int(rh.get("X-Bifrost-Tokens-Saved", "0")),
                "cost_saved_usd": float(rh.get("X-Bifrost-Cost-Saved-Usd", "0")),
                "overhead_ms": float(rh.get("X-Bifrost-Overhead-Ms", f"{wall_ms:.2f}")),
                "redactions": redactions,
                "complexity_score": (
                    float(rh["X-Bifrost-Complexity-Score"])
                    if "X-Bifrost-Complexity-Score" in rh
                    else None
                ),
                "similarity": (
                    float(rh["X-Bifrost-Similarity"])
                    if "X-Bifrost-Similarity" in rh
                    else None
                ),
            }
        )
    return records, pii_injected, pii_detected


def _summarize(
    records: list[dict[str, Any]],
    *,
    mode: str,
    profile: str,
    model: str,
    embedder_mode: str,
    pii_injected: int,
    pii_detected: int,
    tokens_in_orig: int,
    tokens_in_sent: int,
    cost_baseline_usd: float,
    cost_actual_usd: float,
) -> dict[str, Any]:
    total = len(records)
    l1_hits = sum(1 for r in records if r["cache_status"] == "L1_EXACT")
    l2_hits = sum(1 for r in records if r["cache_status"] == "L2_SEMANTIC")
    misses = [r for r in records if r["cache_status"] not in ("L1_EXACT", "L2_SEMANTIC")]
    fast_routes = sum(
        1 for r in misses if r["model_served"] != model
    )
    frontier_routes = len(misses) - fast_routes
    escalated = sum(1 for r in misses if r["escalated"])
    overheads = [r["overhead_ms"] for r in records]

    tokens_saved = max(0, tokens_in_orig - tokens_in_sent)
    token_reduction_pct = (tokens_saved / tokens_in_orig * 100.0) if tokens_in_orig else 0.0
    cost_saved = max(0.0, cost_baseline_usd - cost_actual_usd)
    cost_reduction_pct = (cost_saved / cost_baseline_usd * 100.0) if cost_baseline_usd else 0.0
    pii_recall_pct = (pii_detected / pii_injected * 100.0) if pii_injected else 100.0

    l2_probe_total = sum(1 for r in records if r["bucket"] == "l2_paraphrase")
    l2_probe_hits = sum(
        1
        for r in records
        if r["bucket"] == "l2_paraphrase" and r["cache_status"] in ("L1_EXACT", "L2_SEMANTIC")
    )
    l1_probe_total = sum(1 for r in records if r["bucket"] == "l1_exact")
    l1_probe_hits = sum(
        1 for r in records if r["bucket"] == "l1_exact" and r["cache_status"] == "L1_EXACT"
    )

    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "mode": mode,
        "embedder_mode": embedder_mode,
        "profile": profile,
        "model_requested": model,
        "total_requests": total,
        "cache": {
            "l1_hits": l1_hits,
            "l1_hit_rate_pct": round(l1_hits / total * 100.0, 2),
            "l1_repeat_recall_pct": round(
                l1_probe_hits / l1_probe_total * 100.0 if l1_probe_total else 0.0, 2
            ),
            "l2_hits": l2_hits,
            "l2_hit_rate_pct": round(l2_hits / total * 100.0, 2),
            "l2_paraphrase_recall_pct": round(
                l2_probe_hits / l2_probe_total * 100.0 if l2_probe_total else 0.0, 2
            ),
            "total_hit_rate_pct": round((l1_hits + l2_hits) / total * 100.0, 2),
            "misses": len(misses),
        },
        "routing": {
            "fast_count": fast_routes,
            "frontier_count": frontier_routes,
            "fast_pct_of_misses": round(
                fast_routes / len(misses) * 100.0 if misses else 0.0, 2
            ),
            "frontier_pct_of_misses": round(
                frontier_routes / len(misses) * 100.0 if misses else 0.0, 2
            ),
            "escalated_count": escalated,
        },
        "tokens": {
            "in_orig": tokens_in_orig,
            "in_sent": tokens_in_sent,
            "saved": tokens_saved,
            "reduction_pct": round(token_reduction_pct, 2),
        },
        "cost_usd": {
            "baseline": round(cost_baseline_usd, 6),
            "actual": round(cost_actual_usd, 6),
            "saved": round(cost_saved, 6),
            "reduction_pct": round(cost_reduction_pct, 2),
        },
        "overhead_ms": {
            "mean": round(float(np.mean(overheads)), 2) if overheads else 0.0,
            "p50": _percentile(overheads, 50),
            "p95": _percentile(overheads, 95),
            "p99": _percentile(overheads, 99),
        },
        "pii_redaction": {
            "secrets_injected": pii_injected,
            "redactions_detected": pii_detected,
            "recall_pct": round(pii_recall_pct, 2),
        },
    }


def _print_markdown(report: dict[str, Any]) -> None:
    c = report["cache"]
    r = report["routing"]
    t = report["tokens"]
    cost = report["cost_usd"]
    oh = report["overhead_ms"]
    pii = report["pii_redaction"]

    print("\n| Metric | Value |")
    print("| :--- | :--- |")
    print(f"| Mode / Profile / Model | `{report['mode']}` / `{report['profile']}` / "
          f"`{report['model_requested']}` |")
    print(f"| Embedder | `{report['embedder_mode']}` |")
    print(f"| Total Requests | {report['total_requests']} |")
    print(f"| L1 Exact Cache Hits | {c['l1_hits']} ({c['l1_hit_rate_pct']:.1f}% overall, "
          f"{c['l1_repeat_recall_pct']:.1f}% repeat recall) |")
    print(f"| L2 Semantic Cache Hits | {c['l2_hits']} ({c['l2_hit_rate_pct']:.1f}% overall, "
          f"{c['l2_paraphrase_recall_pct']:.1f}% paraphrase recall) |")
    print(f"| Total Cache Hit Rate | {c['total_hit_rate_pct']:.1f}% |")
    print(f"| Routing (Fast / Frontier) | {r['fast_count']} ({r['fast_pct_of_misses']:.1f}%) / "
          f"{r['frontier_count']} ({r['frontier_pct_of_misses']:.1f}%) "
          f"(escalated: {r['escalated_count']}) |")
    print(f"| Input Token Reduction | {t['saved']:,} saved / {t['in_orig']:,} orig "
          f"({t['reduction_pct']:.1f}%) |")
    print(f"| Simulated Cost Reduction | ${cost['saved']:.6f} saved "
          f"(${cost['actual']:.6f} vs ${cost['baseline']:.6f}, {cost['reduction_pct']:.1f}%) |")
    print(f"| Gateway Overhead (P50 / P95 / P99) | {oh['p50']:.2f} ms / {oh['p95']:.2f} ms / "
          f"{oh['p99']:.2f} ms |")
    print(f"| PII Redaction Recall | {pii['redactions_detected']}/{pii['secrets_injected']} "
          f"({pii['recall_pct']:.1f}%) |")


async def run_local(profile: str, model: str) -> dict[str, Any]:
    from sqlalchemy import select

    from app.config import Settings
    from app.db.models import RequestLog
    from app.main import create_app
    from app.pipeline.cache import SemanticCache
    from app.pipeline.embedder import EmbeddingEngine

    workload = build_workload()
    use_test_embedder = os.getenv("BIFROST_TEST_EMBEDDER") == "1"

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "bench.db"
        cfg = Settings(
            _env_file=None,
            ENV="benchmark",
            DATABASE_URL=f"sqlite+aiosqlite:///{db_path}",
            REDIS_URL="redis://localhost:6379/0",
            SANDBOX_MODE=True,
            LOG_LEVEL="ERROR",
        )
        app = create_app(cfg)
        async with app.router.lifespan_context(app):
            fake_redis = _FakeRedis()
            app.state.redis = fake_redis
            app.state.embedder = await EmbeddingEngine.create(
                use_test_fallback=use_test_embedder
            )
            app.state.cache = SemanticCache(
                redis_client=fake_redis,
                embedder=app.state.embedder,
            )
            app.state.sandbox_stream_delay_s = 0.0
            embedder_mode = app.state.embedder.mode

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://benchmark"
            ) as client:
                records, pii_inj, pii_det = await _run_requests(
                    client, workload, profile=profile, model=model
                )

            # Give background telemetry tasks a brief window to flush.
            await asyncio.sleep(0.05)
            async with app.state.session_factory() as session:
                logs = (await session.execute(select(RequestLog))).scalars().all()
                tokens_in_orig = sum(log.tokens_in_orig for log in logs)
                tokens_in_sent = sum(log.tokens_in_sent for log in logs)
                cost_baseline = sum(log.cost_baseline_usd for log in logs)
                cost_actual = sum(log.cost_actual_usd for log in logs)

    return _summarize(
        records,
        mode="local_sandbox_asgi",
        profile=profile,
        model=model,
        embedder_mode=embedder_mode,
        pii_injected=pii_inj,
        pii_detected=pii_det,
        tokens_in_orig=tokens_in_orig,
        tokens_in_sent=tokens_in_sent,
        cost_baseline_usd=cost_baseline,
        cost_actual_usd=cost_actual,
    )


async def run_remote(url: str, profile: str, model: str, api_key: str | None) -> dict[str, Any]:
    from app.pipeline.pricing import count_messages_tokens

    workload = build_workload()
    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    async with httpx.AsyncClient(base_url=url.rstrip("/"), timeout=60.0) as client:
        status_resp = await client.get("/api/system/status", headers=headers)
        embedder_mode = (
            status_resp.json().get("embedder_mode", "unknown")
            if status_resp.status_code == 200
            else "unknown"
        )
        records, pii_inj, pii_det = await _run_requests(
            client, workload, profile=profile, model=model, api_key=api_key
        )

        tokens_in_orig = sum(
            count_messages_tokens([{"role": "user", "content": item.content}])
            for item in workload
        )
        tokens_saved = sum(r["tokens_saved"] for r in records)
        tokens_in_sent = max(0, tokens_in_orig - tokens_saved)

        cost_baseline = 0.0
        cost_actual = 0.0
        for rec in records:
            trace_resp = await client.get(f"/api/requests/{rec['trace_id']}", headers=headers)
            if trace_resp.status_code == 200:
                detail = trace_resp.json()
                cost_baseline += float(detail.get("cost_baseline_usd", 0.0))
                cost_actual += float(detail.get("cost_actual_usd", 0.0))

    return _summarize(
        records,
        mode=f"remote:{url}",
        profile=profile,
        model=model,
        embedder_mode=embedder_mode,
        pii_injected=pii_inj,
        pii_detected=pii_det,
        tokens_in_orig=tokens_in_orig,
        tokens_in_sent=tokens_in_sent,
        cost_baseline_usd=cost_baseline,
        cost_actual_usd=cost_actual,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Bifrost v2 100-request benchmark.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--local", action="store_true", help="Run in-process via ASGI transport.")
    group.add_argument("--url", type=str, help="Base URL of a running Bifrost gateway.")
    parser.add_argument("--profile", type=str, default="balanced")
    parser.add_argument("--model", type=str, default="gpt-4o")
    parser.add_argument("--api-key", type=str, default=None)
    parser.add_argument("--output", type=Path, default=RESULTS_PATH)
    args = parser.parse_args()

    if args.local:
        report = asyncio.run(run_local(args.profile, args.model))
    else:
        report = asyncio.run(run_remote(args.url, args.profile, args.model, args.api_key))

    _print_markdown(report)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nWrote benchmark report to {args.output}")


if __name__ == "__main__":
    main()
