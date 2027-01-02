<div align="center">

<img src="frontend/public/logo.png" alt="Bifrost" width="68" />

<h1>Bifrost</h1>

<p>OpenAI-compatible LLM routing gateway with PII redaction, tenant-isolated L1 caching (opt-in L2), safe token compression, and ONNX complexity routing.</p>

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

<img src="docs/assets/dashboard-preview.png" alt="Bifrost dashboard preview showing LLM routing telemetry, cache hits, and live request tracing" width="100%" />

---

## 5-Second Drop-In

Swap `base_url` and pass a Bifrost virtual key (`bf_live_*` for a private workspace, or `bf_sandbox` for the zero-spend demo). Add `X-Provider-Key` to switch from Sandbox mock responses to Live BYOK mode:

```python
from openai import OpenAI

client = OpenAI(
    base_url="https://bifrost-gateway-yb1s.onrender.com/v1",
    api_key="bf_live_your_virtual_key",  # or "bf_sandbox"
    default_headers={
        "X-Bifrost-Profile": "balanced",
        # Optional: uncomment for Live BYOK mode instead of Sandbox mock replies
        # "X-Provider-Key": "sk-your-openai-or-gemini-key",
    },
)

resp = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "Explain consistent hashing in 3 bullets."}],
)
print(resp.choices[0].message.content)
```

Optional request headers:

| Header | Purpose |
| :--- | :--- |
| `X-Provider-Key` | BYOK upstream key (printable ASCII, held in request memory only, scrubbed from logs) |
| `X-Upstream-URL` | Custom OpenAI-compatible base URL (SSRF-validated, no embedded credentials, DNS-pinned) |
| `X-Bifrost-Profile` | `quality`, `balanced`, `eco`, or `aggressive` |
| `X-Bifrost-Cache-Bypass` | Set `true` to skip cache lookup and writes |
| `X-Bifrost-Route` | Set `pinned` to force the requested model and disable auto-routing |

Every response emits `X-Bifrost-*` telemetry headers (`Trace-Id`, `Mode`, `Cache`, `Similarity`, `Model-Served`, `Tokens-Saved`, `Cost-Saved-Usd`, `Overhead-Ms`, `Redactions`, `Complexity-Score`, `Escalated`).

---

## Architecture

Each `POST /v1/chat/completions` request executes a linear pipeline inside FastAPI (`backend/app/routes/proxy.py`). Routing runs before compression so the ONNX classifier scores the unmutated prompt and reuses the `bge-small` embedding generated during inference.

```mermaid
flowchart LR
    Req["Request"] --> Guard["PII Redaction<br/>(keys, JWTs, PII)"]
    Guard --> Cache{"L1 Exact Cache<br/>(Redis · opt-in L2)"}
    Cache -- "Hit" --> Resp["Response / SSE"]
    Cache -- "Miss" --> Router["ONNX Router<br/>(Fast vs Frontier)"]
    Router --> Compress["Token Compression"]
    Compress --> Upstream["Upstream Provider<br/>(Circuit Breaker)"]
    Upstream --> Resp
    Upstream -. "Async write" .-> DB[("Telemetry<br/>(Neon PostgreSQL)")]
```

- **Guard & Redaction:** Enforces 2 MB body cap, SHA-256 virtual key auth (`bf_live_*`) with `owner`/`member` RBAC and atomic rotation, Redis RPM rate limits, per-key and per-tenant atomic Lua daily budget reservations (live mode only), SSRF blocking (`not ip.is_global`) with HTTP/1.1 IP pinning, and linear-time redaction offloaded via `asyncio.to_thread` (preserves valid tool-call JSON).
- **Cache (L1 Default, L2 Opt-In):** Scoped by tenant, mode, upstream host, model, profile, system prompt hash, and sampling params. **L1 exact SHA-256 matching** runs in Redis for authenticated private workspaces; **anonymous sandbox traffic bypasses the shared cache**. **L2 semantic caching is opt-in (disabled by default)** because bi-encoder cosine similarity produces false hits on antonyms and entity swaps (e.g., enable vs. disable 2FA, USD→INR vs. INR→USD).
- **ONNX Complexity Router:** `router.onnx` (`5,466` B) evaluates the 384-d `BAAI/bge-small-en-v1.5` embedding plus 6 structural features with `LogisticRegression(C=0.25)` and 4 profile thresholds (`quality=0.25`, `balanced=0.50`, `eco=0.72`, `aggressive=0.80`). Auto-escalates when `tools`/`functions` are present or within the `0.08` confidence margin.
- **Safe Compression:** Preserves code blocks, URLs, JSON payloads, `role: "tool"` history, `system`, and `developer` messages. `balanced`, `eco`, and `quality` perform **whitespace and greeting-safe** rewrites only; lossy filler-word pruning and old-turn deduplication are opt-in under `aggressive`.
- **Upstream & Telemetry:** Zero-buffer SSE pass-through (2 MB JSON/buffer cap, 120s stream deadline, forced `include_usage: true` on live streams) with per-provider circuit breakers (`OPEN` after 5 failures, `HALF_OPEN` after 30s; HTTP 4xx and pool timeouts do not trip the breaker). Writes traces and daily aggregates asynchronously to PostgreSQL (Neon in production, `postgres:16-alpine` locally).

---

## Benchmarks

### End-to-End Gateway (`backend/benchmarks/results.json`)

Run via `python backend/benchmarks/run_benchmark.py --local` inside the backend container (100 deterministic requests strictly disjoint from `train_router.py`, authenticated `bf_live_*` virtual key, `balanced` profile, `gpt-4o` baseline, real `fastembed`, default L2 disabled):

| Metric | Measured Result |
| :--- | :--- |
| L1 exact cache hits | `20` (`20.0%` overall, `100.0%` repeat recall) |
| L2 semantic cache hits | `0` (`0.0%` — opt-in / disabled by default) |
| Total cache hit rate | `20.0%` (`80` misses) |
| Routing split (80 misses) | `49` fast (`61.25%`) / `31` frontier (`38.75%`), `0` escalated |
| Input token reduction (L1 cache + safe compression) | `1,115 / 3,372` (`33.07%`) |
| Simulated cost reduction (vs. `gpt-4o`) | `$0.045963` saved (`$0.025997` vs. `$0.071960`, `63.87%`) |
| Gateway overhead (mean / p50 / p95 / p99, local) | `18.96 ms` / `14.79 ms` / `33.52 ms` / `49.23 ms` |
| Synthetic PII redaction recall | `12 / 12` (`100.0%`) |
| Antonym / entity-swap false cache hits | `0 / 4` (2FA enable/disable, USD↔INR, adult/child dosage, March/May) |

### ONNX Complexity Router (`backend/app/ml/router_meta.json`)

Trained via `backend/ml/train_router.py` on a **624-prompt synthetic dataset** (`304` unique source groups, `493` train / `131` held-out test using `GroupShuffleSplit` + 5-fold `StratifiedGroupKFold`):

| Model | 5-Fold Group CV F1 | Test Acc | Precision | Recall | F1 | ROC-AUC | Brier | Size |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| ONNX logistic (`bge-small` + 6 features) | `0.9168 ± 0.0266` | `0.9313` | `0.9577` | `0.9189` | `0.9379` | `0.9877` | `0.0491` | `5,466 B` |
| Rule-based structural baseline | — | `0.9084` | `0.9697` | `0.8649` | `0.9143` | — | — | `0 B` |

<sub>Caveats: The router evaluation uses a synthetic 624-prompt dataset (+3/131 correct over the 3-rule baseline), not a real-world production traffic benchmark. The end-to-end workload is synthetic (18 QA, 16 complex, 16 verbose, 20 exact repeats, 18 paraphrases, 12 injected PII fixtures) measured locally with mock upstream replies; PII false-positive precision is not benchmarked. On the hosted **Render free tier**, idle cold starts take **~30–50s** and CPU-throttled per-request embedding overhead is **~1.5–4s** (distinct from local Docker/ASGI latency above).</sub>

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
docker compose exec -e BIFROST_TEST_EMBEDDER=1 backend pytest -v
docker compose exec backend ruff check .
npm --prefix frontend run build
```

### Environment Variables

| Variable | Scope | Default / Example | Required | Notes |
| :--- | :--- | :--- | :---: | :--- |
| `DATABASE_URL` | Backend | `postgresql+asyncpg://bifrost:bifrost@postgres:5432/bifrost` | Yes | Normalizes `postgres://`, `postgresql://`, and `sslmode` for `asyncpg` (Neon-compatible). |
| `REDIS_URL` | Backend | `redis://redis:6379/0` | Yes | Supports `rediss://` TLS (Upstash-compatible). Fails open on outage. |
| `CORS_ORIGINS` | Backend | `["http://localhost:3000","http://localhost:5173"]` | Yes | Explicit allowlist; `*` is forbidden with credentials. |
| `ENV` | Backend | `development` | No | `production` disables `/docs`, `/redoc`, `/openapi.json` and enables HSTS. |
| `SANDBOX_MODE` | Backend | `true` | No | Enables zero-spend mock replies and self-signup workspaces; when `false`, `POST /api/workspaces` requires `ADMIN_API_KEY`. |
| `ADMIN_API_KEY` | Backend | `""` | Prod | Bearer token for cross-tenant admin/audit access and production workspace creation. |
| `LOG_LEVEL` | Backend | `INFO` | No | `DEBUG`, `INFO`, `WARNING`, or `ERROR`. |
| `TRUST_CF_HEADERS` | Backend | `false` | No | Trust `CF-Connecting-IP` / `True-Client-IP` behind Cloudflare. |
| `POSTGRES_USER` | Compose | `bifrost` | No | Used by `postgres:16-alpine` and composed `DATABASE_URL`. |
| `POSTGRES_PASSWORD` | Compose | `bifrost` | Prod | Change from default outside local dev. |
| `POSTGRES_DB` | Compose | `bifrost` | No | Initial PostgreSQL database name. |
| `VITE_API_BASE_URL` | Frontend | `http://localhost:8000` | Yes | Gateway base URL with no trailing slash. |

Production deployment uses `render.yaml` (single-worker Docker container) for the backend, Neon for PostgreSQL, Upstash for Redis, and Cloudflare Pages for `frontend/` (`npm run build`, output `dist`, strict CSP via `public/_headers`).

---

## Repository Layout

```text
backend/        FastAPI proxy, pipeline, DB models, ONNX trainer (ml/), benchmarks/, tests/
frontend/       React 18 + TypeScript + Vite + Tailwind observability dashboard
render.yaml     Render Blueprint for single-worker backend deployment
docker-compose.yml
```

MIT License — see [LICENSE](LICENSE).
