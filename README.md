<div align="center">

<img src="frontend/public/logo.png" alt="Bifrost" width="72" />

<h1>Bifrost</h1>

<p><strong>OpenAI-compatible LLM routing gateway with 2-tier semantic caching, PII redaction, and an ONNX complexity router.</strong></p>

<p>
  <img src="https://img.shields.io/badge/tests-120%2F120%20passing-10b981?style=flat-square" alt="Tests: 120/120 passing" />
  <img src="https://img.shields.io/badge/python-3.12%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/React%2018-TypeScript-3178c6?style=flat-square&logo=react&logoColor=white" alt="React 18 + TypeScript" />
  <img src="https://img.shields.io/badge/ONNX%20Runtime-~5.5%20KB-005ced?style=flat-square&logo=onnx&logoColor=white" alt="ONNX Runtime" />
  <img src="https://img.shields.io/badge/license-MIT-52525b?style=flat-square" alt="MIT License" />
</p>

<p>
  <!-- Replace with Cloudflare Pages URL -->
  <a href="#">Live Demo</a> &middot;
  <a href="#quickstart">Quickstart</a> &middot;
  <a href="#architecture">Architecture</a> &middot;
  <a href="#benchmarks">Benchmarks</a> &middot;
  <a href="#security-architecture">Security</a>
</p>

</div>

| **55.3%** | **13.7 ms** | **36.0%** | **12/12** |
| :---: | :---: | :---: | :---: |
| Simulated Cost Reduction | P50 Gateway Overhead | L1+L2 Cache Hit Rate | Synthetic PII Recall |

---

## Dashboard Preview

<!--
<p align="center">
  <img src="docs/screenshots/playground.png" alt="Bifrost Playground" width="49%" />
  <img src="docs/screenshots/overview.png" alt="Bifrost Overview and Traces" width="49%" />
</p>
-->

<sub>Screenshots pending live deployment. Includes four views: <strong>Playground</strong> (streaming SSE + Pipeline X-Ray), <strong>Overview</strong> (spend, latency, cache hit rate), <strong>Traces</strong> (search, routing, redaction logs), and <strong>API Keys</strong> (virtual keys, RPM, budgets).</sub>

---

## Architecture

```mermaid
flowchart TD
    Client["OpenAI SDK / App"] --> G1

    subgraph S1["1. Ingress & Guardrails"]
        G1["Auth & Limits"]
        G2["PII Redactor"]
        G1 --> G2
    end

    subgraph S2["2. 2-Tier Cache"]
        C1{"L1 Redis / L2 Cosine"}
    end

    subgraph S3["3. Router & Compression"]
        R1["ONNX Router"]
        R2["Safe Compressor"]
        R1 --> R2
    end

    subgraph S4["4. Upstream & Telemetry"]
        U1["Circuit Breaker"]
        U2["Sandbox / Live BYOK"]
        U3[("Postgres + Redis")]
        U1 --> U2
    end

    Resp["Response / SSE Replay"]

    G2 --> C1
    C1 -- "Hit" --> Resp
    C1 -- "Miss" --> R1
    R2 --> U1
    U2 --> Resp
    U2 -. "Async Log & Cache" .-> U3
```

---

## Core Capabilities

| Capability | How It Works |
| :--- | :--- |
| **2-Tier Semantic Caching** | L1 exact match in Redis + L2 cosine similarity using `fastembed` (`BAAI/bge-small-en-v1.5`) over a global in-memory ring buffer capped at 1,000 entries with LRU eviction and Redis `MGET` hydration. |
| **ONNX Complexity Router** | `~5.5 KB` (`5,466` bytes) L2-regularized logistic router (`router.onnx`) combining 384-d `bge-small` embeddings with 6 standardized structural features to pick `fast` vs. `frontier` models. Supports 4 profile thresholds (`quality`, `balanced`, `eco`, `aggressive`), a `0.08` escalation band, and auto-escalation for `tools` / legacy `functions`. |
| **Zero-Storage BYOK & Virtual Keys** | `X-Provider-Key` stays in memory only and is scrubbed from `structlog` processors. Virtual `bf_live_*` keys store only SHA-256 digests (`key_hash`) with prefix indexing, soft revocation, Redis sliding-window RPM limits (fail-open on Redis outage), and daily USD budget caps. |
| **PII & Secret Redaction** | Strips API keys, JWTs, emails, phone numbers, and Luhn-valid cards before cache/upstream dispatch. Runs in bounded linear time off the event loop (`asyncio.to_thread`) without mangling valid JSON payloads in tool calls. |
| **SSRF Protection & DNS Pinning** | Custom `X-Upstream-URL` targets allow `http`/`https` only, resolve DNS asynchronously, reject non-global IPs (`not ip.is_global` — blocking loopback, RFC 1918, link-local/metadata, and CGNAT `100.64.0.0/10`), and pin the resolved IP over HTTP/1.1 to close DNS TOCTOU without breaking HTTP/2 `:authority`. |
| **Zero-Buffer SSE & Circuit Breakers** | Streams responses with zero buffering and per-provider circuit breakers (`CLOSED` → `OPEN` after 5 consecutive 5xx/timeout failures → `HALF_OPEN` after 30s). Releases probes cleanly on `CancelledError` / `GeneratorExit` and skips cache writes on incomplete streams. |

---

## Tech Stack

| Layer | Stack | Role |
| :--- | :--- | :--- |
| **Backend** | Python `3.12+`, FastAPI, Uvicorn, Pydantic v2, `httpx` (HTTP/2), `structlog`, `tiktoken` | Async OpenAI-compatible proxy, guardrails, telemetry |
| **ML & Routing** | `onnxruntime`, `fastembed` (`BAAI/bge-small-en-v1.5`), NumPy (`scikit-learn` + `skl2onnx` train-only) | Embeddings, L2 similarity cache, complexity routing |
| **Data & Cache** | PostgreSQL 16 (`asyncpg`), SQLite (`aiosqlite` for tests), SQLAlchemy async, Redis 7 | Tenants, virtual keys, request traces, L1 cache, RPM/budget state |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, `motion/react`, Recharts, Lucide | Observability dashboard and streaming SSE playground |
| **Infra & Deploy** | Docker Compose, GitHub Actions CI, Render Blueprint (`render.yaml`), Cloudflare Pages | Single-worker (`WEB_CONCURRENCY=1`) bounded-memory hosting |

---

## Benchmarks

Measured against the running Docker Compose stack (`http://backend:8000`) via `python backend/benchmarks/run_benchmark.py --url http://backend:8000` (`balanced` profile, `gpt-4o` baseline, `fastembed`, sandbox mode). Raw output: [results.json](backend/benchmarks/results.json).

| Metric | Result |
| :--- | :--- |
| L1 Exact Cache Hits | **20** (**20.0%** overall, **100.0%** repeat recall) |
| L2 Semantic Cache Hits | **16** (**16.0%** overall, **88.9%** paraphrase recall) |
| Total Cache Hit Rate | **36.0%** (64 misses) |
| Routing Split (on 64 misses) | **27** Fast (**42.2%**) / **37** Frontier (**57.8%**), **2** escalated via confidence band |
| Input Token Reduction | **1,149 / 4,316** (**26.6%**) — combined cache hits + compression |
| Simulated Cost Reduction | **\$0.030728** saved (**\$0.024882** vs. **\$0.055610** baseline, **55.3%**) |
| Gateway Overhead (Mean / P50 / P95 / P99) | **18.15 ms** / **13.72 ms** / **48.36 ms** / **59.42 ms** |
| Synthetic PII Redaction Recall | **12/12 (100.0%)** on injected test fixtures |

<details>
<summary><strong>Methodology &amp; Limitations</strong></summary>

- **Synthetic workload:** 100 deterministic requests (18 simple QA, 16 complex reasoning/design, 16 verbose boilerplate prompts, 20 exact repeats, 18 close paraphrases, and 12 prompts with synthetic PII/secret fixtures). Real production traffic distribution will vary substantially.
- **Combined token reduction:** `X-Bifrost-Tokens-Saved` counts full `tokens_in_orig` avoided on L1/L2 cache hits **plus** prompt tokens trimmed by the compressor on misses, so **26.6%** (`1,149 / 4,316`) reflects both stages together rather than compression alone.
- **Simulated pricing:** Cost reduction compares served tier/cache pricing against an unrouted `gpt-4o` baseline in sandbox mode — no live LLM provider API calls or spend occurred.
- **Local latency:** Overhead timings were measured over local Docker Compose networking (`http://backend:8000`) with Postgres 16 and Redis 7 on the same host; WAN/managed-cloud DB and Redis round-trips add latency.
- **Redaction scope:** Recall (`12/12`) covers only the 12 injected synthetic fixtures (API keys, JWT, email, phone, Luhn-valid card); false-positive precision on benign text is not benchmarked.
- **Memory profile:** Single worker (`WEB_CONCURRENCY=1`), `fastembed` with `threads=2`, `~5.5 KB` ONNX artifact, and 1,000-entry global L2 ring buffer. Peak container RSS has not yet been benchmarked via `docker stats`.

</details>

<details>
<summary><strong>ONNX Complexity Router Metrics (<code>router_meta.json</code>)</strong></summary>

Trained via [train_router.py](backend/ml/train_router.py) on **624 balanced prompts** across **304 unique source groups** (312 `fast` / 312 `frontier`, including 144 ambiguous boundary prompts) using `BAAI/bge-small-en-v1.5` (384-d, unscaled unit-norm) + 6 standardized structural features (390-d total) with `LogisticRegression(C=0.25)` (no post-hoc calibrator fitted). Grouped with `GroupShuffleSplit(80/20)` and 5-fold `StratifiedGroupKFold` for zero template leakage. Artifact: [router.onnx](backend/app/ml/router.onnx) (`5,466` bytes, ORT max abs diff `1.8e-07` in [router_meta.json](backend/app/ml/router_meta.json)).

| Model (493 train / 131 test: 57 fast, 74 frontier) | 5-Fold Group CV F1 | Test Acc | Precision | Recall | F1 | ROC-AUC | Brier | Size |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| L2-regularized ONNX logistic router | 0.9168 ± 0.0266 | 0.9313 | 0.9577 | 0.9189 | 0.9379 | 0.9877 | 0.0491 | ~5.5 KB |
| Rule-based structural baseline\* | — | 0.9084 | 0.9697 | 0.8649 | 0.9143 | — | — | 0 B |

<sub>\*Predicts `frontier` when `has_code_block >= 1.0 or reasoning_keyword_density >= 0.35 or norm_token_count >= 0.06`. On the same 131-sample grouped split, adding `bge-small` embeddings + L2 logistic regression improves accuracy by `+0.0229`, recall by `+0.0540`, and F1 by `+0.0236`.</sub>

- **Probability quantiles (held-out grouped test):** `min=0.037`, `p25=0.151`, `p50=0.716`, `p75=0.982`, `max=1.000`.
- **Profile thresholds:** `quality=0.25`, `balanced=0.50`, `eco=0.72`, `aggressive=0.80` (with a `0.08` low-confidence escalation band and automatic escalation when `tools` or legacy `functions` are present).
- These metrics reflect a curated synthetic prompt dataset rather than production traffic guarantees.

</details>

---

## Quickstart

```bash
# 1. Start backend, Postgres 16, and Redis 7
docker compose up -d --build

# 2. Configure and start the React dashboard
cd frontend && cp .env.example .env && npm install && npm run dev
```

Open `http://localhost:5173` for the dashboard, or point any OpenAI SDK client straight at `http://localhost:8000/v1`:

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="bf_sandbox")
resp = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "What is the capital of France?"}],
    extra_headers={"X-Bifrost-Profile": "balanced"},
)
```

<details>
<summary><strong>Request &amp; Response Telemetry Headers</strong></summary>

Pass BYOK credentials via request headers without storing provider keys server-side:

| Request Header | Purpose |
| :--- | :--- |
| `X-Provider-Key` | Optional BYOK API key (kept in RAM only, scrubbed from logs). |
| `X-Upstream-URL` | Optional OpenAI-compatible base URL (SSRF-validated + DNS-pinned). |
| `X-Bifrost-Profile` | Routing/compression profile: `quality`, `balanced`, `eco`, or `aggressive`. |
| `X-Bifrost-Cache-Bypass` | Set to `true` to skip L1/L2 cache lookup. |
| `X-Bifrost-Route` | Set to `pinned` to disable auto-routing and force the requested model. |

Every `/v1/chat/completions` response includes:

| Response Header | Description |
| :--- | :--- |
| `X-Bifrost-Trace-Id` | Unique trace identifier stored in Postgres. |
| `X-Bifrost-Mode` | Execution mode (`sandbox` or `live`). |
| `X-Bifrost-Cache` | Cache outcome (`L1_EXACT`, `L2_SEMANTIC`, or `MISS`). |
| `X-Bifrost-Similarity` | Cosine similarity score on cache hit. |
| `X-Bifrost-Model-Served` | Actual model selected (`fast` or `frontier` tier). |
| `X-Bifrost-Tokens-Saved` | Input tokens avoided via cache hits and/or compression. |
| `X-Bifrost-Cost-Saved-Usd` | Estimated USD saved vs. unrouted requested-model baseline. |
| `X-Bifrost-Overhead-Ms` | Gateway pipeline overhead in milliseconds. |
| `X-Bifrost-Redactions` | Count of PII/secret spans redacted. |
| `X-Bifrost-Complexity-Score` | ONNX router complexity score (`0.00–1.00`). |
| `X-Bifrost-Escalated` | Whether the request escalated to the frontier tier. |

</details>

### Deployment

1. **Database & Cache:** Provision Postgres (Neon/Supabase) with `postgresql+asyncpg://...` and Redis (Upstash) with `rediss://...`.
2. **Backend (Render):** Deploy with [render.yaml](render.yaml). Builds `backend/Dockerfile` with `PRELOAD_MODELS=true` (pre-warming `BAAI/bge-small-en-v1.5`, `o200k_base`, and `cl100k_base` into `/app/.cache`), pins `WEB_CONCURRENCY=1`, and checks `/health/live` (`GET` and `HEAD`). Set `DATABASE_URL`, `REDIS_URL`, and `CORS_ORIGINS` (e.g., `["https://your-app.pages.dev"]`). `ADMIN_API_KEY` auto-generates.
3. **Frontend (Cloudflare Pages):** Root `frontend/`, build command `npm run build`, output directory `dist`, `VITE_API_BASE_URL` set to your Render URL. Security headers are included via [frontend/public/_headers](frontend/public/_headers).

---

<a id="security-architecture"></a>
## Security & Verification

<details>
<summary><strong>OWASP Hardening &amp; Tenant Isolation Details</strong></summary>

- **Security Headers & CORS:** Pure ASGI middleware sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, and strict API `Content-Security-Policy` on JSON responses. Explicit CORS method/header allowlists, `--no-server-header` on Uvicorn, and a 2 MB request body cap (`413`).
- **Tenant & Workspace Isolation:** Every cache key scopes on `(tenant_id, mode, upstream_host, model_requested, profile, system_prompt_hash, sampling_params)`. Anonymous sandbox mode is read-only for keys, omits prompt previews on trace reads, and rate-limits by client IP. Self-serve **Private Workspaces** (`POST /api/workspaces`, IP rate-limited at 5/min) provision isolated `bf_live_*` tenants with `owner` vs. `member` key RBAC and atomic key rotation (`POST /api/keys/{key_id}/rotate`).
- **Safe Compression & Budget Settlement:** Never mutates code blocks, URLs, JSON payloads, or `role: "tool"` history. Atomic Lua-script Redis budget reservations reconcile against actual spend on completion and abort.

</details>

```bash
# Run backend tests and linter
docker compose exec -T backend pytest
docker compose exec -T backend ruff check .

# Type-check and build frontend
cd frontend && npm run build
```

### Repository Layout

```text
backend/        FastAPI gateway, pipeline (guard, redactor, embedder, cache,
                compressor, router, upstream, telemetry), SQLAlchemy models,
                ONNX trainer (ml/), benchmark runner (benchmarks/), pytest suite
frontend/       React 18 + TypeScript + Vite + Tailwind observability console
docker-compose.yml   Local stack (backend, postgres:16-alpine, redis:7-alpine)
render.yaml     Render Docker Blueprint for single-worker deployment
```

---

<sub>Released under the <a href="LICENSE">MIT License</a>.</sub>
