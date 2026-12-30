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

- **Virtual keys (`bf_live_*`):** Only the short prefix and SHA-256 hash (`key_hash`) are persisted in PostgreSQL. Plaintext keys are returned once on creation/rotation and never stored or logged.
- **BYOK upstream keys (`X-Provider-Key`):** Held in request-scoped memory only to proxy the upstream call. They are scrubbed from application logs, traces, and telemetry records.
- **Pre-cache / pre-upstream redaction:** PII and secret redaction (API keys, JWTs, emails, phone numbers, Luhn-valid cards) runs before L1/L2 cache lookups, cache writes, upstream dispatch, and prompt-preview storage.
- **Environment-enforced access control:** `CORS_ORIGINS` uses an explicit allowlist, and cross-tenant admin/audit access requires `ADMIN_API_KEY` (loaded from environment variables). Anonymous sandbox requests are scoped to the read-only `sandbox` tenant and IP rate-limited.
- **SSRF protection:** Custom `X-Upstream-URL` targets allow `http`/`https` only, resolve DNS asynchronously, reject non-global IPs (`not ip.is_global`), and pin the validated IP on connect. Custom upstream requests bypass the shared cache and provider circuit breakers.

## Scope & Caveats

Bifrost provides defense-in-depth redaction and routing controls, not a compliance guarantee. Redaction is pattern- and entropy-based and cannot guarantee zero false negatives on arbitrary formats.
