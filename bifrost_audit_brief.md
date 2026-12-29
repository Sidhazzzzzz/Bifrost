# Bifrost v2 — External Stress-Audit & Recruitment Review Brief

## 1. What This Project Actually Does
**Bifrost v2** is a drop-in, OpenAI-compatible **LLM Cost-Control, Routing, and Security Gateway** paired with a real-time React observability console.

Instead of an application or AI agent calling OpenAI, Anthropic, or Google directly—paying full frontier pricing on every prompt and risking secret/PII leaks—developers point their existing OpenAI SDK (`base_url`) to Bifrost. Every `POST /v1/chat/completions` request runs through a **6-stage pipeline**:

1. **Guard & Auth:** Authenticates SHA-256-hashed virtual keys (`bf_live_*`), enforces atomic Redis Lua sliding-window RPM limits (fail-open on Redis outage), enforces per-tenant daily USD budget caps, and rejects bodies >2 MB (`413`).
2. **PII & Secret Redaction:** Scrubs API keys, JWTs, emails, phone numbers, Luhn-valid credit cards, and high-entropy secrets *before* caching, logging, or upstream dispatch.
3. **2-Tier Caching (L1 Exact + L2 Semantic):**
   - **L1 (Redis):** Exact SHA-256 match scoped by `(tenant_id, model, profile, system_prompt_hash, max_tokens, response_format, stop, seed)`—returns in ~5 ms at $0.
   - **L2 (Local `BAAI/bge-small-en-v1.5` via `fastembed`):** Cosine-similarity match on a bounded in-memory LRU ring buffer (max 1,000 global entries) synced with Redis `ZSET`s.
4. **Safe Token Compression:** Deterministically trims boilerplate/filler and deduplicates old turns while shielding fenced code blocks, inline code, valid JSON, and URLs byte-for-byte.
5. **Local ONNX Complexity Router:** A ~5.5 KB ONNX `LogisticRegression` classifier (`384-d` embedding + `6` structural features = `390-d`) scores prompt complexity (`0.0–1.0`) to route simple prompts to fast tiers (`gpt-4o-mini`, `claude-3-5-haiku`, `gemini-2.5-flash`) and complex/tool-calling/uncertain prompts to frontier tiers.
6. **Circuit-Broken Upstream & SSE Proxy:** Supports `$0` deterministic **Sandbox Mode** and **Live BYOK Mode** (`X-Provider-Key` held strictly in memory, never stored/logged), with SSRF DNS-pinning over HTTP/1.1, zero-buffer SSE pass-through, and per-provider `CLOSED -> OPEN -> HALF_OPEN` circuit breakers.

### Control Plane & Frontend (`frontend/`)
- **Overview:** KPI strip (cost reduction, L1/L2 cache hits, tokens saved, overhead/TTFT), Recharts timeseries, routing breakdown, and ONNX router specs.
- **Playground:** Composer-first multi-turn LLM chat workbench with 1-click starter presets, live 6-stage **Pipeline X-Ray** rail, RAM-only BYOK drawer, and 1-click **Connect SDK** snippets (Python, TypeScript, cURL, LangChain/CrewAI).
- **Traces:** Filterable log explorer with slide-over Gantt stage-timing waterfalls and before/after prompt compression diffs.
- **Virtual Keys & Private Workspaces:** Self-serve isolated workspaces (`POST /api/workspaces`), one-time secret reveal modals, and instant key revocation.

---

## 2. Your Role & Audit Rules (No Constraints, No Fluff)
Act as a **Principal Security Engineer, Staff Distributed Systems Engineer, Staff Frontend Architect, and MAANG Hiring Bar Raiser** reviewing `bifrost_backend_audit.md` and `bifrost_frontend_audit.md`.

**Rules:**
- **No glazing or generic praise.** Lead with real bugs, exploit paths, race conditions, and architectural weaknesses.
- **No constraints on what you can critique.** Challenge every assumption—security, backend logic, ML router validity, agentic compatibility, frontend UX/state, deployment config, and resume credibility.
- **Cite exact file paths and function/line context** for every finding. Separate **Critical / High (must fix before deploy)** from **Medium / Low / Nitpicks**.

---

## 3. Audit Checklist (Stress-Test All 6 Areas)

### A. Security & OWASP LLM/API Hardening
- **SSRF & Network:** Can `X-Upstream-URL` bypass `_is_blocked_ip`, DNS pinning, redirects, IPv6/IPv4-mapped ranges, or HTTP/1.1 `Host`/SNI handling?
- **Auth & Tenant Isolation:** Can Tenant A read, poison, or trigger cache hits/traces/keys belonging to Tenant B or `sandbox`? Are `ADMIN_API_KEY`, `X-Forwarded-For` IP rate limiting, and `POST /api/workspaces` spoofable or abusable?
- **Secret & PII Leakage:** Can `X-Provider-Key`, raw `bf_live_*` keys, or unredacted prompts leak into Postgres, Redis, exception tracebacks, `structlog`, or browser storage? Check OWASP LLM Top 10 risks (sensitive data disclosure, unbounded consumption, improper output handling/XSS).

### B. Backend Logic, Concurrency & Stress Failure Modes
- **Races & Atomicity:** Check `DailyUsage` budget enforcement under concurrent bursts, L2 cache hydration/eviction races, and circuit breaker `HALF_OPEN` probe handling on client disconnect (`CancelledError` / `GeneratorExit`).
- **Streaming & Resource Bounds:** Check SSE error handling, partial stream caching prevention, memory growth under sustained load, and whether `FastAPI + fastembed + onnxruntime` can actually survive a **512 MB RAM** Render container.
- **ML Router Rigor:** Critique `train_router.py`, feature extraction parity, calibration, and benchmark methodology (`run_benchmark.py` / `results.json`). What will an ML interviewer tear apart?

### C. Agentic & SDK Readiness
- Is `/v1/chat/completions` truly drop-in compatible with the **OpenAI Python/TS SDKs, LangChain, CrewAI, and MCP/tool-calling agents**?
- Check tool calls (`tools`, `tool_choice`), multi-turn `tool` role messages, `stream_options.include_usage`, error JSON shapes, and `X-Bifrost-*` headers. What breaks when a real multi-step agent loop runs through Bifrost?

### D. Frontend UI/UX, State & Clean Code
- Audit `PlaygroundPage`, `PipelineXRay`, `OverviewPage`, `TracesPage`, `KeysPage`, `Walkthrough`, `WorkspaceModal`, and `api.ts` for:
  - Broken states, race conditions, memory/abort leaks, or stale closures.
  - UX friction, mobile overflow, keyboard/accessibility gaps, or anything that still feels "AI-generated" rather than engineering-grade.
  - Dead code, duplicated logic, or brittle TypeScript types.

### E. Deployment & Production Readiness
- Audit `Dockerfile`, `render.yaml`, `docker-compose.yml`, `frontend/public/_headers`, and `config.py` for cold-start traps, `DATABASE_URL`/`REDIS_URL` TLS issues (Neon/Supabase/Upstash), CORS edge cases, and healthcheck failures.

### F. Resume & Recruitment Bar-Raiser Verdict
- Give an honest verdict: does this stand out as a **top-tier flagship project** for a **B.Tech CSE (AI/ML) student targeting MAANG SWE/AI roles or a top German M.Sc.**, or what is still missing to make it undeniable?
- List the **top 5 hardest technical interview questions** a staff engineer would ask about this codebase, and flag any claims in `README.md` that aren't backed by the code.
---

### G. Agensi.io Marketplace & `SKILL.md` Packaging Readiness
Context: **Agensi.io** (an AI agent skill marketplace built on the open `SKILL.md` + MCP standard for Claude Code, Cursor, Codex, etc., with an 8-point automated security scan for dangerous commands, prompt injection, and data exfiltration) approached me about packaging **Bifrost** as a listed agent skill.

Audit Bifrost specifically for this opportunity:
- **Packaging Fit:** Can Bifrost v2 be cleanly packaged as a `SKILL.md` skill (e.g., an agent-driven setup/ops skill that boots Bifrost via Docker Compose, wires an agent's `base_url` to `/v1`, and audits token/cost spend) without requiring hacky manual steps?
- **8-Point Security Scan Risks:** Flag anything in the repo (shell commands, Docker mounts, credential handling, `X-Provider-Key` / `bf_live_*` flows, default `SANDBOX_MODE=true`) that could trip a marketplace security review for credential leakage, unsafe network access, or overly broad permissions.
- **Strategic Verdict:** Be candid—is packaging Bifrost as a skill on Agensi.io worth the maintenance effort (and free vs. paid), or is Bifrost better positioned purely as a standalone open-source / resume flagship? If it *is* worth listing, list the exact 3–5 deliverables needed (e.g., `SKILL.md`, minimal setup script, permission scope declaration).