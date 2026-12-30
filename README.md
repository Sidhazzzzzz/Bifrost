<div align="center">

<img src="frontend/public/logo.png" alt="Bifrost" width="68" />

<h1>Bifrost</h1>

<p>OpenAI-compatible LLM routing gateway with PII redaction, L1/L2 semantic caching, token compression, and ONNX complexity routing.</p>

<p>
  <a href="https://bifrost-eot.pages.dev/"><img src="https://img.shields.io/badge/Live%20Demo-bifrost--eot.pages.dev-10b981?style=flat-square" alt="Live Demo" /></a>
  <a href="https://github.com/Sidhazzzzzz/Bifrost/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Sidhazzzzzz/Bifrost/ci.yml?branch=main&style=flat-square&label=CI" alt="CI Status" /></a>
  <a href="https://github.com/Sidhazzzzzz/Bifrost/releases"><img src="https://img.shields.io/badge/release-v2.0.0-3776ab?style=flat-square" alt="Release v2.0.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-52525b?style=flat-square" alt="MIT License" /></a>
</p>

<p>
  <a href="https://bifrost-eot.pages.dev/">Live Demo</a> &middot;
  <a href="#architecture">Architecture</a> &middot;
  <a href="#benchmarks">Benchmarks</a> &middot;
  <a href="#self-hosting">Self-Host</a>
</p>

</div>

<img src="docs/assets/dashboard-preview.png" alt="Bifrost dashboard preview showing LLM routing telemetry, semantic cache hits, and live request tracing" width="100%" />

---

## 5-Second Drop-In

Swap `base_url` and pass a Bifrost virtual key (`bf_live_*` for a private workspace, or `bf_sandbox` for the zero-spend demo):

```python
from openai import OpenAI

client = OpenAI(
    base_url="https://bifrost-gateway-ybts.onrender.com/v1",
    api_key="bf_live_your_virtual_key",  # or "bf_sandbox"
)

resp = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "Explain consistent hashing in 3 bullets."}],
    extra_headers={"X-Bifrost-Profile": "balanced"},
)
print(resp.choices[0].message.content)
```

Optional request headers:

| Header | Purpose |
| :--- | :--- |
| `X-Provider-Key` | BYOK upstream key (held in RAM only, scrubbed from logs) |
| `X-Upstream-URL` | Custom OpenAI-compatible base URL (SSRF-validated + DNS-pinned) |
| `X-Bifrost-Profile` | `quality`, `balanced`, `eco`, or `aggressive` |
| `X-Bifrost-Cache-Bypass` | Set `true` to skip L1/L2 cache lookup |
| `X-Bifrost-Route` | Set `pinned` to force the requested model and disable auto-routing |

Every response emits `X-Bifrost-*` telemetry headers (`Trace-Id`, `Mode`, `Cache`, `Similarity`, `Model-Served`, `Tokens-Saved`, `Cost-Saved-Usd`, `Overhead-Ms`, `Redactions`, `Complexity-Score`, `Escalated`).

---

## Architecture

Each `POST /v1/chat/completions` request executes a linear pipeline inside FastAPI (`backend/app/routes/proxy.py`). Routing runs before compression so the ONNX classifier scores the unmutated prompt and reuses the `bge-small` embedding generated during the cache miss.

```mermaid
flowchart LR
    Req["Request"] --> Guard["PII Redaction<br/>(keys, JWTs, PII)"]
    Guard --> Cache{"L1 Exact / L2 Semantic<br/>(bge-small-en-v1.5 + Redis)"}
    Cache -- "Hit" --> Resp["Response / SSE"]
    Cache -- "Miss" --> Router["ONNX Router<br/>(Fast vs Frontier)"]
    Router --> Compress["Token Compression"]
    Compress --> Upstream["Upstream Provider<br/>(Circuit Breaker)"]
    Upstream --> Resp
    Upstream -. "Async write" .-> DB[("Telemetry<br/>(Neon PostgreSQL)")]
```

- **Guard & Redaction:** Enforces 2 MB body cap, SHA-256 virtual key auth (`bf_live_*`), Redis RPM rate limits, atomic Lua daily budget reservations, SSRF blocking (`not ip.is_global`) with HTTP/1.1 IP pinning, and linear-time redaction offloaded via `asyncio.to_thread` (preserves valid tool-call JSON).
- **L1 / L2 Cache:** Scoped by tenant, mode, upstream host, model, profile, system prompt hash, and sampling params. Exact SHA-256 matches hit Redis L1; semantic misses compare normalized `BAAI/bge-small-en-v1.5` (384-d) vectors against a 1,000-entry global LRU ring backed by Redis (`MGET` hydration).
- **ONNX Complexity Router:** `router.onnx` (`5,466` B) evaluates the 384-d embedding plus 6 structural features with `LogisticRegression(C=0.25)` and 4 profile thresholds (`quality=0.25`, `balanced=0.50`, `eco=0.72`, `aggressive=0.80`). Auto-escalates when `tools`/`functions` are present or within the `0.08` confidence margin.
- **Safe Compression:** Trims boilerplate without mutating code blocks, URLs, JSON payloads, or `role: "tool"` history.
- **Upstream & Telemetry:** Zero-buffer SSE pass-through with per-provider circuit breakers (`OPEN` after 5 failures, `HALF_OPEN` after 30s). Writes traces and daily aggregates asynchronously to PostgreSQL (Neon in production, `postgres:16-alpine` locally).

---

## Benchmarks

### End-to-End Gateway (`backend/benchmarks/results.json`)

Run via `python backend/benchmarks/run_benchmark.py --url http://backend:8000` (100 deterministic requests, `balanced` profile, `gpt-4o` baseline, `fastembed`, sandbox mode, local Docker Compose):

| Metric | Measured Result |
| :--- | :--- |
| L1 exact cache hits | `20` (`20.0%` overall, `100.0%` repeat recall) |
| L2 semantic cache hits | `16` (`16.0%` overall, `88.89%` paraphrase recall) |
| Total cache hit rate | `36.0%` (`64` misses) |
| Routing split (64 misses) | `27` fast (`42.19%`) / `37` frontier (`57.81%`), `2` escalated |
| Input token reduction (cache + compression) | `1,149 / 4,316` (`26.62%`) |
| Simulated cost reduction (vs. `gpt-4o`) | `$0.030728` saved (`$0.024882` vs. `$0.055610`, `55.26%`) |
| Gateway overhead (mean / p50 / p95 / p99) | `18.15 ms` / `13.72 ms` / `48.36 ms` / `59.42 ms` |
| Synthetic PII redaction recall | `12 / 12` (`100.0%`) |

### ONNX Complexity Router (`backend/app/ml/router_meta.json`)

Trained via `backend/ml/train_router.py` on `624` balanced prompts (`304` unique source groups, `493` train / `131` held-out test using `GroupShuffleSplit` + 5-fold `StratifiedGroupKFold`):

| Model | 5-Fold Group CV F1 | Test Acc | Precision | Recall | F1 | ROC-AUC | Brier | Size |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| ONNX logistic (`bge-small` + 6 features) | `0.9168 ± 0.0266` | `0.9313` | `0.9577` | `0.9189` | `0.9379` | `0.9877` | `0.0491` | `5,466 B` |
| Rule-based structural baseline | — | `0.9084` | `0.9697` | `0.8649` | `0.9143` | — | — | `0 B` |

<sub>Caveats: benchmark workload is synthetic (18 QA, 16 reasoning/design, 16 verbose, 20 exact repeats, 18 paraphrases, 12 injected PII fixtures) measured in sandbox mode on local Docker networking. Token reduction combines full prompt avoidance on cache hits with compression on misses. Production hit rates, cost savings, and WAN latencies will differ. PII false-positive precision is not benchmarked.</sub>

---

## Self-Hosting

### Local Stack (Docker Compose)

```bash
git clone https://github.com/Sidhazzzzzz/Bifrost.git
cd Bifrost

# Start FastAPI gateway (:8000), PostgreSQL 16, and Redis 7
docker compose up -d --build

# Optional: start the React dashboard (:5173)
cd frontend && cp .env.example .env && npm install && npm run dev
```

Verify and run checks:

```bash
curl http://127.0.0.1:8000/health/ready
docker compose exec -T backend pytest
docker compose exec -T backend ruff check .
npm --prefix frontend run build
```

### Environment Variables

| Variable | Scope | Default / Example | Required | Notes |
| :--- | :--- | :--- | :---: | :--- |
| `DATABASE_URL` | Backend | `postgresql+asyncpg://bifrost:bifrost@postgres:5432/bifrost` | Yes | Normalizes `postgres://`, `postgresql://`, and `sslmode` for `asyncpg` (Neon-compatible). |
| `REDIS_URL` | Backend | `redis://redis:6379/0` | Yes | Supports `rediss://` TLS (Upstash-compatible). Fails open on outage. |
| `CORS_ORIGINS` | Backend | `["http://localhost:3000","http://localhost:5173"]` | Yes | JSON array or comma-separated origin list. |
| `ENV` | Backend | `development` | No | `development`, `staging`, `production`, or `test`. |
| `SANDBOX_MODE` | Backend | `true` | No | Enables deterministic zero-spend mock replies when `X-Provider-Key` is omitted. |
| `ADMIN_API_KEY` | Backend | `""` | Prod | Bearer token for cross-tenant admin/audit access (auto-generated in `render.yaml`). |
| `LOG_LEVEL` | Backend | `INFO` | No | `DEBUG`, `INFO`, `WARNING`, or `ERROR`. |
| `TRUST_CF_HEADERS` | Backend | `false` | No | Trust `CF-Connecting-IP` / `True-Client-IP` behind Cloudflare. |
| `POSTGRES_USER` | Compose | `bifrost` | No | Used by `postgres:16-alpine` and composed `DATABASE_URL`. |
| `POSTGRES_PASSWORD` | Compose | `bifrost` | Prod | Change from default outside local dev. |
| `POSTGRES_DB` | Compose | `bifrost` | No | Initial PostgreSQL database name. |
| `VITE_API_BASE_URL` | Frontend | `http://localhost:8000` | Yes | Gateway base URL with no trailing slash. |

Production deployment uses `render.yaml` (single-worker Docker container with `PRELOAD_MODELS=true`) for the backend, Neon for PostgreSQL, Upstash for Redis, and Cloudflare Pages for `frontend/` (`npm run build`, output `dist`).

---

## Repository Layout

```text
backend/        FastAPI proxy, pipeline, DB models, ONNX trainer (ml/), benchmarks/, tests/
frontend/       React 18 + TypeScript + Vite + Tailwind observability dashboard
render.yaml     Render Blueprint for single-worker backend deployment
docker-compose.yml
```

MIT License — see [LICENSE](LICENSE).
