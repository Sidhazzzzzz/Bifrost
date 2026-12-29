# Bifrost v2

OpenAI-compatible LLM gateway that cuts API spend and protects sensitive prompts through PII/secret redaction, 2-tier semantic caching, deterministic token compression, and an L2-regularized ONNX logistic fast/frontier router — with a real-time React observability dashboard and SSE playground.

```mermaid
flowchart LR
    Client["OpenAI SDK / App"] --> Guard["1. Guard & Auth<br/>SHA-256 key · RPM · Budget · 2MB cap"]
    Guard --> Redact["2. PII Redactor<br/>API keys · JWT · Email · Phone · Card"]
    Redact --> Cache{"3. 2-Tier Cache<br/>L1 Redis · L2 Cosine"}
    Cache -- "Hit (L1/L2)" --> Resp["Response / SSE Replay<br/>+ X-Bifrost-* Headers"]
    Cache -- Miss --> Compress["4. Safe Compressor<br/>Preserves code · JSON · URLs"]
    Compress --> Route["5. ONNX Router<br/>bge-small + 6 struct features"]
    Route --> Upstream["6. Circuit-Broken Upstream<br/>Sandbox or Live BYOK (HTTP/2 SSE)"]
    Upstream --> Resp
    Upstream -. "Async telemetry & cache write" .-> Store[("Postgres + Redis")]
```

## Engineering Highlights

- **SSRF Protection with DNS Pinning:** Custom `X-Upstream-URL` targets enforce `http`/`https` only, resolve DNS asynchronously, reject non-global IPs (`not ip.is_global` — blocking loopback, RFC 1918, link-local/metadata, and CGNAT `100.64.0.0/10`), and pin the validated IP at connect time over HTTP/1.1 to close the DNS TOCTOU gap without breaking HTTP/2 `:authority`.
- **Zero-Storage BYOK & SHA-256 Virtual Keys:** `X-Provider-Key` headers stay in memory only and are scrubbed from `structlog` processors. Virtual `bf_live_*` keys store only SHA-256 digests (`key_hash`) with prefix indexing, soft revocation, per-key RPM sliding windows in Redis (fail-open on Redis outage), and daily USD budget caps.
- **Strict Tenant & Workspace Isolation:** Every cache key scopes on `(tenant_id, mode, upstream_host, model_requested, profile, system_prompt_hash, sampling_params)`. Anonymous sandbox mode is **read-only** for keys and omits prompt previews on trace reads, with RPM rate limits scoped per client IP; self-serve **Private Workspaces** (`POST /api/workspaces`, IP rate-limited at 5/min) provision isolated `bf_live_*` tenants with private traces, metrics, and keys in Postgres.
- **Bounded-Memory ML Stack:** Runs a single Uvicorn worker (`WEB_CONCURRENCY=1`), `fastembed` `BAAI/bge-small-en-v1.5` (`threads=2`) off the event loop via `asyncio.to_thread`, a `~5.5 KB` (5,466 bytes) ONNX logistic router (`router.onnx`), and a global L2 in-memory ring buffer capped at 1,000 entries with LRU eviction plus Redis `MGET` hydration (peak container RSS has not yet been benchmarked via `docker stats`).
- **True Zero-Buffer SSE & Half-Open Circuit Breakers:** Per-provider breakers (`CLOSED` → `OPEN` after 5 consecutive 5xx/timeout failures → `HALF_OPEN` after 30s) release probes cleanly on client disconnect (`CancelledError` / `GeneratorExit`) and skip cache writes on incomplete streams.
- **OWASP Hardening:** Pure ASGI security-headers middleware (`nosniff`, `DENY`, `strict-origin-when-cross-origin`, `Permissions-Policy`, strict API CSP), explicit CORS allowlists, `--no-server-header` on Uvicorn, and 2 MB body size cap (`413`).

## Benchmark Results

Measured against the running Docker Compose stack (`http://backend:8000`) with `python backend/benchmarks/run_benchmark.py --url http://backend:8000` (100 deterministic requests: 18 simple QA, 16 complex reasoning/design, 16 verbose boilerplate prompts, 20 exact repeats, 18 close paraphrases, and 12 prompts with synthetic PII/secret fixtures). Raw aggregate output is stored in [results.json](backend/benchmarks/results.json).

| Metric | Result |
| :--- | :--- |
| Profile / Baseline / Embedder | `balanced` / `gpt-4o` / `fastembed` (`BAAI/bge-small-en-v1.5`), sandbox mode |
| L1 Exact Cache Hits | **20** (**20.0%** overall, **100.0%** repeat recall) |
| L2 Semantic Cache Hits | **16** (**16.0%** overall, **88.9%** paraphrase recall) |
| Total Cache Hit Rate | **36.0%** (64 misses) |
| Routing Split (on 64 misses) | **27** Fast (**42.2%**) / **37** Frontier (**57.8%**), **2** escalated via confidence band |
| Input Token Reduction | **1,149 / 4,316** (**26.6%**) — **combined cache hits + compression** |
| Simulated Cost Reduction | **\$0.030728** saved (**\$0.024882** vs. **\$0.055610** baseline, **55.3%**) |
| Gateway Overhead (P50 / P95 / P99) | **13.72 ms** / **48.36 ms** / **59.42 ms** |
| Synthetic PII Redaction Recall | **12/12 (100.0%)** on injected test fixtures |

### Methodology & Limitations

- **Synthetic workload:** Cache hit rates and savings reflect a fixed 100-request mixed workload that intentionally includes 20 exact repeats and 18 paraphrases; real production traffic distribution will vary substantially.
- **Combined token reduction:** `X-Bifrost-Tokens-Saved` counts full `tokens_in_orig` avoided on L1/L2 cache hits **plus** prompt tokens trimmed by the compressor on cache misses, so the **26.6%** (`1,149 / 4,316`) figure reflects both stages together rather than compression alone.
- **Simulated pricing:** Cost reduction compares served tier/cache pricing against an unrouted `gpt-4o` baseline in the pricing registry during sandbox mode — no live LLM provider API calls or spend occurred.
- **Local latency:** Overhead timings (P50/P95/P99) were measured over local Docker Compose networking (`http://backend:8000`) with Postgres 16 and Redis 7 on the same host; WAN/managed-cloud DB and Redis round-trips will add latency.
- **Redaction scope:** PII recall (`12/12`) covers only the 12 injected synthetic test fixtures (API keys, JWT, email, phone, Luhn-valid card); false-positive precision on benign text is not benchmarked.

### ONNX Complexity Router (`router_meta.json`)

Trained via [train_router.py](backend/ml/train_router.py) on **624 balanced prompts** across **304 unique source groups** (312 `fast` / 312 `frontier`, including 144 ambiguous boundary prompts) using `BAAI/bge-small-en-v1.5` (384-d, unscaled unit-norm) + 6 standardized structural features (390-d total) with an **L2-regularized ONNX logistic router** (`LogisticRegression(C=0.25)`; Brier score reported; **no post-hoc calibrator fitted**). All template variants of a source item stay in the same group using `GroupShuffleSplit(80/20)` and 5-fold `StratifiedGroupKFold` so train/test and CV splits have zero template leakage. Artifact: [router.onnx](backend/app/ml/router.onnx) (**5,466 bytes / ~5.5 KB**, ORT max abs diff `1.79e-07`, rounded `1.8e-07` in `router_meta.json`).

| Model (same grouped split: 493 train / 131 test) | 5-Fold Group CV F1 | Test Acc | Precision | Recall | F1 | ROC-AUC | Brier | Size |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| L2-regularized ONNX logistic router | 0.9168 ± 0.0266 | 0.9313 | 0.9577 | 0.9189 | 0.9379 | 0.9877 | 0.0491 | ~5.5 KB |
| Rule-based structural baseline\* | — | 0.9084 | 0.9697 | 0.8649 | 0.9143 | — | — | 0 B |

\*Rule-based baseline predicts `frontier` when `has_code_block >= 1.0 or reasoning_keyword_density >= 0.35 or norm_token_count >= 0.06`. On the same 131-sample grouped test split (`57` fast / `74` frontier), adding `bge-small` embeddings + L2 logistic regression improves accuracy by `+0.0229`, recall by `+0.0540`, and F1 by `+0.0236` over the rule-based baseline.

- **Probability quantiles (held-out grouped test):** `min=0.037`, `p25=0.151`, `p50=0.716`, `p75=0.982`, `max=1.000`.
- **Profile thresholds:** `quality=0.25`, `balanced=0.50`, `eco=0.72`, `aggressive=0.80` (with a `0.08` low-confidence escalation band and automatic escalation when `tools` or legacy `functions` are present).
- These metrics reflect a curated synthetic prompt dataset rather than production traffic guarantees.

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

For Live BYOK mode, pass your own provider key via `extra_headers={"X-Provider-Key": "<key>"}` (optionally with `X-Upstream-URL`). Every response returns telemetry headers: `X-Bifrost-Trace-Id`, `X-Bifrost-Mode`, `X-Bifrost-Cache`, `X-Bifrost-Similarity`, `X-Bifrost-Model-Served`, `X-Bifrost-Tokens-Saved`, `X-Bifrost-Cost-Saved-Usd`, `X-Bifrost-Overhead-Ms`, `X-Bifrost-Redactions`, `X-Bifrost-Complexity-Score`, and `X-Bifrost-Escalated`.

## Repository Layout

- `backend/` — FastAPI gateway, pipeline (`guard`, `redactor`, `embedder`, `cache`, `compressor`, `router`, `upstream`, `telemetry`), SQLAlchemy models, ONNX training script (`ml/`), benchmark (`benchmarks/`), and 68+ pytest tests.
- `frontend/` — React 18 + TypeScript + Vite + Tailwind + `motion/react` + Recharts observability console (`Overview`, `Playground`, `Traces`, `Virtual Keys`).
- `render.yaml` — Render Docker Blueprint for the backend service.
- `docker-compose.yml` — Local multi-service stack (`backend`, `postgres:16-alpine`, `redis:7-alpine`).

## Deployment (Render + Upstash + Neon + Cloudflare Pages)

1. **Database & Cache:** Create a Postgres database (Neon or Supabase) using the `postgresql+asyncpg://...` connection string, and a Redis instance (Upstash) using `rediss://...`.
2. **Backend (Render):** Connect this repo using [render.yaml](render.yaml). It builds `backend/Dockerfile` with `PRELOAD_MODELS=true` (pre-warming `BAAI/bge-small-en-v1.5`, `o200k_base`, and `cl100k_base` into `/app/.cache`), pins `WEB_CONCURRENCY=1`, and checks `/health/live` (supports `GET` and `HEAD`). Set `DATABASE_URL`, `REDIS_URL`, and `CORS_ORIGINS` (e.g., `["https://your-app.pages.dev"]`). `ADMIN_API_KEY` auto-generates.
3. **Frontend (Cloudflare Pages):** Point to `frontend/`, build command `npm run build`, output directory `dist`, and set `VITE_API_BASE_URL` to your Render service URL. Security headers are included automatically via [frontend/public/_headers](frontend/public/_headers).

## Verification

```bash
docker compose exec -T backend pytest
docker compose exec -T backend ruff check .
cd frontend && npm run build
```
