# Security Policy

## Supported Versions

| Version | Supported |
| :--- | :---: |
| `2.x` (`main`) | Yes |
| `< 2.0` | No |

## Reporting a Vulnerability

Do **not** open a public GitHub issue for security vulnerabilities.

Instead, report suspected issues privately via [GitHub Security Advisories](https://github.com/Sidhazzzzzz/Bifrost/security/advisories/new). Include:

- Affected component, endpoint, or file path
- Minimal reproduction steps or proof of concept
- Potential impact (e.g., cross-tenant data exposure, SSRF, secret leakage, auth bypass)

**Response timeline:** Expect an initial acknowledgment within **48–72 hours**, followed by triage status and a coordinated disclosure timeline once confirmed.

## Data & Secret Handling

- **Virtual keys (`bf_live_*`):** Only the short prefix and SHA-256 hash (`key_hash`) are persisted in PostgreSQL. Plaintext keys are returned once on creation/rotation and never stored or logged. Key rotation uses a conditional atomic `UPDATE ... WHERE revoked_at IS NULL`.
- **RBAC & tenant isolation:** `owner`/`admin` keys can list, mint, rotate, and revoke keys. `member` keys receive HTTP `403` on `/api/keys` management endpoints and are scoped strictly to their own traces (`RequestLog.key_id`) on `/api/requests`.
- **BYOK upstream keys (`X-Provider-Key`):** Validated as printable ASCII, held in request-scoped memory only to proxy the upstream call, and scrubbed from application logs, traces, and telemetry records.
- **Pre-cache / pre-upstream redaction:** Linear-time PII and secret redaction (API keys, Slack/Stripe tokens, PEM keys, JWTs, URL credentials, unquoted/quoted passwords, emails, phone numbers, Luhn-valid cards, anchored JSON secret keys) runs off the event loop before cache lookups, cache writes, upstream dispatch, and prompt-preview storage.
- **Caching isolation:** Anonymous sandbox requests bypass shared caching. L1 exact caching is scoped per authenticated tenant/mode/upstream/model/profile/system-prompt/sampling params. L2 semantic caching is opt-in (disabled by default).
- **Production hardening:** When `ENV=production`, `/docs`, `/redoc`, and `/openapi.json` are disabled and `Strict-Transport-Security` is enabled. When `SANDBOX_MODE=false`, `POST /api/workspaces` requires a valid `ADMIN_API_KEY` Bearer token (HTTP `403` otherwise). `CORS_ORIGINS` enforces an explicit allowlist and rejects `*`.
- **SSRF protection:** Custom `X-Upstream-URL` targets allow `http`/`https` only, forbid embedded `user:pass` credentials, resolve DNS asynchronously, reject non-global IPs (`not ip.is_global`), and pin the validated IP on connect. Custom upstream requests bypass the shared cache and global provider circuit breakers.

## Scope & Caveats

Bifrost provides defense-in-depth redaction and routing controls, not a compliance guarantee. Redaction is pattern- and entropy-based and cannot guarantee zero false negatives on arbitrary formats.
