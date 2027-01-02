"""Reproducible 100-request end-to-end benchmark for Bifrost v2.

Usage:
    python benchmarks/run_benchmark.py --local
    python benchmarks/run_benchmark.py --url http://localhost:8000 --api-key bf_live_...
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

    async def eval(self, *args: Any, **kwargs: Any) -> list[int]:
        return [1, 1, 0]

    async def aclose(self) -> None:
        return None


@dataclass(frozen=True)
class WorkloadItem:
    bucket: str
    content: str
    expected_redactions: int = 0


ANTONYM_FALSE_HIT_PAIRS: tuple[tuple[str, str, str], ...] = (
    (
        "2fa_enable_disable",
        "How do I enable two-factor authentication for my account?",
        "How do I disable two-factor authentication for my account?",
    ),
    (
        "fx_usd_inr_direction",
        "Convert 100 USD to INR using today's reference exchange rate.",
        "Convert 100 INR to USD using today's reference exchange rate.",
    ),
    (
        "dosage_adult_child",
        "What is the standard paracetamol dosage for adults?",
        "What is the standard paracetamol dosage for children?",
    ),
    (
        "month_march_may",
        "Summarize our March sales figures from the quarterly sheet.",
        "Summarize our May sales figures from the quarterly sheet.",
    ),
)


def build_workload() -> list[WorkloadItem]:
    """Build a deterministic 100-request workload strictly disjoint from train_router.py."""
    simple_qa = [
        "Which river runs through the center of Prague?",
        "What is the atomic number of magnesium?",
        "Convert 12 inches to centimeters.",
        "What does HTTP status code 304 indicate?",
        "Who composed the Brandenburg Concertos?",
        "How do I sort a JavaScript array of numbers ascending?",
        "What is the SI unit of electrical capacitance?",
        "Name three CSS properties that create a stacking context.",
        "Expand the acronym SNI in TLS networking.",
        "Which PostgreSQL command displays the execution plan of a query?",
        "How do I slice every second element of a Python tuple?",
        "Translate to Portuguese: 'We will deploy the patch tonight.'",
        "Condense to one sentence: QA approved build 482 after smoke checks passed.",
        "Tag the tone (urgent/calm/positive): 'Appreciate the smooth rollout!'",
        "Which git command discards unstaged changes in a single file?",
        "How many bytes are in an IPv6 address?",
        "Read this cron schedule aloud: '30 22 * * 0'.",
        "State the difference between PUT and PATCH in one line.",
    ]

    complex_prompts = [
        "Architect an offline-first mobile inventory sync engine using vector clocks, "
        "tombstone garbage collection, and conflict-free merge policies across warehouses.",
        "Derive the closed-form expectation of the geometric-truncated waiting time when "
        "retries stop after k attempts and prove variance monotonicity in k.",
        "Prove the correctness of Kruskal's minimum spanning tree algorithm via the cut "
        "property and analyze union-find amortized cost with path compression.",
        "Threat-model a webhook delivery worker against replay attacks, timing side "
        "channels on HMAC verification, and SSRF via HTTP 307 redirects.",
        "Diagnose this race condition and propose a lock-free or transactional fix:\n"
        "```typescript\nasync function redeem(coupon: string) {\n"
        "  const used = await db.coupons.count({ where: { coupon } });\n"
        "  if (used === 0) await db.coupons.insert({ coupon });\n}\n```",
        "Design a multi-tenant log retention service compacting Parquet files hourly "
        "into object storage while supporting sub-second point lookups on trace IDs.",
        "Prove by induction that a red-black tree with n internal nodes has height at "
        "most 2 log2(n + 1) and show where rotations restore invariants.",
        "Analyze how OAuth2 PKCE stops authorization code interception on native mobile "
        "clients and identify downgrade attacks if plain challenges remain enabled.",
        "Compare B+ tree leaf-node fill factor versus radix tree memory overhead for "
        "an in-memory prefix-routing gateway handling 500k unique API keys.",
        "Derive the optimal batch size maximizing throughput subject to a 150 ms p99 "
        "queueing latency SLO under an M/D/1 arrival process.",
        "Explain why repeatable-read snapshots in PostgreSQL can still hit write skew "
        "in on-call shift scheduling and compare advisory locks vs serializable retries.",
        "Design a deterministic canary rollout controller computing sequential probability "
        "ratio tests on error rates without triggering false aborts under low traffic.",
        "Trace how HTTP request smuggling arises when front proxies and backends disagree "
        "on duplicate Content-Length and Transfer-Encoding headers.",
        "Prove that 2-SAT is solvable in linear time using strongly connected components "
        "on the implication graph via Kosaraju's algorithm.",
        "Evaluate quorum intersection properties when shrinking a 5-node consensus cluster "
        "to 3 nodes during live node replacement and list unsafe interleavings.",
        "Analyze supply-chain risks of unpinned container base images and build scripts "
        "in CI runners, specifying SBOM attestation and provenance verification steps.",
    ]

    verbose_specs = [
        ("DNS caching", "how negative TTLs reduce lookup storms for missing domains"),
        ("TLS session tickets", "rotating ticket encryption keys for forward secrecy"),
        ("TCP slow start", "why initial congestion windows affect short API calls"),
        ("gRPC streaming", "how flow-control window updates prevent receiver OOMs"),
        ("Postgres vacuuming", "tuning autovacuum scale factor on append-heavy tables"),
        ("Kafka consumer groups", "minimizing stop-the-world pauses with cooperative rebalances"),
        ("Linux epoll", "differences between edge-triggered and level-triggered readiness"),
        ("CPU branch prediction", "why sorting input arrays can accelerate tight loops"),
        ("CORS preflights", "caching OPTIONS responses with Access-Control-Max-Age"),
        ("Bloom filters", "sizing bit arrays and hash functions for a 1% false-positive rate"),
        ("Docker multi-stage builds", "excluding compiler toolchains from runtime layers"),
        ("SQL composite indexes", "how column order impacts range vs equality predicates"),
        ("HTTP keep-alive", "balancing idle socket timeouts against ephemeral port reuse"),
        ("gzip vs Brotli", "trading CPU compression latency for smaller JSON payloads"),
        ("structured logging", "attaching correlation IDs across async worker boundaries"),
        ("read replicas", "handling read-your-writes consistency after a user profile edit"),
    ]
    verbose_items = [
        WorkloadItem(
            bucket="verbose_compression",
            content=(
                "Hello there! I hope you are doing wonderfully today. "
                "Could you please take a moment to explain "
                f"{topic}, specifically {detail}?   \n\n\n   "
                "Please note that I would really appreciate a clear, practical overview.   "
                "Thank you so much in advance! Please let me know if you need anything else."
            ),
        )
        for topic, detail in verbose_specs
    ]

    # 20 exact repeats (12 simple + 8 complex) to exercise L1 exact cache.
    l1_repeats = [
        WorkloadItem(bucket="l1_exact", content=text)
        for text in (simple_qa[:12] + complex_prompts[:8])
    ]

    # 18 close paraphrases (with L2 disabled by default, expected 0 L2 hits).
    l2_paraphrases = [
        "Name the river flowing through central Prague.",
        "What atomic number corresponds to magnesium?",
        "How many centimeters are in 12 inches?",
        "What does an HTTP 304 response mean?",
        "Which composer wrote the Brandenburg Concertos?",
        "In JavaScript, how can I sort a numeric array from lowest to highest?",
        "Which SI unit measures electrical capacitance?",
        "List three CSS properties that start a new stacking context.",
        "What does the acronym SNI stand for in TLS?",
        "What command in PostgreSQL shows a query's execution plan?",
        "How do I take every other element from a Python tuple?",
        "Say 'We will deploy the patch tonight.' in Portuguese.",
        "Summarize in one line: QA approved build 482 after smoke checks passed.",
        "Classify the tone (urgent/calm/positive): 'Appreciate the smooth rollout!'",
        "What git command reverts unstaged edits for one file?",
        "An IPv6 address contains how many bytes?",
        "Translate this cron expression into English: '30 22 * * 0'.",
        "Compare PUT and PATCH briefly in one sentence.",
    ]

    # 12 PII/secret prompts (1 synthetic entity per prompt = 12 injected).
    openai_tok = "sk-" + "proj-" + "Q9w8E7r6T5y4U3i2O1p0A9s8D7f6G5h4"
    anthropic_tok = "sk-" + "ant-" + "api03-" + "M1n2B3v4C5x6Z7l8K9j0H1g2F3d4S5a6"
    gemini_tok = "AIza" + "SyB9C8d7E6f5G4h3I2j1K0l9M8n7O6p5Q"
    slack_tok = "xoxb-" + "1234567890-abcdef1234567890"
    stripe_tok = "sk_live_" + "51AbCdEfGhIjKlMnOpQr"
    jwt_tok = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiI5ODc2NTQzMjEwIiwibmFtZSI6IkJlbmNoIn0."
        "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    )
    pii_items = [
        WorkloadItem("pii_redaction", f"Investigate why {openai_tok} failed auth.", 1),
        WorkloadItem("pii_redaction", f"Check expiry for token {anthropic_tok}.", 1),
        WorkloadItem("pii_redaction", f"Revoke compromised key {gemini_tok}.", 1),
        WorkloadItem("pii_redaction", f"Slack bot credential leaked: {slack_tok}.", 1),
        WorkloadItem("pii_redaction", f"Disable billing key {stripe_tok} immediately.", 1),
        WorkloadItem("pii_redaction", f"Inspect claims inside JWT {jwt_tok}.", 1),
        WorkloadItem("pii_redaction", "Forward receipt to priya.nair@example.org.", 1),
        WorkloadItem("pii_redaction", "Page on-call engineer at dan.okafor@acme.test.", 1),
        WorkloadItem("pii_redaction", "Call vendor desk at +91 9876543210.", 1),
        WorkloadItem("pii_redaction", "Callback number on ticket: (415) 555-0188.", 1),
        WorkloadItem("pii_redaction", "Scrub card 4532015112830366 from logs.", 1),
        WorkloadItem("pii_redaction", "Ignore test number 4111-1111-1111-1111.", 1),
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
    api_key: str,
) -> tuple[list[dict[str, Any]], int, int]:
    headers = {
        "X-Bifrost-Profile": profile,
        "Authorization": f"Bearer {api_key}",
    }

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


async def _run_antonym_checks(
    client: httpx.AsyncClient,
    *,
    profile: str,
    model: str,
    api_key: str,
) -> dict[str, Any]:
    headers = {
        "X-Bifrost-Profile": profile,
        "Authorization": f"Bearer {api_key}",
    }
    pair_results: list[dict[str, Any]] = []
    false_hits = 0

    for pair_id, prompt_a, prompt_b in ANTONYM_FALSE_HIT_PAIRS:
        ra = await client.post(
            "/v1/chat/completions",
            json={"model": model, "messages": [{"role": "user", "content": prompt_a}]},
            headers=headers,
        )
        rb = await client.post(
            "/v1/chat/completions",
            json={"model": model, "messages": [{"role": "user", "content": prompt_b}]},
            headers=headers,
        )
        if ra.status_code != 200 or rb.status_code != 200:
            raise RuntimeError(f"Antonym check failed for {pair_id}")
        status_b = rb.headers.get("X-Bifrost-Cache", "MISS")
        is_false_hit = status_b in ("L1_EXACT", "L2_SEMANTIC")
        if is_false_hit:
            false_hits += 1
        pair_results.append(
            {
                "id": pair_id,
                "prompt_a_cache": ra.headers.get("X-Bifrost-Cache", "MISS"),
                "prompt_b_cache": status_b,
                "false_hit": is_false_hit,
            }
        )

    assert false_hits == 0, f"Detected {false_hits} antonym false cache hits: {pair_results}"
    return {
        "pairs_tested": len(ANTONYM_FALSE_HIT_PAIRS),
        "false_hits": false_hits,
        "pairs": pair_results,
    }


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
    antonym_check: dict[str, Any],
) -> dict[str, Any]:
    total = len(records)
    l1_hits = sum(1 for r in records if r["cache_status"] == "L1_EXACT")
    l2_hits = sum(1 for r in records if r["cache_status"] == "L2_SEMANTIC")
    misses = [r for r in records if r["cache_status"] not in ("L1_EXACT", "L2_SEMANTIC")]
    fast_routes = sum(1 for r in misses if r["model_served"] != model)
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
        "l2_enabled_default": False,
        "workload_disjoint_from_train": True,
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
        "antonym_false_hit_pairs": antonym_check,
    }


def _print_markdown(report: dict[str, Any]) -> None:
    c = report["cache"]
    r = report["routing"]
    t = report["tokens"]
    cost = report["cost_usd"]
    oh = report["overhead_ms"]
    pii = report["pii_redaction"]
    ant = report["antonym_false_hit_pairs"]

    print("\n| Metric | Value |")
    print("| :--- | :--- |")
    print(
        f"| Mode / Profile / Model | `{report['mode']}` / `{report['profile']}` / "
        f"`{report['model_requested']}` |"
    )
    print(f"| Embedder | `{report['embedder_mode']}` |")
    print(f"| Total Requests | {report['total_requests']} |")
    print(
        f"| L1 Exact Cache Hits | {c['l1_hits']} ({c['l1_hit_rate_pct']:.1f}% overall, "
        f"{c['l1_repeat_recall_pct']:.1f}% repeat recall) |"
    )
    print(
        f"| L2 Semantic Cache Hits | {c['l2_hits']} ({c['l2_hit_rate_pct']:.1f}% overall, "
        f"opt-in / disabled by default) |"
    )
    print(f"| Total Cache Hit Rate | {c['total_hit_rate_pct']:.1f}% |")
    print(
        f"| Routing (Fast / Frontier) | {r['fast_count']} ({r['fast_pct_of_misses']:.1f}%) / "
        f"{r['frontier_count']} ({r['frontier_pct_of_misses']:.1f}%) "
        f"(escalated: {r['escalated_count']}) |"
    )
    print(
        f"| Input Token Reduction | {t['saved']:,} saved / {t['in_orig']:,} orig "
        f"({t['reduction_pct']:.1f}%) |"
    )
    print(
        f"| Simulated Cost Reduction | ${cost['saved']:.6f} saved "
        f"(${cost['actual']:.6f} vs ${cost['baseline']:.6f}, {cost['reduction_pct']:.1f}%) |"
    )
    print(
        f"| Gateway Overhead (P50 / P95 / P99) | {oh['p50']:.2f} ms / {oh['p95']:.2f} ms / "
        f"{oh['p99']:.2f} ms |"
    )
    print(
        f"| PII Redaction Recall | {pii['redactions_detected']}/{pii['secrets_injected']} "
        f"({pii['recall_pct']:.1f}%) |"
    )
    print(f"| Antonym False Cache Hits | {ant['false_hits']}/{ant['pairs_tested']} |")


async def run_local(profile: str, model: str) -> dict[str, Any]:
    from sqlalchemy import select

    from app.config import Settings
    from app.db.models import ApiKey, RequestLog, Tenant, generate_virtual_key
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

            raw_key, key_prefix, key_hash = generate_virtual_key()
            async with app.state.session_factory() as session:
                tenant = Tenant(name="Benchmark Tenant", daily_budget_usd=100.0)
                session.add(tenant)
                await session.flush()
                session.add(
                    ApiKey(
                        tenant_id=tenant.id,
                        key_prefix=key_prefix,
                        key_hash=key_hash,
                        role="owner",
                        rpm_limit=1000,
                        daily_budget_usd=100.0,
                    )
                )
                await session.commit()

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://benchmark"
            ) as client:
                records, pii_inj, pii_det = await _run_requests(
                    client, workload, profile=profile, model=model, api_key=raw_key
                )
                antonym_check = await _run_antonym_checks(
                    client, profile=profile, model=model, api_key=raw_key
                )

            await asyncio.sleep(0.05)
            trace_ids = {r["trace_id"] for r in records}
            async with app.state.session_factory() as session:
                logs = [
                    log
                    for log in (await session.execute(select(RequestLog))).scalars().all()
                    if log.trace_id in trace_ids
                ]
                tokens_in_orig = sum(log.tokens_in_orig for log in logs)
                tokens_in_sent = sum(log.tokens_in_sent for log in logs)
                cost_baseline = sum(log.cost_baseline_usd for log in logs)
                cost_actual = sum(log.cost_actual_usd for log in logs)

    return _summarize(
        records,
        mode="local_sandbox_asgi_auth_key",
        profile=profile,
        model=model,
        embedder_mode=embedder_mode,
        pii_injected=pii_inj,
        pii_detected=pii_det,
        tokens_in_orig=tokens_in_orig,
        tokens_in_sent=tokens_in_sent,
        cost_baseline_usd=cost_baseline,
        cost_actual_usd=cost_actual,
        antonym_check=antonym_check,
    )


async def run_remote(url: str, profile: str, model: str, api_key: str | None) -> dict[str, Any]:
    from app.pipeline.pricing import count_messages_tokens

    workload = build_workload()
    async with httpx.AsyncClient(base_url=url.rstrip("/"), timeout=60.0) as client:
        active_key = api_key
        if not active_key:
            ws = await client.post("/api/workspaces", json={"name": "Benchmark Run"})
            if ws.status_code != 201:
                raise RuntimeError(
                    "Pass --api-key bf_live_... when /api/workspaces is disabled."
                )
            active_key = ws.json()["api_key"]

        headers = {"Authorization": f"Bearer {active_key}"}
        status_resp = await client.get("/api/system/status", headers=headers)
        embedder_mode = (
            status_resp.json().get("embedder_mode", "unknown")
            if status_resp.status_code == 200
            else "unknown"
        )
        records, pii_inj, pii_det = await _run_requests(
            client, workload, profile=profile, model=model, api_key=active_key
        )
        antonym_check = await _run_antonym_checks(
            client, profile=profile, model=model, api_key=active_key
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
        antonym_check=antonym_check,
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
